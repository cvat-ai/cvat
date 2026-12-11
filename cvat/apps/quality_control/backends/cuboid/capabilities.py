# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from types import MappingProxyType

from cvat.apps.engine.models import DimensionType, MediaType
from cvat.apps.quality_control.backends.capabilities import QualityBackendCapabilities
from cvat.apps.quality_control.models import (
    QualityRequirementAnnotationType,
    ShapeSimilarityMetricType,
)

CAPABILITIES = QualityBackendCapabilities(
    dimension=DimensionType.DIM_3D,
    media_types=frozenset({MediaType.POINT_CLOUD}),
    supported_parameters=frozenset(
        {
            "annotation_type",
            "target_metric",
            "target_metric_threshold",
            "similarity_metric",
            "iou_threshold",
            "compare_attributes",
            "attribute_comparison",
        }
    ),
    similarity_metrics=MappingProxyType(
        {QualityRequirementAnnotationType.CUBOID: (ShapeSimilarityMetricType.IOU,)}
    ),
)
