# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    # Quality models import this module for requirement defaults.
    from cvat.apps.engine.models import DimensionType, MediaType
    from cvat.apps.quality_control.models import (
        QualityRequirementAnnotationType,
        ShapeSimilarityMetricType,
    )


class UnsupportedRequirementParameterError(ValueError):
    """A requirement sets a parameter value that its annotation type does not support."""

    def __init__(self, field_name: str, message: str) -> None:
        super().__init__(message)
        self.field_name = field_name


@dataclass(frozen=True)
class QualityBackendCapabilities:
    """Configuration support, available without importing a backend implementation.

    Each annotation type lists its default similarity metric first. Parameters
    absent from supported_parameters must be unset (None), including new ones.
    IoU threshold policies are accepted only for threshold_policy_types,
    other types use numeric thresholds.
    """

    dimension: DimensionType
    media_types: frozenset[MediaType]
    supported_parameters: frozenset[str]
    similarity_metrics: Mapping[
        QualityRequirementAnnotationType, tuple[ShapeSimilarityMetricType, ...]
    ]
    threshold_policy_types: frozenset[QualityRequirementAnnotationType]

    def get_default_similarity_metric(
        self, annotation_type: QualityRequirementAnnotationType | str
    ) -> ShapeSimilarityMetricType:
        return self.similarity_metrics[annotation_type][0]

    def validate_requirement_parameters(
        self,
        annotation_type: QualityRequirementAnnotationType | str,
        parameters: Mapping[str, Any],
    ) -> None:
        """Check the inherited parameter values that a requirement sets.

        The keys are names of the inherited QualityRequirement fields. None means
        that the value is inherited and is not checked: a requirement and its ancestors
        have the same annotation type, so the values set at each level are checked
        when that level is saved.

        Raises UnsupportedRequirementParameterError for the first unsupported value.
        """
        assert annotation_type in self.similarity_metrics, annotation_type

        for field_name, value in parameters.items():
            if value is not None and field_name not in self.supported_parameters:
                raise UnsupportedRequirementParameterError(
                    field_name,
                    f"This setting is not supported for '{annotation_type}' requirements.",
                )

        similarity_metric = parameters.get("similarity_metric")
        supported_metrics = self.similarity_metrics[annotation_type]
        if similarity_metric is not None and similarity_metric not in supported_metrics:
            raise UnsupportedRequirementParameterError(
                "similarity_metric",
                f"The '{similarity_metric}' similarity metric is not supported "
                f"for '{annotation_type}' requirements. Supported metrics: "
                + ", ".join(f"'{metric}'" for metric in sorted(supported_metrics))
                + ".",
            )

        if (
            isinstance(parameters.get("iou_threshold"), Mapping)
            and annotation_type not in self.threshold_policy_types
        ):
            raise UnsupportedRequirementParameterError(
                "iou_threshold",
                f"IoU threshold policies are not supported for '{annotation_type}' requirements. "
                "Use a number between 0 and 1.",
            )


def get_all_backend_capabilities() -> tuple[QualityBackendCapabilities, ...]:
    # Capability definitions use model enums; models import this module for defaults.
    from .cuboid.capabilities import CAPABILITIES as cuboid_capabilities
    from .datumaro.capabilities import CAPABILITIES as datumaro_capabilities

    return (datumaro_capabilities, cuboid_capabilities)


def get_backend_capabilities(
    annotation_type: QualityRequirementAnnotationType | str,
) -> QualityBackendCapabilities:
    for capabilities in get_all_backend_capabilities():
        if annotation_type in capabilities.similarity_metrics:
            return capabilities

    raise ValueError(f"Unknown quality requirement annotation type '{annotation_type}'")
