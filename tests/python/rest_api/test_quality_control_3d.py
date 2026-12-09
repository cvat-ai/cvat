# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import json
from http import HTTPStatus
from io import BytesIO
from pathlib import Path
from time import monotonic, sleep
from types import SimpleNamespace
from typing import Any
from zipfile import ZipFile

import pytest
import requests
from deepdiff import DeepDiff
from PIL import Image

from shared.utils.config import (
    delete_method,
    get_method,
    make_api_client,
    patch_method,
    post_method,
    put_method,
)

from .test_quality_requirements import _QualityRequirementsTestBase
from .utils import create_quality_report, create_task, export_backup, import_backup


def point_clouds(*, context_images: bool = False) -> BytesIO:
    """Repeated basenames exercise frame identity independently of file names."""
    archive = BytesIO()
    archive.name = "quality-clouds.zip"
    with ZipFile(archive, "w") as output:
        for frame in range(18):
            output.writestr(
                f"{frame:02d}/frame.pcd",
                "VERSION .7\nFIELDS x y z\nSIZE 4 4 4\nTYPE F F F\nCOUNT 1 1 1\n"
                "WIDTH 2\nHEIGHT 1\nVIEWPOINT 0 0 0 1 0 0 0\nPOINTS 2\nDATA ascii\n"
                f"{frame} 0 0\n{frame} 1 1\n",
            )
            if context_images:
                image = BytesIO()
                Image.new("RGB", (8, 8), color=(frame * 10, 0, 0)).save(image, format="PNG")
                output.writestr(f"{frame:02d}/frame.png", image.getvalue())
    archive.seek(0)
    return archive


def cuboid(label_id, *, x=0, frame=0, size=(2, 2, 2), angles=(0, 0, 0), **fields):
    return {
        "type": "cuboid",
        "frame": frame,
        "label_id": label_id,
        "points": [x, 0, 0, *angles, *size, *([0] * 7)],
        "occluded": False,
        "outside": False,
        "attributes": [],
        "source": "manual",
        **fields,
    }


@pytest.mark.usefixtures(
    "restore_db_per_function",
    "restore_redis_inmem_per_function",
    "restore_redis_ondisk_per_function",
)
@pytest.mark.timeout(120)
class TestCuboidQuality(_QualityRequirementsTestBase):
    def create_cloud_task(
        self,
        user: str,
        *,
        project_id: int | None = None,
        gt: bool = True,
        validation_mode: str | None = None,
        frames_per_job_count: int = 1,
    ) -> SimpleNamespace:
        spec = {"name": "3D quality REST"}
        if project_id is not None:
            spec["project_id"] = project_id
        else:
            spec["labels"] = [
                {
                    "name": name,
                    "type": "cuboid",
                    "attributes": [
                        {
                            "name": attr,
                            "input_type": "text",
                            "mutable": False,
                            "default_value": "external-id" if attr == "track_id" else "generated",
                            "values": [],
                        }
                        for attr in ("source", "track_id")
                    ],
                }
                for name in ("car", "person")
            ]
        data = {
            "image_quality": 100,
            "client_files": [point_clouds(context_images=validation_mode == "gt_pool")],
            "start_frame": 10,
            "stop_frame": 16,
            "frame_filter": "step=2",
        }
        if validation_mode is not None:
            data["validation_params"] = {
                "mode": validation_mode,
                "frame_selection_method": "random_uniform",
                "frame_count": 2,
                "random_seed": 42,
            }
            if validation_mode == "gt_pool":
                spec["segment_size"] = 4
                for field in ("start_frame", "stop_frame", "frame_filter"):
                    del data[field]
                data.update(sorting_method="random", use_cache=True, chunk_size=2)
                data["validation_params"]["frames_per_job_count"] = frames_per_job_count
        task_id, _ = create_task(user, spec, data)
        task = SimpleNamespace(
            id=task_id,
            labels=self._get_task_labels_by_name(user, task_id=task_id),
            gt_id=None,
        )
        jobs = get_method(user, "jobs", task_id=task.id).json()["results"]
        task.jobs = [job for job in jobs if job["type"] == "annotation"]
        task.job_id = next(job["id"] for job in jobs if job["type"] == "annotation")
        if validation_mode is not None:
            task.gt_id = next(job["id"] for job in jobs if job["type"] == "ground_truth")
        elif gt:
            task.gt_id = self.create_gt(user, task.id)
        if task.gt_id is not None:
            self._complete_job(user, task.gt_id)
        task.settings = self._get_task_settings(user, task_id=task.id)
        task.base = next(
            requirement
            for requirement in task.settings["requirements"]
            if requirement["annotation_type"] == "cuboid"
        )
        assert task.base["name"] == "Base cuboid"
        assert task.base["enabled"] is False
        return task

    @staticmethod
    def create_gt(user, task_id):
        response = post_method(
            user,
            "jobs",
            {
                "task_id": task_id,
                "type": "ground_truth",
                "frame_selection_method": "manual",
                "frames": [0, 2],
            },
        )
        assert response.status_code == HTTPStatus.CREATED, response.content
        return response.json()["id"]

    @pytest.fixture
    def cloud_task(self, admin_user):
        return self.create_cloud_task(admin_user)

    @staticmethod
    def put_annotations(user, job_id, *, shapes=(), tracks=()):
        response = put_method(
            user,
            f"jobs/{job_id}/annotations",
            {"version": 0, "tags": [], "shapes": list(shapes), "tracks": list(tracks)},
        )
        assert response.status_code == HTTPStatus.OK, response.content
        return response.json()

    def enable(self, user, task, **fields):
        requirement, response = self._patch_requirement(
            user, task.base["id"], {"enabled": True, "iou_threshold": 0.5, **fields}
        )
        assert response.status_code == HTTPStatus.OK, response.content
        return requirement

    def report(self, user, task):
        report = create_quality_report(user=user, task_id=task.id)
        return report, self._get_report_data(user, report["id"])

    def test_project_can_configure_both_dimensions_before_adding_tasks(
        self, admin_user: str
    ) -> None:
        # https://github.com/cvat-ai/cvat/pull/11557#issuecomment-7480153547
        response = post_method(
            admin_user,
            "projects",
            {"name": "Mixed quality requirements", "labels": [{"name": "car", "type": "cuboid"}]},
        )
        assert response.status_code == HTTPStatus.CREATED
        project_id = response.json()["id"]
        settings = self._get_project_settings(admin_user, project_id=project_id)
        assert {
            r["annotation_type"] for r in settings["requirements"]
        } == self._base_annotation_types
        configured, response = self._patch_settings(
            admin_user,
            settings["id"],
            {
                "requirements": [
                    {**r, "enabled": r["annotation_type"] in {"rectangle", "cuboid"}}
                    for r in settings["requirements"]
                ]
            },
        )
        assert response.status_code == HTTPStatus.OK, response.content
        assert sum(r["enabled"] for r in configured["requirements"]) == 2

        project_report = create_quality_report(user=admin_user, project_id=project_id)
        project_data = self._get_report_data(admin_user, project_report["id"])
        assert set(project_data["groups"]) == {"Base rectangle", "Base cuboid"}
        assert project_data["comparison_summary"]["requirements"]["enabled_count"] == 2
        assert project_data["comparison_summary"]["requirements"]["not_computed_count"] == 2

        task = self.create_cloud_task(admin_user, project_id=project_id, gt=False)
        project_report = create_quality_report(user=admin_user, project_id=project_id)
        project_data = self._get_report_data(admin_user, project_report["id"])
        assert set(project_data["groups"]) == {"Base cuboid"}
        assert project_data["comparison_summary"]["requirements"]["enabled_count"] == 1
        assert project_data["comparison_summary"]["requirements"]["not_computed_count"] == 1

        task.gt_id = self.create_gt(admin_user, task.id)
        self._complete_job(admin_user, task.gt_id)
        shape = cuboid(task.labels["car"].id)
        self.put_annotations(admin_user, task.gt_id, shapes=[shape])
        self.put_annotations(admin_user, task.job_id, shapes=[shape])
        report, data = self.report(admin_user, task)
        project_report = create_quality_report(user=admin_user, project_id=project_id)
        project_data = self._get_report_data(admin_user, project_report["id"])

        assert self._get_project_settings(admin_user, project_id=project_id)["requirements"] == (
            configured["requirements"]
        )
        assert set(data["groups"]) == {"Base cuboid"}
        assert data["comparison_summary"]["requirements"]["enabled_count"] == 1
        assert data["groups"]["Base cuboid"]["comparison_summary"]["score"] == 1
        assert self._get_report_conflicts(admin_user, report["id"]) == []
        assert set(project_data["groups"]) == {"Base cuboid"}
        assert project_data["comparison_summary"]["requirements"]["enabled_count"] == 1

        _, response = self._patch_settings(
            admin_user, configured["id"], {"job_filter": '{"==":[{"var":"id"},0]}'}
        )
        assert response.status_code == HTTPStatus.OK, response.content
        project_report = create_quality_report(user=admin_user, project_id=project_id)
        project_data = self._get_report_data(admin_user, project_report["id"])
        assert project_data["comparison_summary"]["tasks"]["included_count"] == 0
        assert set(project_data["groups"]) == {"Base cuboid"}
        assert project_data["comparison_summary"]["requirements"]["enabled_count"] == 1
        assert project_data["comparison_summary"]["requirements"]["not_computed_count"] == 1

    def test_settings_are_initialized_before_gt_and_preserved_when_recreated(self, admin_user):
        task = self.create_cloud_task(admin_user, gt=False)
        requirements = task.settings["requirements"]
        assert {r["annotation_type"] for r in requirements} == self._base_annotation_types
        before = task.settings["updated_date"]
        for query in ({"task_id": task.id}, {"settings_id": task.settings["id"]}):
            listed_requirements, response = self._list_requirements(admin_user, **query)
            assert response.status_code == HTTPStatus.OK
            assert {r["id"] for r in listed_requirements} == {r["id"] for r in requirements}
        assert self._get_task_settings(admin_user, task_id=task.id)["updated_date"] == before
        settings, response = self._patch_settings(
            admin_user, task.settings["id"], {"inherit": False}
        )
        assert response.status_code == HTTPStatus.OK
        assert settings["requirements"] == requirements

        gt_id = self.create_gt(admin_user, task.id)
        settings = self._get_task_settings(admin_user, task_id=task.id)
        base = next(r for r in settings["requirements"] if r["annotation_type"] == "cuboid")
        assert (base["name"], base["annotation_type"], base["enabled"]) == (
            "Base cuboid",
            "cuboid",
            False,
        )
        base, response = self._patch_requirement(
            admin_user, base["id"], {"enabled": True, "iou_threshold": 0.8}
        )
        assert response.status_code == HTTPStatus.OK
        requirements = self._get_task_settings(admin_user, task_id=task.id)["requirements"]
        response = delete_method(admin_user, f"jobs/{gt_id}")
        assert response.status_code == HTTPStatus.NO_CONTENT
        self.create_gt(admin_user, task.id)
        assert self._get_task_settings(admin_user, task_id=task.id)["requirements"] == requirements

    def test_metrics_conflicts_pagination_and_stored_references(self, admin_user, cloud_task):
        task = cloud_task
        car, person = (task.labels[name].id for name in ("car", "person"))
        gt = [cuboid(car, x=10 * i) for i in range(5)]
        ds = [cuboid(car, x=10 * i) for i in range(3)]
        ds += [cuboid(person, x=30), cuboid(car, x=100)]
        saved_gt = self.put_annotations(admin_user, task.gt_id, shapes=gt)
        saved_ds = self.put_annotations(admin_user, task.job_id, shapes=ds)
        self.enable(admin_user, task)
        report, data = self.report(admin_user, task)
        summary = data["groups"]["Base cuboid"]["comparison_summary"]
        assert summary["score"] == 0.5
        response = get_method(admin_user, "quality/reports", parent_id=report["id"], target="job")
        assert response.status_code == HTTPStatus.OK
        [job_report] = response.json()["results"]
        conflicts = self._get_report_conflicts(admin_user, job_report["id"])
        assert {c["type"] for c in conflicts} == {
            "missing_annotation",
            "extra_annotation",
            "mismatching_label",
        }
        expected = {
            "missing_annotation": {(task.gt_id, saved_gt["shapes"][4]["id"])},
            "extra_annotation": {(task.job_id, saved_ds["shapes"][4]["id"])},
            "mismatching_label": {
                (task.gt_id, saved_gt["shapes"][3]["id"]),
                (task.job_id, saved_ds["shapes"][3]["id"]),
            },
        }
        for conflict in conflicts:
            assert conflict["frame"] == 0
            assert {(r["job_id"], r["obj_id"]) for r in conflict["annotation_ids"]} == expected[
                conflict["type"]
            ]
            assert all(
                r["shape_type"] == "cuboid" and r["type"] == "shape"
                for r in conflict["annotation_ids"]
            )
        response = get_method(
            admin_user,
            "quality/conflicts",
            report_id=report["id"],
            job_id=task.job_id,
            frame=0,
            page_size=1,
        )
        assert response.status_code == HTTPStatus.OK
        assert response.json()["count"] == len(conflicts)
        assert len(response.json()["results"]) == 1
        assert response.json()["next"] is not None

        self.put_annotations(admin_user, task.job_id, shapes=gt)
        new_report, data = self.report(admin_user, task)
        assert new_report["id"] != report["id"]
        assert data["groups"]["Base cuboid"]["comparison_summary"]["score"] == 1
        self.put_annotations(admin_user, task.gt_id)
        assert self._get_report_conflicts(admin_user, job_report["id"]) == conflicts

    def test_matching_thresholds_labels_duplicates_and_empty_sides(self, admin_user, cloud_task):
        task = cloud_task
        car, person = (task.labels[name].id for name in ("car", "person"))
        cases = [
            # Labels take precedence over the higher-IoU, wrong-label pair.
            ([cuboid(car), cuboid(person, x=1)], [cuboid(person), cuboid(car, x=1)], 0.3, 1, 0),
            ([cuboid(car), cuboid(person, x=1)], [cuboid(person), cuboid(car, x=1)], 0.5, 0, 2),
            ([cuboid(car)], [cuboid(car), cuboid(car)], 0.5, 0.5, 1),
            ([cuboid(car)], [cuboid(car, x=10)], 0, 0, 2),
            ([cuboid(car)], [], 0.5, 0, 1),
            ([], [cuboid(car)], 0.5, 0, 1),
            ([], [], 0.5, None, 0),
        ]
        for gt, ds, threshold, score, conflict_count in cases:
            self.put_annotations(admin_user, task.gt_id, shapes=gt)
            self.put_annotations(admin_user, task.job_id, shapes=ds)
            self.enable(admin_user, task, iou_threshold=threshold)
            report, data = self.report(admin_user, task)
            assert data["groups"]["Base cuboid"]["comparison_summary"]["score"] == score, (
                gt,
                ds,
                threshold,
            )
            assert len(self._get_report_conflicts(admin_user, report["id"])) == conflict_count

    def test_small_rotated_cuboids_keep_annotation_precision(self, admin_user, cloud_task):
        task = cloud_task
        shape = cuboid(
            task.labels["car"].id,
            x=0.123456,
            size=(0.004, 0.006, 0.008),
            angles=(0.31, -0.47, 0.83),
        )
        self.put_annotations(admin_user, task.gt_id, shapes=[shape])
        self.put_annotations(admin_user, task.job_id, shapes=[shape])
        self.enable(admin_user, task, iou_threshold=1)
        report, data = self.report(admin_user, task)
        assert data["groups"]["Base cuboid"]["comparison_summary"]["score"] == 1
        assert self._get_report_conflicts(admin_user, report["id"]) == []

    def test_tracks_interpolate_and_conflicts_reference_server_track_ids(
        self, admin_user: str, cloud_task: SimpleNamespace
    ) -> None:
        task = cloud_task

        def track(stop):
            shapes = [cuboid(task.labels["car"].id, x=frame, frame=frame) for frame in (0, stop)]
            for shape in shapes:
                del shape["label_id"]
                del shape["source"]
            return {
                "frame": 0,
                "label_id": task.labels["car"].id,
                "attributes": [],
                "shapes": shapes,
            }

        gt = self.put_annotations(admin_user, task.gt_id, tracks=[track(2)])
        self.put_annotations(admin_user, task.job_id, tracks=[track(3)])
        self.enable(admin_user, task)
        report, data = self.report(admin_user, task)
        assert data["comparison_summary"]["frames"] == [0, 2]
        assert data["groups"]["Base cuboid"]["comparison_summary"]["score"] == 1
        assert self._get_report_conflicts(admin_user, report["id"]) == []
        self.put_annotations(admin_user, task.job_id)
        report, _ = self.report(admin_user, task)
        conflicts = self._get_report_conflicts(admin_user, report["id"])
        assert {c["frame"] for c in conflicts} == {0, 2}
        assert len(conflicts) == 2
        for conflict in conflicts:
            [reference] = conflict["annotation_ids"]
            assert reference == {
                "obj_id": gt["tracks"][0]["id"],
                "job_id": task.gt_id,
                "type": "track",
                "shape_type": "cuboid",
            }

    def test_disabled_gt_frames_are_excluded_from_quality_reports(self, admin_user: str) -> None:
        # https://github.com/cvat-ai/cvat/pull/11557
        task = self.create_cloud_task(admin_user, validation_mode="gt")
        response = get_method(admin_user, f"tasks/{task.id}/validation_layout")
        assert response.status_code == HTTPStatus.OK, response.content
        frames = response.json()["validation_frames"]
        assert len(frames) == 2
        self.put_annotations(
            admin_user,
            task.gt_id,
            shapes=[cuboid(task.labels["car"].id, frame=frame) for frame in frames],
        )
        self.enable(admin_user, task)

        response = patch_method(
            admin_user, f"tasks/{task.id}/validation_layout", {"disabled_frames": [frames[1]]}
        )
        assert response.status_code == HTTPStatus.OK, response.content
        report, data = self.report(admin_user, task)

        assert data["comparison_summary"]["frames"] == [frames[0]]
        assert [c["frame"] for c in self._get_report_conflicts(admin_user, report["id"])] == [
            frames[0]
        ]

    def test_metadata_filters_and_attribute_comparison(self, admin_user, cloud_task):
        task = cloud_task
        label = task.labels["car"]
        source_id = next(attr.id for attr in label.attributes if attr.name == "source")
        shape = cuboid(
            label.id, occluded=True, attributes=[{"spec_id": source_id, "value": "generated"}]
        )
        self.put_annotations(admin_user, task.gt_id, shapes=[shape])
        self.put_annotations(admin_user, task.job_id, shapes=[shape])
        self.enable(
            admin_user,
            task,
            filter=json.dumps(
                {
                    "and": [
                        {"==": [{"var": "shape.source"}, "manual"]},
                        {"==": [{"var": "shape.occluded"}, True]},
                        {"==": [{"var": "shape.attribute.name"}, "source"]},
                        {"==": [{"var": "shape.attribute.value"}, "generated"]},
                    ]
                }
            ),
        )
        _, data = self.report(admin_user, task)
        assert data["groups"]["Base cuboid"]["comparison_summary"]["score"] == 1
        shape["attributes"][0]["value"] = "generateX"
        self.put_annotations(admin_user, task.job_id, shapes=[shape])
        for comparator, count in (({}, 2), ({"comparator": "levenshtein", "threshold": 0.7}, 0)):
            self.enable(
                admin_user,
                task,
                filter="",
                attribute_comparison={
                    "rules": [{"spec_id": source_id, "enabled": True, **comparator}]
                },
            )
            report, _ = self.report(admin_user, task)
            assert len(self._get_report_conflicts(admin_user, report["id"])) == count

    def test_requirement_inheritance_and_settings_round_trip(self, admin_user, cloud_task):
        task = cloud_task
        self.enable(admin_user, task, iou_threshold=0.8)
        child, response = self._create_requirement(
            admin_user,
            {
                "settings_id": task.settings["id"],
                "parent_requirement": task.base["id"],
                "name": "Cars",
                "annotation_type": "cuboid",
                "required_score": 0.8,
            },
        )
        assert response.status_code == HTTPStatus.CREATED, response.content
        assert child["annotation_type"] is None
        assert child["effective"]["annotation_type"] == "cuboid"
        assert child["effective"]["iou_threshold"] == 0.8
        for threshold, effective in ((0.6, 0.6), (None, 0.8)):
            child, response = self._patch_requirement(
                admin_user, child["id"], {"iou_threshold": threshold}
            )
            assert response.status_code == HTTPStatus.OK
            assert child["iou_threshold"] == threshold
            assert child["effective"]["iou_threshold"] == effective
        settings = self._get_task_settings(admin_user, task_id=task.id)
        restored, response = self._patch_settings(
            admin_user, settings["id"], {"requirements": settings["requirements"]}
        )
        assert response.status_code == HTTPStatus.OK, response.content
        assert not DeepDiff(
            restored["requirements"],
            settings["requirements"],
            exclude_regex_paths=[r"root\[\d+\]\['updated_date'\]"],
        )

    def test_unsupported_cuboid_parameters_are_rejected_atomically(self, admin_user, cloud_task):
        task = cloud_task
        cases = [
            {"iou_threshold": {"type": "iou", "mode": "constant", "value": 0.5}},
            {"iou_threshold": -0.1},
            {"iou_threshold": 1.1},
            {"similarity_metric": "boundary_f"},
            {"match_groups": True},
            {"group_match_threshold": 0.5},
            {"panoptic_comparison": True},
            {"filter": '{"var":"shape.area"}'},
            {"filter": '{"var":"shape.track.area"}'},
            {"filter": '{"var":"shape.skeleton.label"}'},
        ]
        before = self._get_task_settings(admin_user, task_id=task.id)
        for fields in cases:
            _, response = self._patch_requirement(admin_user, task.base["id"], fields)
            assert response.status_code == HTTPStatus.BAD_REQUEST, (fields, response.content)
            _, response = self._patch_settings(
                admin_user,
                task.settings["id"],
                {"requirements": [{"id": task.base["id"], "enabled": True, **fields}]},
            )
            assert response.status_code == HTTPStatus.BAD_REQUEST, (fields, response.content)
            assert self._get_task_settings(admin_user, task_id=task.id) == before

    @pytest.mark.parametrize("validation_mode", ["gt", "gt_pool"])
    def test_project_initialization_inheritance_aggregation_and_report_reuse(
        self,
        admin_user: str,
        validation_mode: str,
    ) -> None:
        response = post_method(
            admin_user,
            "projects",
            {"name": "3D quality project", "labels": [{"name": "car", "type": "cuboid"}]},
        )
        assert response.status_code == HTTPStatus.CREATED
        project_id = response.json()["id"]
        sibling = self.create_cloud_task(admin_user, project_id=project_id, gt=False)
        project_settings = self._get_project_settings(admin_user, project_id=project_id)
        assert {
            r["annotation_type"] for r in project_settings["requirements"]
        } == self._base_annotation_types
        task = self.create_cloud_task(
            admin_user, project_id=project_id, validation_mode=validation_mode
        )
        settings = self._get_project_settings(admin_user, project_id=project_id)
        base = next(r for r in settings["requirements"] if r["annotation_type"] == "cuboid")
        assert base["annotation_type"] == "cuboid"
        assert task.settings["inherit"] is True
        assert {
            r["annotation_type"]
            for r in self._get_task_settings(admin_user, task_id=sibling.id)["requirements"]
        } == self._base_annotation_types
        _, response = self._patch_requirement(admin_user, base["id"], {"enabled": True})
        assert response.status_code == HTTPStatus.OK
        task_report, _ = self.report(admin_user, task)
        project_report = create_quality_report(user=admin_user, project_id=project_id)
        response = get_method(
            admin_user, "quality/reports", parent_id=project_report["id"], target="task"
        )
        assert response.status_code == HTTPStatus.OK
        [child_report] = response.json()["results"]
        assert child_report["id"] == task_report["id"]
        timestamp = self._get_project_settings(admin_user, project_id=project_id)["updated_date"]
        self.create_gt(admin_user, sibling.id)
        settings = self._get_project_settings(admin_user, project_id=project_id)
        preserved_base = next(r for r in settings["requirements"] if r["id"] == base["id"])
        assert preserved_base["enabled"] is True
        assert settings["updated_date"] == timestamp

    def test_ground_truth_media_and_backup_restore(
        self, admin_user: str, cloud_task: SimpleNamespace, tmp_path: Path
    ) -> None:
        task = cloud_task
        response = get_method(admin_user, f"jobs/{task.gt_id}/data/meta")
        assert response.status_code == HTTPStatus.OK
        # Media metadata uses source frame numbers; annotations and reports use task indices.
        assert response.json()["included_frames"] == [10, 14]
        for job_id, frame, quality in ((task.gt_id, 2, "original"), (task.job_id, 0, "compressed")):
            response = get_method(
                admin_user, f"jobs/{job_id}/data", type="frame", number=frame, quality=quality
            )
            assert response.status_code == HTTPStatus.OK
            assert b"FIELDS" in response.content[:500]
        response = get_method(
            admin_user, f"jobs/{task.gt_id}/data", type="chunk", number=0, quality="compressed"
        )
        assert response.status_code == HTTPStatus.OK
        with ZipFile(BytesIO(response.content)) as chunk:
            assert chunk.namelist()
            assert all(name.endswith(".pcd") for name in chunk.namelist())
            assert all(b"FIELDS" in chunk.read(name)[:500] for name in chunk.namelist())
        shape = cuboid(task.labels["car"].id, angles=(0.31, -0.47, 0.83))
        self.put_annotations(admin_user, task.gt_id, shapes=[shape])
        self.enable(admin_user, task)
        report, _ = self.report(admin_user, task)
        assert len(self._get_report_conflicts(admin_user, report["id"])) == 1
        with make_api_client(admin_user) as client:
            backup = export_backup(client.tasks_api, id=task.id, lightweight=False)
            backup_path = tmp_path / "3d-quality-backup.zip"
            backup_path.write_bytes(backup)
            with backup_path.open("rb") as backup_file:
                request = import_backup(
                    client.tasks_api, task_file_request={"task_file": backup_file}
                )
            assert request.status.value == "finished", request.message
            restored_id = request.result_id
        settings = self._get_task_settings(admin_user, task_id=restored_id)
        base = next(r for r in settings["requirements"] if r["annotation_type"] == "cuboid")
        assert base["annotation_type"] == "cuboid"
        # Backups recreate the GT and its default requirements, not quality settings.
        assert base["enabled"] is False
        response = get_method(admin_user, "jobs", task_id=restored_id, type="ground_truth")
        assert response.status_code == HTTPStatus.OK
        [gt] = response.json()["results"]
        self._complete_job(admin_user, gt["id"])
        response = get_method(admin_user, f"jobs/{gt['id']}/annotations")
        assert response.status_code == HTTPStatus.OK
        [restored_shape] = response.json()["shapes"]
        assert restored_shape["type"] == "cuboid"
        assert restored_shape["points"] == shape["points"]
        restored = SimpleNamespace(id=restored_id, base=base)
        self.enable(admin_user, restored)
        report, _ = self.report(admin_user, restored)
        assert len(self._get_report_conflicts(admin_user, report["id"])) == 1

    def test_report_without_ground_truth_is_rejected(self, admin_user):
        task = self.create_cloud_task(admin_user, gt=False)
        response = post_method(admin_user, "quality/reports", {"task_id": task.id})
        assert response.status_code == HTTPStatus.BAD_REQUEST
        response = get_method(admin_user, "quality/reports", task_id=task.id, target="task")
        assert response.status_code == HTTPStatus.OK
        assert response.json()["count"] == 0

    @pytest.fixture
    def honeypot_task(self, admin_user: str) -> SimpleNamespace:
        task = self.create_cloud_task(admin_user, validation_mode="gt_pool")
        response = get_method(admin_user, f"tasks/{task.id}/validation_layout")
        assert response.status_code == HTTPStatus.OK
        task.layout = response.json()
        assert task.layout["mode"] == "gt_pool"
        assert len(task.jobs) == task.layout["honeypot_count"] == 4
        assert len(task.layout["validation_frames"]) == 2
        assert set(task.layout["honeypot_real_frames"]) == set(task.layout["validation_frames"])
        return task

    def test_honeypot_reports_match_source_frames_and_preserve_conflict_references(
        self,
        admin_user: str,
        honeypot_task: SimpleNamespace,
    ) -> None:
        task = honeypot_task
        car, person = (task.labels[name].id for name in ("car", "person"))
        source_shapes = {
            frame: cuboid(car, frame=frame, x=10 * index, angles=(0.31, -0.47, 0.83))
            for index, frame in enumerate(task.layout["validation_frames"])
        }
        saved_gt = self.put_annotations(admin_user, task.gt_id, shapes=source_shapes.values())
        first_honeypot = task.layout["honeypot_frames"][0]
        saved_ds = {}
        for job in task.jobs:
            shapes = [
                {
                    **source_shapes[source],
                    "frame": frame,
                    "label_id": person if frame == first_honeypot else car,
                }
                for frame, source in zip(
                    task.layout["honeypot_frames"], task.layout["honeypot_real_frames"]
                )
                if job["start_frame"] <= frame <= job["stop_frame"]
            ]
            assert len(shapes) == 1
            saved_ds[job["id"]] = self.put_annotations(admin_user, job["id"], shapes=shapes)
        self.enable(admin_user, task)

        report, data = self.report(admin_user, task)

        assert data["comparison_summary"]["frames"] == task.layout["honeypot_frames"]
        assert data["groups"]["Base cuboid"]["comparison_summary"]["score"] == 0.75
        [conflict] = self._get_report_conflicts(admin_user, report["id"])
        assert conflict["type"] == "mismatching_label"
        assert conflict["frame"] == first_honeypot
        first_job = next(
            job for job in task.jobs if job["start_frame"] <= first_honeypot <= job["stop_frame"]
        )
        source_frame = task.layout["honeypot_real_frames"][0]
        gt_shape = next(shape for shape in saved_gt["shapes"] if shape["frame"] == source_frame)
        assert {(ref["job_id"], ref["obj_id"]) for ref in conflict["annotation_ids"]} == {
            (task.gt_id, gt_shape["id"]),
            (first_job["id"], saved_ds[first_job["id"]]["shapes"][0]["id"]),
        }
        response = get_method(admin_user, "quality/reports", parent_id=report["id"], target="job")
        assert response.status_code == HTTPStatus.OK
        assert {item["job_id"] for item in response.json()["results"]} == {
            job["id"] for job in task.jobs
        }
        for job_report in response.json()["results"]:
            job_data = self._get_report_data(admin_user, job_report["id"])
            job = next(job for job in task.jobs if job["id"] == job_report["job_id"])
            assert job_data["comparison_summary"]["frames"] == [
                frame
                for frame in task.layout["honeypot_frames"]
                if job["start_frame"] <= frame <= job["stop_frame"]
            ]

    def test_honeypots_normalize_filtered_source_frames_before_quality_comparison(
        self,
        admin_user: str,
    ) -> None:
        task_id, _ = create_task(
            admin_user,
            {"name": "Filtered 3D honeypots", "labels": [{"name": "car", "type": "cuboid"}]},
            {
                "image_quality": 100,
                "client_files": [point_clouds()],
                "start_frame": 10,
                "stop_frame": 16,
                "frame_filter": "step=2",
                "sorting_method": "random",
                "validation_params": {
                    "mode": "gt_pool",
                    "frame_selection_method": "random_uniform",
                    "frame_count": 2,
                    "frames_per_job_count": 1,
                    "random_seed": 42,
                },
            },
        )
        response = get_method(admin_user, f"tasks/{task_id}/data/meta")
        assert response.status_code == HTTPStatus.OK
        meta = response.json()
        assert meta["start_frame"] == 0
        assert meta["frame_filter"] == ""
        assert len(meta["frames"]) == 5
        assert len({frame["name"] for frame in meta["frames"]}) == 4
        response = get_method(admin_user, f"tasks/{task_id}/validation_layout")
        assert response.status_code == HTTPStatus.OK
        layout = response.json()
        [frame], [source] = layout["honeypot_frames"], layout["honeypot_real_frames"]
        assert source in layout["validation_frames"]
        response = get_method(admin_user, "jobs", task_id=task_id)
        assert response.status_code == HTTPStatus.OK
        jobs = response.json()["results"]
        gt_id = next(job["id"] for job in jobs if job["type"] == "ground_truth")
        job_id = next(job["id"] for job in jobs if job["type"] == "annotation")
        labels = self._get_task_labels_by_name(admin_user, task_id=task_id)
        shape = cuboid(labels["car"].id, frame=source, angles=(0.31, -0.47, 0.83))
        self.put_annotations(admin_user, gt_id, shapes=[shape])
        self.put_annotations(admin_user, job_id, shapes=[{**shape, "frame": frame}])
        self._complete_job(admin_user, gt_id)
        base = next(
            r
            for r in self._get_task_settings(admin_user, task_id=task_id)["requirements"]
            if r["annotation_type"] == "cuboid"
        )
        task = SimpleNamespace(id=task_id, base=base)
        self.enable(admin_user, task)

        report, data = self.report(admin_user, task)

        assert data["comparison_summary"]["frames"] == [frame]
        assert data["groups"]["Base cuboid"]["comparison_summary"]["score"] == 1
        assert self._get_report_conflicts(admin_user, report["id"]) == []

    def test_disabled_honeypot_sources_are_excluded_from_quality_reports(
        self,
        admin_user: str,
        honeypot_task: SimpleNamespace,
    ) -> None:
        task = honeypot_task
        disabled = task.layout["validation_frames"][0]
        self.put_annotations(
            admin_user,
            task.gt_id,
            shapes=[
                cuboid(task.labels["car"].id, frame=frame)
                for frame in task.layout["validation_frames"]
            ],
        )
        self.enable(admin_user, task)
        response = patch_method(
            admin_user, f"tasks/{task.id}/validation_layout", {"disabled_frames": [disabled]}
        )
        assert response.status_code == HTTPStatus.OK
        expected_frames = [
            frame
            for frame, source in zip(
                task.layout["honeypot_frames"], task.layout["honeypot_real_frames"]
            )
            if source != disabled
        ]
        assert len(expected_frames) == 2

        report, data = self.report(admin_user, task)

        assert data["comparison_summary"]["frames"] == expected_frames
        conflicts = self._get_report_conflicts(admin_user, report["id"])
        assert sorted(conflict["frame"] for conflict in conflicts) == expected_frames
        assert all(conflict["type"] == "missing_annotation" for conflict in conflicts)

        response = patch_method(
            admin_user, f"tasks/{task.id}/validation_layout", {"disabled_frames": []}
        )
        assert response.status_code == HTTPStatus.OK
        _, data = self.report(admin_user, task)
        assert data["comparison_summary"]["frames"] == task.layout["honeypot_frames"]

    def test_multiple_honeypots_can_share_a_source_frame_in_the_same_job(
        self,
        admin_user: str,
    ) -> None:
        task = self.create_cloud_task(admin_user, validation_mode="gt_pool", frames_per_job_count=2)
        response = get_method(admin_user, f"tasks/{task.id}/validation_layout")
        assert response.status_code == HTTPStatus.OK
        layout = response.json()
        assert layout["honeypot_count"] == 2 * len(task.jobs) == 8
        [source, disabled] = layout["validation_frames"]
        response = patch_method(
            admin_user,
            f"tasks/{task.id}/validation_layout",
            {
                "disabled_frames": [disabled],
                "frame_selection_method": "manual",
                "honeypot_real_frames": [source] * layout["honeypot_count"],
            },
        )
        assert response.status_code == HTTPStatus.OK, response.content
        shape = cuboid(task.labels["car"].id, frame=source, angles=(0.31, -0.47, 0.83))
        self.put_annotations(admin_user, task.gt_id, shapes=[shape])
        for job in task.jobs:
            shapes = [
                {**shape, "frame": frame}
                for frame in layout["honeypot_frames"]
                if job["start_frame"] <= frame <= job["stop_frame"]
            ]
            assert len(shapes) == 2
            self.put_annotations(admin_user, job["id"], shapes=shapes)
        self.enable(admin_user, task)

        report, data = self.report(admin_user, task)

        assert data["comparison_summary"]["frames"] == layout["honeypot_frames"]
        assert data["groups"]["Base cuboid"]["comparison_summary"]["score"] == 1
        assert self._get_report_conflicts(admin_user, report["id"]) == []

    def assert_honeypot_media(self, user: str, task: SimpleNamespace) -> None:
        response = get_method(user, f"tasks/{task.id}/data/meta")
        assert response.status_code == HTTPStatus.OK
        meta = response.json()
        for frame, source in zip(
            task.layout["honeypot_frames"], task.layout["honeypot_real_frames"]
        ):
            job = next(job for job in task.jobs if job["start_frame"] <= frame <= job["stop_frame"])
            assert meta["frames"][frame]["name"] == meta["frames"][source]["name"]
            assert meta["frames"][frame]["related_files"] == 1
            for quality in ("original", "compressed"):
                response = self.get_media(
                    user, f"jobs/{task.gt_id}/data", type="frame", number=source, quality=quality
                )
                assert response.status_code == HTTPStatus.OK
                source_pcd = response.content
                assert b"FIELDS x y z" in source_pcd[:500]
                response = self.get_media(
                    user, f"jobs/{job['id']}/data", type="frame", number=frame, quality=quality
                )
                assert response.status_code == HTTPStatus.OK
                assert response.content == source_pcd
                response = self.get_media(
                    user,
                    f"jobs/{job['id']}/data",
                    type="chunk",
                    index=(frame - job["start_frame"]) // meta["chunk_size"],
                    quality=quality,
                )
                assert response.status_code == HTTPStatus.OK
                with ZipFile(BytesIO(response.content)) as chunk:
                    assert (
                        chunk.read(
                            chunk.namelist()[(frame - job["start_frame"]) % meta["chunk_size"]]
                        )
                        == source_pcd
                    )
            context_images = []
            for job_id, number in ((task.gt_id, source), (job["id"], frame)):
                response = self.get_media(
                    user, f"jobs/{job_id}/data", type="context_image", number=number
                )
                assert response.status_code == HTTPStatus.OK
                with ZipFile(BytesIO(response.content)) as chunk:
                    [name] = chunk.namelist()
                    context_images.append(chunk.read(name))
            assert context_images[0] == context_images[1]

    @staticmethod
    def get_media(user: str, endpoint: str, **params: Any) -> requests.Response:
        deadline = monotonic() + 30
        while True:
            response = get_method(user, endpoint, **params)
            if response.status_code != HTTPStatus.TOO_MANY_REQUESTS or monotonic() >= deadline:
                return response
            sleep(float(response.headers["Retry-After"]))

    @pytest.mark.parametrize("target", ["task", "job"])
    def test_can_replace_honeypots_and_refresh_point_cloud_media(
        self,
        admin_user: str,
        honeypot_task: SimpleNamespace,
        target: str,
    ) -> None:
        task = honeypot_task
        self.put_annotations(
            admin_user,
            task.gt_id,
            shapes=[
                cuboid(task.labels["car"].id, frame=frame)
                for frame in task.layout["validation_frames"]
            ],
        )
        response = get_method(admin_user, f"jobs/{task.gt_id}/annotations")
        assert response.status_code == HTTPStatus.OK
        saved_gt = response.json()
        for job in task.jobs:
            self.put_annotations(
                admin_user,
                job["id"],
                shapes=[
                    cuboid(task.labels["car"].id, frame=frame)
                    for frame in task.layout["honeypot_frames"]
                    if job["start_frame"] <= frame <= job["stop_frame"]
                ],
            )
        self.assert_honeypot_media(admin_user, task)
        first_job = task.jobs[0]
        replacement_frames = [
            task.layout["validation_frames"][1 - task.layout["validation_frames"].index(source)]
            for source in task.layout["honeypot_real_frames"]
        ]
        if target == "task":
            endpoint = f"tasks/{task.id}/validation_layout"
            requested_frames = replacement_frames
            changed_frames = task.layout["honeypot_frames"]
        else:
            endpoint = f"jobs/{first_job['id']}/validation_layout"
            changed_frames = [
                frame
                for frame in task.layout["honeypot_frames"]
                if first_job["start_frame"] <= frame <= first_job["stop_frame"]
            ]
            requested_frames = [
                source
                for frame, source in zip(task.layout["honeypot_frames"], replacement_frames)
                if frame in changed_frames
            ]

        response = patch_method(
            admin_user,
            endpoint,
            {
                "frame_selection_method": "manual",
                "honeypot_real_frames": requested_frames,
            },
        )

        assert response.status_code == HTTPStatus.OK, response.content
        response = get_method(admin_user, f"tasks/{task.id}/validation_layout")
        assert response.status_code == HTTPStatus.OK
        new_layout = response.json()
        assert new_layout["honeypot_real_frames"] == [
            new if frame in changed_frames else old
            for frame, old, new in zip(
                task.layout["honeypot_frames"],
                task.layout["honeypot_real_frames"],
                replacement_frames,
            )
        ]
        task.layout = new_layout
        self.assert_honeypot_media(admin_user, task)
        for job in task.jobs:
            response = get_method(admin_user, f"jobs/{job['id']}/annotations")
            assert response.status_code == HTTPStatus.OK
            assert {shape["frame"] for shape in response.json()["shapes"]} == {
                frame
                for frame in task.layout["honeypot_frames"]
                if job["start_frame"] <= frame <= job["stop_frame"] and frame not in changed_frames
            }
        response = get_method(admin_user, f"jobs/{task.gt_id}/annotations")
        assert response.status_code == HTTPStatus.OK
        assert response.json()["shapes"] == saved_gt["shapes"]

    def test_random_honeypot_replacement_uses_active_validation_frames(
        self,
        admin_user: str,
        honeypot_task: SimpleNamespace,
    ) -> None:
        task = honeypot_task
        [disabled, active] = task.layout["validation_frames"]

        response = patch_method(
            admin_user,
            f"tasks/{task.id}/validation_layout",
            {
                "disabled_frames": [disabled],
                "frame_selection_method": "random_uniform",
            },
        )

        assert response.status_code == HTTPStatus.OK, response.content
        assert response.json()["honeypot_real_frames"] == [active] * task.layout["honeypot_count"]
        response = patch_method(
            admin_user,
            f"jobs/{task.jobs[0]['id']}/validation_layout",
            {
                "frame_selection_method": "manual",
                "honeypot_real_frames": [disabled],
            },
        )
        assert response.status_code == HTTPStatus.BAD_REQUEST
        assert "disabled" in response.text

    def test_honeypot_backup_restores_layout_annotations_media_and_quality(
        self,
        admin_user: str,
        honeypot_task: SimpleNamespace,
        tmp_path: Path,
    ) -> None:
        task = honeypot_task
        self.put_annotations(
            admin_user,
            task.gt_id,
            shapes=[
                cuboid(task.labels["car"].id, frame=frame, angles=(0.31, -0.47, 0.83))
                for frame in task.layout["validation_frames"]
            ],
        )
        self.enable(admin_user, task)
        _, expected_data = self.report(admin_user, task)
        with make_api_client(admin_user) as client:
            backup = export_backup(client.tasks_api, id=task.id, lightweight=False)
            backup_path = tmp_path / "3d-honeypots.zip"
            backup_path.write_bytes(backup)
            with backup_path.open("rb") as backup_file:
                request = import_backup(
                    client.tasks_api, task_file_request={"task_file": backup_file}
                )
            assert request.status.value == "finished", request.message
        restored = SimpleNamespace(id=request.result_id)
        response = get_method(admin_user, "jobs", task_id=restored.id)
        assert response.status_code == HTTPStatus.OK
        restored.jobs = [job for job in response.json()["results"] if job["type"] == "annotation"]
        restored.gt_id = next(
            job["id"] for job in response.json()["results"] if job["type"] == "ground_truth"
        )
        response = get_method(admin_user, f"tasks/{restored.id}/validation_layout")
        assert response.status_code == HTTPStatus.OK
        restored.layout = response.json()
        assert restored.layout == task.layout
        self.assert_honeypot_media(admin_user, restored)
        restored.base = next(
            r
            for r in self._get_task_settings(admin_user, task_id=restored.id)["requirements"]
            if r["annotation_type"] == "cuboid"
        )
        assert restored.base["annotation_type"] == "cuboid"
        self._complete_job(admin_user, restored.gt_id)
        self.enable(admin_user, restored)

        _, restored_data = self.report(admin_user, restored)

        assert (
            restored_data["comparison_summary"]["frames"]
            == expected_data["comparison_summary"]["frames"]
        )
        assert restored_data["groups"]["Base cuboid"]["comparison_summary"]["score"] == 0
        response = get_method(admin_user, f"jobs/{restored.gt_id}/annotations")
        assert response.status_code == HTTPStatus.OK
        assert {shape["frame"] for shape in response.json()["shapes"]} == set(
            task.layout["validation_frames"]
        )
        assert all(
            shape["points"][3:6] == [0.31, -0.47, 0.83] for shape in response.json()["shapes"]
        )
