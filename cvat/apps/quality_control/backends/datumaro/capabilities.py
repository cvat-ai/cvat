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
from cvat.apps.quality_control.threshold_policy import ADAPTIVE_IOU_TYPES

CAPABILITIES = QualityBackendCapabilities(
    dimension=DimensionType.DIM_2D,
    media_types=frozenset({MediaType.IMAGE}),
    supported_parameters=frozenset(
        field.field.name
        for field in (
            QualityRequirement.annotation_type,
            QualityRequirement.target_metric,
            QualityRequirement.target_metric_threshold,
            QualityRequirement.similarity_metric,
            QualityRequirement.boundary_f_tolerance,
            QualityRequirement.boundary_f_threshold,
            QualityRequirement.iou_threshold,
            QualityRequirement.oks_threshold,
            QualityRequirement.oks_sigma,
            QualityRequirement.line_thickness,
            QualityRequirement.point_size_base,
            QualityRequirement.compare_line_orientation,
            QualityRequirement.line_orientation_threshold,
            QualityRequirement.compare_groups,
            QualityRequirement.group_match_threshold,
            QualityRequirement.check_covered_annotations,
            QualityRequirement.object_visibility_threshold,
            QualityRequirement.panoptic_comparison,
            QualityRequirement.compare_attributes,
            QualityRequirement.attribute_comparison,
        )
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
    threshold_policy_types=ADAPTIVE_IOU_TYPES,
)
