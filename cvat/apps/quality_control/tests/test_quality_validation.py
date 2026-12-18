# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

"""Validation of new annotations and handling of legacy quality data."""

import json
from unittest.mock import patch

from django.test import TransactionTestCase
from rest_framework import status
from rest_framework.test import APIClient

from cvat.apps.engine.models import (
    Data,
    DimensionType,
    Image,
    Job,
    JobType,
    Label,
    LabeledShape,
    MediaType,
    Project,
    Segment,
    ShapeType,
    Task,
    ValidationLayout,
)
from cvat.apps.iam.models import User
from cvat.apps.quality_control import models
from cvat.apps.quality_control.comparison_report import RequirementCalculationStatus
from cvat.apps.quality_control.quality_calculators import (
    ProjectQualityCalculator,
    TaskQualityCalculator,
)


class TestQualityValidation(TransactionTestCase):
    def setUp(self):
        self.project = Project.objects.create(name="3D project")
        self.task = Task.objects.create(
            name="3D",
            dimension="3d",
            media_type="point_cloud",
            project=self.project,
            data=Data.objects.create(size=1, chunk_size=1, image_quality=100),
        )

    def create_gt(self):
        ValidationLayout.objects.create(task_data=self.task.data, mode="gt", frames=[0])
        segment = Segment.objects.create(task=self.task, start_frame=0, stop_frame=0)
        return Job.objects.create(segment=segment, type=JobType.GROUND_TRUTH)

    def make_task_audio(self) -> None:
        Task.objects.filter(pk=self.task.pk).update(
            dimension=DimensionType.DIM_1D, media_type=MediaType.AUDIO
        )
        self.task.refresh_from_db()

    def test_unsupported_task_media_fails_before_loading_annotations_or_saving_reports(self):
        self.create_gt()
        self.make_task_audio()

        with (
            patch(
                "cvat.apps.quality_control.quality_calculators.make_job_data_provider"
            ) as provider,
            self.assertRaisesRegex(ValueError, "only supported for 2D and 3D data"),
        ):
            TaskQualityCalculator().compute_report(self.task)

        provider.assert_not_called()
        self.assertFalse(models.QualityReport.objects.exists())

    def test_project_validates_tasks_before_reusing_saved_reports(self):
        gt = self.create_gt()
        self.make_task_audio()
        # Simulate a relevant cached report: validation must still happen first.
        report = models.QualityReport.objects.create(
            task=self.task,
            data="{}",
            target_last_updated=self.task.updated_date,
            gt_last_updated=gt.updated_date,
        )

        with (
            patch.object(ProjectQualityCalculator, "is_task_report_relevant", return_value=True),
            patch.object(TaskQualityCalculator, "compute_report") as compute_task_report,
            self.assertRaisesRegex(ValueError, "only supported for 2D and 3D data"),
        ):
            ProjectQualityCalculator().compute_report(self.project)
        compute_task_report.assert_not_called()
        self.assertEqual(
            list(models.QualityReport.objects.values_list("id", flat=True)), [report.id]
        )

    def test_report_request_with_unsupported_task_media_is_rejected_before_scheduling(
        self,
    ) -> None:
        # https://github.com/cvat-ai/cvat/pull/11557#discussion_r4877577092
        # https://github.com/cvat-ai/cvat/pull/11557#discussion_r4915643825
        self.create_gt()
        self.make_task_audio()
        admin = User.objects.create_superuser(username="admin", email="", password="admin")
        client = APIClient()
        client.force_authenticate(admin)

        for target in ({"project_id": self.project.id}, {"task_id": self.task.id}):
            with self.subTest(target=target):
                response = client.post("/api/quality/reports", target, format="json")

                self.assertEqual(
                    response.status_code, status.HTTP_400_BAD_REQUEST, response.content
                )
                self.assertIn(
                    f"Cannot create a quality report for task {self.task.pk}",
                    str(response.data),
                )
        self.assertFalse(models.QualityReport.objects.exists())

    def test_3d_annotation_api_rejects_invalid_cuboids(self) -> None:
        # https://github.com/cvat-ai/cvat/pull/11557#discussion_r4917617255
        gt = self.create_gt()
        label = Label.objects.create(project=self.project, name="car", type=ShapeType.CUBOID)
        skeleton_label = Label.objects.create(
            project=self.project, name="skeleton", type=ShapeType.SKELETON
        )
        admin = User.objects.create_superuser(username="admin", email="", password="admin")
        client = APIClient()
        client.force_authenticate(admin)
        points = [0, 0, 0, 0, 0, 0, 1, 1, 1] + [0] * 7
        task_path = f"/api/tasks/{self.task.pk}/annotations"
        for coordinate, value, message in (
            (0, "1e999", "Cuboid coordinates must be finite."),
            (6, "-1", "Cuboid side lengths must be nonnegative."),
        ):
            invalid_points = points.copy()
            invalid_points[coordinate] = "INVALID"
            shape = {"type": ShapeType.CUBOID, "frame": 0, "points": invalid_points}
            track = {"label_id": label.pk, "frame": 0, "shapes": [shape]}
            parent_track = {
                "label_id": skeleton_label.pk,
                "frame": 0,
                "shapes": [{"type": ShapeType.SKELETON, "frame": 0}],
                "elements": [track],
            }
            for path, annotations in (
                (f"/api/jobs/{gt.pk}/annotations", {"shapes": [{**shape, "label_id": label.pk}]}),
                (task_path, {"tracks": [track]}),
                (task_path, {"tracks": [parent_track]}),
            ):
                with self.subTest(path=path, annotations=annotations, value=value):
                    payload = json.dumps(annotations).replace('"INVALID"', value)
                    response = client.put(path, payload, content_type="application/json")
                    self.assertEqual(
                        response.status_code,
                        status.HTTP_400_BAD_REQUEST,
                        response.content,
                    )
                    self.assertIn(message, str(response.data))

    def test_requirement_without_cuboids_is_not_computed(self) -> None:
        self.create_gt()
        Image.objects.create(data=self.task.data, path="cloud.pcd", frame=0, width=1, height=1)
        segment = Segment.objects.create(task=self.task, start_frame=0, stop_frame=0)
        Job.objects.create(segment=segment, type=JobType.ANNOTATION)
        self.project.quality_settings.requirements.filter(
            annotation_type=models.QualityRequirementAnnotationType.CUBOID
        ).update(enabled=True)

        report = TaskQualityCalculator().compute_report(self.task)

        self.assertIsNotNone(report)
        [result] = report.summary.requirements.items
        self.assertEqual(result.calculation.status, RequirementCalculationStatus.NOT_COMPUTED)

    def test_legacy_invalid_cuboid_is_unmatched_instead_of_failing_the_report(
        self,
    ) -> None:
        gt = self.create_gt()
        data = self.task.data
        Image.objects.create(data=data, path="cloud.pcd", frame=0, width=1, height=1)
        label = Label.objects.create(project=self.project, name="car", type=ShapeType.CUBOID)
        segment = Segment.objects.create(task=self.task, start_frame=0, stop_frame=0)
        annotation_job = Job.objects.create(segment=segment, type=JobType.ANNOTATION)
        gt_shape = LabeledShape.objects.create(
            job=gt,
            label=label,
            frame=0,
            type=ShapeType.CUBOID,
            points=[0, 0, 0, 0, 0, 0, -1, 1, 1] + [0] * 7,
        )
        LabeledShape.objects.create(
            job=annotation_job,
            label=label,
            frame=0,
            type=ShapeType.CUBOID,
            points=[0, 0, 0, 0, 0, 0, 1, 1, 1] + [0] * 7,
        )
        self.project.quality_settings.requirements.filter(annotation_type="cuboid").update(
            enabled=True,
            iou_threshold=0,
        )

        report = TaskQualityCalculator().compute_report(self.task.pk)

        self.assertIsNotNone(report)
        self.assertTrue(
            models.AnnotationId.objects.filter(
                conflict__report__job=annotation_job,
                conflict__type=models.AnnotationConflictType.MISSING_ANNOTATION,
                job_id=gt.pk,
                obj_id=gt_shape.pk,
            ).exists()
        )
