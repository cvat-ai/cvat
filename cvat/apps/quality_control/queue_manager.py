# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from __future__ import annotations

import logging
from typing import ClassVar

from django.conf import settings
from rest_framework import serializers

from cvat.apps.engine.models import (
    JobType,
    Project,
    RequestTarget,
    Task,
)
from cvat.apps.profiler import silk_profile
from cvat.apps.quality_control.data_providers import QualitySettingsManager
from cvat.apps.quality_control.quality_calculators import (
    ProjectQualityCalculator,
    TaskQualityCalculator,
)
from cvat.apps.quality_control.quality_handlers import resolve_effective_requirements
from cvat.apps.quality_control.rq import QualityRequestId
from cvat.apps.quality_control.validation import get_validated_task_requirements
from cvat.apps.redis_handler.background import AbstractRequestManager

_VALIDATION_BATCH_SIZE = 1000
logger = logging.getLogger(__name__)


class QualityReportQueueManager(AbstractRequestManager):
    QUEUE_NAME = settings.CVAT_QUEUES.QUALITY_REPORTS.value
    SUPPORTED_TARGETS: ClassVar[set[RequestTarget]] = {RequestTarget.TASK, RequestTarget.PROJECT}

    @property
    def job_result_ttl(self):
        return 120

    def get_job_by_id(self, id_, /):
        try:
            id_ = QualityRequestId.parse_and_validate_queue(
                id_, expected_queue=self.QUEUE_NAME, try_legacy_format=True
            ).render()
        except ValueError:
            raise serializers.ValidationError("Provided request ID is invalid")

        return super().get_job_by_id(id_)

    def build_request_id(self):
        return QualityRequestId(
            target=self.target,
            target_id=self.db_instance.pk,
        ).render()

    def validate_request(self) -> None:
        super().validate_request()

        if isinstance(self.db_instance, Project):
            tasks = (
                self.db_instance.tasks.filter(segment__job__type=JobType.GROUND_TRUTH)
                .select_related("quality_settings", "project__quality_settings")
                .prefetch_related(
                    "quality_settings__requirements__parent",
                    "project__quality_settings__requirements__parent",
                )
                .iterator(chunk_size=_VALIDATION_BATCH_SIZE)
            )
        elif isinstance(self.db_instance, Task):
            if self.db_instance.gt_job is None:
                raise serializers.ValidationError(
                    "Quality reports require a Ground Truth job in the task"
                )
            tasks = [self.db_instance]
        else:
            raise AssertionError(f"Unexpected quality report target {type(self.db_instance)}")

        for task in tasks:
            quality_settings = QualitySettingsManager().get_task_settings(task)
            try:
                get_validated_task_requirements(
                    task,
                    resolve_effective_requirements(list(quality_settings.requirements.all())),
                )
            except ValueError:
                logger.warning("Invalid quality settings for task %s", task.pk, exc_info=True)
                raise serializers.ValidationError(
                    f"Cannot create a quality report for task {task.pk}. "
                    "Check its media type and enabled quality requirements."
                ) from None

    def init_callback_with_params(self):
        assert isinstance(self.db_instance, (Task, Project))
        method_name = f"check_{self.target}_quality"
        self.callback = getattr(QualityReportManager, method_name)
        self.callback_kwargs = {
            f"{self.target}_id": self.db_instance.pk,
        }


class QualityReportManager:
    @classmethod
    @silk_profile()
    def check_task_quality(cls, *, task_id: int) -> int:
        report = TaskQualityCalculator().compute_report(task=task_id)
        if not report:
            return None

        return report.id

    @classmethod
    @silk_profile()
    def check_project_quality(cls, *, project_id: int) -> int:
        return ProjectQualityCalculator().compute_report(project=project_id).id
