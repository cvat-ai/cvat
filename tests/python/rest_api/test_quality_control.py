# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import json
from collections.abc import Callable, Collection, Iterable
from copy import deepcopy
from functools import partial
from http import HTTPStatus
from itertools import groupby, product
from typing import Any

import pytest
from cvat_sdk.api_client import exceptions, models
from cvat_sdk.api_client.api_client import ApiClient, Endpoint
from cvat_sdk.core.helpers import get_paginated_collection
from deepdiff import DeepDiff

from shared.fixtures.data import Container
from shared.tasks.utils import parse_frame_step
from shared.utils.config import (
    delete_method,
    get_method,
    make_api_client,
    patch_method,
    post_method,
)
from shared.utils.helpers import generate_image_files

from .utils import (
    CollectionSimpleFilterTestBase,
    create_gt_job,
    create_quality_report,
    create_task,
    invite_user_to_org,
    register_new_user,
    wait_background_request,
)


class _PermissionTestBase:
    def get_task_quality_settings(self, user: str, task_id: int) -> dict[str, Any]:
        response = get_method(user, "quality/settings", task_id=task_id)
        assert response.status_code == HTTPStatus.OK

        results = response.json()["results"]
        assert len(results) == 1
        return results[0]

    def enable_base_quality_requirement(
        self, user: str, task_id: int, *, annotation_type: str = "rectangle"
    ) -> dict[str, Any]:
        settings = self.get_task_quality_settings(user, task_id)
        response = patch_method(
            user,
            f"quality/settings/{settings['id']}",
            {"inherit": False},
        )
        assert response.status_code == HTTPStatus.OK

        requirement = next(
            requirement
            for requirement in settings["requirements"]
            if requirement["is_base"] and requirement["annotation_type"] == annotation_type
        )

        response = patch_method(
            user,
            f"quality/settings/requirements/{requirement['id']}",
            {"enabled": True, "required_score": 0.0},
        )
        assert response.status_code == HTTPStatus.OK
        return response.json()

    @staticmethod
    def assert_quality_settings_contract(settings: dict[str, Any]) -> None:
        assert {
            "id",
            "task_id",
            "project_id",
            "job_filter",
            "inherit",
            "max_validations_per_job",
            "requirements",
            "created_date",
            "updated_date",
        } == set(settings)
        assert isinstance(settings["requirements"], list)
        assert settings["requirements"]

    @pytest.fixture(scope="class")
    def find_sandbox_task(self, tasks, jobs, users, is_task_staff):
        def _find(
            is_staff: bool, *, has_gt_jobs: bool | None = None
        ) -> tuple[dict[str, Any], dict[str, Any]]:
            task = next(
                t
                for t in tasks
                if t["organization"] is None
                and not users[t["owner"]["id"]]["is_superuser"]
                and (
                    has_gt_jobs is None
                    or has_gt_jobs
                    == any(
                        j for j in jobs if j["task_id"] == t["id"] and j["type"] == "ground_truth"
                    )
                )
            )

            if is_staff:
                user = task["owner"]
            else:
                user = next(u for u in users if not is_task_staff(u["id"], task["id"]))

            return task, user

        return _find

    @pytest.fixture(scope="class")
    def find_sandbox_task_without_gt(self, find_sandbox_task):
        return partial(find_sandbox_task, has_gt_jobs=False)

    @pytest.fixture(scope="class")
    def find_org_task(self, tasks, jobs, users, is_org_member, is_task_staff):
        def _find(
            is_staff: bool, user_org_role: str, *, has_gt_jobs: bool | None = None
        ) -> tuple[dict[str, Any], dict[str, Any]]:
            for user in users:
                if user["is_superuser"]:
                    continue

                task = next(
                    (
                        t
                        for t in tasks
                        if t["organization"] is not None
                        and is_task_staff(user["id"], t["id"]) == is_staff
                        and is_org_member(user["id"], t["organization"], role=user_org_role)
                        and (
                            has_gt_jobs is None
                            or has_gt_jobs
                            == any(
                                j
                                for j in jobs
                                if j["task_id"] == t["id"] and j["type"] == "ground_truth"
                            )
                        )
                    ),
                    None,
                )
                if task is not None:
                    break

            assert task

            return task, user

        return _find

    @pytest.fixture(scope="class")
    def find_org_task_without_gt(self, find_org_task):
        return partial(find_org_task, has_gt_jobs=False)

    @pytest.fixture(scope="class")
    def find_sandbox_project(self, projects, tasks, users, labels, is_project_staff):
        def _find(
            is_staff: bool, has_gt_jobs: bool | None = False
        ) -> tuple[dict[str, Any], dict[str, Any]]:
            project = next(
                p
                for p in projects
                if p["organization"] is None
                if not users[p["owner"]["id"]]["is_superuser"]
                if any(l for l in labels if l.get("project_id") == p["id"])
                if any(t for t in tasks if t["project_id"] == p["id"] and t["size"])
                if (
                    has_gt_jobs is None
                    or has_gt_jobs
                    == any(t["validation_mode"] for t in tasks if t["project_id"] == p["id"])
                )
            )

            if is_staff:
                user = project["owner"]
            else:
                user = next(u for u in users if not is_project_staff(u["id"], project["id"]))

            return project, user

        return _find

    @pytest.fixture(scope="class")
    def find_sandbox_project_without_validation(self, find_sandbox_project):
        return partial(find_sandbox_project, has_gt_jobs=False)

    @pytest.fixture
    def find_org_project(
        self,
        restore_db_per_function,
        admin_user,
        projects,
        tasks,
        users,
        labels,
        is_org_member,
        is_project_staff,
    ):
        def _find(
            is_staff: bool, user_org_role: str, has_gt_jobs: bool | None = False
        ) -> tuple[dict[str, Any], dict[str, Any]]:
            project = None

            for user in users:
                if user["is_superuser"]:
                    continue

                project = next(
                    (
                        p
                        for p in projects
                        if p["organization"] is not None
                        if any(l for l in labels if l.get("project_id") == p["id"])
                        if (
                            has_gt_jobs is None
                            or has_gt_jobs
                            == any(
                                t["validation_mode"] for t in tasks if t["project_id"] == p["id"]
                            )
                        )
                        if any(t for t in tasks if t["project_id"] == p["id"] and t["size"])
                        if is_project_staff(user["id"], p["id"]) == is_staff
                        if is_org_member(user["id"], p["organization"], role=user_org_role)
                    ),
                    None,
                )
                if project is not None:
                    break

            if not project:
                project = next(
                    p
                    for p in projects
                    if p["organization"] is not None
                    if any(l for l in labels if l.get("project_id") == p["id"])
                    if any(t for t in tasks if t["project_id"] == p["id"] and t["size"])
                    if (
                        has_gt_jobs is None
                        or has_gt_jobs
                        == any(t["validation_mode"] for t in tasks if t["project_id"] == p["id"])
                    )
                )
                user = next(
                    u
                    for u in users
                    if is_org_member(u["id"], project["organization"], role=user_org_role)
                )

                if is_staff:
                    with make_api_client(admin_user) as api_client:
                        api_client.projects_api.partial_update(
                            project["id"],
                            patched_project_write_request=models.PatchedProjectWriteRequest(
                                assignee_id=user["id"]
                            ),
                        )

            return project, user

        return _find

    @pytest.fixture
    def find_org_project_without_validation(self, find_org_project):
        return partial(find_org_project, has_gt_jobs=False)

    _default_sandbox_cases = ("is_staff, allow", [(True, True), (False, False)])

    _default_org_cases = (
        "org_role, is_staff, allow",
        [
            ("owner", True, True),
            ("owner", False, True),
            ("maintainer", True, True),
            ("maintainer", False, True),
            ("supervisor", True, True),
            ("supervisor", False, False),
            ("worker", True, True),
            ("worker", False, False),
        ],
    )
    _default_org_roles = ("owner", "maintainer", "supervisor", "worker")

    key_field_for_target = {
        "project": "project_id",
        "task": "task_id",
        "job": "job_id",
    }

    @staticmethod
    def strip_root_annotation_summary_fields(report: dict[str, Any]) -> dict[str, Any]:
        report = deepcopy(report)
        for field in (
            "valid_count",
            "ds_count",
            "gt_count",
            "total_count",
            "accuracy",
            "precision",
            "recall",
        ):
            report["summary"].pop(field, None)

        return report


@pytest.mark.usefixtures("restore_db_per_class")
class TestListQualityReports(_PermissionTestBase):
    def _test_list_reports_200(self, user, *, expected_data=None, **kwargs):
        with make_api_client(user) as api_client:
            results = get_paginated_collection(
                api_client.quality_api.list_reports_endpoint,
                return_json=True,
                **kwargs,
            )

            if expected_data is not None:
                assert DeepDiff(expected_data, results) == {}

            return results

    def _test_list_reports_403(self, user, **kwargs):
        with make_api_client(user) as api_client:
            _, response = api_client.quality_api.list_reports(
                **kwargs, _parse_response=False, _check_status=False
            )

            assert response.status == HTTPStatus.FORBIDDEN

    def test_can_list_quality_reports(self, admin_user, quality_reports):
        # Reports in the shared fixture use the legacy format and are hidden from the new UI.
        self._test_list_reports_200(admin_user, sort="-id", expected_data=[])

    @pytest.mark.usefixtures("restore_db_per_function")
    @pytest.mark.parametrize("target", ["project", "task", "job"])
    @pytest.mark.parametrize(*_PermissionTestBase._default_sandbox_cases)
    def test_user_list_reports_in_sandbox(
        self,
        is_staff,
        allow,
        admin_user,
        tasks,
        find_sandbox_task_without_gt,
        find_sandbox_project_without_validation,
        target,
    ):
        if target == "project":
            project, user = find_sandbox_project_without_validation(is_staff)
            task = next(t for t in tasks if t["project_id"] == project["id"] and t["size"])
            create_gt_job(admin_user, task["id"])
            report = create_quality_report(user=admin_user, project_id=project["id"])
            target_id = project["id"]
        else:
            task, user = find_sandbox_task_without_gt(is_staff)
            create_gt_job(admin_user, task["id"])
            report = create_quality_report(user=admin_user, task_id=task["id"])
            target_id = task["id"]

            if target == "job":
                with make_api_client(admin_user) as api_client:
                    report = json.loads(
                        api_client.quality_api.list_reports(target="job", parent_id=report["id"])[
                            1
                        ].data
                    )["results"][0]
                    target_id = report["job_id"]

        list_kwargs = {
            "user": user["username"],
            "target": target,
            self.key_field_for_target[target]: target_id,
        }

        if allow:
            self._test_list_reports_200(expected_data=[report], **list_kwargs)
        else:
            self._test_list_reports_403(**list_kwargs)

    @pytest.mark.usefixtures("restore_db_per_function")
    @pytest.mark.parametrize("target", ["project", "task", "job"])
    @pytest.mark.parametrize(*_PermissionTestBase._default_org_cases)
    def test_user_list_reports_in_org(
        self,
        find_org_task_without_gt,
        find_org_project_without_validation,
        tasks,
        org_role,
        is_staff,
        allow,
        admin_user,
        target,
    ):
        if target == "project":
            project, user = find_org_project_without_validation(is_staff, org_role)
            task = next(t for t in tasks if t["project_id"] == project["id"] and t["size"])
            create_gt_job(admin_user, task["id"])
            report = create_quality_report(user=admin_user, project_id=project["id"])
            target_id = project["id"]
        else:
            task, user = find_org_task_without_gt(is_staff, org_role)
            create_gt_job(admin_user, task["id"])
            report = create_quality_report(user=admin_user, task_id=task["id"])
            target_id = task["id"]

            if target == "job":
                with make_api_client(admin_user) as api_client:
                    report = json.loads(
                        api_client.quality_api.list_reports(target="job", parent_id=report["id"])[
                            1
                        ].data
                    )["results"][0]
                    target_id = report["job_id"]

        list_kwargs = {
            "user": user["username"],
            "target": target,
            self.key_field_for_target[target]: target_id,
        }

        if allow:
            self._test_list_reports_200(expected_data=[report], **list_kwargs)
        else:
            self._test_list_reports_403(**list_kwargs)

    @pytest.mark.usefixtures("restore_db_per_function")
    @pytest.mark.parametrize(*_PermissionTestBase._default_sandbox_cases)
    def test_user_list_reports_by_parent_id_in_sandbox(
        self,
        is_staff,
        allow,
        admin_user,
        find_sandbox_task_without_gt,
    ):
        task, user = find_sandbox_task_without_gt(is_staff)
        create_gt_job(admin_user, task["id"])
        report = create_quality_report(user=admin_user, task_id=task["id"])
        if allow:
            self._test_list_reports_200(user=user["username"], parent_id=report["id"], target="job")
        else:
            self._test_list_reports_403(user=user["username"], parent_id=report["id"], target="job")

    @pytest.mark.usefixtures("restore_db_per_function")
    @pytest.mark.parametrize(*_PermissionTestBase._default_org_cases)
    def test_user_list_reports_by_parent_id_in_org(
        self,
        find_org_task_without_gt,
        org_role,
        is_staff,
        allow,
        admin_user,
    ):
        task, user = find_org_task_without_gt(is_staff, org_role)
        create_gt_job(admin_user, task["id"])
        report = create_quality_report(user=admin_user, task_id=task["id"])
        if allow:
            self._test_list_reports_200(user=user["username"], parent_id=report["id"], target="job")
        else:
            self._test_list_reports_403(user=user["username"], parent_id=report["id"], target="job")


class TestSimpleQualityReportsFilters(CollectionSimpleFilterTestBase):
    @pytest.fixture(autouse=True)
    def setup(self, restore_db_per_class, admin_user, quality_reports, jobs, tasks, projects):
        self.user = admin_user

        project_report = next(report for report in quality_reports if report["target"] == "project")
        task_report = next(
            report
            for report in quality_reports
            if report["target"] == "task" and report["parent_id"] == project_report["id"]
        )
        create_quality_report(user=admin_user, task_id=task_report["task_id"])
        create_quality_report(user=admin_user, project_id=project_report["project_id"])

        with make_api_client(admin_user) as api_client:
            current_reports = get_paginated_collection(
                api_client.quality_api.list_reports_endpoint,
                return_json=True,
            )

        self.samples = [
            _PermissionTestBase.strip_root_annotation_summary_fields(report)
            for report in current_reports
        ]
        self.job_samples = jobs
        self.task_samples = tasks
        self.project_samples = projects

    def _get_endpoint(self, api_client: ApiClient) -> Endpoint:
        return api_client.quality_api.list_reports_endpoint

    def _get_field_samples(self, field: str) -> tuple[Any, list[dict[str, Any]]]:
        def _get_job_reports(task_ids: Collection[int]) -> list[dict[str, Any]]:
            job_ids = {j["id"] for j in self.job_samples if j["task_id"] in task_ids}
            return [
                r for r in self.samples if self._get_field(r, self._map_field("job_id")) in job_ids
            ]

        if field == "project_id":
            project_id, project_reports = super()._get_field_samples(field)
            return project_id, list(project_reports) + _get_job_reports(
                [r["task_id"] for r in project_reports]
            )
        elif field == "task_id":
            task_id, task_reports = super()._get_field_samples(field)
            return task_id, list(task_reports) + _get_job_reports([task_id])
        elif field == "org_id":
            org_id = self.task_samples[
                next(
                    s
                    for s in self.samples
                    if s["task_id"] and self.task_samples[s["task_id"]]["organization"]
                )["task_id"]
            ]["organization"]
            return org_id, [
                s
                for s in self.samples
                if s["job_id"]
                and self.job_samples[s["job_id"]]["organization"] == org_id
                or s["task_id"]
                and self.task_samples[s["task_id"]]["organization"] == org_id
                or s["project_id"]
                and self.project_samples[s["project_id"]]["organization"] == org_id
            ]
        else:
            return super()._get_field_samples(field)

    @pytest.mark.parametrize(
        "field",
        ("project_id", "task_id", "job_id", "parent_id", "target", "org_id"),
    )
    def test_can_use_simple_filter_for_object_list(self, field):
        if field in {"project_id", "task_id"}:
            value, expected_reports = self._get_field_samples(field)

            for target in ("project", "task", "job"):
                received_reports = self._retrieve_collection(**{field: value, "target": target})
                self._compare_results(
                    [report for report in expected_reports if report["target"] == target],
                    received_reports,
                )

            return

        if field == "parent_id":
            project_report = next(r for r in self.samples if r["target"] == "project")
            # Task reports can be shared by several project reports, while the serialized
            # parent_id contains only the first parent. Get the complete direct-child set
            # from the endpoint before checking the nested job reports.
            task_reports = self._retrieve_collection(parent_id=project_report["id"], target="task")
            task_report_ids = {r["id"] for r in task_reports}
            project_job_reports = [
                r
                for r in self.samples
                if r["target"] == "job" and r["parent_id"] in task_report_ids
            ]

            self._compare_results(
                project_job_reports,
                self._retrieve_collection(parent_id=project_report["id"], target="job"),
            )

            assert task_reports
            assert project_job_reports
            project_task_ids = {
                task["id"]
                for task in self.task_samples
                if task["project_id"] == project_report["project_id"]
            }
            assert all(
                report["target"] == "task" and report["task_id"] in project_task_ids
                for report in task_reports
            )

            task_report = next(
                report
                for report in task_reports
                if any(
                    job_report["parent_id"] == report["id"] for job_report in project_job_reports
                )
            )
            self._compare_results(
                [r for r in project_job_reports if r["parent_id"] == task_report["id"]],
                self._retrieve_collection(parent_id=task_report["id"], target="job"),
            )
            return

        return super()._test_can_use_simple_filter_for_object_list(field)

    @pytest.mark.parametrize(
        ("parent_target", "target"),
        [
            ("job", None),
            ("job", "job"),
            ("job", "task"),
            ("job", "project"),
            ("task", None),
            ("task", "task"),
            ("task", "project"),
            ("project", None),
            ("project", "project"),
            ("project", "unknown"),
        ],
    )
    def test_cannot_use_invalid_parent_target_combination(self, parent_target, target):
        parent_report = next(r for r in self.samples if r["target"] == parent_target)
        request_params = {"parent_id": parent_report["id"]}
        if target is not None:
            request_params["target"] = target

        response = get_method(self.user, "quality/reports", **request_params)

        assert response.status_code == HTTPStatus.BAD_REQUEST

    @pytest.mark.parametrize("field", ("project_id", "task_id"))
    def test_target_is_required_for_object_filter(self, field):
        value, _ = self._get_field_samples(field)

        response = get_method(self.user, "quality/reports", **{field: value})

        assert response.status_code == HTTPStatus.BAD_REQUEST
        assert "target" in response.json()[0]


@pytest.mark.usefixtures("restore_db_per_class")
class TestGetQualityReports(_PermissionTestBase):
    def _test_get_report_200(
        self, user: str, obj_id: int, *, expected_data: dict[str, Any] | None = None, **kwargs
    ):
        with make_api_client(user) as api_client:
            _, response = api_client.quality_api.retrieve_report(obj_id, **kwargs)
            assert response.status == HTTPStatus.OK

        if expected_data is not None:
            assert DeepDiff(expected_data, json.loads(response.data), ignore_order=True) == {}

        return response

    def _test_get_report_403(self, user: str, obj_id: int, **kwargs):
        with make_api_client(user) as api_client:
            _, response = api_client.quality_api.retrieve_report(
                obj_id, **kwargs, _parse_response=False, _check_status=False
            )
            assert response.status == HTTPStatus.FORBIDDEN

        return response

    @pytest.mark.usefixtures("restore_db_per_function")
    @pytest.mark.parametrize(*_PermissionTestBase._default_sandbox_cases)
    def test_user_get_report_in_sandbox_task(
        self, is_staff, allow, admin_user, find_sandbox_task_without_gt
    ):
        task, user = find_sandbox_task_without_gt(is_staff)

        create_gt_job(admin_user, task["id"])
        report = create_quality_report(user=admin_user, task_id=task["id"])

        if allow:
            self._test_get_report_200(user["username"], report["id"], expected_data=report)
        else:
            self._test_get_report_403(user["username"], report["id"])

    @pytest.mark.usefixtures("restore_db_per_function")
    @pytest.mark.parametrize(*_PermissionTestBase._default_org_cases)
    def test_user_get_report_in_org_task(
        self,
        find_org_task_without_gt,
        org_role,
        is_staff,
        allow,
        admin_user,
    ):
        task, user = find_org_task_without_gt(is_staff, org_role)

        create_gt_job(admin_user, task["id"])
        report = create_quality_report(user=admin_user, task_id=task["id"])

        if allow:
            self._test_get_report_200(user["username"], report["id"], expected_data=report)
        else:
            self._test_get_report_403(user["username"], report["id"])


@pytest.mark.usefixtures("restore_db_per_class")
class TestGetQualityReportData(_PermissionTestBase):
    def _test_get_report_data_200(
        self, user: str, obj_id: int, *, expected_data: dict[str, Any] | None = None, **kwargs
    ):
        with make_api_client(user) as api_client:
            _, response = api_client.quality_api.retrieve_report_data(obj_id, **kwargs)
            assert response.status == HTTPStatus.OK

        if expected_data is not None:
            assert DeepDiff(expected_data, json.loads(response.data), ignore_order=True) == {}

        return response

    def _test_get_report_data_403(self, user: str, obj_id: int, **kwargs):
        with make_api_client(user) as api_client:
            _, response = api_client.quality_api.retrieve_report_data(
                obj_id, **kwargs, _parse_response=False, _check_status=False
            )
            assert response.status == HTTPStatus.FORBIDDEN

        return response

    @pytest.mark.usefixtures("restore_db_per_function")
    @pytest.mark.parametrize("target", ["project", "task", "job"])
    def test_can_get_full_report_data(
        self,
        admin_user,
        target,
        tasks,
        find_sandbox_task_without_gt,
        find_sandbox_project_without_validation,
    ):
        if target == "project":
            project, _ = find_sandbox_project_without_validation(True)
            task = next(t for t in tasks if t["project_id"] == project["id"] and t["size"])
            create_gt_job(admin_user, task["id"])
            report = create_quality_report(user=admin_user, project_id=project["id"])
        else:
            task, _ = find_sandbox_task_without_gt(True)
            create_gt_job(admin_user, task["id"])
            report = create_quality_report(user=admin_user, task_id=task["id"])

            if target == "job":
                with make_api_client(admin_user) as api_client:
                    report = api_client.quality_api.list_reports(
                        target="job", parent_id=report["id"]
                    )[0].results[0]

        report_id = report.id if target == "job" else report["id"]
        report_data = json.loads(self._test_get_report_data_200(admin_user, report_id).data)

        for key in ["parameters", "comparison_summary"]:
            assert key in report_data.keys(), key
        assert "frame_results" not in report_data
        assert isinstance(report_data["groups"], dict)

    @pytest.mark.usefixtures("restore_db_per_function")
    @pytest.mark.parametrize("target", ["task", "job"])
    def test_gt_annotation_links_use_validation_frames_in_honeypot_task(
        self, admin_user, target, tasks, jobs
    ):
        # Checks for regressions against the issue https://github.com/cvat-ai/cvat/issues/8628

        task_id = next(t["id"] for t in tasks if t["validation_mode"] == "gt_pool")
        task_jobs = [j for j in jobs if j["task_id"] == task_id]
        gt_job = next(j for j in task_jobs if j["type"] == "ground_truth")
        self.enable_base_quality_requirement(admin_user, task_id)
        label_id = get_method(admin_user, "labels", task_id=task_id).json()["results"][0]["id"]

        for job in task_jobs:
            points = [1, 1, 5, 5] if job["type"] == "ground_truth" else [50, 50, 60, 60]
            shapes = [
                {"type": "rectangle", "frame": frame, "label_id": label_id, "points": points}
                for frame in range(job["start_frame"], job["stop_frame"] + 1)
            ]
            response = patch_method(
                admin_user,
                f"jobs/{job['id']}/annotations",
                {"shapes": shapes, "tracks": [], "tags": []},
                action="create",
            )
            assert response.status_code == HTTPStatus.OK, response.content

        response = get_method(admin_user, f"jobs/{gt_job['id']}/annotations")
        assert response.status_code == HTTPStatus.OK, response.content
        gt_shape_frames = {shape["id"]: shape["frame"] for shape in response.json()["shapes"]}

        with make_api_client(admin_user) as api_client:
            api_client.jobs_api.partial_update(
                gt_job["id"],
                patched_job_write_request=models.PatchedJobWriteRequest(
                    stage="acceptance", state="completed"
                ),
            )

            report = create_quality_report(user=admin_user, task_id=task_id)
            if target == "job":
                report = api_client.quality_api.list_reports(target="job", parent_id=report["id"])[
                    0
                ].results[0]
                report_id = report.id
            else:
                report_id = report["id"]

        report_data = json.loads(self._test_get_report_data_200(admin_user, report_id).data)

        gt_annotation_links = [
            (conflict["frame_id"], ann_id)
            for group in report_data["groups"].values()
            for frame_result in group["frame_results"].values()
            for conflict in frame_result["conflicts"]
            for ann_id in conflict["annotation_ids"]
            if ann_id["job_id"] == gt_job["id"]
        ]
        assert any(
            conflict_frame != gt_shape_frames[ann_id["obj_id"]]
            for conflict_frame, ann_id in gt_annotation_links
        )
        for _, ann_id in gt_annotation_links:
            assert ann_id["url"].endswith(
                f"tasks/{task_id}/jobs/{gt_job['id']}"
                f"?frame={gt_shape_frames[ann_id['obj_id']]}"
                f"&type=shape&serverID={ann_id['obj_id']}"
            )

    def test_cannot_get_report_data_as_csv(self, admin_user, quality_reports):
        report_id = next(iter(quality_reports))["id"]

        response = get_method(admin_user, f"quality/reports/{report_id}/data", format="csv")

        assert response.status_code == HTTPStatus.BAD_REQUEST
        assert "format" in response.json()

    def test_legacy_report_can_be_downloaded_but_is_hidden_from_ui(
        self, admin_user, quality_reports
    ):
        fixture_report = next(report for report in quality_reports if report["target"] == "task")
        report_id = fixture_report["id"]

        response = get_method(
            admin_user,
            "quality/reports",
            task_id=fixture_report["task_id"],
            target="task",
        )
        assert response.status_code == HTTPStatus.OK
        assert all(report["id"] != report_id for report in response.json()["results"])

        response = get_method(admin_user, "quality/reports", include_legacy="invalid")
        assert response.status_code == HTTPStatus.BAD_REQUEST
        assert "include_legacy" in response.json()

        response = get_method(
            admin_user,
            "quality/reports",
            task_id=fixture_report["task_id"],
            target="task",
            include_legacy="true",
        )
        assert response.status_code == HTTPStatus.OK
        legacy_reports = response.json()["results"]
        discovered_report = next(report for report in legacy_reports if report["id"] == report_id)

        response = get_method(admin_user, f"quality/reports/{discovered_report['id']}/data")
        assert response.status_code == HTTPStatus.OK
        report_data = response.json()
        assert "parameters" in report_data
        assert "comparison_summary" in report_data
        assert "groups" not in report_data

        response = get_method(admin_user, f"quality/reports/{report_id}")
        assert response.status_code == HTTPStatus.OK
        assert response.json()["id"] == report_id

        response = get_method(admin_user, f"quality/reports/{report_id}/confusion")
        assert response.status_code == HTTPStatus.NOT_FOUND

    @pytest.mark.usefixtures("restore_db_per_function")
    @pytest.mark.parametrize(*_PermissionTestBase._default_sandbox_cases)
    def test_user_get_report_data_in_sandbox_task(
        self, is_staff, allow, admin_user, find_sandbox_task_without_gt
    ):
        task, user = find_sandbox_task_without_gt(is_staff)

        create_gt_job(admin_user, task["id"])
        report = create_quality_report(user=admin_user, task_id=task["id"])
        report_data = json.loads(self._test_get_report_data_200(admin_user, report["id"]).data)

        if allow:
            self._test_get_report_data_200(
                user["username"], report["id"], expected_data=report_data
            )
        else:
            self._test_get_report_data_403(user["username"], report["id"])

    @pytest.mark.usefixtures("restore_db_per_function")
    @pytest.mark.parametrize(*_PermissionTestBase._default_org_cases)
    def test_user_get_report_data_in_org_task(
        self,
        find_org_task_without_gt,
        org_role,
        is_staff,
        allow,
        admin_user,
    ):
        task, user = find_org_task_without_gt(is_staff, org_role)

        create_gt_job(admin_user, task["id"])
        report = create_quality_report(user=admin_user, task_id=task["id"])
        report_data = json.loads(self._test_get_report_data_200(admin_user, report["id"]).data)

        if allow:
            self._test_get_report_data_200(
                user["username"], report["id"], expected_data=report_data
            )
        else:
            self._test_get_report_data_403(user["username"], report["id"])

    @pytest.mark.usefixtures("restore_db_per_function")
    @pytest.mark.parametrize("has_assignee", [False, True])
    def test_can_get_report_data_with_job_assignees(
        self, admin_user, jobs, users_by_name, has_assignee
    ):
        gt_job = next(
            j
            for j in jobs
            if j["type"] == "ground_truth"
            and j["stage"] == "acceptance"
            and j["state"] == "completed"
        )
        task_id = gt_job["task_id"]

        normal_job = next(j for j in jobs if j["type"] == "annotation" and j["task_id"] == task_id)
        if has_assignee:
            new_assignee = users_by_name[admin_user]
        else:
            new_assignee = None

        if bool(normal_job["assignee"]) != has_assignee:
            with make_api_client(admin_user) as api_client:
                api_client.jobs_api.partial_update(
                    normal_job["id"],
                    patched_job_write_request={
                        "assignee": new_assignee["id"] if new_assignee else None
                    },
                )

        task_report = create_quality_report(user=admin_user, task_id=task_id)

        with make_api_client(admin_user) as api_client:
            job_report = api_client.quality_api.list_reports(
                job_id=normal_job["id"], parent_id=task_report["id"], target="job"
            )[0].results[0]

        report_data = json.loads(self._test_get_report_data_200(admin_user, job_report["id"]).data)
        assert (
            DeepDiff(
                (
                    {
                        k: v
                        for k, v in new_assignee.items()
                        if k in ["id", "username", "first_name", "last_name"]
                    }
                    if new_assignee
                    else None
                ),
                report_data["assignee"],
            )
            == {}
        )


@pytest.mark.usefixtures("restore_db_per_function")
class TestPostQualityReports(_PermissionTestBase):
    def test_can_create_report(self, admin_user, jobs):
        gt_job = next(
            j
            for j in jobs
            if j["type"] == "ground_truth"
            and j["stage"] == "acceptance"
            and j["state"] == "completed"
        )
        task_id = gt_job["task_id"]

        report = create_quality_report(user=admin_user, task_id=task_id)
        assert models.QualityReport._from_openapi_data(**report)

    @pytest.mark.parametrize("has_assignee", [False, True])
    def test_can_create_report_with_job_assignees(
        self, admin_user, jobs, users_by_name, has_assignee
    ):
        gt_job = next(
            j
            for j in jobs
            if j["type"] == "ground_truth"
            and j["stage"] == "acceptance"
            and j["state"] == "completed"
        )
        task_id = gt_job["task_id"]

        normal_job = next(j for j in jobs if j["type"] == "annotation")
        if bool(normal_job["assignee"]) != has_assignee:
            with make_api_client(admin_user) as api_client:
                api_client.jobs_api.partial_update(
                    normal_job["id"],
                    patched_job_write_request={
                        "assignee": users_by_name[admin_user]["id"] if has_assignee else None
                    },
                )

        report = create_quality_report(user=admin_user, task_id=task_id)
        assert models.QualityReport._from_openapi_data(**report)

    def test_cannot_create_report_without_gt_job(self, admin_user, tasks):
        task_id = next(t["id"] for t in tasks if t["jobs"]["count"] == 1)

        with pytest.raises(exceptions.ApiException) as capture:
            create_quality_report(user=admin_user, task_id=task_id)

        assert "Quality reports require a Ground Truth job in the task" in capture.value.body

    def _test_create_report_200(self, user: str, task_id: int):
        return create_quality_report(user=user, task_id=task_id)

    def _test_create_report_403(self, user: str, task_id: int):
        with make_api_client(user) as api_client:
            _, response = api_client.quality_api.create_report(
                quality_report_create_request=models.QualityReportCreateRequest(task_id=task_id),
                _parse_response=False,
                _check_status=False,
            )
            assert response.status == HTTPStatus.FORBIDDEN

        return response

    @pytest.mark.parametrize(*_PermissionTestBase._default_sandbox_cases)
    def test_user_create_report_in_sandbox_task(
        self, is_staff, allow, admin_user, find_sandbox_task_without_gt
    ):
        task, user = find_sandbox_task_without_gt(is_staff)

        create_gt_job(admin_user, task["id"])

        if allow:
            self._test_create_report_200(user["username"], task["id"])
        else:
            self._test_create_report_403(user["username"], task["id"])

    @pytest.mark.parametrize(*_PermissionTestBase._default_org_cases)
    def test_user_create_report_in_org_task(
        self,
        find_org_task_without_gt,
        org_role,
        is_staff,
        allow,
        admin_user,
    ):
        task, user = find_org_task_without_gt(is_staff, org_role)

        create_gt_job(admin_user, task["id"])

        if allow:
            self._test_create_report_200(user["username"], task["id"])
        else:
            self._test_create_report_403(user["username"], task["id"])

    @staticmethod
    def _initialize_report_creation(task_id: int, user: str) -> str:
        with make_api_client(user) as api_client:
            _, response = api_client.quality_api.create_report(
                quality_report_create_request=models.QualityReportCreateRequest(task_id=task_id),
                _parse_response=False,
            )
            rq_id = json.loads(response.data)["rq_id"]
            assert rq_id

            return rq_id

    # users with task:view rights can check status of report creation
    def _test_check_status_of_report_creation(
        self,
        rq_id: str,
        *,
        task_staff: str,
        another_user: str,
        another_user_status: int = HTTPStatus.FORBIDDEN,
    ):
        with make_api_client(another_user) as api_client:
            _, response = api_client.requests_api.retrieve(
                rq_id, _parse_response=False, _check_status=False
            )
            assert response.status == another_user_status

        with make_api_client(task_staff) as api_client:
            wait_background_request(api_client, rq_id)

    @pytest.mark.parametrize(
        "role",
        # owner and maintainer have rights even without being assigned to a task
        ("supervisor", "worker"),
    )
    def test_task_assignee_can_check_status_of_report_creation_in_org(
        self,
        find_org_task_without_gt: Callable[[bool, str], tuple[dict[str, Any], dict[str, Any]]],
        role: str,
        admin_user: str,
    ):
        task, another_user = find_org_task_without_gt(is_staff=False, user_org_role=role)
        create_gt_job(admin_user, task["id"])

        task_owner = task["owner"]

        rq_id = self._initialize_report_creation(task_id=task["id"], user=task_owner["username"])
        self._test_check_status_of_report_creation(
            rq_id,
            task_staff=task_owner["username"],
            another_user=another_user["username"],
        )

        with make_api_client(task_owner["username"]) as api_client:
            api_client.tasks_api.partial_update(
                task["id"],
                patched_task_write_request=models.PatchedTaskWriteRequest(
                    assignee_id=another_user["id"]
                ),
            )

        self._test_check_status_of_report_creation(
            rq_id,
            task_staff=task_owner["username"],
            another_user=another_user["username"],
            another_user_status=HTTPStatus.OK,
        )

    def test_user_without_rights_cannot_check_status_of_report_creation_in_sandbox(
        self,
        find_sandbox_task_without_gt: Callable[[bool], tuple[dict[str, Any], dict[str, Any]]],
        admin_user: str,
        users: Iterable,
    ):
        task, task_staff = find_sandbox_task_without_gt(is_staff=True)

        create_gt_job(admin_user, task["id"])

        another_user = next(
            u
            for u in users
            if (
                u["id"] != task_staff["id"]
                and not u["is_superuser"]
                and u["id"] != task["owner"]["id"]
                and u["id"] != (task["assignee"] or {}).get("id")
            )
        )
        rq_id = self._initialize_report_creation(task["id"], task_staff["username"])
        self._test_check_status_of_report_creation(
            rq_id, task_staff=task_staff["username"], another_user=another_user["username"]
        )

    @pytest.mark.parametrize(
        "same_org, role",
        [
            pair
            for pair in product([True, False], _PermissionTestBase._default_org_roles)
            if not (pair[0] and pair[1] in ["owner", "maintainer"])
        ],
    )
    def test_user_without_rights_cannot_check_status_of_report_creation_in_org(
        self,
        same_org: bool,
        role: str,
        admin_user: str,
        find_org_task_without_gt: Callable[[bool, str], tuple[dict[str, Any], dict[str, Any]]],
        organizations,
    ):
        task, task_staff = find_org_task_without_gt(is_staff=True, user_org_role="supervisor")

        create_gt_job(admin_user, task["id"])

        # create another user that passes the requirements
        another_user = register_new_user(f"{same_org}{role}")
        org_id = (
            task["organization"]
            if same_org
            else next(o for o in organizations if o["id"] != task["organization"])["id"]
        )
        invite_user_to_org(another_user["email"], org_id, role)

        rq_id = self._initialize_report_creation(task["id"], task_staff["username"])
        self._test_check_status_of_report_creation(
            rq_id, task_staff=task_staff["username"], another_user=another_user["username"]
        )

    @pytest.mark.parametrize("is_sandbox", (True, False))
    def test_admin_can_check_status_of_report_creation(
        self,
        is_sandbox: bool,
        users: Iterable,
        admin_user: str,
        find_org_task_without_gt: Callable[[bool, str], tuple[dict[str, Any], dict[str, Any]]],
        find_sandbox_task_without_gt: Callable[[bool], tuple[dict[str, Any], dict[str, Any]]],
    ):
        if is_sandbox:
            task, task_staff = find_sandbox_task_without_gt(is_staff=True)
        else:
            task, task_staff = find_org_task_without_gt(is_staff=True, user_org_role="owner")

        admin = next(
            u
            for u in users
            if (
                u["is_superuser"]
                and u["id"] != task_staff["id"]
                and u["id"] != task["owner"]["id"]
                and u["id"] != (task["assignee"] or {}).get("id")
            )
        )

        create_gt_job(admin_user, task["id"])

        rq_id = self._initialize_report_creation(task["id"], task_staff["username"])

        with make_api_client(admin["username"]) as api_client:
            wait_background_request(api_client, rq_id)


@pytest.mark.usefixtures("restore_db_per_class")
class TestListQualityConflicts(_PermissionTestBase):
    def _test_list_conflicts_200(self, user, report_id, *, expected_data=None, **kwargs):
        with make_api_client(user) as api_client:
            results = get_paginated_collection(
                api_client.quality_api.list_conflicts_endpoint,
                return_json=True,
                report_id=report_id,
                **kwargs,
            )

            if expected_data is not None:
                assert DeepDiff(expected_data, results) == {}

        return results

    def _test_list_conflicts_403(self, user, report_id, **kwargs):
        with make_api_client(user) as api_client:
            _, response = api_client.quality_api.list_conflicts(
                report_id=report_id, **kwargs, _parse_response=False, _check_status=False
            )

            assert response.status == HTTPStatus.FORBIDDEN

    @pytest.mark.usefixtures("restore_db_per_function")
    def test_can_list_job_report_conflicts(self, admin_user, find_sandbox_task_without_gt):
        task, _ = find_sandbox_task_without_gt(True)

        create_gt_job(admin_user, task["id"])
        requirement = self.enable_base_quality_requirement(admin_user, task["id"])
        task_report = create_quality_report(user=admin_user, task_id=task["id"])

        with make_api_client(admin_user) as api_client:
            report = json.loads(
                api_client.quality_api.list_reports(target="job", parent_id=task_report["id"])[
                    1
                ].data
            )["results"][0]

        conflicts = self._test_list_conflicts_200(admin_user, report["id"])

        assert conflicts
        assert all(conflict["report_id"] == report["id"] for conflict in conflicts)
        assert all(
            conflict["requirements"] == [{"id": requirement["id"], "name": requirement["name"]}]
            for conflict in conflicts
        )
        assert self._test_list_conflicts_200(admin_user, task_report["id"]) == conflicts

    @pytest.mark.usefixtures("restore_db_per_function")
    def test_conflicts_reference_only_triggering_requirements_from_report(
        self, admin_user, find_sandbox_task_without_gt
    ):
        task, _ = find_sandbox_task_without_gt(True)
        create_gt_job(admin_user, task["id"])
        base_requirement = self.enable_base_quality_requirement(admin_user, task["id"])

        requirements = [base_requirement]
        # Calculate children in the reverse ID order to exercise sorting after merging conflicts.
        for name, filter_expression, sort_order in (
            ("Overlapping rectangles", None, 2),
            ("Earlier overlapping rectangles", None, 1),
            (
                "Filtered out rectangles",
                json.dumps({"==": [{"var": "shape.label"}, "__no_matching_label__"]}),
                0,
            ),
        ):
            payload = {
                "settings_id": base_requirement["settings_id"],
                "parent_requirement": base_requirement["id"],
                "name": name,
                "enabled": True,
                "sort_order": sort_order,
            }
            if filter_expression is not None:
                payload["filter"] = filter_expression
            response = post_method(admin_user, "quality/settings/requirements", payload)
            assert response.status_code == HTTPStatus.CREATED
            if filter_expression is None:
                requirements.append(response.json())

        task_report = create_quality_report(user=admin_user, task_id=task["id"])
        conflicts = self._test_list_conflicts_200(admin_user, task_report["id"], page_size=1)
        assert conflicts
        expected_requirements = [
            {"id": requirement["id"], "name": requirement["name"]} for requirement in requirements
        ]
        for conflict in conflicts:
            assert len(conflict["requirements"]) == len(expected_requirements)
            assert conflict["requirements"] == sorted(expected_requirements, key=lambda r: r["id"])

        with make_api_client(admin_user) as api_client:
            _, response = api_client.quality_api.retrieve_report_data(task_report["id"])
            assert response.status == HTTPStatus.OK
            report_data = json.loads(response.data)
        for requirement in expected_requirements:
            group_conflicts = [
                conflict
                for frame in report_data["groups"][requirement["name"]]["frame_results"].values()
                for conflict in frame["conflicts"]
            ]
            assert group_conflicts
            assert all(conflict["requirements"] == [requirement] for conflict in group_conflicts)

        child_requirement = requirements[1]
        response = patch_method(
            admin_user,
            f"quality/settings/requirements/{child_requirement['id']}",
            {"name": "Renamed rectangles", "enabled": False},
        )
        assert response.status_code == HTTPStatus.OK
        self._test_list_conflicts_200(
            admin_user, task_report["id"], expected_data=conflicts, page_size=1
        )
        response = delete_method(
            admin_user, f"quality/settings/requirements/{child_requirement['id']}"
        )
        assert response.status_code == HTTPStatus.NO_CONTENT
        self._test_list_conflicts_200(
            admin_user, task_report["id"], expected_data=conflicts, page_size=1
        )

    def test_legacy_report_conflicts_have_no_requirements(self, admin_user, quality_conflicts):
        report_id = next(iter(quality_conflicts))["report_id"]
        conflicts = self._test_list_conflicts_200(admin_user, report_id)

        assert conflicts
        assert all(conflict["requirements"] == [] for conflict in conflicts)

    @pytest.mark.usefixtures("restore_db_per_function")
    @pytest.mark.parametrize(*_PermissionTestBase._default_sandbox_cases)
    def test_user_list_conflicts_in_sandbox_task(
        self, is_staff, allow, admin_user, find_sandbox_task_without_gt
    ):
        task, user = find_sandbox_task_without_gt(is_staff)

        create_gt_job(admin_user, task["id"])
        self.enable_base_quality_requirement(admin_user, task["id"])
        report = create_quality_report(user=admin_user, task_id=task["id"])
        conflicts = self._test_list_conflicts_200(admin_user, report_id=report["id"])
        assert conflicts

        if allow:
            self._test_list_conflicts_200(user["username"], report["id"], expected_data=conflicts)
        else:
            self._test_list_conflicts_403(user["username"], report["id"])

    @pytest.mark.usefixtures("restore_db_per_function")
    @pytest.mark.parametrize(*_PermissionTestBase._default_org_cases)
    def test_user_list_conflicts_in_org_task(
        self,
        find_org_task_without_gt,
        org_role,
        is_staff,
        allow,
        admin_user,
    ):
        task, user = find_org_task_without_gt(is_staff, org_role)
        user = user["username"]

        create_gt_job(admin_user, task["id"])
        self.enable_base_quality_requirement(admin_user, task["id"])
        report = create_quality_report(user=admin_user, task_id=task["id"])
        conflicts = self._test_list_conflicts_200(admin_user, report_id=report["id"])
        assert conflicts

        if allow:
            self._test_list_conflicts_200(user, report["id"], expected_data=conflicts)
        else:
            self._test_list_conflicts_403(user, report["id"])


class TestSimpleQualityConflictsFilters(CollectionSimpleFilterTestBase):
    @pytest.fixture(autouse=True)
    def setup(
        self,
        restore_db_per_class,
        admin_user,
        quality_conflicts,
        quality_reports,
        jobs,
        tasks,
        projects,
    ):
        self.user = admin_user
        self.samples = quality_conflicts
        self.report_samples = quality_reports
        self.job_samples = jobs
        self.task_samples = tasks
        self.project_samples = projects

    def _get_endpoint(self, api_client: ApiClient) -> Endpoint:
        return api_client.quality_api.list_conflicts_endpoint

    def _get_field_samples(self, field: str) -> tuple[Any, list[dict[str, Any]]]:
        def _get_job_reports(task_ids: Collection[int]) -> list[dict[str, Any]]:
            job_ids = {j["id"] for j in self.job_samples if j["task_id"] in task_ids}
            return [
                r
                for r in self.report_samples
                if self._get_field(r, self._map_field("job_id")) in job_ids
            ]

        if field == "job_id":
            job_id = self._find_valid_field_value(self.report_samples, field_path=["job_id"])
            job_reports = {r["id"] for r in self.report_samples if r["job_id"] == job_id}
            return job_id, [
                c
                for c in self.samples
                if self._get_field(c, self._map_field("report_id")) in job_reports
            ]
        elif field == "task_id":
            task_id = self._find_valid_field_value(self.report_samples, field_path=["task_id"])
            task_reports = [r for r in self.report_samples if r["task_id"] == task_id]
            task_report_ids = {r["id"] for r in task_reports}
            task_report_ids |= {r["id"] for r in _get_job_reports([task_id])}
            return task_id, [
                c
                for c in self.samples
                if self._get_field(c, self._map_field("report_id")) in task_report_ids
            ]
        elif field == "project_id":
            project_id = self._find_valid_field_value(
                self.report_samples, field_path=["project_id"]
            )
            project_reports = [r for r in self.report_samples if r["project_id"] == project_id]
            project_report_ids = {r["id"] for r in project_reports}
            project_report_ids |= {
                r["id"] for r in _get_job_reports([r["task_id"] for r in project_reports])
            }
            return project_id, [
                c
                for c in self.samples
                if self._get_field(c, self._map_field("report_id")) in project_report_ids
            ]
        elif field == "org_id":
            org_id = self.task_samples[
                next(
                    s
                    for s in self.report_samples
                    if s["task_id"] and self.task_samples[s["task_id"]]["organization"]
                )["task_id"]
            ]["organization"]
            report_ids = {
                s["id"]
                for s in self.report_samples
                if s["job_id"]
                and self.job_samples[s["job_id"]]["organization"] == org_id
                or s["task_id"]
                and self.task_samples[s["task_id"]]["organization"] == org_id
            }
            return org_id, [c for c in self.samples if c["report_id"] in report_ids]
        else:
            return super()._get_field_samples(field)

    @pytest.mark.parametrize(
        "field",
        ("report_id", "severity", "type", "frame", "job_id", "task_id", "project_id", "org_id"),
    )
    def test_can_use_simple_filter_for_object_list(self, field):
        return super()._test_can_use_simple_filter_for_object_list(field)

    @pytest.mark.parametrize("filter_name", ["project_id", "task_id", "job_id"])
    def test_cannot_use_object_id_filters_without_permissions(
        self, is_project_staff, is_task_staff, is_job_staff, users, filter_name
    ):
        non_admin_user = next(
            u for u in users if not u["is_superuser"] and u["username"] != self.user
        )

        if filter_name == "project_id":
            samples = self.project_samples
            is_staff = is_project_staff
        elif filter_name == "task_id":
            samples = self.task_samples
            is_staff = is_task_staff
        elif filter_name == "job_id":
            samples = self.job_samples
            is_staff = is_job_staff
        else:
            assert False

        obj_id = next(obj["id"] for obj in samples if not is_staff(non_admin_user["id"], obj["id"]))

        with make_api_client(non_admin_user["username"]) as api_client:
            _, response = api_client.quality_api.list_reports(
                **{filter_name: obj_id}, _parse_response=False, _check_status=False
            )

        assert response.status == HTTPStatus.FORBIDDEN


@pytest.mark.usefixtures("restore_db_per_class")
class TestListSettings(_PermissionTestBase):
    def _test_list_settings_200(
        self,
        user: str,
        task_id: int,
        *,
        expected_data: list[dict[str, Any]] | None = None,
        **kwargs,
    ):
        with make_api_client(user) as api_client:
            actual = get_paginated_collection(
                api_client.quality_api.list_settings_endpoint,
                task_id=task_id,
                **kwargs,
                return_json=True,
            )

        if expected_data is not None:
            assert DeepDiff(expected_data, actual, ignore_order=True) == {}

    def _test_list_settings_403(self, user: str, task_id: int, **kwargs):
        with make_api_client(user) as api_client:
            _, response = api_client.quality_api.list_settings(
                task_id=task_id, **kwargs, _parse_response=False, _check_status=False
            )
            assert response.status == HTTPStatus.FORBIDDEN

        return response

    @pytest.mark.parametrize(*_PermissionTestBase._default_sandbox_cases)
    def test_user_list_settings_in_sandbox(self, admin_user, find_sandbox_task, is_staff, allow):
        task, user = find_sandbox_task(is_staff)

        settings = [self.get_task_quality_settings(admin_user, task["id"])]

        if allow:
            self._test_list_settings_200(
                user["username"], task_id=task["id"], expected_data=settings
            )
        else:
            self._test_list_settings_403(user["username"], task_id=task["id"])

    @pytest.mark.parametrize(*_PermissionTestBase._default_org_cases)
    def test_user_list_settings_in_org_task(
        self,
        find_org_task,
        org_role,
        is_staff,
        allow,
        admin_user,
    ):
        task, user = find_org_task(is_staff, org_role)

        settings = [self.get_task_quality_settings(admin_user, task["id"])]
        org_id = task["organization"]

        if allow:
            self._test_list_settings_200(
                user["username"], task_id=task["id"], expected_data=settings, org_id=org_id
            )
        else:
            self._test_list_settings_403(user["username"], task_id=task["id"], org_id=org_id)


class TestSimpleQualitySettingsFilters(CollectionSimpleFilterTestBase):
    @pytest.fixture(autouse=True)
    def setup(self, restore_db_per_class, admin_user, quality_settings, tasks, projects):
        self.user = admin_user
        self.samples = quality_settings
        self.task_samples = tasks
        self.project_samples = projects

    def _get_endpoint(self, api_client: ApiClient) -> Endpoint:
        return api_client.quality_api.list_settings_endpoint

    def _compare_results(self, gt_objects, received_objects):
        diff = DeepDiff(
            list(gt_objects),
            list(received_objects),
            ignore_order=True,
            exclude_regex_paths=[
                r"root\[\d+\]\['created_date'\]",
                r"root\[\d+\]\['updated_date'\]",
                r"root\[\d+\]\['requirements'\]",
            ],
        )

        assert diff == {}, diff

    def _get_field_samples(self, field):
        if field == "parent_type":
            parent_type = "project"
            return parent_type, [s for s in self.samples if s["project_id"]]
        elif field == "project_id":
            project_id = self._find_valid_field_value(self.samples, field_path=["project_id"])
            project_task_ids = {t["id"] for t in self.task_samples if t["project_id"] == project_id}
            return project_id, [
                s
                for s in self.samples
                if s["project_id"] == project_id or s["task_id"] in project_task_ids
            ]
        elif field == "org_id":
            org_id = self.task_samples[
                next(
                    s
                    for s in self.samples
                    if s["task_id"] and self.task_samples[s["task_id"]]["organization"]
                )["task_id"]
            ]["organization"]
            return org_id, [
                s
                for s in self.samples
                if s["task_id"]
                and self.task_samples[s["task_id"]]["organization"] == org_id
                or s["project_id"]
                and self.project_samples[s["project_id"]]["organization"] == org_id
            ]
        else:
            return super()._get_field_samples(field)

    @pytest.mark.parametrize(
        "field",
        (
            "task_id",
            "project_id",
            "parent_type",
            "inherit",
            "org_id",
        ),
    )
    def test_can_use_simple_filter_for_object_list(self, field):
        return super()._test_can_use_simple_filter_for_object_list(field)

    @pytest.mark.parametrize("filter_name", ["project_id", "task_id"])
    def test_cannot_use_object_id_filters_without_permissions(
        self, is_project_staff, is_task_staff, projects, tasks, users, filter_name
    ):
        non_admin_user = next(
            u for u in users if not u["is_superuser"] and u["username"] != self.user
        )

        if filter_name == "project_id":
            samples = projects
            is_staff = is_project_staff
        elif filter_name == "task_id":
            samples = tasks
            is_staff = is_task_staff
        else:
            assert False

        obj_id = next(obj["id"] for obj in samples if not is_staff(non_admin_user["id"], obj["id"]))

        with make_api_client(non_admin_user["username"]) as api_client:
            _, response = api_client.quality_api.list_reports(
                **{filter_name: obj_id}, _parse_response=False, _check_status=False
            )

        assert response.status == HTTPStatus.FORBIDDEN


@pytest.mark.usefixtures("restore_db_per_class")
class TestGetSettings(_PermissionTestBase):
    def _test_get_settings_200(
        self, user: str, obj_id: int, *, expected_data: dict[str, Any] | None = None, **kwargs
    ):
        with make_api_client(user) as api_client:
            _, response = api_client.quality_api.retrieve_settings(obj_id, **kwargs)
            assert response.status == HTTPStatus.OK

        if expected_data is not None:
            assert DeepDiff(expected_data, json.loads(response.data), ignore_order=True) == {}

        return response

    def _test_get_settings_403(self, user: str, obj_id: int, **kwargs):
        with make_api_client(user) as api_client:
            _, response = api_client.quality_api.retrieve_settings(
                obj_id, **kwargs, _parse_response=False, _check_status=False
            )
            assert response.status == HTTPStatus.FORBIDDEN

        return response

    def test_can_get_settings(self, admin_user, quality_settings):
        settings = self.get_task_quality_settings(
            admin_user, next(iter(quality_settings))["task_id"]
        )
        settings_id = settings["id"]
        response = self._test_get_settings_200(admin_user, settings_id, expected_data=settings)
        self.assert_quality_settings_contract(json.loads(response.data))

    @pytest.mark.parametrize(*_PermissionTestBase._default_sandbox_cases)
    def test_user_get_settings_in_sandbox_task(
        self, admin_user, find_sandbox_task, is_staff, allow
    ):
        task, user = find_sandbox_task(is_staff)

        settings = self.get_task_quality_settings(admin_user, task["id"])
        settings_id = settings["id"]

        if allow:
            self._test_get_settings_200(user["username"], settings_id, expected_data=settings)
        else:
            self._test_get_settings_403(user["username"], settings_id)

    @pytest.mark.parametrize(*_PermissionTestBase._default_org_cases)
    def test_user_get_settings_in_org_task(
        self,
        find_org_task,
        org_role,
        is_staff,
        allow,
        admin_user,
    ):
        task, user = find_org_task(is_staff, org_role)

        settings = self.get_task_quality_settings(admin_user, task["id"])
        settings_id = settings["id"]

        if allow:
            self._test_get_settings_200(user["username"], settings_id, expected_data=settings)
        else:
            self._test_get_settings_403(user["username"], settings_id)


@pytest.mark.usefixtures("restore_db_per_function")
class TestPatchSettings(_PermissionTestBase):
    def _test_patch_settings_200(
        self,
        user: str,
        obj_id: int,
        data: dict[str, Any],
        *,
        expected_data: dict[str, Any] | None = None,
        **kwargs,
    ):
        with make_api_client(user) as api_client:
            _, response = api_client.quality_api.partial_update_settings(
                obj_id, patched_quality_settings_request=data, **kwargs
            )
            assert response.status == HTTPStatus.OK

        if expected_data is not None:
            assert (
                DeepDiff(
                    expected_data,
                    json.loads(response.data),
                    exclude_paths=["root['updated_date']"],
                    ignore_order=True,
                )
                == {}
            )

        return response

    def _test_patch_settings_403(self, user: str, obj_id: int, data: dict[str, Any], **kwargs):
        with make_api_client(user) as api_client:
            _, response = api_client.quality_api.partial_update_settings(
                obj_id,
                patched_quality_settings_request=data,
                **kwargs,
                _parse_response=False,
                _check_status=False,
            )
            assert response.status == HTTPStatus.FORBIDDEN

        return response

    def _get_request_data(self, data: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        patched_data = {
            "inherit": not data["inherit"],
            "max_validations_per_job": 0 if data["max_validations_per_job"] else 1,
        }

        expected_data = deepcopy(data)
        expected_data.update(patched_data)

        return patched_data, expected_data

    def test_can_patch_settings(self, admin_user, quality_settings):
        settings = self.get_task_quality_settings(
            admin_user, next(iter(quality_settings))["task_id"]
        )
        settings_id = settings["id"]
        data, expected_data = self._get_request_data(settings)
        self._test_patch_settings_200(admin_user, settings_id, data, expected_data=expected_data)

    @pytest.mark.parametrize(*_PermissionTestBase._default_sandbox_cases)
    def test_user_patch_settings_in_sandbox_task(
        self, admin_user, find_sandbox_task, is_staff, allow
    ):
        task, user = find_sandbox_task(is_staff)

        settings = self.get_task_quality_settings(admin_user, task["id"])
        settings_id = settings["id"]
        data, expected_data = self._get_request_data(settings)

        if allow:
            self._test_patch_settings_200(
                user["username"], settings_id, data, expected_data=expected_data
            )
        else:
            self._test_patch_settings_403(user["username"], settings_id, data)

    @pytest.mark.parametrize(*_PermissionTestBase._default_org_cases)
    def test_user_patch_settings_in_org_task(
        self,
        find_org_task,
        org_role,
        is_staff,
        allow,
        admin_user,
    ):
        task, user = find_org_task(is_staff, org_role)

        settings = self.get_task_quality_settings(admin_user, task["id"])
        settings_id = settings["id"]
        data, expected_data = self._get_request_data(settings)

        if allow:
            self._test_patch_settings_200(
                user["username"], settings_id, data, expected_data=expected_data
            )
        else:
            self._test_patch_settings_403(user["username"], settings_id, data)


@pytest.mark.usefixtures("restore_db_per_function")
class TestQualityReportContents(_PermissionTestBase):
    demo_task_id = 22  # this task reproduces all the checkable cases
    demo_task_id_multiple_jobs = 23  # this task reproduces cases for multiple jobs

    @pytest.mark.parametrize("task_id", [demo_task_id])
    def test_report_summary(self, task_id, tasks, jobs, quality_reports):
        gt_job = next(j for j in jobs if j["task_id"] == task_id and j["type"] == "ground_truth")
        task = tasks[task_id]
        report = next(r for r in quality_reports if r["task_id"] == task_id)

        summary = report["summary"]
        assert 0 < summary["conflict_count"]
        assert all(summary["conflicts_by_type"].values())
        assert summary["conflict_count"] == sum(summary["conflicts_by_type"].values())
        assert summary["conflict_count"] == summary["error_count"]
        assert summary["validation_frames"] == gt_job["frame_count"]
        assert summary["validation_frame_share"] == summary["validation_frames"] / task["size"]

    def test_accumulation_annotation_conflicts_multiple_jobs(self, admin_user):
        requirement = self.enable_base_quality_requirement(
            admin_user, self.demo_task_id_multiple_jobs
        )
        report = create_quality_report(user=admin_user, task_id=self.demo_task_id_multiple_jobs)
        with make_api_client(admin_user) as api_client:
            _, response = api_client.quality_api.retrieve_report_data(report["id"])
            assert response.status == HTTPStatus.OK
        report_data = json.loads(response.data)
        assert "annotations" not in report_data["comparison_summary"]
        assert "frame_results" not in report_data

        group_report = report_data["groups"][requirement["name"]]
        assert "annotations" not in group_report["comparison_summary"]
        assert "annotation_components" not in group_report["comparison_summary"]
        assert group_report["comparison_summary"]["score"] == 0.5
        assert group_report["comparison_summary"]["score_components"] == {
            "valid_count": 2,
            "missing_count": 1,
            "extra_count": 1,
        }
        task_confusion_matrix = group_report["comparison_summary"]["confusion_matrix"]["rows"]

        expected_frame_confusion_matrix = {
            "5": [[1, 0, 0], [0, 0, 0], [0, 0, 0]],
            "7": [[1, 0, 0], [0, 0, 0], [0, 0, 0]],
            "4": [[0, 0, 1], [0, 0, 0], [1, 0, 0]],
        }
        for frame_id in group_report["frame_results"].keys():
            assert "annotation_components" not in group_report["frame_results"][frame_id]
            assert "annotations" not in group_report["frame_results"][frame_id]
            assert (
                group_report["frame_results"][frame_id]["confusion_matrix"]["rows"]
                == expected_frame_confusion_matrix[frame_id]
            )

        assert task_confusion_matrix == [[2, 0, 1], [0, 0, 0], [1, 0, 0]]

    @pytest.mark.parametrize("task_id", [8])
    def test_can_compute_quality_if_non_skeleton_label_follows_skeleton_label(
        self, admin_user, labels, task_id
    ):
        new_label_name = "non_skeleton"
        with make_api_client(admin_user) as api_client:
            task_labels = [label for label in labels if label.get("task_id") == task_id]
            assert any(label["type"] == "skeleton" for label in task_labels)
            task_labels += [{"name": new_label_name, "type": "any"}]
            api_client.tasks_api.partial_update(
                task_id,
                patched_task_write_request=models.PatchedTaskWriteRequest(labels=task_labels),
            )

            new_label_obj, _ = api_client.labels_api.list(task_id=task_id, name=new_label_name)
            new_label_id = new_label_obj.results[0].id
            api_client.tasks_api.update_annotations(
                task_id,
                labeled_data_request={
                    "shapes": [
                        models.LabeledShapeRequest(
                            type="rectangle",
                            frame=0,
                            label_id=new_label_id,
                            points=[0, 0, 1, 1],
                        )
                    ]
                },
            )

        create_gt_job(admin_user, task_id)

        report = create_quality_report(user=admin_user, task_id=task_id)
        with make_api_client(admin_user) as api_client:
            _, response = api_client.quality_api.retrieve_report_data(report["id"])
            assert response.status == HTTPStatus.OK

    def test_excluded_gt_job_frames_are_not_included_in_honeypot_task_quality_report(
        self, admin_user, tasks, jobs
    ):
        task_id = next(t["id"] for t in tasks if t["validation_mode"] == "gt_pool")
        gt_job = next(j for j in jobs if j["task_id"] == task_id if j["type"] == "ground_truth")
        gt_job_frames = range(gt_job["start_frame"], gt_job["stop_frame"] + 1)
        self.enable_base_quality_requirement(admin_user, task_id)

        with make_api_client(admin_user) as api_client:
            gt_job_meta, _ = api_client.jobs_api.retrieve_data_meta(gt_job["id"])
            gt_frame_names = [f.name for f in gt_job_meta.frames]

            task_meta, _ = api_client.tasks_api.retrieve_data_meta(task_id)
            honeypot_frames = [
                i
                for i, f in enumerate(task_meta.frames)
                if f.name in gt_frame_names and i not in gt_job_frames
            ]
            gt_frame_uses = {
                name: (gt_job["start_frame"] + gt_frame_names.index(name), list(ids))
                for name, ids in groupby(
                    sorted(
                        [
                            i
                            for i in range(task_meta.size)
                            if task_meta.frames[i].name in gt_frame_names
                        ],
                        key=lambda i: task_meta.frames[i].name,
                    ),
                    key=lambda i: task_meta.frames[i].name,
                )
            }

            api_client.jobs_api.partial_update(
                gt_job["id"],
                patched_job_write_request=models.PatchedJobWriteRequest(
                    stage="acceptance", state="completed"
                ),
            )
            report = create_quality_report(user=admin_user, task_id=task_id)

            _, response = api_client.quality_api.retrieve_report_data(report["id"])
            assert response.status == HTTPStatus.OK
            assert honeypot_frames == json.loads(response.data)["comparison_summary"]["frames"]

            excluded_gt_frame, excluded_gt_frame_honeypots = next(
                (i, honeypots) for i, honeypots in gt_frame_uses.values() if len(honeypots) > 1
            )
            api_client.jobs_api.partial_update_data_meta(
                gt_job["id"],
                patched_job_data_meta_write_request=models.PatchedJobDataMetaWriteRequest(
                    deleted_frames=[excluded_gt_frame]
                ),
            )

            report = create_quality_report(user=admin_user, task_id=task_id)

            _, response = api_client.quality_api.retrieve_report_data(report["id"])
            assert response.status == HTTPStatus.OK
            assert [
                v for v in honeypot_frames if v not in excluded_gt_frame_honeypots
            ] == json.loads(response.data)["comparison_summary"]["frames"]

    def test_can_compute_report_when_frame_names_differ_only_by_extension(
        self, admin_user: str
    ) -> None:
        # https://github.com/cvat-ai/cvat/pull/11613
        filenames = ["frame.jpg", "frame.png"]
        task_id, _ = create_task(
            admin_user,
            spec={
                "name": "Frames with different extensions",
                "labels": [{"name": "car", "type": "rectangle"}],
            },
            data={
                "image_quality": 70,
                "client_files": generate_image_files(len(filenames), filenames=filenames),
                "validation_params": {
                    "mode": "gt",
                    "frame_selection_method": "manual",
                    "frames": filenames,
                },
            },
        )
        self.enable_base_quality_requirement(admin_user, task_id)
        with make_api_client(admin_user) as api_client:
            meta, _ = api_client.tasks_api.retrieve_data_meta(task_id)
            assert [frame.name for frame in meta.frames] == filenames

        report = create_quality_report(user=admin_user, task_id=task_id)

        with make_api_client(admin_user) as api_client:
            _, response = api_client.quality_api.retrieve_report_data(report["id"])
        assert response.status == HTTPStatus.OK
        assert json.loads(response.data)["comparison_summary"]["frames"] == [0, 1]

    @pytest.mark.parametrize("task_id", [33])
    def test_can_compute_report_when_honeypots_in_a_job_share_a_validation_frame(
        self, admin_user: str, task_id: int, jobs: Container
    ) -> None:
        # https://github.com/cvat-ai/cvat/pull/11613
        response = get_method(admin_user, f"tasks/{task_id}/validation_layout")
        assert response.status_code == HTTPStatus.OK
        layout = response.json()
        assert layout["mode"] == "gt_pool" and any(
            sum(j["start_frame"] <= f <= j["stop_frame"] for f in layout["honeypot_frames"]) > 1
            for j in jobs
            if j["task_id"] == task_id and j["type"] == "annotation"
        ), f"Task {task_id} must have at least two honeypots in the same annotation job"

        self.enable_base_quality_requirement(admin_user, task_id)
        source_frame, *other_validation_frames = layout["validation_frames"]
        response = patch_method(
            admin_user,
            f"tasks/{task_id}/validation_layout",
            {
                "disabled_frames": other_validation_frames,
                "frame_selection_method": "manual",
                "honeypot_real_frames": [source_frame] * layout["honeypot_count"],
            },
        )
        assert response.status_code == HTTPStatus.OK, response.content

        gt_job = next(j for j in jobs if j["task_id"] == task_id and j["type"] == "ground_truth")
        with make_api_client(admin_user) as api_client:
            api_client.jobs_api.partial_update(
                gt_job["id"],
                patched_job_write_request=models.PatchedJobWriteRequest(
                    stage="acceptance", state="completed"
                ),
            )

        report = create_quality_report(user=admin_user, task_id=task_id)

        with make_api_client(admin_user) as api_client:
            _, response = api_client.quality_api.retrieve_report_data(report["id"])
        assert response.status == HTTPStatus.OK
        report_data = json.loads(response.data)
        assert report_data["comparison_summary"]["frames"] == layout["honeypot_frames"]

    @pytest.mark.parametrize("task_id", [23])
    def test_excluded_gt_job_frames_are_not_included_in_simple_gt_job_task_quality_report(
        self, admin_user, task_id: int, jobs
    ):
        gt_job = next(j for j in jobs if j["task_id"] == task_id if j["type"] == "ground_truth")
        self.enable_base_quality_requirement(admin_user, task_id)

        with make_api_client(admin_user) as api_client:
            gt_job_meta, _ = api_client.jobs_api.retrieve_data_meta(gt_job["id"])
            gt_frames = [
                (f - gt_job_meta.start_frame) // parse_frame_step(gt_job_meta.frame_filter)
                for f in gt_job_meta.included_frames
            ]

            api_client.jobs_api.partial_update(
                gt_job["id"],
                patched_job_write_request=models.PatchedJobWriteRequest(
                    stage="acceptance", state="completed"
                ),
            )
            report = create_quality_report(user=admin_user, task_id=task_id)

            _, response = api_client.quality_api.retrieve_report_data(report["id"])
            assert response.status == HTTPStatus.OK
            assert gt_frames == json.loads(response.data)["comparison_summary"]["frames"]

            excluded_gt_frame = gt_frames[0]
            api_client.jobs_api.partial_update_data_meta(
                gt_job["id"],
                patched_job_data_meta_write_request=models.PatchedJobDataMetaWriteRequest(
                    deleted_frames=[excluded_gt_frame]
                ),
            )

            report = create_quality_report(user=admin_user, task_id=task_id)

            _, response = api_client.quality_api.retrieve_report_data(report["id"])
            assert response.status == HTTPStatus.OK
            assert [f for f in gt_frames if f != excluded_gt_frame] == json.loads(response.data)[
                "comparison_summary"
            ]["frames"]

    def test_quality_metrics_in_task_with_gt_and_tracks(
        self,
        admin_user,
        tasks,
        labels,
    ):
        task_id = next(
            t["id"]
            for t in tasks
            if not t["validation_mode"] and t["size"] >= 5 and not t["project_id"]
        )
        label_id = next(l["id"] for l in labels if l.get("task_id") == task_id)
        requirement = self.enable_base_quality_requirement(admin_user, task_id)

        with make_api_client(admin_user) as api_client:
            gt_frames = [1, 3]
            gt_job = api_client.jobs_api.create(
                job_write_request=models.JobWriteRequest(
                    type="ground_truth",
                    task_id=task_id,
                    frame_selection_method="manual",
                    frames=gt_frames,
                )
            )[0]

            gt_annotations = {
                "shapes": [
                    {
                        "frame": 1,
                        "label_id": label_id,
                        "points": [0.5, 1.5, 2.5, 3.5],
                        "rotation": 0,
                        "type": "rectangle",
                        "occluded": False,
                        "outside": False,
                        "attributes": [],
                    },
                    {
                        "frame": 3,
                        "label_id": label_id,
                        "points": [3.0, 4.0, 5.0, 6.0],
                        "rotation": 0,
                        "type": "rectangle",
                        "occluded": False,
                        "outside": False,
                        "attributes": [],
                    },
                ]
            }

            normal_annotations = {
                "tracks": [
                    {
                        "type": "rectangle",
                        "frame": 0,
                        "label_id": label_id,
                        "shapes": [
                            {
                                "frame": 0,
                                "points": [1.0, 2.0, 3.0, 4.0],
                                "rotation": 0,
                                "type": "rectangle",
                                "occluded": False,
                                "outside": False,
                                "attributes": [],
                            },
                            {
                                "frame": 2,  # not included, but must affect interpolation
                                "points": [0.0, 1.0, 2.0, 3.0],
                                "rotation": 0,
                                "type": "rectangle",
                                "occluded": False,
                                "outside": False,
                                "attributes": [],
                            },
                            {
                                "frame": 4,
                                "points": [6.0, 7.0, 8.0, 9.0],
                                "rotation": 0,
                                "type": "rectangle",
                                "occluded": False,
                                "outside": False,
                                "attributes": [],
                            },
                        ],
                    }
                ]
            }

            api_client.jobs_api.update_annotations(gt_job.id, labeled_data_request=gt_annotations)

            api_client.tasks_api.update_annotations(
                task_id, labeled_data_request=normal_annotations
            )

            api_client.jobs_api.partial_update(
                gt_job.id,
                patched_job_write_request=models.PatchedJobWriteRequest(
                    stage="acceptance", state="completed"
                ),
            )

            report = create_quality_report(user=admin_user, task_id=task_id)

            assert report["summary"]["conflict_count"] == 0
            assert "valid_count" not in report["summary"]
            item = next(
                item
                for item in report["summary"]["requirements"]["items"]
                if item["name"] == requirement["name"]
            )
            assert item["score"] == 1.0
            assert item["score_components"] == {
                "valid_count": 2,
                "missing_count": 0,
                "extra_count": 0,
            }

    def test_project_report_aggregates_nested_task_reports(self, quality_reports, tasks, jobs):
        project_report = max(
            (r for r in quality_reports if r["target"] == "project"), key=lambda r: r["id"]
        )
        task_reports = [r for r in quality_reports if r["parent_id"] == project_report["id"]]

        tasks_with_configured_validation = [
            t
            for t in tasks
            if t["project_id"] == project_report["project_id"]
            if any(
                j
                for j in jobs
                if j["task_id"] == t["id"]
                and j["type"] == "ground_truth"
                and j["state"] == "completed"
                and j["stage"] == "acceptance"
            )
        ]
        assert len(task_reports) == len(tasks_with_configured_validation)

        summary = project_report["summary"]

        # other summary fields are simply aggregated
        for summary_field in [
            "conflict_count",
            "error_count",
            "total_frames",
            "validation_frames",
        ]:
            assert summary[summary_field] == sum(r["summary"][summary_field] for r in task_reports)


@pytest.mark.usefixtures("restore_db_per_function")
class TestPostProjectQualityReports(_PermissionTestBase):
    def _test_create_report_200(self, user: str, project_id: int):
        return create_quality_report(user=user, project_id=project_id)

    def _test_create_report_403(self, user: str, project_id: int):
        with make_api_client(user) as api_client:
            _, response = api_client.quality_api.create_report(
                quality_report_create_request=models.QualityReportCreateRequest(
                    project_id=project_id
                ),
                _parse_response=False,
                _check_status=False,
            )
            assert response.status == HTTPStatus.FORBIDDEN

        return response

    def test_can_create_project_report(self, admin_user, projects, tasks, labels):
        project = next(
            p
            for p in projects
            if p["tasks"]["count"] > 0
            and any(l for l in labels if l.get("project_id") == p["id"])
            and not any(t["validation_mode"] for t in tasks if t.get("project_id") == p["id"])
        )
        project_id = project["id"]

        # Create GT jobs for all tasks in the project
        tasks = [t for t in tasks if t.get("project_id") == project_id]
        for task in tasks:
            create_gt_job(admin_user, task["id"])

        # Create project report
        report = create_quality_report(user=admin_user, project_id=project_id)

        # Check report data
        with make_api_client(admin_user) as api_client:
            report_data = json.load(api_client.quality_api.retrieve_report_data(report["id"])[0])

        for r in [report, report_data]:
            # Verify report was created
            assert r["project_id"] == project_id
            assert r.get("task_id") is None
            assert r.get("job_id") is None
            assert r.get("parent_id") is None

        # Verify child reports were created
        with make_api_client(admin_user) as api_client:
            child_reports = get_paginated_collection(
                api_client.quality_api.list_reports_endpoint,
                parent_id=report["id"],
                target="task",
                return_json=True,
            )

        assert len(child_reports) == len(tasks)
        for child in child_reports:
            assert child["parent_id"] == report["id"]

    def test_can_create_project_report_in_empty_project(self, admin_user, projects):
        project = next(p for p in projects if p["tasks"]["count"] == 0)
        project_id = project["id"]

        report = create_quality_report(user=admin_user, project_id=project_id)

        assert report["project_id"] == project_id
        assert "total_count" not in report["summary"]
        assert report["summary"]["tasks"]["total"] == 0

    def test_can_create_project_report_when_there_are_tasks_without_validation(
        self, admin_user, projects, tasks, labels
    ):
        project = next(
            p
            for p in projects
            if p["tasks"]["count"] > 0
            and any(l for l in labels if l.get("project_id") == p["id"])
            and not any(t["validation_mode"] for t in tasks if t.get("project_id") == p["id"])
        )
        project_id = project["id"]

        create_quality_report(user=admin_user, project_id=project_id)

    def test_can_create_project_report_when_gt_job_is_not_in_acceptance_completed(self, admin_user):
        with make_api_client(admin_user) as api_client:
            project, response = api_client.projects_api.create(
                {
                    "name": "project-report-with-unfinished-gt",
                    "labels": [{"name": "car", "type": "rectangle"}],
                }
            )
            assert response.status == HTTPStatus.CREATED

        task_id, _ = create_task(
            admin_user,
            spec={
                "name": "task-with-unfinished-gt",
                "project_id": project.id,
            },
            data={
                "image_quality": 70,
                "client_files": generate_image_files(1),
            },
        )
        gt_job = create_gt_job(admin_user, task_id)

        with make_api_client(admin_user) as api_client:
            api_client.jobs_api.partial_update(
                gt_job.id,
                patched_job_write_request=models.PatchedJobWriteRequest(
                    stage="annotation", state="new"
                ),
            )

        report = create_quality_report(user=admin_user, project_id=project.id)

        with make_api_client(admin_user) as api_client:
            child_reports = get_paginated_collection(
                api_client.quality_api.list_reports_endpoint,
                parent_id=report["id"],
                target="task",
                return_json=True,
            )

        assert report["project_id"] == project.id
        assert any(child_report["task_id"] == task_id for child_report in child_reports)

    def test_can_reuse_relevant_task_reports_in_project_report(
        self, admin_user, projects, tasks, labels, quality_settings, quality_reports
    ):
        project = next(
            p
            for p in projects
            if any(r["project_id"] == p["id"] for r in quality_reports)
            if p["tasks"]["count"] >= 2
            if all(t["size"] > 0 for t in tasks if t["project_id"] == p["id"])
            if any(l for l in labels if l.get("project_id") == p["id"])
            if any(t["validation_mode"] for t in tasks if t.get("project_id") == p["id"])
            if all(
                s["inherit"]
                for s in quality_settings
                if s["task_id"]
                if tasks[s["task_id"]]["project_id"] == p["id"]
            )
        )
        project_id = project["id"]

        project_tasks = sorted(
            [t for t in tasks if t.get("project_id") == project_id], key=lambda t: t["id"]
        )

        # NOTE @grigorii: The shared fixture reports use the legacy format and must not be
        # reused in a generalized report. Create current reports to verify the reuse behavior.
        latest_task_reports = {
            task["id"]: create_quality_report(user=admin_user, task_id=task["id"])
            for task in project_tasks
        }

        # Create project report before task changes
        new_report_before_task_changes = create_quality_report(
            user=admin_user, project_id=project_id
        )

        with make_api_client(admin_user) as api_client:
            task_reports_in_new_report_before_task_changes = {
                r["id"]
                for r in get_paginated_collection(
                    api_client.quality_api.list_reports_endpoint,
                    parent_id=new_report_before_task_changes["id"],
                    target="task",
                    return_json=True,
                )
            }
            assert task_reports_in_new_report_before_task_changes == {
                r["id"] for r in latest_task_reports.values()
            }

        with make_api_client(admin_user) as api_client:
            modified_task_id = project_tasks[0]["id"]
            api_client.tasks_api.update_annotations(
                modified_task_id, labeled_data_request={"shapes": []}
            )

        # Create new project report after task changes
        new_report_after_task_changes = create_quality_report(
            user=admin_user, project_id=project_id
        )

        with make_api_client(admin_user) as api_client:
            task_reports_in_new_report_after_task_changes = {
                (r["id"], r["task_id"])
                for r in get_paginated_collection(
                    api_client.quality_api.list_reports_endpoint,
                    parent_id=new_report_after_task_changes["id"],
                    target="task",
                    return_json=True,
                )
            }
            assert {
                r for r in task_reports_in_new_report_after_task_changes if r[1] != modified_task_id
            } == {
                (r["id"], r["task_id"])
                for task_id, r in latest_task_reports.items()
                if task_id != modified_task_id
            }
            assert (
                latest_task_reports[modified_task_id]["id"],
                modified_task_id,
            ) not in task_reports_in_new_report_after_task_changes

    @pytest.mark.parametrize(*_PermissionTestBase._default_sandbox_cases)
    def test_user_create_project_report_in_sandbox(self, is_staff, allow, find_sandbox_project):
        project, user = find_sandbox_project(is_staff)

        if allow:
            self._test_create_report_200(user=user["username"], project_id=project["id"])
        else:
            self._test_create_report_403(user=user["username"], project_id=project["id"])

    @pytest.mark.parametrize(*_PermissionTestBase._default_org_cases)
    def test_user_create_project_report_in_org(self, org_role, is_staff, allow, find_org_project):
        project, user = find_org_project(is_staff, org_role)

        if allow:
            self._test_create_report_200(user=user["username"], project_id=project["id"])
        else:
            self._test_create_report_403(user=user["username"], project_id=project["id"])

    def test_cannot_create_report_with_both_task_and_project_id(self, admin_user, tasks):
        task = next(t for t in tasks if t.get("project_id") is not None)
        task_id = task["id"]
        project_id = task["project_id"]

        with pytest.raises(exceptions.ApiException) as e:
            with make_api_client(admin_user) as api_client:
                api_client.quality_api.create_report(
                    quality_report_create_request=models.QualityReportCreateRequest(
                        task_id=task_id, project_id=project_id
                    ),
                )

        assert HTTPStatus.BAD_REQUEST == e.value.status
        assert "Only 1 of the fields" in e.value.body
