# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

"""Internal failure paths that cannot be produced through the public REST API."""

from unittest.mock import patch

from django.db import transaction
from django.test import TestCase

from cvat.apps.engine.models import Data, Job, JobType, Project, Segment, Task, ValidationLayout
from cvat.apps.quality_control import models
from cvat.apps.quality_control.quality_calculators import (
    ProjectQualityCalculator,
    TaskQualityCalculator,
)


class TestQualityValidation(TestCase):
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

    def test_failed_gt_creation_rolls_back_task_and_project_requirements(self):
        before = list(models.QualitySettings.objects.order_by("id").values())
        with self.assertRaisesRegex(ValueError, "creation failed"):
            with transaction.atomic():
                self.create_gt()
                raise ValueError("GT creation failed")
        self.assertFalse(Job.objects.filter(type=JobType.GROUND_TRUTH).exists())
        self.assertFalse(models.QualityRequirement.objects.exists())
        self.assertEqual(list(models.QualitySettings.objects.order_by("id").values()), before)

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
            name="Invalid 2D requirement",
            annotation_type="rectangle",
            enabled=True,
            **models.QualityRequirement.get_base_defaults("rectangle"),
        )
        settings = self.task.quality_settings
        settings.inherit = False
        settings.save()
        with (
            patch.object(ProjectQualityCalculator, "is_task_report_relevant", return_value=True),
            patch.object(TaskQualityCalculator, "compute_report") as compute_task_report,
            self.assertRaisesRegex(ValueError, "only cuboid"),
        ):
            ProjectQualityCalculator().compute_report(self.project)
        compute_task_report.assert_not_called()
        self.assertEqual(
            list(models.QualityReport.objects.values_list("id", flat=True)), [report.id]
        )
