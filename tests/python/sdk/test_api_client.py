# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT


import enum
import json
from types import SimpleNamespace

import pytest
from cvat_sdk.api_client import ApiClient, Configuration, exceptions, models
from cvat_sdk.api_client.api.tasks_api import TasksApi
from cvat_sdk.api_client.model_utils import to_json

from shared.utils.config import BASE_URL, make_api_client


def test_can_make_custom_request_with_call_api_method(admin_user):
    with make_api_client(admin_user) as api_client:
        _, response = api_client.call_api("/api/users/self", method="GET", _parse_response=False)

        assert json.loads(response.data)["username"] == admin_user


def test_can_make_custom_request_with_request_method(admin_user):
    with make_api_client(admin_user) as api_client:
        headers = api_client.get_common_headers()
        query_params = []
        api_client.update_params_for_auth(headers=headers, queries=query_params)
        assert not query_params

        response = api_client.request(
            "GET", BASE_URL + "/api/users/self", headers=headers, _parse_response=False
        )

        assert json.loads(response.data)["username"] == admin_user


def test_call_api_request_headers_override_defaults_and_skip_none(monkeypatch):
    api_client = ApiClient(Configuration(host=BASE_URL))
    api_client.set_default_header("X-Organization", "default-org")
    api_client.set_default_header("X-Remove-Me", "default-value")

    captured_headers = {}

    def fake_request(method, url, query_params=None, headers=None, **kwargs):
        captured_headers.update(headers)
        return SimpleNamespace(data=b"{}", status=200, msg="OK", headers={})

    monkeypatch.setattr(api_client, "request", fake_request)

    _, response = api_client.call_api(
        "/api/server/about",
        method="GET",
        header_params={
            "X-Organization": "request-org",
            "X-Remove-Me": None,
        },
        _parse_response=False,
    )

    assert response.status == 200
    assert captured_headers["X-Organization"] == "request-org"
    assert "X-Remove-Me" not in captured_headers


def test_endpoint_header_params_with_none_are_omitted(monkeypatch):
    api_client = ApiClient(Configuration(host=BASE_URL))
    api_client.set_default_header("X-Organization", "default-org")

    captured_request = {}

    def fake_request(method, url, query_params=None, headers=None, **kwargs):
        captured_request.update(
            method=method,
            url=url,
            query_params=query_params,
            headers=headers,
        )
        return SimpleNamespace(
            data=b'{"count":0,"next":null,"previous":null,"results":[]}',
            status=200,
            msg="OK",
            headers={},
        )

    monkeypatch.setattr(api_client, "request", fake_request)

    _, response = TasksApi(api_client).list_endpoint.call_with_http_info(
        org_id=123,
        x_organization=None,
        _parse_response=False,
    )

    assert response.status == 200
    assert "X-Organization" not in captured_request["headers"]
    assert dict(captured_request["query_params"]) == {"org_id": 123}


def test_string_enums_provide_values_as_members():
    assert issubclass(models.ShapeType, enum.Enum)
    assert models.ShapeType.RECTANGLE.value == "rectangle"
    assert models.ShapeType("rectangle") is models.ShapeType.RECTANGLE
    assert [status.value for status in models.OperationStatus] == [
        "new",
        "in progress",
        "completed",
        "rejected",
    ]


def test_string_enum_members_can_be_used_as_strings():
    member = models.ShapeType.RECTANGLE

    assert isinstance(member, str)
    assert member == "rectangle"
    assert {"rectangle": 1}[member] == 1
    assert f"{member}" == "rectangle"
    assert json.dumps([member]) == '["rectangle"]'


@pytest.mark.parametrize(
    "member, value",
    [
        (models.OperationStatus.IN_PROGRESS, "in progress"),
        (models.EventsEnum.CREATE_TASK, "create:task"),
        (models.Issue3DViewFormatEnum.VALUE_3D_PERSPECTIVE_V1, "3d-perspective-v1"),
    ],
)
def test_string_enum_member_names_are_valid_python_names(member: enum.StrEnum, value: str):
    assert member.value == value


@pytest.mark.parametrize("value", ["circle", 5, None, ["rectangle"]])
def test_string_enums_reject_invalid_values(value: str | int | list[str] | None):
    with pytest.raises(exceptions.ApiValueError, match="Invalid value for ShapeType"):
        models.ShapeType(value)


def test_string_enum_type_errors_include_field_path():
    with pytest.raises(exceptions.ApiTypeError) as capture:
        models.LabeledShapeRequest(type=5, frame=0, label_id=1, points=[0.0, 0.0, 5.0, 5.0])

    assert capture.value.path_to_item == ["type", "value"]


def test_string_enum_fields_reject_none():
    with pytest.raises(exceptions.ApiTypeError):
        models.LabeledShapeRequest(type=None, frame=0, label_id=1, points=[0.0, 0.0, 5.0, 5.0])


def test_can_convert_string_enums_with_to_str():
    with pytest.warns(DeprecationWarning, match="use the 'value' attribute"):
        value = models.RequestStatus.FINISHED.to_str()

    assert value == "finished"


def test_can_get_string_enum_members_by_original_names():
    assert models.EventsEnum["CREATE:TASK"] is models.EventsEnum.CREATE_TASK


def test_string_enums_provide_allowed_values_with_original_names():
    allowed_values = models.EventsEnum.allowed_values[("value",)]

    assert allowed_values["CREATE:TASK"] == models.EventsEnum.CREATE_TASK


@pytest.mark.parametrize(
    "shape_type", [models.ShapeType.RECTANGLE, "rectangle"], ids=["member", "string"]
)
def test_can_use_string_enums_in_requests(shape_type: str):
    shape = models.LabeledShapeRequest(
        type=shape_type, frame=0, label_id=1, points=[0.0, 0.0, 5.0, 5.0]
    )

    assert shape.type is models.ShapeType.RECTANGLE
    assert shape.to_dict()["type"] == "rectangle"
    assert not isinstance(shape.to_dict()["type"], enum.Enum)
    assert to_json(shape)["type"] == "rectangle"


@pytest.mark.parametrize(
    "new_type", [models.ShapeType.ELLIPSE, "ellipse"], ids=["member", "string"]
)
def test_can_assign_new_values_to_string_enum_fields(new_type: str):
    shape = models.LabeledShapeRequest(
        type="rectangle", frame=0, label_id=1, points=[0.0, 0.0, 5.0, 5.0]
    )

    shape.type = new_type

    assert shape.type is models.ShapeType.ELLIPSE
    assert to_json(shape)["type"] == "ellipse"


@pytest.mark.parametrize(
    "value, expected",
    [
        ("points", models.AnnotationTypeEnum.POINTS),
        ("", models.BlankEnum.EMPTY),
        (None, None),
    ],
    ids=["value", "blank", "null"],
)
def test_can_use_optional_string_enums_in_requests(
    value: str | None, expected: enum.StrEnum | None
):
    requirement = models.PatchedQualityRequirementRequest(annotation_type=value)

    assert requirement.annotation_type is expected
    assert to_json(requirement) == {"annotation_type": value}


def test_can_parse_string_enums_from_responses(monkeypatch: pytest.MonkeyPatch):
    api_client = ApiClient(Configuration(host=BASE_URL))
    annotations = {
        "version": 1,
        "tags": [],
        "tracks": [],
        "shapes": [{"type": "rectangle", "frame": 0, "label_id": 1, "points": [0, 0, 5, 5]}],
    }
    response = SimpleNamespace(
        data=json.dumps(annotations).encode(),
        status=200,
        msg="OK",
        headers={"Content-Type": "application/json"},
    )
    monkeypatch.setattr(api_client, "request", lambda *args, **kwargs: response)

    parsed_annotations, _ = api_client.jobs_api.retrieve_annotations(1)

    assert parsed_annotations.shapes[0].type is models.ShapeType.RECTANGLE
