# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

"""Validation of new annotations and handling of legacy quality data."""

from unittest.mock import patch

from django.test import TransactionTestCase
from rest_framework import status
from rest_framework.test import APIClient

from cvat.apps.engine.models import (
    Data,
    Image,
    Job,
    JobType,
    Label,
    LabeledShape,
    Project,
    Segment,
    ShapeType,
    Task,
    ValidationLayout,
)
from cvat.apps.iam.models import User
from cvat.apps.quality_control import models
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

    def test_invalid_persisted_settings_fail_before_loading_annotations_or_saving_reports(self):
        self.create_gt()
        base = self.project.quality_settings.requirements.get(annotation_type="cuboid")
        base.enabled = True
        base.save()
        defaults = models.QualityRequirement.get_base_defaults("cuboid")
        for fields in (
            {"compare_groups": True},
            {"iou_threshold": {"type": "iou", "mode": "constant", "value": 0.5}},
            {"similarity_metric": "boundary_f"},
        ):
            with self.subTest(fields=fields):
                # The API rejects these values; old data or direct writes can still contain them.
                models.QualityRequirement.objects.filter(pk=base.pk).update(**fields)
                with (
                    patch(
                        "cvat.apps.quality_control.quality_calculators.make_job_data_provider"
                    ) as provider,
                    self.assertRaises(ValueError),
                ):
                    TaskQualityCalculator().compute_report(self.task)
                provider.assert_not_called()
                self.assertFalse(models.QualityReport.objects.exists())
                models.QualityRequirement.objects.filter(pk=base.pk).update(
                    **{name: defaults.get(name, "") for name in fields}
                )

    def test_project_validates_tasks_before_reusing_saved_reports(self):
        gt = self.create_gt()
        report = models.QualityReport.objects.create(
            task=self.task,
            data="{}",
            target_last_updated=self.task.updated_date,
            gt_last_updated=gt.updated_date,
        )
        # Simulate a relevant cached report: validation must still happen first.
        self.task.quality_settings.requirements.create(
            name="Invalid cuboid requirement",
            annotation_type="cuboid",
            enabled=True,
            **{
                **models.QualityRequirement.get_base_defaults("cuboid"),
                "similarity_metric": "boundary_f",
            },
        )
        settings = self.task.quality_settings
        settings.inherit = False
        settings.save()
        with (
            patch.object(ProjectQualityCalculator, "is_task_report_relevant", return_value=True),
            patch.object(TaskQualityCalculator, "compute_report") as compute_task_report,
            self.assertRaisesRegex(ValueError, "similarity metric"),
        ):
            ProjectQualityCalculator().compute_report(self.project)
        compute_task_report.assert_not_called()
        self.assertEqual(
            list(models.QualityReport.objects.values_list("id", flat=True)), [report.id]
        )

    def test_invalid_project_request_is_rejected_before_scheduling(self) -> None:
        # https://github.com/cvat-ai/cvat/pull/11557#discussion_r4877577092
        self.create_gt()
        base = self.project.quality_settings.requirements.get(annotation_type="cuboid")
        models.QualityRequirement.objects.filter(pk=base.pk).update(
            enabled=True, compare_groups=True
        )
        admin = User.objects.create_superuser(username="admin", email="", password="admin")
        client = APIClient()
        client.force_authenticate(admin)

        with self.assertLogs("cvat.apps.quality_control.queue_manager", level="WARNING") as logs:
            response = client.post(
                "/api/quality/reports", {"project_id": self.project.id}, format="json"
            )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.content)
        self.assertIn("Check its media type and enabled quality requirements.", str(response.data))
        self.assertNotIn("compare_groups", str(response.data))
        self.assertIn("compare_groups", "\n".join(logs.output))
        self.assertFalse(models.QualityReport.objects.exists())

    def test_3d_annotation_api_rejects_negative_cuboid_side_lengths(self) -> None:
        gt = self.create_gt()
        label = Label.objects.create(project=self.project, name="car", type=ShapeType.CUBOID)
        admin = User.objects.create_superuser(username="admin", email="", password="admin")
        client = APIClient()
        client.force_authenticate(admin)
        points = [0, 0, 0, 0, 0, 0, -1, 1, 1] + [0] * 7
        shape = {"type": ShapeType.CUBOID, "frame": 0, "points": points}

        for path, annotations in (
            (f"/api/jobs/{gt.pk}/annotations", {"shapes": [{**shape, "label_id": label.pk}]}),
            (
                f"/api/tasks/{self.task.pk}/annotations",
                {"tracks": [{"label_id": label.pk, "frame": 0, "shapes": [shape]}]},
            ),
        ):
            with self.subTest(path=path):
                response = client.put(path, annotations, format="json")
                self.assertEqual(
                    response.status_code, status.HTTP_400_BAD_REQUEST, response.content
                )
                self.assertIn("Cuboid side lengths must be nonnegative.", str(response.data))

    def test_legacy_invalid_cuboid_is_unmatched_instead_of_failing_the_report(self) -> None:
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
