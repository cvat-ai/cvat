# Copyright (C) 2022 Intel Corporation
# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import json
from copy import deepcopy
from http import HTTPStatus
from typing import Any

import pytest
from cvat_sdk import models
from cvat_sdk.api_client.api_client import ApiClient, Endpoint
from deepdiff import DeepDiff
from requests import Response

from shared.fixtures.init import container_exec_cvat
from shared.utils.config import (
    get_method,
    get_paginated_collection,
    make_api_client,
    patch_method,
    post_method,
)

from .utils import CollectionSimpleFilterTestBase, create_task

CUBOID = [1, 2, 3, 0, 0, 0.2, 4, 5, 6, 0, 0, 0, 0, 0, 0, 0]
CAMERA_VIEW = {
    "format": "3d-perspective-v1",
    "position": [10, -5, 8],
    "target": [0, 0, 1],
    "up": [0, 0, 1],
    "zoom": 1.5,
}
IMAGE_VIEW = {
    "format": "2d-image-v1",
    "center": [100.5, 200.25],
    "scale": 2.5,
    "rotation": 90,
}


@pytest.mark.usefixtures("restore_db_per_function")
@pytest.mark.infra_profile("standard")
class TestIssueReviewContext:
    @pytest.fixture
    def point_cloud_job(self, tasks, jobs):
        return next(job for job in jobs if tasks[job["task_id"]]["dimension"] == "3d")

    @pytest.fixture
    def image_job(self, tasks, jobs):
        return next(
            job
            for job in jobs
            if job["type"] == "annotation" and tasks[job["task_id"]]["dimension"] == "2d"
        )

    @pytest.fixture
    def cuboid_annotation(self, admin_user, point_cloud_job, labels):
        label = next(
            label for label in labels if label.get("task_id") == point_cloud_job["task_id"]
        )
        shape = {
            "type": "cuboid",
            "label_id": label["id"],
            "frame": point_cloud_job["start_frame"],
            "points": CUBOID,
        }
        response = patch_method(
            admin_user,
            f"jobs/{point_cloud_job['id']}/annotations",
            {"shapes": [shape]},
            action="create",
        )
        assert response.status_code == HTTPStatus.OK, response.content
        (annotation,) = response.json()["shapes"]
        return annotation

    @staticmethod
    def _create_issue(user: str, job: dict[str, Any], **overrides: Any) -> Response:
        return post_method(
            user,
            "issues",
            {
                "job": job["id"],
                "frame": job["start_frame"],
                "position": [0, 0, 1],
                "message": "Check this object",
                **overrides,
            },
        )

    @pytest.mark.parametrize("start_frame, frame", [(0, 1), (1, 0)], ids=["step", "offset"])
    def test_can_create_point_issue_on_a_task_relative_frame(self, admin_user, start_frame, frame):
        task_id, _ = create_task(
            admin_user,
            {"name": "Stepped 3D review", "labels": [{"name": "car"}]},
            {
                "server_files": ["test_canvas3d.zip"],
                "image_quality": 70,
                "use_cache": True,
                "start_frame": start_frame,
                "stop_frame": 2,
                "frame_filter": "step=2",
            },
        )
        (job,) = get_paginated_collection(admin_user, "jobs", task_id=task_id)
        assert job["stop_frame"] == frame

        response = self._create_issue(admin_user, job, frame=frame)

        assert response.status_code == HTTPStatus.CREATED, response.content
        issue = response.json()
        assert issue["position"] == [0, 0, 1]
        assert issue["frame"] == frame
        assert issue["metadata"] is None
        (comment,) = get_paginated_collection(admin_user, "comments", issue_id=issue["id"])
        assert comment["message"] == "Check this object"

    def test_cannot_create_a_3d_issue_outside_the_job(self, admin_user, point_cloud_job):
        response = self._create_issue(
            admin_user, point_cloud_job, frame=point_cloud_job["stop_frame"] + 1
        )

        assert response.status_code == HTTPStatus.BAD_REQUEST, response.content
        assert "frame" in response.json()

    def test_can_move_a_cuboid_issue_without_editing_the_annotation(
        self, admin_user, point_cloud_job, cuboid_annotation
    ):
        metadata = {"views": {"perspective": CAMERA_VIEW}}
        created = self._create_issue(
            admin_user, point_cloud_job, position=CUBOID, metadata=metadata
        )
        assert created.status_code == HTTPStatus.CREATED, created.content
        assert created.json()["position"] == CUBOID
        endpoint = f"issues/{created.json()['id']}"
        updated = [7, 8, 9, *CUBOID[3:]]

        response = patch_method(admin_user, endpoint, {"position": updated})

        assert response.status_code == HTTPStatus.OK, response.content
        assert response.json()["metadata"] == metadata
        assert response.json()["comments"]["count"] == 1
        saved = get_method(admin_user, endpoint).json()
        assert saved["position"] == updated
        assert saved["metadata"] == metadata
        annotations = get_method(admin_user, f"jobs/{point_cloud_job['id']}/annotations").json()
        assert cuboid_annotation in annotations["shapes"]

    @pytest.mark.parametrize("position", [[1, 2], [0, 0, "inf"], [*CUBOID[:6], 0, *CUBOID[7:]]])
    def test_cannot_save_invalid_3d_positions(self, admin_user, point_cloud_job, position):
        response = self._create_issue(admin_user, point_cloud_job, position=position)

        assert response.status_code == HTTPStatus.BAD_REQUEST, response.content
        assert "position" in response.json()

    def test_can_save_and_update_camera_views_without_changing_geometry(
        self, admin_user, point_cloud_job
    ):
        metadata = {
            "views": {
                "perspective": CAMERA_VIEW,
                "alternate": {**CAMERA_VIEW, "position": [5, -10, 8]},
            }
        }
        created = self._create_issue(admin_user, point_cloud_job, position=CUBOID)
        assert created.status_code == HTTPStatus.CREATED, created.content
        assert created.json()["metadata"] is None
        endpoint = f"issues/{created.json()['id']}"
        updated_view = {**CAMERA_VIEW, "zoom": 2}

        initial = patch_method(admin_user, endpoint, {"metadata": metadata})
        updated = patch_method(
            admin_user, endpoint, {"metadata": {"views": {"perspective": updated_view}}}
        )

        assert initial.status_code == HTTPStatus.OK, initial.content
        assert initial.json()["metadata"] == metadata
        assert updated.status_code == HTTPStatus.OK, updated.content
        saved = get_method(admin_user, endpoint).json()
        assert saved["position"] == CUBOID
        assert saved["metadata"] == {"views": {**metadata["views"], "perspective": updated_view}}

    def test_cannot_save_an_image_view_on_a_3d_issue(self, admin_user, point_cloud_job):
        issue = self._create_issue(admin_user, point_cloud_job)
        assert issue.status_code == HTTPStatus.CREATED, issue.content

        response = patch_method(
            admin_user,
            f"issues/{issue.json()['id']}",
            {"metadata": {"views": {"image": IMAGE_VIEW}}},
        )

        assert response.status_code == HTTPStatus.BAD_REQUEST, response.content
        assert "format" in response.json()["metadata"]["views"]["image"]

    @pytest.mark.timeout(45)
    @pytest.mark.parametrize(
        "first_update",
        [
            pytest.param({"position": [7, 8, 9, *CUBOID[3:]]}, id="geometry-and-view"),
            pytest.param(
                {"metadata": {"views": {"perspective": {**CAMERA_VIEW, "zoom": 2}}}},
                id="different-views",
            ),
        ],
    )
    def test_preserves_concurrent_3d_issue_updates(
        self, request, admin_user, point_cloud_job, first_update
    ):
        original_views = {"overview": CAMERA_VIEW}
        created = self._create_issue(
            admin_user, point_cloud_job, position=CUBOID, metadata={"views": original_views}
        )
        assert created.status_code == HTTPStatus.CREATED, created.content
        issue_id = created.json()["id"]
        alternate_view = {**CAMERA_VIEW, "zoom": 3}
        updates = [first_update, {"metadata": {"views": {"alternate": alternate_view}}}]

        # Synchronize the requests in the server process, using its PostgreSQL database.
        output = container_exec_cvat(
            request,
            [
                "./manage.py",
                "shell",
                "--verbosity",
                "0",
                "-c",
                "from cvat.apps.engine.tests.test_issue_review_context import patch_issue_concurrently\n"
                f"print(patch_issue_concurrently({issue_id}, {admin_user!r}, {updates!r}))",
            ],
        )

        assert json.loads(output.strip().splitlines()[-1]) == [HTTPStatus.OK, HTTPStatus.OK]
        saved = get_method(admin_user, f"issues/{issue_id}")
        assert saved.status_code == HTTPStatus.OK, saved.content
        assert saved.json()["position"] == first_update.get("position", CUBOID)
        assert saved.json()["metadata"]["views"] == {
            **original_views,
            **first_update.get("metadata", {}).get("views", {}),
            "alternate": alternate_view,
        }

    @pytest.mark.parametrize(
        "changes",
        [
            {"format": "unknown-format"},
            {"format": []},
            {"position": [1, 2]},
            {"position": CAMERA_VIEW["target"]},
            {"up": [0, 0, 0]},
            {"zoom": 0},
            {"zoom": "inf"},
        ],
    )
    def test_cannot_save_invalid_camera_views(self, admin_user, point_cloud_job, changes):
        views = {"perspective": CAMERA_VIEW, "alternate": {**CAMERA_VIEW, **changes}}

        response = self._create_issue(admin_user, point_cloud_job, metadata={"views": views})

        assert response.status_code == HTTPStatus.BAD_REQUEST, response.content
        assert "alternate" in response.json()["metadata"]["views"]

    def test_can_set_a_2d_view_only_at_creation(self, admin_user, image_job):
        metadata = {"views": {"image": IMAGE_VIEW}}
        created = self._create_issue(
            admin_user, image_job, position=[0, 0, 1, 1], metadata=metadata
        )
        assert created.status_code == HTTPStatus.CREATED, created.content
        assert created.json()["metadata"] == metadata
        endpoint = f"issues/{created.json()['id']}"

        updated = patch_method(
            admin_user, endpoint, {"metadata": {"views": {"image": {**IMAGE_VIEW, "scale": 3}}}}
        )
        resolved = patch_method(admin_user, endpoint, {"resolved": True})

        assert updated.status_code == HTTPStatus.BAD_REQUEST, updated.content
        assert "metadata" in updated.json()
        assert resolved.status_code == HTTPStatus.OK, resolved.content
        assert resolved.json()["resolved"]
        assert get_method(admin_user, endpoint).json()["metadata"] == metadata

    @pytest.mark.parametrize(
        "changes",
        [{"center": [1]}, {"center": [1, "inf"]}, {"scale": 0}, {"scale": "inf"}, {"rotation": 45}],
    )
    def test_cannot_save_invalid_2d_views(self, admin_user, image_job, changes):
        response = self._create_issue(
            admin_user,
            image_job,
            position=[0, 0, 1, 1],
            metadata={"views": {"image": {**IMAGE_VIEW, **changes}}},
        )

        assert response.status_code == HTTPStatus.BAD_REQUEST, response.content
        assert next(iter(changes)) in response.json()["metadata"]["views"]["image"]

    def test_cannot_save_a_2d_view_outside_the_job(self, admin_user, image_job):
        response = self._create_issue(
            admin_user,
            image_job,
            frame=image_job["stop_frame"] + 1,
            position=[0, 0, 1, 1],
            metadata={"views": {"image": IMAGE_VIEW}},
        )

        assert response.status_code == HTTPStatus.BAD_REQUEST, response.content
        assert "frame" in response.json()

    @pytest.mark.parametrize(
        "job_fixture, position, view, incompatible",
        [
            ("image_job", [0, 0, 1, 1], IMAGE_VIEW, CAMERA_VIEW),
            ("point_cloud_job", [0, 0, 1], CAMERA_VIEW, IMAGE_VIEW),
        ],
    )
    def test_view_format_must_match_job_dimension(
        self, admin_user, request, job_fixture, position, view, incompatible
    ):
        response = self._create_issue(
            admin_user,
            request.getfixturevalue(job_fixture),
            position=position,
            metadata={"views": {"primary": view, "other": incompatible}},
        )

        assert response.status_code == HTTPStatus.BAD_REQUEST, response.content
        assert "format" in response.json()["metadata"]["views"]["other"]

    def test_annotation_edits_and_deletion_preserve_the_issue(
        self, admin_user, point_cloud_job, cuboid_annotation
    ):
        created = self._create_issue(admin_user, point_cloud_job, position=CUBOID)
        assert created.status_code == HTTPStatus.CREATED, created.content
        issue_endpoint = f"issues/{created.json()['id']}"
        annotations_endpoint = f"jobs/{point_cloud_job['id']}/annotations"
        moved = {**cuboid_annotation, "points": [2, 3, 4, *CUBOID[3:]]}

        updated = patch_method(
            admin_user, annotations_endpoint, {"shapes": [moved]}, action="update"
        )

        assert updated.status_code == HTTPStatus.OK, updated.content
        assert updated.json()["shapes"][0]["id"] == moved["id"]
        assert updated.json()["shapes"][0]["points"] == moved["points"]
        assert get_method(admin_user, issue_endpoint).json()["position"] == CUBOID

        deleted = patch_method(
            admin_user, annotations_endpoint, {"shapes": [moved]}, action="delete"
        )
        resolved = patch_method(admin_user, issue_endpoint, {"resolved": True})

        assert deleted.status_code == HTTPStatus.OK, deleted.content
        assert all(
            shape["id"] != moved["id"]
            for shape in get_method(admin_user, annotations_endpoint).json()["shapes"]
        )
        assert resolved.status_code == HTTPStatus.OK, resolved.content
        assert resolved.json()["position"] == CUBOID
        assert resolved.json()["resolved"]


@pytest.mark.usefixtures("restore_db_per_function")
class TestPostIssues:
    def _test_check_response(self, user, data, is_allow, **kwargs):
        with make_api_client(user) as client:
            _, response = client.issues_api.create(
                models.IssueWriteRequest(**data),
                **kwargs,
                _parse_response=False,
                _check_status=False,
            )

        if is_allow:
            assert response.status == HTTPStatus.CREATED
            response_json = json.loads(response.data)
            assert user == response_json["owner"]["username"]

            with make_api_client(user) as client:
                comments, _ = client.comments_api.list(issue_id=response_json["id"])
            assert data["message"] == comments.results[0].message

            assert (
                DeepDiff(
                    {"metadata": None, **data},
                    response_json,
                    exclude_regex_paths=r"root\['created_date|updated_date|comments|id|owner|message'\]",
                )
                == {}
            )
        else:
            assert response.status == HTTPStatus.FORBIDDEN

    @pytest.mark.parametrize("org", [""])
    @pytest.mark.parametrize(
        "privilege, job_staff, is_allow",
        [
            ("admin", True, True),
            ("admin", False, True),
            ("worker", True, True),
            ("worker", False, False),
            ("user", True, True),
            ("user", False, False),
        ],
    )
    def test_user_create_issue(
        self, org, privilege, job_staff, is_allow, find_job_staff_user, find_users, jobs_by_org
    ):
        users = find_users(privilege=privilege)
        jobs = jobs_by_org[org]
        username, jid = find_job_staff_user(jobs, users, job_staff)
        (job,) = filter(lambda job: job["id"] == jid, jobs)

        data = {
            "assignee": None,
            "comments": [],
            "job": jid,
            "frame": job["start_frame"],
            "position": [
                0.0,
                0.0,
                1.0,
                1.0,
            ],
            "resolved": False,
            "message": "lorem ipsum",
        }

        self._test_check_response(username, data, is_allow)

    @pytest.mark.parametrize("org", [2])
    @pytest.mark.parametrize(
        "role, job_staff, is_allow",
        [
            ("maintainer", False, True),
            ("owner", False, True),
            ("supervisor", False, False),
            ("worker", False, False),
            ("maintainer", True, True),
            ("owner", True, True),
            ("supervisor", True, True),
            ("worker", True, True),
        ],
    )
    def test_member_create_issue(
        self, org, role, job_staff, is_allow, find_job_staff_user, find_users, jobs_by_org, jobs
    ):
        users = find_users(role=role, org=org)
        username, jid = find_job_staff_user(jobs_by_org[org], users, job_staff)
        job = jobs[jid]

        data = {
            "assignee": None,
            "comments": [],
            "job": jid,
            "frame": job["start_frame"],
            "position": [
                0.0,
                0.0,
                1.0,
                1.0,
            ],
            "resolved": False,
            "message": "lorem ipsum",
        }

        self._test_check_response(username, data, is_allow, org_id=org)


@pytest.mark.usefixtures("restore_db_per_function")
class TestPatchIssues:
    def _test_check_response(self, user, issue_id, data, is_allow, **kwargs):
        request_data, expected_response_data = data
        with make_api_client(user) as client:
            _, response = client.issues_api.partial_update(
                issue_id,
                patched_issue_write_request=models.PatchedIssueWriteRequest(**request_data),
                **kwargs,
                _parse_response=False,
                _check_status=False,
            )

        if is_allow:
            assert response.status == HTTPStatus.OK
            assert (
                DeepDiff(
                    expected_response_data,
                    json.loads(response.data),
                    exclude_regex_paths=r"root\['created_date|updated_date|comments|id|owner'\]",
                )
                == {}
            )
        else:
            assert response.status == HTTPStatus.FORBIDDEN

    @pytest.fixture(scope="class")
    def request_and_response_data(self, issues, users):
        def get_data(issue_id, *, username: str = None):
            response_data = deepcopy(issues[issue_id])
            response_data["resolved"] = not response_data["resolved"]
            request_data = {"resolved": response_data["resolved"], "assignee": None}
            response_data["assignee"] = None

            if username:
                assignee = next(u for u in users if u["username"] == username)
                request_data["assignee"] = assignee["id"]
                response_data["assignee"] = {
                    k: assignee[k] for k in ["id", "username", "url", "first_name", "last_name"]
                }
            return request_data, response_data

        return get_data

    @pytest.mark.parametrize("org", [""])
    @pytest.mark.parametrize(
        "privilege, issue_staff, issue_admin, is_allow",
        [
            ("admin", True, None, True),
            ("admin", False, None, True),
            ("user", True, None, True),
            ("user", False, None, False),
            ("worker", False, True, True),
            ("worker", True, False, True),
            ("worker", False, False, False),
        ],
    )
    def test_user_update_issue(
        self,
        org,
        privilege,
        issue_staff,
        issue_admin,
        is_allow,
        find_issue_staff_user,
        find_users,
        issues_by_org,
        request_and_response_data,
    ):
        users = find_users(privilege=privilege)
        issues = issues_by_org[org]
        username, issue_id = find_issue_staff_user(issues, users, issue_staff, issue_admin)

        data = request_and_response_data(issue_id, username=username)
        self._test_check_response(username, issue_id, data, is_allow)

    @pytest.mark.parametrize("org", [2])
    @pytest.mark.parametrize(
        "role, issue_staff, issue_admin, is_allow",
        [
            ("maintainer", True, None, True),
            ("maintainer", False, None, True),
            ("supervisor", True, None, True),
            ("supervisor", False, None, False),
            ("owner", True, None, True),
            ("owner", False, None, True),
            ("worker", False, True, True),
            ("worker", True, False, True),
            ("worker", False, False, False),
        ],
    )
    def test_member_update_issue(
        self,
        org,
        role,
        issue_staff,
        issue_admin,
        is_allow,
        find_issue_staff_user,
        find_users,
        issues_by_org,
        request_and_response_data,
    ):
        users = find_users(role=role, org=org)
        issues = issues_by_org[org]
        username, issue_id = find_issue_staff_user(issues, users, issue_staff, issue_admin)

        data = request_and_response_data(issue_id, username=username)
        self._test_check_response(username, issue_id, data, is_allow)


@pytest.mark.usefixtures("restore_db_per_function")
class TestDeleteIssues:
    def _test_check_response(self, user, issue_id, expect_success, **kwargs):
        with make_api_client(user) as client:
            _, response = client.issues_api.destroy(
                issue_id,
                **kwargs,
                _parse_response=False,
                _check_status=False,
            )

        if expect_success:
            assert response.status == HTTPStatus.NO_CONTENT

            _, response = client.issues_api.retrieve(
                issue_id, _parse_response=False, _check_status=False
            )
            assert response.status == HTTPStatus.NOT_FOUND
        else:
            assert response.status == HTTPStatus.FORBIDDEN

    @pytest.mark.parametrize("org", [""])
    @pytest.mark.parametrize(
        "privilege, issue_staff, issue_admin, expect_success",
        [
            ("admin", True, None, True),
            ("admin", False, None, True),
            ("user", True, None, True),
            ("user", False, None, False),
            ("worker", False, True, True),
            ("worker", True, False, False),
            ("worker", False, False, False),
        ],
    )
    def test_user_delete_issue(
        self,
        org,
        privilege,
        issue_staff,
        issue_admin,
        expect_success,
        find_issue_staff_user,
        find_users,
        issues_by_org,
    ):
        users = find_users(privilege=privilege)
        issues = issues_by_org[org]
        username, issue_id = find_issue_staff_user(issues, users, issue_staff, issue_admin)

        self._test_check_response(username, issue_id, expect_success)

    @pytest.mark.parametrize("org", [2])
    @pytest.mark.parametrize(
        "role, issue_staff, issue_admin, expect_success",
        [
            ("maintainer", True, None, True),
            ("maintainer", False, None, True),
            ("supervisor", True, None, True),
            ("supervisor", False, None, False),
            ("owner", True, None, True),
            ("owner", False, None, True),
            ("worker", False, True, True),
            ("worker", True, False, False),
            ("worker", False, False, False),
        ],
    )
    def test_org_member_delete_issue(
        self,
        org,
        role,
        issue_staff,
        issue_admin,
        expect_success,
        find_issue_staff_user,
        find_users,
        issues_by_org,
    ):
        users = find_users(role=role, org=org)
        issues = issues_by_org[org]
        username, issue_id = find_issue_staff_user(issues, users, issue_staff, issue_admin)

        self._test_check_response(username, issue_id, expect_success)


class TestIssuesListFilters(CollectionSimpleFilterTestBase):
    field_lookups = {
        "owner": ["owner", "username"],
        "assignee": ["assignee", "username"],
        "job_id": ["job"],
        "frame_id": ["frame"],
    }

    @pytest.fixture(autouse=True)
    def setup(self, restore_db_per_class, admin_user, issues):
        self.user = admin_user
        self.samples = issues

    def _get_endpoint(self, api_client: ApiClient) -> Endpoint:
        return api_client.issues_api.list_endpoint

    @pytest.mark.parametrize(
        "field",
        ("owner", "assignee", "job_id", "resolved", "frame_id"),
    )
    def test_can_use_simple_filter_for_object_list(self, field):
        return super()._test_can_use_simple_filter_for_object_list(field)


class TestCommentsListFilters(CollectionSimpleFilterTestBase):
    field_lookups = {
        "owner": ["owner", "username"],
        "issue_id": ["issue"],
    }

    @pytest.fixture(autouse=True)
    def setup(self, restore_db_per_class, admin_user, comments, issues):
        self.user = admin_user
        self.samples = comments
        self.sample_issues = issues

    def _get_endpoint(self, api_client: ApiClient) -> Endpoint:
        return api_client.comments_api.list_endpoint

    def _get_field_samples(self, field: str) -> tuple[Any, list[dict[str, Any]]]:
        if field == "job_id":
            issue_id, issue_comments = super()._get_field_samples("issue_id")
            issue = next(s for s in self.sample_issues if s["id"] == issue_id)
            return issue["job"], issue_comments
        elif field == "frame_id":
            frame_id = self._find_valid_field_value(self.sample_issues, ["frame"])
            issues = [s["id"] for s in self.sample_issues if s["frame"] == frame_id]
            comments = [
                s for s in self.samples if self._get_field(s, self._map_field("issue_id")) in issues
            ]
            return frame_id, comments
        else:
            return super()._get_field_samples(field)

    @pytest.mark.parametrize(
        "field",
        ("owner", "issue_id", "job_id", "frame_id"),
    )
    def test_can_use_simple_filter_for_object_list(self, field):
        return super()._test_can_use_simple_filter_for_object_list(field)


@pytest.mark.usefixtures("restore_db_per_class")
class TestListIssues:
    def _test_can_see_issues(self, user, data, **kwargs):
        results = get_paginated_collection(user, "issues", **kwargs)

        assert DeepDiff(data, results) == {}

    def test_admin_can_see_all_issues(self, issues):
        self._test_can_see_issues("admin2", issues.raw)

    @pytest.mark.parametrize("field_value, query_value", [(1, 1), (None, "")])
    def test_can_filter_by_org_id(self, field_value, query_value, issues, jobs):
        issues = filter(lambda i: jobs[i["job"]]["organization"] == field_value, issues)
        self._test_can_see_issues("admin2", list(issues), org_id=query_value)
