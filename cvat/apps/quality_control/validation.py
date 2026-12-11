# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING

from cvat.apps.quality_control.backends.factory import get_quality_backend_class

if TYPE_CHECKING:
    from cvat.apps.engine.models import Task
    from cvat.apps.quality_control.quality_handlers import EffectiveQualityRequirement


def get_validated_task_requirements(
    task: Task, requirements: Iterable[EffectiveQualityRequirement]
) -> list[EffectiveQualityRequirement]:
    """Validate and return requirements applicable to the task's backend.

    Validate before calculation or report reuse. Project reports validate each
    contributing task, including tasks with saved reports that can be reused.
    """
    backend_class = get_quality_backend_class(task.dimension)
    backend_class.validate_task(task)
    applicable_requirements = backend_class.get_applicable_requirements(requirements)
    for requirement in applicable_requirements:
        if requirement.enabled:
            backend_class.validate_requirement(requirement)
    return applicable_requirements
