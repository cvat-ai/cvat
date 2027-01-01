# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from types import SimpleNamespace
from typing import Any

from cvat_sdk.core.proxies.annotations import AnnotationCrudMixin


class _FakeAnnotation:
    def __init__(self, **data: Any) -> None:
        self.id = data["id"]
        self._data = data

    def to_dict(self) -> dict[str, Any]:
        return dict(self._data)


class _FakeApi:
    def __init__(self, annotations: SimpleNamespace) -> None:
        self._annotations = annotations
        self.partial_update_kwargs: dict[str, Any] | None = None

    def retrieve_annotations(self, entity_id: int) -> tuple[SimpleNamespace, None]:
        assert entity_id == 1
        return self._annotations, None

    def partial_update_annotations(self, **kwargs: Any) -> None:
        self.partial_update_kwargs = kwargs


class _Entity(AnnotationCrudMixin):
    _model_id_field = "id"

    def __init__(self, api: _FakeApi) -> None:
        self.api = api
        self.id = 1


def _remove(ids: list[int], annotations: SimpleNamespace) -> Any:
    api = _FakeApi(annotations)
    _Entity(api).remove_annotations(ids=ids)

    assert api.partial_update_kwargs is not None
    assert api.partial_update_kwargs["action"] == "delete"
    assert api.partial_update_kwargs["id"] == 1
    return api.partial_update_kwargs["patched_labeled_data_request"]


def test_remove_annotations_includes_intervals() -> None:
    annotations = SimpleNamespace(
        tags=[],
        tracks=[],
        shapes=[],
        intervals=[
            _FakeAnnotation(id=10, label_id=1, start=0, stop=10),
            _FakeAnnotation(id=11, label_id=1, start=10, stop=20),
        ],
    )

    request = _remove([10], annotations)

    assert [interval.id for interval in request.intervals] == [10]
    assert request.tags == []
    assert request.tracks == []
    assert request.shapes == []


def test_remove_annotations_includes_intervals_with_other_annotation_types() -> None:
    annotations = SimpleNamespace(
        tags=[_FakeAnnotation(id=1, frame=0, label_id=1)],
        tracks=[_FakeAnnotation(id=2, frame=0, label_id=1, shapes=[])],
        shapes=[_FakeAnnotation(id=3, frame=0, label_id=1, type="rectangle", points=[1, 1, 2, 2])],
        intervals=[
            _FakeAnnotation(id=4, label_id=1, start=0, stop=10),
            _FakeAnnotation(id=5, label_id=1, start=10, stop=20),
        ],
    )

    request = _remove([1, 2, 3, 4], annotations)

    assert [tag.id for tag in request.tags] == [1]
    assert [track.id for track in request.tracks] == [2]
    assert [shape.id for shape in request.shapes] == [3]
    assert [interval.id for interval in request.intervals] == [4]
