# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from __future__ import annotations

import logging
from collections.abc import Collection, Iterator, Mapping
from functools import cached_property
from typing import TYPE_CHECKING, Any

from cvat.apps.dataset_manager import data_model as cdm
from cvat.apps.dataset_manager.bindings import CommonData
from cvat.apps.dataset_manager.data_model.adapters.datumaro import DatumaroCuboidAdapter
from cvat.apps.quality_control.backends.base import (
    ComparisonSample,
    FrameComparisonSample,
    QualityBackend,
)
from cvat.apps.quality_control.backends.cuboid.capabilities import CAPABILITIES
from cvat.apps.quality_control.backends.datumaro.matching import Comparator
from cvat.apps.quality_control.geometry.cuboid import IOU_TOLERANCE, CuboidGeometry, cuboid_iou
from cvat.apps.quality_control.matching import (
    AnnotationMatches,
    AttributeMatchingFunction,
    MatchingResults,
    PairwiseComparison,
    match_segments,
)
from cvat.apps.quality_control.models import QualityRequirementAnnotationType

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from cvat.apps.quality_control.backends.datumaro.data_provider import DatumaroJobDataProvider
    from cvat.apps.quality_control.quality_handlers import EffectiveQualityRequirement


class _CuboidView(DatumaroCuboidAdapter):
    def __init__(self, view: DatumaroCuboidAdapter, provider: DatumaroJobDataProvider) -> None:
        super().__init__(
            view.native_annotation, reference_getter=provider.dm_ann_to_annotation_reference
        )
        source = provider.get_source_annotation(view.native_annotation)
        assert isinstance(source, (CommonData.LabeledShape, CommonData.TrackedShape))
        # CVAT's shared 2D/3D cuboid wire format pads the nine 3D pose/size
        # components to 16 entries. The trailing seven values carry no 3D geometry.
        self.points = tuple(source.points[:9] if len(source.points) == 16 else source.points)
        self._source = source

    @property
    def source(self) -> str | None:
        return self._source.source

    @property
    def metadata(self) -> Mapping[str, Any]:
        tracked = isinstance(self._source, CommonData.TrackedShape)
        return {
            "source": self.source,
            "occluded": self._source.occluded,
            "outside": self._source.outside,
            "track_id": self._source.track_id if tracked else None,
            "keyframe": self._source.keyframe if tracked else None,
        }

    @cached_property
    def geometry(self) -> CuboidGeometry | None:
        try:
            return CuboidGeometry.from_points(self.points)
        except (ValueError, TypeError) as error:
            logger.warning("Invalid cuboid %s: %s", self.reference, error)
            return None


class Cuboid3DBackend(QualityBackend):
    capabilities = CAPABILITIES

    def __init__(
        self, ds_provider: DatumaroJobDataProvider, gt_provider: DatumaroJobDataProvider
    ) -> None:
        self._ds_provider = ds_provider
        self._gt_provider = gt_provider
        self._similarities: dict[tuple[int, int], float] = {}

    @property
    def catalog(self) -> cdm.LabelCatalog:
        return self._gt_provider.label_catalog

    @property
    def ignored_attributes(self) -> Collection[str]:
        return Comparator.IGNORED_ATTRIBUTES

    @property
    def total_samples(self) -> int:
        return self._ds_provider.total_samples

    def iter_samples(self) -> Iterator[FrameComparisonSample]:
        def annotations(item, provider):
            return tuple(
                _CuboidView(view, provider)
                for view in item.annotations
                if isinstance(view, cdm.Cuboid)
                and not provider.get_source_annotation(view.native_annotation).outside
            )

        for ds_item in self._ds_provider.dataset:
            source_frame = self._ds_provider.get_source_frame_id(ds_item.frame_id)
            gt_item = self._gt_provider.dataset.get(str(source_frame), subset=ds_item.subset)
            if gt_item is None:
                continue
            try:
                yield FrameComparisonSample(
                    gt_annotations=annotations(gt_item, self._gt_provider),
                    ds_annotations=annotations(ds_item, self._ds_provider),
                    frame_id=ds_item.frame_id,
                )
            finally:
                self._clear_sample_cache()

    def _clear_sample_cache(self) -> None:
        self._similarities.clear()

    def prepare_sample(
        self, sample: ComparisonSample, *, requirement_type: QualityRequirementAnnotationType | str
    ) -> ComparisonSample:
        if requirement_type != QualityRequirementAnnotationType.CUBOID:
            raise AssertionError("3D quality comparison supports only cuboid requirements")
        return sample

    def compare(
        self,
        sample: ComparisonSample,
        *,
        requirement: EffectiveQualityRequirement,
        attribute_matcher: AttributeMatchingFunction,
    ) -> MatchingResults:
        comparisons = {}

        def distance(gt, ds):
            key = (id(gt), id(ds))
            if key not in comparisons:
                if key not in self._similarities:
                    gt_geometry, ds_geometry = gt.geometry, ds.geometry
                    # Keep invalid stored cuboids in the report as unmatched annotations.
                    self._similarities[key] = (
                        cuboid_iou(gt_geometry, ds_geometry)
                        if gt_geometry is not None and ds_geometry is not None
                        else 0.0
                    )
                comparisons[key] = PairwiseComparison(
                    geometry_similarity=self._similarities[key],
                    conflicting_attribute_names=attribute_matcher(gt, ds).conflicting_names,
                )
            return comparisons[key].similarity

        assert isinstance(requirement.iou_threshold, int | float)
        matches = AnnotationMatches(
            *match_segments(
                sample.gt_annotations,
                sample.ds_annotations,
                distance=distance,
                # Convex hull volume can round an exact match just below the inclusive cutoff.
                dist_thresh=max(0.0, requirement.iou_threshold - IOU_TOLERANCE),
            ),
            comparisons,
        )
        return MatchingResults(matches, matches, covered_annotations=[], group_comparisons=[])

    def close(self) -> None:
        self._clear_sample_cache()
