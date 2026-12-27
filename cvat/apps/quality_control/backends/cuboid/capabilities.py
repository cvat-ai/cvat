# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from types import MappingProxyType

from cvat.apps.engine.models import DimensionType, MediaType
from cvat.apps.quality_control.backends.capabilities import QualityBackendCapabilities
from cvat.apps.quality_control.models import (
    QualityRequirement,
    QualityRequirementAnnotationType,
    ShapeSimilarityMetricType,
)

CAPABILITIES = QualityBackendCapabilities(
    dimension=DimensionType.DIM_3D,
    media_types=frozenset({MediaType.POINT_CLOUD}),
    supported_parameters=frozenset(
        field.field.name
        for field in (
            QualityRequirement.annotation_type,
            QualityRequirement.target_metric,
            QualityRequirement.target_metric_threshold,
            QualityRequirement.similarity_metric,
            QualityRequirement.iou_threshold,
            QualityRequirement.compare_attributes,
            QualityRequirement.attribute_comparison,
        )
    ),
    similarity_metrics=MappingProxyType(
        {QualityRequirementAnnotationType.CUBOID: (ShapeSimilarityMetricType.IOU,)}
    ),
    threshold_policy_types=frozenset(),
)
