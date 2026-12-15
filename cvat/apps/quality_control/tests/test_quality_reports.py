# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from __future__ import annotations

import unittest

import datumaro as dm
from django.test import TestCase

from cvat.apps.dataset_manager.bindings import CommonData
from cvat.apps.engine.models import (
    Data,
    DimensionType,
    Image,
    Job,
    JobType,
    Label,
    MediaType,
    Segment,
    ShapeType,
    Task,
    ValidationLayout,
)
from cvat.apps.quality_control.backends.datumaro.data_provider import (
    DatumaroJobDataProvider,
    _MemoizingAnnotationConverterFactory,
)


class TestMemoizingAnnotationConverter(unittest.TestCase):
    def test_skeleton_keypoint_aliases_resolve_to_the_source_annotation(self) -> None:
        keypoint_source = CommonData.LabeledShape(
            type=ShapeType.POINTS,
            frame=0,
            label=2,
            points=[4, 5],
            occluded=False,
            attributes=[],
            source=None,
            id=20,
        )
        skeleton_source = CommonData.LabeledShape(
            type=ShapeType.SKELETON,
            frame=0,
            label=1,
            points=[],
            occluded=False,
            attributes=[],
            source=None,
            elements=[keypoint_source],
            id=10,
        )
        keypoint = dm.Points(
            [4, 5],
            [dm.Points.Visibility.visible],
            label=2,
        )
        skeleton = dm.Skeleton([keypoint], label=1)
        wrapped_keypoint = keypoint.wrap(attributes={"source": "manual"})
        annotation_memo = _MemoizingAnnotationConverterFactory()

        annotation_memo.remember_conversion(skeleton_source, [skeleton])
        annotation_memo.remember_annotation_alias(keypoint, wrapped_keypoint)

        self.assertEqual(annotation_memo.get_source_ann(keypoint), keypoint_source)
        self.assertEqual(annotation_memo.get_source_ann(wrapped_keypoint), keypoint_source)


class TestDatumaroJobDataProvider(TestCase):
    def test_honeypots_sharing_a_validation_frame_are_separate_samples(self) -> None:
        # https://github.com/cvat-ai/cvat/pull/11557#discussion_r4916978889
        task = Task.objects.create(
            name="honeypots",
            dimension=DimensionType.DIM_2D,
            media_type=MediaType.IMAGE,
            data=Data.objects.create(size=4, chunk_size=4, image_quality=100, stop_frame=3),
        )
        for frame, real_frame in ((0, 3), (1, 3), (2, 2), (3, 3)):
            Image.objects.create(
                data=task.data,
                path=f"frame_{real_frame}.jpg",
                frame=frame,
                real_frame=real_frame,
                is_placeholder=frame != real_frame,
                width=10,
                height=10,
            )
        ValidationLayout.objects.create(task_data=task.data, mode="gt_pool", frames=[3])
        Label.objects.create(task=task, name="car")
        job = Job.objects.create(
            segment=Segment.objects.create(task=task, start_frame=0, stop_frame=2),
            type=JobType.ANNOTATION,
        )
        assert task.data.images.filter(is_placeholder=True).count() == 2

        provider = DatumaroJobDataProvider(job.id)

        self.assertEqual([item.frame_id for item in provider.dataset], [0, 1, 2])
        self.assertEqual([provider.get_source_frame_id(frame) for frame in range(3)], [3, 3, 2])
