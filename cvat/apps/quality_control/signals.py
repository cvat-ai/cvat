# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from typing import Any

from django.db.models.signals import post_save
from django.dispatch import receiver

from cvat.apps.engine.models import Project, Task
from cvat.apps.quality_control.models import (
    QualitySettings,
    ensure_base_quality_requirements,
)


def _ensure_base_requirements_for_task(task: Task) -> None:
    quality_settings, _ = QualitySettings.objects.get_or_create(task_id=task.id)
    ensure_base_quality_requirements(quality_settings)


def _ensure_base_requirements_for_project(project: Project) -> None:
    quality_settings, _ = QualitySettings.objects.get_or_create(project_id=project.id)
    ensure_base_quality_requirements(quality_settings)


@receiver(post_save, sender=Project)
def __save_project__initialize_quality_settings(
    instance: Project, created: bool, raw: bool, **kwargs: Any
) -> None:
    if created and not raw:
        _ensure_base_requirements_for_project(instance)


@receiver(post_save, sender=Task)
def __save_task__initialize_quality_settings(instance: Task, created: bool, **kwargs: Any) -> None:
    if created and not kwargs.get("raw"):
        _ensure_base_requirements_for_task(instance)
