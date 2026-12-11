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
    dimension=DimensionType.DIM_2D,
    media_types=frozenset({MediaType.IMAGE}),
    supported_parameters=frozenset(
        {
            "annotation_type",
            "target_metric",
            "target_metric_threshold",
            "similarity_metric",
            "boundary_f_tolerance",
            "boundary_f_threshold",
            "iou_threshold",
            "oks_threshold",
            "oks_sigma",
            "line_thickness",
            "point_size_base",
            "compare_line_orientation",
            "line_orientation_threshold",
            "compare_groups",
            "group_match_threshold",
            "check_covered_annotations",
            "object_visibility_threshold",
            "panoptic_comparison",
            "compare_attributes",
            "attribute_comparison",
        }
    ),
    similarity_metrics=MappingProxyType(
        {
            QualityRequirementAnnotationType.TAG: (ShapeSimilarityMetricType.EQUALITY,),
            QualityRequirementAnnotationType.RECTANGLE: (
                ShapeSimilarityMetricType.IOU,
                ShapeSimilarityMetricType.BOUNDARY_F,
            ),
            QualityRequirementAnnotationType.POLYGON: (
                ShapeSimilarityMetricType.IOU,
                ShapeSimilarityMetricType.BOUNDARY_F,
            ),
            QualityRequirementAnnotationType.MASK: (
                ShapeSimilarityMetricType.IOU,
                ShapeSimilarityMetricType.BOUNDARY_F,
            ),
            QualityRequirementAnnotationType.POLYLINE: (
                ShapeSimilarityMetricType.IOU,
                ShapeSimilarityMetricType.BOUNDARY_F,
            ),
            QualityRequirementAnnotationType.ELLIPSE: (
                ShapeSimilarityMetricType.IOU,
                ShapeSimilarityMetricType.BOUNDARY_F,
            ),
            QualityRequirementAnnotationType.POINTS: (ShapeSimilarityMetricType.OKS,),
            QualityRequirementAnnotationType.SKELETON: (ShapeSimilarityMetricType.OKS,),
            QualityRequirementAnnotationType.SKELETON_KEYPOINT: (ShapeSimilarityMetricType.OKS,),
        }
    ),
)
