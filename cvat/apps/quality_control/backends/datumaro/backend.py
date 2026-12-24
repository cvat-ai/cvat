# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from __future__ import annotations

import itertools
import math
from collections.abc import Iterator, Sequence
from typing import TYPE_CHECKING, cast

import attrs
import datumaro as dm
import numpy as np
from shapely import make_valid
from shapely.errors import ShapelyError
from shapely.geometry import Polygon
from shapely.ops import unary_union

from cvat.apps.dataset_manager import data_model as cdm
from cvat.apps.dataset_manager.data_model.adapters.datumaro import (
    DatumaroAnnotationAdapter,
    DatumaroSampleAdapter,
    to_datumaro_annotation_type,
)
from cvat.apps.quality_control.attribute_comparison import attribute_comparison_may_compare
from cvat.apps.quality_control.backends.base import (
    ComparisonSample,
    FrameComparisonSample,
    QualityBackend,
)
from cvat.apps.quality_control.backends.datumaro.capabilities import CAPABILITIES
from cvat.apps.quality_control.backends.datumaro.matching import (
    Comparator,
    ComparisonParameters,
    DistanceComparator,
)
from cvat.apps.quality_control.filters import RequirementJsonLogicFilter
from cvat.apps.quality_control.matching import (
    AnnotationMatches,
    AttributeMatchingFunction,
    GroupComparison,
    MatchingResults,
)
from cvat.apps.quality_control.models import (
    QualityRequirementAnnotationType,
    ShapeSimilarityMetricType,
)
from cvat.apps.quality_control.threshold_policy import (
    ConstantThresholdPolicy,
    LinearThresholdPolicy,
    ThresholdPolicy,
    ThresholdPolicyEvaluator,
)

if TYPE_CHECKING:
    from cvat.apps.quality_control.backends.datumaro.data_provider import DatumaroJobDataProvider
    from cvat.apps.quality_control.quality_handlers import EffectiveQualityRequirement


class Datumaro2DBackend(QualityBackend):
    capabilities = CAPABILITIES

    def __init__(
        self, ds_provider: DatumaroJobDataProvider, gt_provider: DatumaroJobDataProvider
    ) -> None:
        self._ds_provider = ds_provider
        self._gt_provider = gt_provider
        self._views: dict[tuple[int, int], DatumaroAnnotationAdapter] = {}
        self._native_items: tuple[dm.DatasetItem, dm.DatasetItem] | None = None

    @property
    def catalog(self) -> cdm.LabelCatalog:
        return self._gt_provider.label_catalog

    @property
    def ignored_attributes(self):
        return Comparator.IGNORED_ATTRIBUTES

    @property
    def total_samples(self) -> int:
        return self._ds_provider.total_samples

    def _view(
        self, annotation: dm.Annotation, provider: DatumaroJobDataProvider
    ) -> DatumaroAnnotationAdapter:
        key = (id(provider), id(annotation))
        if key not in self._views:
            self._views[key] = provider.dataset.adapt_annotation(annotation)
        return self._views[key]

    def iter_samples(self) -> Iterator[FrameComparisonSample]:
        def annotations(item: cdm.Sample, provider: DatumaroJobDataProvider):
            views = []
            for annotation in item.annotations:
                view = cast(DatumaroAnnotationAdapter, annotation)
                key = (id(provider), id(view.native_annotation))
                views.append(self._views.setdefault(key, view))
            return tuple(views)

        for ds_item in self._ds_provider.dataset:
            gt_frame_id = self._ds_provider.get_source_frame_id(ds_item.frame_id)
            gt_item = self._gt_provider.dataset.get(str(gt_frame_id), subset=ds_item.subset)
            if gt_item is None:
                continue

            self._native_items = (
                cast(DatumaroSampleAdapter, gt_item).native_item,
                cast(DatumaroSampleAdapter, ds_item).native_item,
            )
            try:
                yield FrameComparisonSample(
                    gt_annotations=annotations(gt_item, self._gt_provider),
                    ds_annotations=annotations(ds_item, self._ds_provider),
                    frame_id=ds_item.frame_id,
                )
            finally:
                self._clear_sample_cache()

    def _clear_sample_cache(self) -> None:
        self._native_items = None
        self._views.clear()

    def prepare_sample(
        self,
        sample: ComparisonSample,
        *,
        requirement_type: QualityRequirementAnnotationType | str,
    ) -> ComparisonSample:
        if requirement_type != QualityRequirementAnnotationType.SKELETON_KEYPOINT:
            return sample

        def prepare(annotations, provider):
            used_groups = {ann.group for ann in annotations if ann.group}
            virtual_groups = itertools.count(max({0, *used_groups}) + 1)
            prepared = []
            annotation_filter = RequirementJsonLogicFilter(
                expression="",
                catalog=self.catalog,
                included_annotation_types=[cdm.Skeleton],
            )
            for view in annotations:
                ann = cast(DatumaroAnnotationAdapter, view).native_annotation
                if ann.type != dm.AnnotationType.skeleton:
                    continue
                skeleton_group = ann.group or next(virtual_groups)
                parent_context = annotation_filter.build_shape_context_for_annotation(view)
                parent_attrs = dict(ann.attributes or {})
                for element in ann.elements:
                    element_attrs = dict(element.attributes or {})
                    for name in ("source", "track_id", "keyframe"):
                        if name not in element_attrs and name in parent_attrs:
                            element_attrs[name] = parent_attrs[name]
                    visibility = list(element.visibility or [])
                    if visibility:
                        element_attrs.setdefault(
                            "outside", visibility[0] == dm.Points.Visibility.absent
                        )
                        element_attrs.setdefault(
                            "occluded", visibility[0] == dm.Points.Visibility.hidden
                        )
                    element_attrs[RequirementJsonLogicFilter.PARENT_SKELETON_CONTEXT_KEY] = (
                        parent_context
                    )
                    wrapped = element.wrap(attributes=element_attrs, group=skeleton_group)
                    provider.remember_dm_ann_alias(element, wrapped)
                    prepared.append(self._view(wrapped, provider))
            return tuple(prepared)

        return attrs.evolve(
            sample,
            gt_annotations=prepare(sample.gt_annotations, self._gt_provider),
            ds_annotations=prepare(sample.ds_annotations, self._ds_provider),
        )

    @staticmethod
    def _comparison_parameters(requirement: EffectiveQualityRequirement) -> ComparisonParameters:
        settings = ComparisonParameters(
            annotation_type=to_datumaro_annotation_type(requirement.comparison_annotation_type),
            similarity_metric=requirement.similarity_metric,
        )
        for name in (
            "boundary_f_tolerance",
            "boundary_f_threshold",
            "iou_threshold",
            "oks_threshold",
            "oks_sigma",
            "line_thickness",
            "point_size_base",
            "compare_line_orientation",
            "line_orientation_threshold",
            "compare_attributes",
            "compare_groups",
            "group_match_threshold",
            "check_covered_annotations",
            "object_visibility_threshold",
            "panoptic_comparison",
        ):
            value = getattr(requirement, name)
            if name == "iou_threshold" and isinstance(value, ThresholdPolicy):
                continue
            if value is not None:
                setattr(settings, name, value)
        settings.compare_attributes = attribute_comparison_may_compare(
            requirement.attribute_comparison
        )
        return settings

    def _configure_matching_threshold(
        self,
        requirement: EffectiveQualityRequirement,
        gt_item: dm.DatasetItem,
        settings: ComparisonParameters,
    ):
        # TODO: remove this function from the backend
        # variable thresholds are only used with the IoU similarity metric
        if requirement.similarity_metric != ShapeSimilarityMetricType.IOU:
            return

        policy = requirement.iou_threshold
        evaluator = (
            ThresholdPolicyEvaluator(policy) if isinstance(policy, ThresholdPolicy) else None
        )
        if isinstance(policy, ConstantThresholdPolicy):
            settings.iou_threshold = evaluator()
        elif isinstance(policy, LinearThresholdPolicy):
            thresholds = {}

            def evaluate_gt_threshold(gt_annotation_parts: Sequence[dm.Annotation]) -> float:
                key = tuple(id(ann) for ann in gt_annotation_parts)
                if key not in thresholds:
                    try:
                        area = self.shape_area(
                            [self._view(ann, self._gt_provider) for ann in gt_annotation_parts]
                        )
                        thresholds[key] = evaluator(area)
                    except (ValueError, TypeError, ArithmeticError, ShapelyError) as error:
                        raise ValueError(
                            "Cannot compute linear IoU threshold for requirement "
                            f"{requirement.name!r} on frame {gt_item.id!r}: "
                            "invalid ground-truth shape area or geometry."
                        ) from error

                return thresholds[key]

            settings.iou_threshold = evaluate_gt_threshold
        elif policy is not None and not isinstance(policy, float | int):
            raise AssertionError(f"Unsupported IoU threshold policy: {policy!r}")

    def shape_area(self, annotations: Sequence[cdm.Annotation2D]) -> float:
        # FIXME: the area computed here can be different from what's used by IoU during comparisons:
        # - with panoptic comparison, IoU uses only the visible (not covered) part of the GT object,
        #   but the area here is computed for the whole shape
        # - IoU uses the shapes rasterized within the image, but the area here is not limited
        #   by the image (e.g. for polygons partially outside the image)

        native = [cast(DatumaroAnnotationAdapter, ann).native_annotation for ann in annotations]
        if not native:
            raise AssertionError("GT shape area requires at least one annotation")
        if len(native) == 1:
            area = float(annotations[0].get_area())
            if not math.isfinite(area) or area < 0:
                # Invalid coordinates are input data errors, not backend invariants.
                raise ValueError("GT shape area must be finite and nonnegative.")
            if isinstance(native[0], dm.Ellipse):
                # Use the same rotated, rasterized geometry as ellipse IoU.
                from pycocotools import mask as mask_utils

                gt_item, _ = self._native_items
                height, width = gt_item.media_as(dm.Image).size
                polygon = DistanceComparator.to_polygon(native[0])
                return float(
                    mask_utils.area(
                        mask_utils.merge(mask_utils.frPyObjects([polygon.points], height, width))
                    )
                )
            return area
        if all(ann.type == dm.AnnotationType.polygon for ann in native):
            # Repair self-crossings and zero-width cuts used to represent polygon holes.
            polygons = [
                make_valid(Polygon(np.asarray(ann.points).reshape(-1, 2))) for ann in native
            ]
            return float(unary_union(polygons).area)
        if all(ann.type == dm.AnnotationType.mask for ann in native):
            mask = np.array(native[0].image, dtype=bool, copy=True)
            for ann in native[1:]:
                np.logical_or(mask, ann.image, out=mask)
            return float(np.count_nonzero(mask))
        raise ValueError("Cannot compute a GT union area for these annotation types.")

    def compare(
        self,
        sample: ComparisonSample,
        *,
        requirement: EffectiveQualityRequirement,
        attribute_matcher: AttributeMatchingFunction,
    ) -> MatchingResults:
        if self._native_items is None:
            raise RuntimeError("Comparison must run while iterating backend samples")
        gt_original, ds_original = self._native_items
        gt_item = gt_original.wrap(
            annotations=[
                cast(DatumaroAnnotationAdapter, a).native_annotation for a in sample.gt_annotations
            ]
        )
        ds_item = ds_original.wrap(
            annotations=[
                cast(DatumaroAnnotationAdapter, a).native_annotation for a in sample.ds_annotations
            ]
        )
        settings = self._comparison_parameters(requirement)
        self._configure_matching_threshold(requirement, gt_item, settings)

        comparator = Comparator(
            self._gt_provider.dataset.native_dataset.categories(),
            settings=settings,
            attribute_matcher=lambda a, b: attribute_matcher(
                self._view(a, self._gt_provider), self._view(b, self._ds_provider)
            ),
        )
        native_results = comparator.match_annotations(gt_item, ds_item)

        def normalize(result):
            matches, mismatches, gt_unmatched, ds_unmatched, comparisons = result
            gt_views = {id(a): self._view(a, self._gt_provider) for a in gt_item.annotations}
            ds_views = {id(a): self._view(a, self._ds_provider) for a in ds_item.annotations}
            return AnnotationMatches(
                [(gt_views[id(a)], ds_views[id(b)]) for a, b in matches],
                [(gt_views[id(a)], ds_views[id(b)]) for a, b in mismatches],
                [gt_views[id(a)] for a in gt_unmatched],
                [ds_views[id(b)] for b in ds_unmatched],
                {
                    (id(gt_views[a]), id(ds_views[b])): value
                    for (a, b), value in comparisons.items()
                },
            )

        covered_annotations = []
        group_comparisons = []
        matches, mismatches, _, _, _ = native_results["all_shape_ann_types"]

        if requirement.annotation_type != QualityRequirementAnnotationType.TAG:
            if settings.check_covered_annotations:
                covered_annotations = [
                    self._view(ann, self._ds_provider) for ann in comparator.find_covered(ds_item)
                ]
            if settings.compare_groups:
                gt_groups, gt_group_map = comparator.find_groups(gt_item)
                ds_groups, ds_group_map = comparator.find_groups(ds_item)
                matched_objects = matches + mismatches
                ds_to_gt_groups = comparator.match_groups(gt_groups, ds_groups, matched_objects)
                for gt_ann, ds_ann in matched_objects:
                    gt_group = gt_groups.get(gt_group_map[id(gt_ann)], [gt_ann])
                    ds_group = ds_groups.get(ds_group_map[id(ds_ann)], [ds_ann])
                    ds_gt_group = ds_to_gt_groups.get(ds_group_map[id(ds_ann)])
                    group_comparisons.append(
                        GroupComparison(
                            gt_annotation=self._view(gt_ann, self._gt_provider),
                            ds_annotation=self._view(ds_ann, self._ds_provider),
                            gt_group_size=len(gt_group),
                            ds_group_size=len(ds_group),
                            groups_match=ds_gt_group == gt_group_map[id(gt_ann)],
                        )
                    )

        return MatchingResults(
            all_ann_types=normalize(native_results["all_ann_types"]),
            all_shape_ann_types=normalize(native_results["all_shape_ann_types"]),
            covered_annotations=covered_annotations,
            group_comparisons=group_comparisons,
        )

    def close(self) -> None:
        self._clear_sample_cache()
