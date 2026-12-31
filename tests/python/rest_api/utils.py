# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import json
from abc import ABCMeta, abstractmethod
from collections.abc import Callable, Hashable, Iterable, Iterator, Sequence
from copy import deepcopy
from http import HTTPStatus
from io import BytesIO
from time import sleep
from typing import Any, TypeAlias, TypeVar

import requests
from cvat_sdk.api_client import apis, models
from cvat_sdk.api_client.api.jobs_api import JobsApi
from cvat_sdk.api_client.api.projects_api import ProjectsApi
from cvat_sdk.api_client.api.tasks_api import TasksApi
from cvat_sdk.api_client.api_client import ApiClient, Endpoint
from cvat_sdk.api_client.exceptions import ForbiddenException
from cvat_sdk.core.helpers import get_paginated_collection
from deepdiff import DeepDiff
from urllib3 import HTTPResponse

from shared.utils.config import (
    DEFAULT_INTERVAL,
    TEST_REQUEST_TIMEOUT,
    USER_PASS,
    make_api_client,
    post_method,
)
from shared.utils.helpers import generate_image_files, generate_point_clouds

DEFAULT_RETRIES = 50

DEFAULT_EXPORT_RETRIES = 100
DEFAULT_IMPORT_RETRIES = 100


def initialize_export(endpoint: Endpoint, *, expect_forbidden: bool = False, **kwargs) -> str:
    _, response = endpoint.call_with_http_info(**kwargs, _parse_response=False, _check_status=False)
    if expect_forbidden:
        assert (
            response.status == HTTPStatus.FORBIDDEN
        ), f"Request should be forbidden, status: {response.status}"
        raise ForbiddenException()

    assert response.status == HTTPStatus.ACCEPTED, (f"Status: {response.status}", response.data)

    # define background request ID returned in the server response
    rq_id = json.loads(response.data).get("rq_id")
    assert rq_id, "The rq_id parameter was not found in the server response"
    return rq_id


def wait_background_request(
    api_client: ApiClient,
    rq_id: str,
    *,
    max_retries: int = DEFAULT_RETRIES,
    interval: float = DEFAULT_INTERVAL,
) -> tuple[models.Request, HTTPResponse]:
    for _ in range(max_retries):
        background_request, response = api_client.requests_api.retrieve(rq_id)
        assert response.status == HTTPStatus.OK

        if background_request.status.value == "finished":
            return background_request, response
        assert (
            background_request.status.value != "failed"
        ), f"Background request failed with message: {background_request.message}"

        sleep(interval)

    assert False, (
        f"Export process was not finished within allowed time ({interval * max_retries}, sec). "
        + f"Last status was: {background_request.status.value}"
    )


def wait_and_download_v2(
    api_client: ApiClient,
    rq_id: str,
    *,
    max_retries: int = DEFAULT_EXPORT_RETRIES,
    interval: float = DEFAULT_INTERVAL,
) -> bytes:
    background_request, _ = wait_background_request(
        api_client, rq_id, max_retries=max_retries, interval=interval
    )

    # return downloaded file in case of local downloading
    assert background_request.result_url

    headers = api_client.get_common_headers()
    query_params = []
    api_client.update_params_for_auth(headers=headers, queries=query_params)
    assert not query_params  # query auth is not expected

    response = requests.get(
        background_request.result_url, headers=headers, timeout=TEST_REQUEST_TIMEOUT
    )
    assert response.status_code == HTTPStatus.OK, f"Status: {response.status_code}"
    return response.content


def export_v2(
    endpoint: Endpoint,
    *,
    max_retries: int = DEFAULT_EXPORT_RETRIES,
    interval: float = DEFAULT_INTERVAL,
    expect_forbidden: bool = False,
    wait_result: bool = True,
    download_result: bool = True,
    **kwargs,
) -> bytes | str:
    """Export datasets|annotations|backups using the second version of export API

    Args:
        endpoint (Endpoint): Export endpoint, will be called only to initialize export process
        max_retries (int, optional): Number of retries when checking process status. Defaults to 30.
        interval (float, optional): Interval in seconds between retries. Defaults to 0.1.
        expect_forbidden (bool, optional): Should export request be forbidden or not. Defaults to False.
        download_result (bool, optional): Download exported file. Defaults to True.

    Returns:
        bytes: The content of the file if downloaded locally.
        str: If `wait_result` or `download_result` were False.
    """
    # initialize background process and ensure that the first request returns 403 code if request should be forbidden
    rq_id = initialize_export(endpoint, expect_forbidden=expect_forbidden, **kwargs)

    if not wait_result:
        return rq_id

    # check status of background process
    if download_result:
        return wait_and_download_v2(
            endpoint.api_client,
            rq_id,
            max_retries=max_retries,
            interval=interval,
        )

    background_request, _ = wait_background_request(
        endpoint.api_client, rq_id, max_retries=max_retries, interval=interval
    )
    return background_request.id


def export_dataset(
    api: ProjectsApi | TasksApi | JobsApi,
    *,
    save_images: bool,
    max_retries: int = 300,
    interval: float = DEFAULT_INTERVAL,
    format: str = "CVAT for images 1.1",  # pylint: disable=redefined-builtin
    **kwargs,
) -> bytes | None:
    return export_v2(
        api.create_dataset_export_endpoint,
        max_retries=max_retries,
        interval=interval,
        save_images=save_images,
        format=format,
        **kwargs,
    )


# FUTURE-TODO: support username: optional, api_client: optional
# tODO: make func signature more userfrendly
def export_project_dataset(username: str, *args, **kwargs) -> bytes | None:
    with make_api_client(username) as api_client:
        return export_dataset(api_client.projects_api, *args, **kwargs)


def export_task_dataset(username: str, *args, **kwargs) -> bytes | None:
    with make_api_client(username) as api_client:
        return export_dataset(api_client.tasks_api, *args, **kwargs)


def export_job_dataset(username: str, *args, **kwargs) -> bytes | None:
    with make_api_client(username) as api_client:
        return export_dataset(api_client.jobs_api, *args, **kwargs)


def export_backup(
    api: ProjectsApi | TasksApi,
    *,
    max_retries: int = DEFAULT_EXPORT_RETRIES,
    interval: float = DEFAULT_INTERVAL,
    **kwargs,
) -> bytes | None:
    endpoint = api.create_backup_export_endpoint
    return export_v2(endpoint, max_retries=max_retries, interval=interval, **kwargs)


def export_project_backup(username: str, *args, **kwargs) -> bytes | None:
    with make_api_client(username) as api_client:
        return export_backup(api_client.projects_api, *args, **kwargs)


def export_task_backup(username: str, *args, **kwargs) -> bytes | None:
    with make_api_client(username) as api_client:
        return export_backup(api_client.tasks_api, *args, **kwargs)


def import_resource(
    endpoint: Endpoint,
    *,
    max_retries: int = DEFAULT_IMPORT_RETRIES,
    interval: float = DEFAULT_INTERVAL,
    expect_forbidden: bool = False,
    wait_result: bool = True,
    **kwargs,
) -> models.Request | None:
    # initialize background process and ensure that the first request returns 403 code if request should be forbidden
    _, response = endpoint.call_with_http_info(
        **kwargs,
        _parse_response=False,
        _check_status=False,
        _content_type="multipart/form-data",
    )
    if expect_forbidden:
        assert response.status == HTTPStatus.FORBIDDEN, "Request should be forbidden"
        raise ForbiddenException()

    assert response.status == HTTPStatus.ACCEPTED

    if not wait_result:
        return None

    # define background request ID returned in the server response
    rq_id = json.loads(response.data).get("rq_id")
    assert rq_id, "The rq_id parameter was not found in the server response"

    # check status of background process
    for _ in range(max_retries):
        background_request, response = endpoint.api_client.requests_api.retrieve(rq_id)
        assert response.status == HTTPStatus.OK
        if background_request.status.value in (
            models.RequestStatus.allowed_values[("value",)]["FINISHED"],
            models.RequestStatus.allowed_values[("value",)]["FAILED"],
        ):
            break
        sleep(interval)
    else:
        assert False, (
            f"Import process was not finished within allowed time ({interval * max_retries}, sec). "
            + f"Last status was: {background_request.status.value}"
        )
    return background_request


def import_backup(
    api: ProjectsApi | TasksApi,
    *,
    max_retries: int = DEFAULT_IMPORT_RETRIES,
    interval: float = DEFAULT_INTERVAL,
    **kwargs,
):
    endpoint = api.create_backup_endpoint
    return import_resource(endpoint, max_retries=max_retries, interval=interval, **kwargs)


def create_quality_report(
    *, user: str, task_id: int | None = None, project_id: int | None = None
) -> dict:
    assert task_id is not None or project_id is not None

    with make_api_client(user) as api_client:
        _, response = api_client.quality_api.create_report(
            quality_report_create_request=models.QualityReportCreateRequest(
                **({"task_id": task_id} if task_id else {}),
                **({"project_id": project_id} if project_id else {}),
            ),
            _parse_response=False,
        )
        assert response.status == HTTPStatus.ACCEPTED
        rq_id = json.loads(response.data)["rq_id"]

        background_request, _ = wait_background_request(api_client, rq_id)
        assert (
            background_request.status.value
            == models.RequestStatus.allowed_values[("value",)]["FINISHED"]
        )
        report_id = background_request.result_id

        _, response = api_client.quality_api.retrieve_report(report_id, _parse_response=False)

        return json.loads(response.data)


def create_gt_job(user: str, task_id: int, *, complete: bool = True) -> models.IJobRead:
    with make_api_client(user) as api_client:
        meta, _ = api_client.tasks_api.retrieve_data_meta(task_id)
        start_frame = meta.start_frame

        job, _ = api_client.jobs_api.create(
            models.JobWriteRequest(
                type="ground_truth",
                task_id=task_id,
                frame_selection_method="manual",
                frames=[start_frame],
            )
        )

        if complete:
            labels, _ = api_client.labels_api.list(
                **({"project_id": job.project_id} if job.project_id else {"task_id": task_id})
            )

            api_client.jobs_api.update_annotations(
                job.id,
                labeled_data_request={
                    "shapes": [
                        {
                            "frame": start_frame,
                            "label_id": labels.results[0].id,
                            "type": "rectangle",
                            "points": [1, 1, 2, 2],
                        },
                    ],
                },
            )

            api_client.jobs_api.partial_update(
                job.id,
                patched_job_write_request={
                    "stage": "acceptance",
                    "state": "completed",
                },
            )

    return job


def create_consensus_merge(
    *,
    task_id: int | None = None,
    job_id: int | None = None,
    user: str,
    raise_on_error: bool = True,
    wait_result: bool = True,
) -> HTTPResponse:
    assert task_id is not None or job_id is not None

    kwargs = {}
    if task_id is not None:
        kwargs["task_id"] = task_id
    if job_id is not None:
        kwargs["job_id"] = job_id

    with make_api_client(user) as api_client:
        _, response = api_client.consensus_api.create_merge(
            consensus_merge_create_request=models.ConsensusMergeCreateRequest(**kwargs),
            _parse_response=False,
            _check_status=raise_on_error,
        )

        if not raise_on_error and response.status != HTTPStatus.ACCEPTED:
            return response
        assert response.status == HTTPStatus.ACCEPTED

        if wait_result:
            rq_id = json.loads(response.data)["rq_id"]
            background_request, _ = wait_background_request(api_client, rq_id)
            assert (
                background_request.status.value
                == models.RequestStatus.allowed_values[("value",)]["FINISHED"]
            )

        return response


def import_project_backup(username: str, file_content: BytesIO, **kwargs):
    with make_api_client(username) as api_client:
        return import_backup(
            api_client.projects_api, project_file_request={"project_file": file_content}, **kwargs
        )


def import_task_backup(username: str, file_content: BytesIO, **kwargs):
    with make_api_client(username) as api_client:
        return import_backup(
            api_client.tasks_api, task_file_request={"task_file": file_content}, **kwargs
        )


def import_project_dataset(username: str, file_content: BytesIO, **kwargs):
    with make_api_client(username) as api_client:
        return import_resource(
            api_client.projects_api.create_dataset_endpoint,
            dataset_file_request={"dataset_file": file_content},
            **kwargs,
        )


def import_task_annotations(username: str, file_content: BytesIO, **kwargs):
    with make_api_client(username) as api_client:
        return import_resource(
            api_client.tasks_api.create_annotations_endpoint,
            annotation_file_request={"annotation_file": file_content},
            **kwargs,
        )


def import_job_annotations(username: str, file_content: BytesIO, **kwargs):
    with make_api_client(username) as api_client:
        return import_resource(
            api_client.jobs_api.create_annotations_endpoint,
            annotation_file_request={"annotation_file": file_content},
            **kwargs,
        )


FieldPath: TypeAlias = Sequence[str | Callable]


class CollectionSimpleFilterTestBase(metaclass=ABCMeta):
    # These fields need to be defined in the subclass
    user: str
    samples: list[dict[str, Any]]
    field_lookups: dict[str, FieldPath] = None
    cmp_ignore_keys: list[str] = ["updated_date"]

    @abstractmethod
    def _get_endpoint(self, api_client: ApiClient) -> Endpoint: ...

    def _retrieve_collection(self, **kwargs) -> list:
        kwargs["return_json"] = True
        with make_api_client(self.user) as api_client:
            return get_paginated_collection(self._get_endpoint(api_client), **kwargs)

    @classmethod
    def _get_field(cls, d: dict[str, Any], path: str | FieldPath) -> Any | None:
        assert path
        for key in path:
            if isinstance(d, dict):
                assert isinstance(key, str)
                d = d.get(key)
            else:
                if callable(key):
                    assert isinstance(d, str)
                    d = key(d)
                else:
                    d = None

        return d

    def _map_field(self, name: str) -> FieldPath:
        return (self.field_lookups or {}).get(name, [name])

    @classmethod
    def _find_valid_field_value(
        cls, samples: Iterator[dict[str, Any]], field_path: FieldPath
    ) -> Any:
        value = None
        for sample in samples:
            value = cls._get_field(sample, field_path)
            if value:
                break

        assert value, f"Failed to find a sample for the '{'.'.join(field_path)}' field"
        return value

    def _get_field_samples(self, field: str) -> tuple[Any, list[dict[str, Any]]]:
        field_path = self._map_field(field)
        field_value = self._find_valid_field_value(self.samples, field_path)

        gt_objects = filter(lambda p: field_value == self._get_field(p, field_path), self.samples)

        return field_value, gt_objects

    def _compare_results(self, gt_objects, received_objects):
        if self.cmp_ignore_keys:
            ignore_keys = [f"root['{k}']" for k in self.cmp_ignore_keys]
        else:
            ignore_keys = None

        diff = DeepDiff(
            list(gt_objects),
            received_objects,
            exclude_paths=ignore_keys,
            ignore_order=True,
        )

        assert diff == {}, diff

    def _test_can_use_simple_filter_for_object_list(
        self, field: str, field_values: list[Any] | None = None
    ):
        gt_objects = []
        field_path = self._map_field(field)

        if not field_values:
            value, gt_objects = self._get_field_samples(field)
            field_values = [value]

        are_gt_objects_initialized = bool(gt_objects)

        for value in field_values:
            if not are_gt_objects_initialized:
                gt_objects = [
                    sample
                    for sample in self.samples
                    if value == self._get_field(sample, field_path)
                ]
            received_items = self._retrieve_collection(**{field: value})
            self._compare_results(gt_objects, received_items)


def get_attrs(obj: Any, attributes: Sequence[str]) -> tuple[Any, ...]:
    """Returns 1 or more object attributes as a tuple"""
    return (getattr(obj, attr) for attr in attributes)


def build_exclude_paths_expr(ignore_fields: Iterator[str]) -> list[str]:
    exclude_expr_parts = []
    for key in ignore_fields:
        if "." in key:
            key_parts = key.split(".")
            expr = r"root\['{}'\]".format(key_parts[0])
            expr += "".join(r"\[.*\]\['{}'\]".format(part) for part in key_parts[1:])
        else:
            expr = r"root\['{}'\]".format(key)

        exclude_expr_parts.append(expr)

    return exclude_expr_parts


def wait_until_task_is_created(api: apis.RequestsApi, rq_id: str) -> models.Request:
    for _ in range(100):
        request_details, _ = api.retrieve(rq_id)

        if request_details.status.value in ("finished", "failed"):
            return request_details
        sleep(1)
    raise Exception("Cannot create task")


def create_task(username, spec, data, content_type="application/json", **kwargs):
    with make_api_client(username) as api_client:
        task, response_ = api_client.tasks_api.create(spec, **kwargs)
        assert response_.status == HTTPStatus.CREATED

        sent_upload_start = False

        data_kwargs = (kwargs or {}).copy()
        data_kwargs.pop("org", None)
        data_kwargs.pop("org_id", None)

        if data.get("client_files") and "json" in content_type:
            _, response = api_client.tasks_api.create_data(
                task.id,
                data_request=models.DataRequest(image_quality=data["image_quality"]),
                upload_start=True,
                _content_type=content_type,
                **data_kwargs,
            )
            assert response.status == HTTPStatus.ACCEPTED
            sent_upload_start = True

            # Can't encode binary files in json
            _, response = api_client.tasks_api.create_data(
                task.id,
                data_request=models.DataRequest(
                    client_files=data["client_files"],
                    image_quality=data["image_quality"],
                ),
                upload_multiple=True,
                _content_type="multipart/form-data",
                **data_kwargs,
            )
            assert response.status == HTTPStatus.OK

            data = data.copy()
            del data["client_files"]

        last_kwargs = {}
        if sent_upload_start:
            last_kwargs["upload_finish"] = True

        result, response = api_client.tasks_api.create_data(
            task.id,
            data_request=deepcopy(data),
            _content_type=content_type,
            **data_kwargs,
            **last_kwargs,
        )
        assert response.status == HTTPStatus.ACCEPTED

        request_details = wait_until_task_is_created(api_client.requests_api, result.rq_id)
        assert request_details.status.value == "finished", request_details.message

    return task.id, response_.headers.get("X-Request-Id")


def generate_task_files(annotation_type: str, count: int) -> list[BytesIO]:
    """Generate media for annotations of the given type: images or point clouds."""
    match annotation_type:
        case "rectangle":
            return generate_image_files(count)
        case "cuboid":
            return [generate_point_clouds(count)]
        case _:
            raise AssertionError(f"Unexpected annotation type {annotation_type}")


def create_annotation_task(
    user: str,
    annotation_type: str,
    *,
    project_id: int | None = None,
    attributes: list[dict[str, Any]] | None = None,
    validation_mode: str | None = None,
    frames_per_job_count: int = 1,
    filtered: bool = False,
    use_cache: bool = True,
) -> int:
    """
    Create a task with generated media for annotations of the given type.

    The task uses the project labels, if there is a project. Otherwise, it gets
    the "car" and "person" labels with the given attributes.
    If a validation mode is set, the task has 2 validation frames. In the "gt_pool" mode,
    each annotation job also gets frames_per_job_count honeypots.
    A filtered task includes only 4 of the uploaded frames.
    """
    spec: dict[str, Any] = {"name": f"{annotation_type} task"}
    if project_id is not None:
        spec["project_id"] = project_id
    else:
        spec["labels"] = [
            {"name": name, "type": annotation_type, "attributes": attributes or []}
            for name in ("car", "person")
        ]

    frame_count = 16 if filtered or validation_mode is not None else 4
    data: dict[str, Any] = {
        "image_quality": 100,
        "client_files": generate_task_files(annotation_type, frame_count),
    }
    if filtered:
        data.update(start_frame=8, stop_frame=14, frame_filter="step=2")
    if validation_mode is not None:
        # In an unfiltered task with 2 validation frames and 1 honeypot per job, the last job
        # fits in one chunk (2 + 1 frames), while the others need two (4 + 1 frames).
        spec["segment_size"] = 4
        data.update(
            sorting_method="random",
            use_cache=use_cache,
            chunk_size=3,
            validation_params={
                "mode": validation_mode,
                "frame_selection_method": "random_uniform",
                "frame_count": 2,
                "random_seed": 42,
            },
        )
        if validation_mode == "gt_pool":
            data["validation_params"]["frames_per_job_count"] = frames_per_job_count

    task_id, _ = create_task(user, spec, data)
    return task_id


def make_shape(
    annotation_type: str,
    label_id: int,
    *,
    x: float = 0,
    frame: int = 0,
    angles: tuple[float, float, float] = (0, 0, 0),
    size: tuple[float, float, float] = (2, 2, 2),
    **fields: Any,
) -> dict[str, Any]:
    if annotation_type == "cuboid":
        points = [x, 0, 0, *angles, *size, *([0] * 7)]
    else:
        assert annotation_type == "rectangle"
        points = [x, 0, x + size[0], size[1]]
    return {
        "type": annotation_type,
        "frame": frame,
        "label_id": label_id,
        "points": points,
        "occluded": False,
        "outside": False,
        "attributes": [],
        "source": "manual",
        **fields,
    }


def compare_annotations(
    a: dict,
    b: dict,
    *,
    ignore_spec_ids: bool = False,
    ignore_source: bool = False,
    ignore_score: bool = False,
) -> dict:
    def _exclude_cb(obj, path: str):
        # ignore track elements which do not have shapes
        split_path = path.rsplit("['elements']", maxsplit=1)
        if len(split_path) == 2:
            if split_path[1].count("[") == 1 and not obj["shapes"]:
                return True

        return path.endswith("['elements']") and not obj

    excluded_paths = [
        r"root\['version|updated_date'\]",
        r"root(\['\w+'\]\[\d+\])+\['id'\]",
    ]

    if ignore_score:
        excluded_paths += [
            r"root(\['\w+'\]\[\d+\])+\['score'\]",
        ]

    if ignore_source:
        excluded_paths += [
            r"root(\['\w+'\]\[\d+\])+\['source'\]",
        ]

    if ignore_spec_ids:
        excluded_paths += [
            r"root(\['\w+'\]\[\d+\])+\['label_id'\]",
            r"root(\['\w+'\]\[\d+\])+\['attributes'\]\[\d+\]\['spec_id'\]",
        ]

    return DeepDiff(
        a,
        b,
        ignore_order=True,
        significant_digits=2,  # annotations are stored with 2 decimal digit precision
        exclude_obj_callback=_exclude_cb,
        exclude_regex_paths=excluded_paths,
    )


DATUMARO_FORMAT_FOR_DIMENSION = {
    "2d": "Datumaro 1.0",
    "3d": "Datumaro 3D 1.0",
}


def calc_end_frame(start_frame: int, stop_frame: int, frame_step: int) -> int:
    return stop_frame - ((stop_frame - start_frame) % frame_step) + frame_step


_T = TypeVar("_T")
_T2 = TypeVar("_T2")


def unique(
    it: Iterator[_T] | Iterable[_T], *, key: Callable[[_T], Hashable] = None
) -> Iterable[_T]:
    return {key(v): v for v in it}.values()


def register_new_user(username: str) -> dict[str, Any]:
    response = post_method(
        "admin1",
        "auth/register",
        data={
            "username": username,
            "password1": USER_PASS,
            "password2": USER_PASS,
            "email": f"{username}@email.com",
        },
    )

    assert response.status_code == HTTPStatus.CREATED
    return response.json()


def invite_user_to_org(
    user_email: str,
    org_id: int,
    role: str,
):
    with make_api_client("admin1") as api_client:
        invitation, _ = api_client.invitations_api.create(
            models.InvitationWriteRequest(
                role=role,
                email=user_email,
            ),
            org_id=org_id,
        )
        return invitation


def get_cloud_storage_content(
    username: str,
    cloud_storage_id: int,
    *,
    manifest: str | None = None,
    prefix: str | None = None,
) -> list[str]:
    kwargs = {}

    if manifest is not None:
        kwargs["manifest_path"] = manifest

    if prefix is not None:
        kwargs["prefix"] = prefix

    prefix = (prefix or "").rstrip("/") + "/"

    with make_api_client(username) as api_client:
        data, _ = api_client.cloudstorages_api.retrieve_content_v2(cloud_storage_id, **kwargs)
        return [
            f"{prefix}{f['name']}{'/' if str(f['type']) == 'DIR' else ''}" for f in data["content"]
        ]


def export_events(
    api_client: ApiClient,
    *,
    api_version: int,
    max_retries: int = 100,
    interval: float = 0.1,
    **kwargs,
) -> bytes | None:
    if api_version == 1:
        endpoint = api_client.events_api.list_endpoint
        query_id = ""
        for _ in range(max_retries):
            _, response = endpoint.call_with_http_info(
                **kwargs, query_id=query_id, _parse_response=False
            )
            if response.status == HTTPStatus.CREATED:
                break
            assert response.status == HTTPStatus.ACCEPTED
            if not query_id:
                response_json = json.loads(response.data)
                query_id = response_json["query_id"]
            sleep(interval)

        assert response.status == HTTPStatus.CREATED

        _, response = endpoint.call_with_http_info(
            **kwargs, query_id=query_id, action="download", _parse_response=False
        )
        assert response.status == HTTPStatus.OK

        return response.data

    assert api_version == 2

    request_id, response = api_client.events_api.create_export(**kwargs, _check_status=False)
    assert response.status == HTTPStatus.ACCEPTED

    if "location" in kwargs and "cloud_storage_id" in kwargs:
        background_request, response = wait_background_request(
            api_client, rq_id=request_id.rq_id, max_retries=max_retries, interval=interval
        )
        assert background_request.result_url is None
        return None

    return wait_and_download_v2(
        api_client, rq_id=request_id.rq_id, max_retries=max_retries, interval=interval
    )


def iter_exclude(
    it: Iterable[_T], excludes: Iterable[_T2], *, key: Callable[[_T], _T2] | None = None
) -> Iterable[_T]:
    excludes = set(excludes)

    if not key:
        key = lambda v: v

    return (v for v in it if key(v) not in excludes)
