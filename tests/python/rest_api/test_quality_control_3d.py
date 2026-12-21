# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import json
from http import HTTPStatus
from typing import Any

import pytest

from .test_quality_requirements import _ShapeQualityTask, _ShapeQualityTestBase


class TestCuboidQuality(_ShapeQualityTestBase):
    @pytest.fixture
    def annotation_type(self) -> str:
        return "cuboid"

    def test_cuboid_iou_threshold_is_inclusive(
        self, admin_user: str, shape_task: _ShapeQualityTask
    ) -> None:
        # https://github.com/cvat-ai/cvat/pull/11557
        task = shape_task
        car = task.labels["car"].id
        outer = task.shape(car, size=(10, 2, 1))
        inner = task.shape(car, size=(4, 2, 1))
        angles = (0.31, -0.47, 0.83)
        cases = [
            # Containment gives an exact volume ratio, even after a common rotation.
            ([outer], [inner], 0.4, 1, 0),
            ([outer], [inner], 0.4 - 1e-10, 1, 0),
            ([outer], [inner], 0.4 + 1e-10, 0, 2),
            (
                [task.shape(car, angles=angles)],
                [task.shape(car, angles=angles, size=(1, 2, 2))],
                0.5,
                1,
                0,
            ),
        ]
        self._check_matching_cases(admin_user, task, cases)

    def test_small_rotated_cuboids_keep_annotation_precision(
        self, admin_user: str, shape_task: _ShapeQualityTask
    ) -> None:
        task = shape_task
        shape = task.shape(
            task.labels["car"].id,
            x=0.123456,
            size=(0.004, 0.006, 0.008),
            angles=(0.31, -0.47, 0.83),
        )
        self._put_annotations(admin_user, task.gt_id, shapes=[shape])
        self._put_annotations(admin_user, task.job_id, shapes=[shape])
        self._enable(admin_user, task, iou_threshold=1)
        report, data = self._report(admin_user, task)
        assert data["groups"]["Base cuboid"]["comparison_summary"]["score"] == 1
        assert self._get_report_conflicts(admin_user, report["id"]) == []

    def test_source_filter_distinguishes_cuboid_metadata_from_user_attributes(
        self, admin_user: str, task_with_source_attribute: tuple[_ShapeQualityTask, dict[str, Any]]
    ) -> None:
        task, _ = task_with_source_attribute
        self._enable(
            admin_user,
            task,
            filter=json.dumps(
                {
                    "and": [
                        {"==": [{"var": "shape.source"}, "manual"]},
                        {"==": [{"var": "shape.attribute.name"}, "source"]},
                        {"==": [{"var": "shape.attribute.value"}, "generated"]},
                    ]
                }
            ),
        )

        _, data = self._report(admin_user, task)

        assert data["groups"]["Base cuboid"]["comparison_summary"]["score"] == 1

    def test_unsupported_cuboid_parameters_are_rejected_atomically(
        self, admin_user: str, shape_task: _ShapeQualityTask
    ) -> None:
        task = shape_task
        cases = [
            {"iou_threshold": {"type": "iou", "mode": "constant", "value": 0.5}},
            {"iou_threshold": -0.1},
            {"iou_threshold": 1.1},
            {"similarity_metric": "boundary_f"},
            {"match_groups": True},
            {"match_groups": False},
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
                before["id"],
                {"requirements": [{"id": task.base["id"], "enabled": True, **fields}]},
            )
            assert response.status_code == HTTPStatus.BAD_REQUEST, (fields, response.content)
            assert self._get_task_settings(admin_user, task_id=task.id) == before
