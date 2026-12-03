# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import json
from http import HTTPStatus
from io import BytesIO
from types import SimpleNamespace
from zipfile import ZipFile

import pytest
from deepdiff import DeepDiff

from shared.utils.config import (
    delete_method,
    get_method,
    make_api_client,
    patch_method,
    post_files_method,
    post_method,
    put_method,
)

from .test_quality_requirements import _QualityRequirementsTestBase
from .utils import (
    create_quality_report,
    create_task,
    export_backup,
    import_backup,
    wait_until_task_is_created,
)


def point_clouds():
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


@pytest.mark.usefixtures("restore_db_per_function")
@pytest.mark.timeout(120)
class TestCuboidQuality(_QualityRequirementsTestBase):
    def create_cloud_task(self, user, *, project_id=None, gt=True, upload_gt=False):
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
            "client_files": [point_clouds()],
            "start_frame": 10,
            "stop_frame": 16,
            "frame_filter": "step=2",
        }
        if upload_gt:
            data["validation_params"] = {
                "mode": "gt",
                "frame_selection_method": "random_uniform",
                "frame_count": 2,
                "random_seed": 42,
            }
        task_id, _ = create_task(user, spec, data)
        task = SimpleNamespace(
            id=task_id,
            labels=self._get_task_labels_by_name(user, task_id=task_id),
            gt_id=None,
        )
        jobs = get_method(user, "jobs", task_id=task.id).json()["results"]
        task.job_id = next(job["id"] for job in jobs if job["type"] == "annotation")
        if upload_gt:
            task.gt_id = next(job["id"] for job in jobs if job["type"] == "ground_truth")
        elif gt:
            task.gt_id = self.create_gt(user, task.id)
        if task.gt_id is not None:
            self._complete_job(user, task.gt_id)
        task.settings = self._get_task_settings(user, task_id=task.id)
        if task.gt_id is not None:
            [task.base] = task.settings["requirements"]
            assert task.base["annotation_type"] == "cuboid"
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

    def test_settings_are_initialized_by_gt_and_preserved_when_recreated(self, admin_user):
        task = self.create_cloud_task(admin_user, gt=False)
        assert task.settings["requirements"] == []
        before = task.settings["updated_date"]
        for query in ({"task_id": task.id}, {"settings_id": task.settings["id"]}):
            requirements, response = self._list_requirements(admin_user, **query)
            assert response.status_code == HTTPStatus.OK
            assert requirements == []
        assert self._get_task_settings(admin_user, task_id=task.id)["updated_date"] == before
        settings, response = self._patch_settings(
            admin_user, task.settings["id"], {"inherit": False}
        )
        assert response.status_code == HTTPStatus.OK
        assert settings["requirements"] == []

        gt_id = self.create_gt(admin_user, task.id)
        settings = self._get_task_settings(admin_user, task_id=task.id)
        [base] = settings["requirements"]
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
            requirement_id=task.base["id"],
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
        self, admin_user, cloud_task
    ):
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
        response = patch_method(
            admin_user, f"tasks/{task.id}/validation_layout", {"disabled_frames": [2]}
        )
        assert response.status_code == HTTPStatus.OK
        report, data = self.report(admin_user, task)
        assert data["comparison_summary"]["frames"] == [0]
        assert [c["frame"] for c in self._get_report_conflicts(admin_user, report["id"])] == [0]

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

    def test_project_initialization_inheritance_aggregation_and_report_reuse(self, admin_user):
        response = post_method(
            admin_user,
            "projects",
            {"name": "3D quality project", "labels": [{"name": "car", "type": "cuboid"}]},
        )
        assert response.status_code == HTTPStatus.CREATED
        project_id = response.json()["id"]
        sibling = self.create_cloud_task(admin_user, project_id=project_id, gt=False)
        assert self._get_project_settings(admin_user, project_id=project_id)["requirements"] == []
        task = self.create_cloud_task(admin_user, project_id=project_id, upload_gt=True)
        settings = self._get_project_settings(admin_user, project_id=project_id)
        [base] = settings["requirements"]
        assert base["annotation_type"] == "cuboid"
        assert task.settings["inherit"] is True
        assert self._get_task_settings(admin_user, task_id=sibling.id)["requirements"] == []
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
        assert settings["requirements"][0]["id"] == base["id"]
        assert settings["requirements"][0]["enabled"] is True
        assert settings["updated_date"] == timestamp

    @pytest.mark.usefixtures("restore_redis_ondisk_per_function")
    def test_ground_truth_media_and_backup_restore(self, admin_user, cloud_task, tmp_path):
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
        response = patch_method(
            admin_user, f"tasks/{task.id}/validation_layout", {"disabled_frames": [2]}
        )
        assert response.status_code == HTTPStatus.OK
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
        [base] = settings["requirements"]
        assert base["annotation_type"] == "cuboid"
        # Backups recreate the GT and its default requirements, not quality settings.
        assert base["enabled"] is False
        response = get_method(admin_user, f"tasks/{restored_id}/validation_layout")
        assert response.status_code == HTTPStatus.OK
        assert response.json()["disabled_frames"] == [2]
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

    def test_point_cloud_upload_rejects_ground_truth_pool(self, admin_user):
        response = post_method(
            admin_user,
            "tasks",
            {
                "name": "Unsupported 3D honeypots",
                "labels": [{"name": "car", "type": "cuboid"}],
            },
        )
        assert response.status_code == HTTPStatus.CREATED
        task_id = response.json()["id"]
        with point_clouds() as archive:
            response = post_files_method(
                admin_user,
                f"tasks/{task_id}/data",
                data={
                    "image_quality": 100,
                    "sorting_method": "random",
                    "validation_params.mode": "gt_pool",
                    "validation_params.frame_selection_method": "random_uniform",
                    "validation_params.frame_count": 2,
                    "validation_params.frames_per_job_count": 1,
                },
                files={"client_files[0]": (archive.name, archive)},
            )
        assert response.status_code == HTTPStatus.ACCEPTED, response.content
        with make_api_client(admin_user) as client:
            request = wait_until_task_is_created(client.requests_api, response.json()["rq_id"])
        assert request.status.value == "failed"
        assert "ordinary ground truth" in request.message
        settings = self._get_task_settings(admin_user, task_id=task_id)
        assert settings["requirements"] == []
