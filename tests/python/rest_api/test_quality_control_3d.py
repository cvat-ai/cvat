# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import pytest

from .test_quality_requirements import _ShapeQualityTask, _ShapeQualityTestBase


class TestCuboidQuality(_ShapeQualityTestBase):
    @pytest.fixture(scope="class")
    def annotation_type(self) -> str:
        return "cuboid"

    def test_rotated_cuboid_iou_threshold_is_inclusive(
        self, admin_user: str, shape_task: _ShapeQualityTask
    ) -> None:
        # https://github.com/cvat-ai/cvat/pull/11557
        task = shape_task
        car = task.labels["car"].id
        angles = (0.31, -0.47, 0.83)
        # Containment gives an exact volume ratio even after a common rotation.
        self._check_matching(
            admin_user,
            task,
            gt=[task.shape(car, angles=angles)],
            ds=[task.shape(car, angles=angles, size=(1, 2, 2))],
            threshold=0.5,
            score=1,
        )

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
        self._check_matching(admin_user, task, gt=[shape], ds=[shape], threshold=1, score=1)
