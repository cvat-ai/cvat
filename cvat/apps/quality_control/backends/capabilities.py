# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    # Quality models import this module for requirement defaults.
    from cvat.apps.engine.models import DimensionType, MediaType
    from cvat.apps.quality_control.models import (
        QualityRequirementAnnotationType,
        ShapeSimilarityMetricType,
    )


@dataclass(frozen=True)
class QualityBackendCapabilities:
    """Configuration support, available without importing a backend implementation.

    Each annotation type lists its default similarity metric first. Parameters
    absent from supported_parameters must be unset (None), including new ones.
    """

    dimension: DimensionType
    media_types: frozenset[MediaType]
    supported_parameters: frozenset[str]
    similarity_metrics: Mapping[
        QualityRequirementAnnotationType, tuple[ShapeSimilarityMetricType, ...]
    ]

    def get_default_similarity_metric(
        self, annotation_type: QualityRequirementAnnotationType | str
    ) -> ShapeSimilarityMetricType:
        return self.similarity_metrics[annotation_type][0]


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
