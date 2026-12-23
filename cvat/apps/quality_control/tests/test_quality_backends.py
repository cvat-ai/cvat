# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from __future__ import annotations

import ast
import json
import math
import unittest
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import datumaro as dm
import numpy as np
from attrs import evolve
from django.conf import settings
from fakeredis import FakeRedis
from pycocotools import mask as mask_utils
from rq import Queue, SimpleWorker
from rq.job import Job
from shapely.errors import ShapelyError

from cvat.apps.dataset_manager import data_model as cdm
from cvat.apps.dataset_manager.bindings import CommonData
from cvat.apps.dataset_manager.data_model.adapters.datumaro import adapt_annotation
from cvat.apps.engine.models import DimensionType, SourceType
from cvat.apps.engine.rq import BaseRQMeta
from cvat.apps.quality_control import data_providers, filters, models, quality_handlers
from cvat.apps.quality_control.attribute_comparison import CVAT_ATTRIBUTE_SPEC_IDS_ATTR
from cvat.apps.quality_control.backends import (
    ComparisonSample,
    FrameComparisonSample,
    QualityBackend,
    make_quality_backend,
)
from cvat.apps.quality_control.backends.datumaro import Datumaro2DBackend
from cvat.apps.quality_control.backends.datumaro.data_provider import (
    DatumaroJobDataProvider,
    _MemoizingAnnotationConverterFactory,
)
from cvat.apps.quality_control.backends.datumaro.matching import Comparator, DistanceComparator
from cvat.apps.quality_control.comparison_report import ComparisonReport, ComparisonReportParameters
from cvat.apps.quality_control.data_providers import JobDataProvider
from cvat.apps.quality_control.matching import (
    AnnotationMatches,
    GroupComparison,
    MatchingResults,
)
from cvat.apps.quality_control.quality_handlers import (
    DatasetQualityEstimator,
    EffectiveQualityRequirement,
    RequirementHandler,
)
from cvat.apps.quality_control.threshold_policy import parse_threshold_policy
from cvat.apps.redis_handler.serializers import RequestSerializer
from cvat.apps.redis_handler.utils import send_request_failed_signal

LINEAR_POLICY = {
    "type": "iou",
    "mode": "linear",
    "input": "gt.shape_area",
    "extrapolation": "clamp",
    "points": [{"x": 100, "y": 0.4}, {"x": 1000, "y": 0.9}],
}


def make_requirement(annotation_type="rectangle", **kwargs):
    return EffectiveQualityRequirement(
        name=annotation_type,
        enabled=True,
        filter="",
        annotation_type=annotation_type,
        target_metric=models.QualityTargetMetricType.parse("accuracy"),
        target_metric_threshold=0.8,
        **{
            "source_requirement_id": 1,
            "similarity_metric": models.DefaultComparisonSettings.get_default_similarity_metric(
                annotation_type
            ),
            **kwargs,
        },
    )


def make_item(*annotations, frame=0):
    return dm.DatasetItem(
        id=str(frame),
        annotations=annotations,
        media=dm.Image.from_numpy(data=np.zeros((50, 50, 3), dtype=np.uint8)),
    )


def make_provider(
    job_id: int,
    *items: dm.DatasetItem,
    labels: Sequence[cdm.Label] | None = None,
    source_frame_ids: Mapping[int, int] | None = None,
) -> DatumaroJobDataProvider:
    if labels is None:
        labels = (cdm.Label(10, "car", "any"), cdm.Label(20, "person", "any"))
    categories = dm.LabelCategories()
    for label in labels:
        categories.add(label.name, parent=label.parent)

    provider = DatumaroJobDataProvider.__new__(DatumaroJobDataProvider)
    provider.job_id = job_id
    provider._load_label_catalog = lambda: cdm.LabelCatalog(tuple(labels))
    native_dataset = dm.Dataset.from_iterable(
        items, categories={dm.AnnotationType.label: categories}
    )
    provider._make_dm_dataset = lambda extractor_class: native_dataset
    provider._annotation_memo = _MemoizingAnnotationConverterFactory()
    provider._source_frame_ids = dict(source_frame_ids or {})

    class JobData(list):
        db_instance = SimpleNamespace(
            segment=SimpleNamespace(task=SimpleNamespace(dimension=DimensionType.DIM_2D))
        )

    provider.job_data = JobData(items)

    def source(
        annotation: dm.Annotation,
    ) -> CommonData.Tag | CommonData.LabeledShape | CommonData.TrackedShape:
        if annotation.type == dm.AnnotationType.label:
            return CommonData.Tag(
                frame=0,
                label=annotation.label,
                attributes=[],
                source=SourceType.MANUAL,
                id=annotation.id,
            )
        shape_type = {dm.AnnotationType.bbox: "rectangle"}.get(
            annotation.type, annotation.type.name
        )
        if "track_id" in annotation.attributes:
            return CommonData.TrackedShape(
                type=shape_type,
                frame=0,
                points=[],
                occluded=False,
                outside=False,
                keyframe=False,
                attributes=[],
                track_id=annotation.attributes["track_id"],
                elements=[source(a) for a in getattr(annotation, "elements", ())],
                id=annotation.id,
            )
        return CommonData.LabeledShape(
            type=shape_type,
            frame=0,
            label=annotation.label,
            points=[],
            occluded=False,
            attributes=[],
            source=SourceType.MANUAL,
            id=annotation.id,
            elements=[source(a) for a in getattr(annotation, "elements", ())],
        )

    for item in items:
        for annotation in item.annotations:
            provider._annotation_memo.remember_conversion(source(annotation), [annotation])
    return provider


class TestDatumaroQualityBackend(unittest.TestCase):
    def compare(self, gt_item, ds_item, requirement=None, *, labels=None):
        requirement = requirement or make_requirement()
        gt_provider = make_provider(1, gt_item, labels=labels)
        ds_provider = make_provider(2, ds_item, labels=labels)
        backend = Datumaro2DBackend(ds_provider, gt_provider)
        iterator = backend.iter_samples()
        sample = next(iterator)
        handler = RequirementHandler.for_requirement(requirement, backend=backend)
        result = handler.match_annotations(sample)
        return result, backend, iterator, handler, sample

    def test_matching_and_pairwise_data_preserve_native_results(self) -> None:
        factories = {
            "rectangle": lambda label, id: dm.Bbox(1, 1, 10, 10, label=label, id=id),
            "polygon": lambda label, id: dm.Polygon(
                [1, 1, 11, 1, 11, 11, 1, 11], label=label, id=id
            ),
            "mask": lambda label, id: dm.Mask(
                np.ones((50, 50), dtype=bool, order="F"), label=label, id=id
            ),
            "ellipse": lambda label, id: dm.Ellipse(1, 1, 11, 11, label=label, id=id),
            "polyline": lambda label, id: dm.PolyLine([1, 1, 11, 11], label=label, id=id),
            "points": lambda label, id: dm.Points([1, 1, 11, 11], label=label, id=id),
            "tag": lambda label, id: dm.Label(label=label, id=id),
        }
        for target, factory in factories.items():
            for ds_label in (0, 1):
                with self.subTest(target=target, ds_label=ds_label):
                    gt_item = make_item(factory(0, 11))
                    ds_item = make_item(factory(ds_label, 22))
                    requirement = make_requirement(target)
                    result, backend, iterator, handler, sample = self.compare(
                        gt_item, ds_item, requirement
                    )
                    for annotation in (*sample.gt_annotations, *sample.ds_annotations):
                        self.assertIsInstance(annotation, requirement.comparison_annotation_type)
                        self.assertEqual(annotation.annotation_type, target)
                    native = Comparator(
                        backend._gt_provider.dataset.native_dataset.categories(),
                        settings=backend._comparison_parameters(requirement),
                    ).match_annotations(gt_item, ds_item)
                    adapted = backend.compare(
                        sample, requirement=requirement, attribute_matcher=handler._match_attrs
                    )
                    for native_matches, adapted_matches in (
                        (native["all_ann_types"], adapted.all_ann_types),
                        (native["all_shape_ann_types"], adapted.all_shape_ann_types),
                    ):
                        for original, converted in zip(native_matches[:4], adapted_matches[:4]):

                            def ids(objects):
                                return [
                                    tuple(a.id for a in v) if isinstance(v, tuple) else v.id
                                    for v in objects
                                ]

                            self.assertEqual(ids(original), ids(converted))
                        self.assertEqual(
                            list(native_matches[4].values()),
                            list(adapted_matches.comparisons.values()),
                        )
                    for pair in result.matched_pairs:
                        self.assertEqual([a.reference.job_id for a in pair], [1, 2])
                        self.assertEqual([a.reference.obj_id for a in pair], [11, 22])
                    iterator.close()

    def test_conflicts_and_matrix_keep_source_identity(self):
        result, _, iterator, _, _ = self.compare(
            make_item(dm.Bbox(1, 1, 10, 10, label=0, id=11), dm.Bbox(30, 30, 5, 5, label=0, id=12)),
            make_item(dm.Bbox(1, 1, 10, 10, label=1, id=11), dm.Bbox(40, 40, 5, 5, label=1, id=23)),
        )
        conflicts = result.summary.conflicts
        self.assertEqual(
            [str(c.type) for c in conflicts],
            ["missing_annotation", "extra_annotation", "mismatching_label"],
        )
        self.assertEqual(
            [[(a.job_id, a.obj_id) for a in c.annotation_ids] for c in conflicts],
            [[(1, 12)], [(2, 23)], [(2, 11), (1, 11)]],
        )
        np.testing.assert_array_equal(
            result.summary.confusion_matrix.rows, [[0, 0, 0], [1, 0, 1], [1, 0, 0]]
        )
        iterator.close()

    def test_filters_and_attribute_rules_do_not_modify_cached_annotations(self) -> None:
        attrs_gt = {
            "text": "hello",
            "source": "generated",
            CVAT_ATTRIBUTE_SPEC_IDS_ATTR: {"text": 50},
        }
        attrs_ds = {**attrs_gt, "text": "world"}
        gt = make_item(dm.Bbox(1, 1, 10, 10, label=0, id=1, attributes=attrs_gt))
        ds = make_item(dm.Bbox(1, 1, 10, 10, label=0, id=2, attributes=attrs_ds))
        requirement = make_requirement(
            attribute_comparison={"rules": [{"spec_id": 50, "enabled": True}]}
        )
        result, backend, iterator, _, sample = self.compare(gt, ds, requirement)
        self.assertEqual(result.summary.annotation_summary.valid_count, 0)
        self.assertEqual(result.summary.annotation_summary.missing_count, 1)
        self.assertEqual(result.summary.annotation_summary.extra_count, 1)
        requirement.filter = json.dumps(
            {
                "and": [
                    {"==": [{"var": "shape.attribute.name"}, "text"]},
                    {"==": [{"var": "shape.attribute.value"}, "hello"]},
                    {"==": [{"var": "shape.source"}, "manual"]},
                    {"==": [{"var": "shape.type"}, "rectangle"]},
                    {">": [{"var": "shape.area"}, 50]},
                ]
            }
        )
        handler = RequirementHandler.for_requirement(requirement, backend=backend)
        selected, _ = handler._filter_sample(sample)
        self.assertEqual([a.id for a in selected.gt_annotations], [1])
        self.assertEqual(list(selected.ds_annotations), [])
        self.assertEqual(gt.annotations[0].attributes, attrs_gt)
        self.assertEqual(ds.annotations[0].attributes, attrs_ds)
        iterator.close()

    def test_skeleton_preparation_preserves_element_and_track_references(self) -> None:
        labels = (
            cdm.Label(10, "person", "skeleton"),
            cdm.Label(11, "head", "points", parent="person"),
        )
        for tracked in (False, True):
            with self.subTest(tracked=tracked):
                attributes = {"source": "generated", **({"track_id": 100} if tracked else {})}
                point = dm.Points(
                    [10, 10], label=1, id=20, attributes={"track_id": 200} if tracked else {}
                )
                skeleton = dm.Skeleton([point], label=0, id=10, attributes=attributes)
                provider = make_provider(1, make_item(skeleton), labels=labels)
                backend = Datumaro2DBackend(provider, provider)
                iterator = backend.iter_samples()
                original = next(iterator)
                prepared = backend.prepare_sample(
                    original,
                    requirement_type=models.QualityRequirementAnnotationType.SKELETON_KEYPOINT,
                )
                view = prepared.gt_annotations[0]
                self.assertIsInstance(view, cdm.Points)
                self.assertEqual(
                    view.reference,
                    cdm.AnnotationReference(
                        200 if tracked else 20, 1, "track" if tracked else "shape", "points"
                    ),
                )
                self.assertEqual(view.source, SourceType.MANUAL)
                self.assertNotIn("source", view.attributes)
                self.assertEqual(point.group, 0)
                requirement = make_requirement("skeleton_keypoint")
                conditions = [
                    {"==": [{"var": "shape.skeleton.label"}, "person"]},
                    {"==": [{"var": "shape.skeleton.source"}, "manual"]},
                ]
                if tracked:
                    conditions.append({"==": [{"var": "shape.track.source"}, "manual"]})
                requirement.filter = json.dumps({"and": conditions})
                handler = RequirementHandler.for_requirement(requirement, backend=backend)
                selected, _ = handler._filter_sample(prepared)
                self.assertEqual(list(selected.gt_annotations), [view])
                iterator.close()

    def test_empty_sample_and_report_round_trip(self):
        for gt_item, ds_item in (
            (make_item(), make_item()),
            (make_item(), make_item(dm.Label(label=0, id=1))),
        ):
            with self.subTest(ds_count=len(ds_item.annotations)):
                gt = make_provider(1, gt_item)
                ds = make_provider(2, ds_item)
                report = DatasetQualityEstimator(
                    ds,
                    gt,
                    requirements=[make_requirement("tag")],
                    report_parameters=ComparisonReportParameters(),
                ).generate_report()
                restored = ComparisonReport.from_json(report.to_json())
                self.assertEqual(json.loads(report.to_json()), json.loads(restored.to_json()))
                self.assertEqual(report.comparison_summary.frames, [0])
                summary = report.groups["tag"].comparison_summary
                self.assertEqual(
                    str(summary.calculation.status),
                    "computed" if ds_item.annotations else "not_computed",
                )
                self.assertEqual(summary.score, 0 if ds_item.annotations else None)

    def test_provider_cleanup_does_not_materialize_a_dataset(self) -> None:
        provider = DatumaroJobDataProvider.__new__(DatumaroJobDataProvider)
        provider._annotation_memo = _MemoizingAnnotationConverterFactory()
        with mock.patch.object(provider, "_make_dm_dataset", side_effect=AssertionError):
            provider.close()
            provider.close()
        self.assertNotIn("dm_dataset", provider.__dict__)
        self.assertNotIn("dataset", provider.__dict__)

    def test_provider_returns_cdm_data_and_direct_source_references(self):
        provider = make_provider(2, make_item(dm.Bbox(1, 1, 10, 10, id=11, label=0)))
        dataset = provider.dataset
        self.assertIsInstance(dataset, cdm.Dataset)
        self.assertIs(provider.dataset, dataset)
        self.assertIs(provider.label_catalog, dataset.label_catalog)
        annotation = next(iter(dataset)).annotations[0]
        self.assertIsInstance(annotation, cdm.Annotation)
        self.assertIs(annotation.reference.type, cdm.AnnotationReferenceType.SHAPE)
        self.assertEqual((annotation.reference.job_id, annotation.reference.obj_id), (2, 11))
        provider.close()
        self.assertNotIn("dataset", provider.__dict__)
        self.assertNotIn("dm_dataset", provider.__dict__)
        self.assertEqual(provider._annotation_memo._annotation_mapping, {})

    def test_group_and_coverage_checks_use_original_references(self):
        gt = make_item(
            dm.Bbox(0, 0, 20, 20, id=1, label=0, group=1),
            dm.Bbox(30, 30, 10, 10, id=2, label=0, group=1),
        )
        ds = make_item(
            dm.Bbox(0, 0, 20, 20, id=11, label=0),
            dm.Bbox(30, 30, 10, 10, id=12, label=0),
        )
        result, _, iterator, _, _ = self.compare(gt, ds)
        self.assertEqual(
            [c.type for c in result.summary.conflicts],
            [models.AnnotationConflictType.MISMATCHING_GROUPS],
        )
        self.assertEqual(result.summary.annotation_summary.valid_count, 2)
        iterator.close()

        # z_order determines which annotation is covered. It is not a filter or
        # matching attribute, and the covered object's server ID must survive.
        result, _, iterator, _, _ = self.compare(
            make_item(),
            make_item(
                dm.Bbox(5, 5, 5, 5, id=13, label=0, z_order=0),
                dm.Bbox(0, 0, 20, 20, id=14, label=0, z_order=1),
            ),
        )
        covered = [
            c
            for c in result.summary.conflicts
            if c.type == models.AnnotationConflictType.COVERED_ANNOTATION
        ]
        self.assertEqual(
            [[(a.job_id, a.obj_id) for a in c.annotation_ids] for c in covered], [[(2, 13)]]
        )
        iterator.close()

    def test_disabled_group_and_coverage_checks_skip_backend_computations(self):
        with (
            mock.patch.object(Comparator, "find_groups") as find_groups,
            mock.patch.object(Comparator, "find_covered") as find_covered,
        ):
            result, _, iterator, _, _ = self.compare(
                make_item(dm.Bbox(0, 0, 20, 20, id=1, label=0)),
                make_item(dm.Bbox(0, 0, 20, 20, id=11, label=0)),
                make_requirement(compare_groups=False, check_covered_annotations=False),
            )
            try:
                self.assertEqual(result.summary.conflicts, [])
                find_groups.assert_not_called()
                find_covered.assert_not_called()
            finally:
                iterator.close()

    def test_skeleton_and_keypoint_targets_keep_distinct_matching_units(self):
        labels = (
            cdm.Label(10, "person", "skeleton"),
            cdm.Label(11, "head", "points", parent="person"),
            cdm.Label(12, "foot", "points", parent="person"),
        )

        def skeleton(annotation_id):
            return dm.Skeleton(
                [
                    dm.Points([10, 10], label=1, id=annotation_id + 1),
                    dm.Points([20, 20], label=2, id=annotation_id + 2),
                ],
                label=0,
                id=annotation_id,
            )

        for target, count in (("skeleton", 1), ("skeleton_keypoint", 2)):
            with self.subTest(target=target):
                result, _, iterator, _, _ = self.compare(
                    make_item(skeleton(10)),
                    make_item(skeleton(20)),
                    make_requirement(target),
                    labels=labels,
                )
                self.assertEqual(result.summary.annotation_summary.valid_count, count)
                self.assertEqual(len(result.matched_pairs), count)
                self.assertEqual(result.summary.conflicts, [])
                iterator.close()

    def test_multiple_requirements_and_frames_preserve_sources_and_counts(self) -> None:
        gt = make_provider(
            1,
            make_item(dm.Bbox(1, 1, 10, 10, id=1, label=0)),
            make_item(dm.Label(id=2, label=1), frame=1),
        )
        ds = make_provider(
            2,
            make_item(dm.Bbox(1, 1, 10, 10, id=11, label=0)),
            make_item(dm.Label(id=12, label=1), frame=1),
        )
        report = DatasetQualityEstimator(
            ds,
            gt,
            requirements=[make_requirement(), make_requirement("tag")],
            report_parameters=ComparisonReportParameters(),
        ).generate_report()
        self.assertEqual(report.comparison_summary.frames, [0, 1])
        for target in ("rectangle", "tag"):
            self.assertEqual(report.groups[target].comparison_summary.score, 1)
        self.assertEqual(report.get_conflicts(), [])
        self.assertEqual(len(list(ds.dataset.native_dataset)[0].annotations), 1)

    def test_honeypots_are_compared_with_their_validation_frames(self) -> None:
        # https://github.com/cvat-ai/cvat/pull/11613
        gt = make_provider(1, make_item(dm.Bbox(1, 1, 10, 10, id=1, label=0), frame=5))
        ds = make_provider(
            2,
            make_item(dm.Bbox(1, 1, 10, 10, id=11, label=0), frame=0),
            make_item(dm.Bbox(30, 30, 10, 10, id=12, label=0), frame=2),
            source_frame_ids={0: 5, 2: 5},
        )

        report = DatasetQualityEstimator(
            ds,
            gt,
            requirements=[make_requirement()],
            report_parameters=ComparisonReportParameters(),
        ).generate_report()

        self.assertEqual(report.comparison_summary.frames, [0, 2])
        self.assertEqual(
            sorted(
                (conflict.frame_id, conflict.type.value)
                for conflict in report.get_conflicts()
                if conflict.annotation_ids[0].job_id == 2
            ),
            [(2, "extra_annotation")],
        )

    def test_total_samples_counts_the_job_not_only_compared_frames(self):
        gt = make_provider(1, make_item(frame=1))
        ds = make_provider(2, make_item(frame=1))
        ds.job_data.extend([None] * 9)
        backend = Datumaro2DBackend(ds, gt)
        self.assertEqual(ds.total_samples, 10)
        self.assertEqual(backend.total_samples, 10)
        self.assertEqual(len(list(backend.iter_samples())), 1)

        report = DatasetQualityEstimator(
            ds,
            gt,
            requirements=[make_requirement()],
            report_parameters=ComparisonReportParameters(),
        ).generate_report()
        summary = json.loads(report.to_json())["comparison_summary"]
        self.assertEqual(summary["total_frames"], 10)
        self.assertEqual(summary["frames"], [1])
        self.assertNotIn("total_samples", summary)

    def test_backend_releases_sample_state_after_comparison_error(self):
        gt = make_provider(1, make_item())
        ds = make_provider(2, make_item())
        estimator = DatasetQualityEstimator(
            ds,
            gt,
            requirements=[make_requirement()],
            report_parameters=ComparisonReportParameters(),
        )
        with mock.patch.object(
            estimator._backend, "compare", side_effect=RuntimeError("comparison failed")
        ):
            with self.assertRaisesRegex(RuntimeError, "comparison failed"):
                estimator.generate_report()
        self.assertEqual(estimator._backend._views, {})
        self.assertIsNone(estimator._backend._native_items)

    def test_audio_is_not_enabled_by_the_new_contract(self):
        provider = mock.Mock()
        provider.dimension = DimensionType.DIM_1D
        with self.assertRaisesRegex(ValueError, "only supported for 2D"):
            make_quality_backend(provider, provider)


def generate_report_with_nonfinite_gt():
    return DatasetQualityEstimator(
        make_provider(2, make_item(frame=7)),
        make_provider(1, make_item(dm.Bbox(0, 0, math.nan, 10, label=0), frame=7)),
        requirements=[make_requirement(iou_threshold=parse_threshold_policy(LINEAR_POLICY))],
        report_parameters=ComparisonReportParameters(),
    ).generate_report()


class TestAdaptiveShapeAreas(unittest.TestCase):
    def _polygon_group_area(self, polygons):
        backend = Datumaro2DBackend(mock.Mock(), mock.Mock())
        annotations = [
            adapt_annotation(polygon, reference_getter=mock.Mock()) for polygon in polygons
        ]
        return backend.shape_area(annotations)

    def _report(self, gt, ds, *, annotation_type="rectangle", policy=None):
        requirement = make_requirement(
            annotation_type,
            iou_threshold=parse_threshold_policy(policy if policy is not None else LINEAR_POLICY),
        )
        return DatasetQualityEstimator(
            make_provider(2, *ds),
            make_provider(1, *gt),
            requirements=[requirement],
            report_parameters=ComparisonReportParameters(),
        ).generate_report()

    def test_invalid_area_fails_report_even_without_matching_candidates(self):
        for width in [-1, math.nan, math.inf, -math.inf]:
            with (
                self.subTest(width=width),
                self.assertRaisesRegex(
                    ValueError, "requirement 'rectangle' on frame '7': invalid ground-truth"
                ),
            ):
                self._report(
                    [make_item(dm.Bbox(0, 0, width, 10, label=0), frame=7)],
                    [make_item(frame=7)],
                )

    def test_zero_area_is_unmatched_and_report_is_computed(self):
        valid = dm.Bbox(5, 5, 10, 10, label=0)
        report = self._report(
            [make_item(dm.Bbox(0, 0, 0, 10, label=0)), make_item(valid, frame=1)],
            [make_item(valid.wrap()), make_item(valid.wrap(), frame=1)],
        )
        summary = report.groups["rectangle"].comparison_summary
        self.assertEqual(str(summary.calculation.status), "computed")
        self.assertAlmostEqual(summary.score, 1 / 3)
        self.assertEqual(report.comparison_summary.requirements.not_computed_count, 0)

    def test_polygon_union_failure_has_context_and_preserves_cause(self):
        polygons = [
            dm.Polygon([0, 0, 4, 0, 4, 4, 0, 4], label=0, group=1),
            dm.Polygon([2, 0, 6, 0, 6, 4, 2, 4], label=0, group=1),
        ]
        cause = ShapelyError("Internal geometry failure")
        with (
            mock.patch(
                "cvat.apps.quality_control.backends.datumaro.backend.make_valid",
                side_effect=cause,
            ),
            self.assertRaisesRegex(
                ValueError, "requirement 'polygon' on frame '3': invalid ground-truth"
            ) as caught,
        ):
            self._report(
                [make_item(*polygons, frame=3)],
                [make_item(*(polygon.wrap() for polygon in polygons), frame=3)],
                annotation_type="polygon",
            )
        self.assertIs(caught.exception.__cause__, cause)

    def test_invalid_area_fails_background_request_with_public_message(self):
        connection = FakeRedis()
        self.addCleanup(connection.close)
        queue = Queue(settings.CVAT_QUEUES.QUALITY_REPORTS.value, connection=connection)
        job = queue.enqueue(
            generate_report_with_nonfinite_gt, on_failure=send_request_failed_signal
        )
        worker = SimpleWorker([queue], connection=connection, prepare_for_work=False)
        with mock.patch.object(worker, "handle_exception"):
            self.assertFalse(worker.perform_job(job, queue))

        failed_job = Job.fetch(job.id, connection=connection)
        self.assertTrue(failed_job.is_failed)
        serializer = RequestSerializer()
        serializer._base_rq_job_meta = BaseRQMeta.for_job(failed_job)
        self.assertEqual(
            serializer.get_message(failed_job),
            "ValueError: Cannot compute linear IoU threshold for requirement 'rectangle' "
            "on frame '7': invalid ground-truth shape area or geometry.\n",
        )

    def test_self_intersecting_polygon_group_uses_repaired_union_area(self):
        polygons = [
            dm.Polygon([0, 0, 4, 4, 0, 4, 4, 0], label=0, group=1),
            dm.Polygon([2, 0, 6, 0, 6, 4, 2, 4], label=0, group=1),
        ]
        # The bowtie has area 8; the rectangle has area 16 and overlaps it by 4.
        self.assertEqual(self._polygon_group_area(polygons), 20)
        report = self._report(
            [make_item(*polygons)],
            [make_item(*(polygon.wrap() for polygon in polygons))],
            annotation_type="polygon",
        )
        self.assertEqual(report.groups["polygon"].comparison_summary.score, 1)

    def test_polygon_group_hole_area_does_not_depend_on_ring_direction(self):
        exterior = [(0, 0), (10, 0), (10, 10), (0, 10), (0, 0)]
        interior = [(2, 2), (8, 2), (8, 8), (2, 8), (2, 2)]
        for reverse_interior in (False, True):
            with self.subTest(reverse_interior=reverse_interior):
                ring = interior[::-1] if reverse_interior else interior
                # Connect the hole to the exterior with a zero-width cut.
                points = [
                    coordinate for point in exterior + ring + [exterior[0]] for coordinate in point
                ]
                polygons = [
                    dm.Polygon(points),
                    dm.Polygon([3, 3, 7, 3, 7, 7, 3, 7]),
                ]
                # The outer square (100) minus the hole (36), partially filled by 16.
                self.assertEqual(self._polygon_group_area(polygons), 80)

    def test_ellipses_use_individual_thresholds(self):
        report = self._report(
            [make_item(dm.Ellipse(0, 0, 10, 10, label=0), dm.Ellipse(20, 20, 40, 40, label=0))],
            [make_item(dm.Ellipse(0, 0, 8, 10, label=0), dm.Ellipse(20, 20, 36, 40, label=0))],
            annotation_type="ellipse",
            policy={**LINEAR_POLICY, "points": [{"x": 100, "y": 0.4}, {"x": 300, "y": 0.95}]},
        )
        self.assertAlmostEqual(report.groups["ellipse"].comparison_summary.score, 1 / 3)

    def test_linear_iou_policy_is_not_applied_to_boundary_f(self):
        # the shapes are matched by Boundary F, but would not pass the IoU threshold
        requirement = make_requirement(
            "rectangle",
            similarity_metric=models.ShapeSimilarityMetricType.BOUNDARY_F,
            boundary_f_tolerance=2,
            boundary_f_threshold=0.3,
            iou_threshold=parse_threshold_policy(
                {**LINEAR_POLICY, "points": [{"x": 100, "y": 1.0}, {"x": 1000, "y": 1.0}]}
            ),
        )
        report = DatasetQualityEstimator(
            make_provider(2, make_item(dm.Bbox(9, 5, 20, 20, label=0))),
            make_provider(1, make_item(dm.Bbox(5, 5, 20, 20, label=0))),
            requirements=[requirement],
            report_parameters=ComparisonReportParameters(),
        ).generate_report()

        self.assertEqual(report.groups["rectangle"].comparison_summary.score, 1)

    def test_ellipse_area_matches_its_mask(self):
        ellipse = dm.Ellipse(5, 5, 25, 15, label=0, attributes={"rotation": 35})
        polygon = DistanceComparator.to_polygon(ellipse)
        rle = mask_utils.merge(mask_utils.frPyObjects([polygon.points], 50, 50))
        provider = make_provider(1, make_item(ellipse, dm.RleMask(rle, label=0)))
        backend = Datumaro2DBackend(provider, provider)
        samples = backend.iter_samples()
        sample = next(samples)
        try:
            self.assertEqual(
                backend.shape_area([sample.gt_annotations[0]]),
                backend.shape_area([sample.gt_annotations[1]]),
            )
        finally:
            samples.close()


class TestQualityBackendBoundary(unittest.TestCase):
    def test_frame_sample_requires_a_frame_and_preserves_it_when_filtered(self):
        with self.assertRaises(TypeError):
            FrameComparisonSample((), (), frame_id=None)
        sample = FrameComparisonSample((), (), frame_id=7)
        filtered = evolve(sample, ds_annotations=[])
        self.assertIsInstance(filtered, FrameComparisonSample)
        self.assertEqual(filtered.frame_id, 7)

    def test_frame_report_rejects_a_generic_sample_and_closes_backend(self):
        backend = mock.Mock(spec=QualityBackend)
        backend.iter_samples.return_value = iter([ComparisonSample((), ())])
        with mock.patch.object(quality_handlers, "make_quality_backend", return_value=backend):
            estimator = DatasetQualityEstimator(
                mock.Mock(),
                mock.Mock(),
                requirements=[],
                report_parameters=ComparisonReportParameters(),
            )
        with self.assertRaisesRegex(ValueError, "Only frame comparison reports"):
            estimator.generate_report()
        backend.close.assert_called_once_with()

    def test_filters_accept_new_annotation_types_and_their_subclasses(self):
        class Event(cdm.Annotation):
            annotation_type = "event"
            id = 1
            label = None
            attributes = {}
            reference = cdm.AnnotationReference(1, 1, "tag")
            source = None
            group = 0
            score = 1.0

        class DerivedEvent(Event):
            pass

        annotation_filter = filters.RequirementJsonLogicFilter(
            expression=json.dumps({"==": [{"var": "shape.type"}, "event"]}),
            catalog=cdm.LabelCatalog(()),
            included_annotation_types=[Event],
        )
        event = DerivedEvent()
        self.assertTrue(annotation_filter.matches_annotation(event))
        self.assertIsNone(annotation_filter.build_shape_context_for_annotation(event).area)
        tag = adapt_annotation(dm.Label(label=0), reference_getter=mock.Mock())
        self.assertFalse(annotation_filter.matches_annotation(tag))

    def test_filters_preserve_area_for_2d_annotations_and_none_for_other_types(self):
        annotation_filter = filters.RequirementJsonLogicFilter(
            expression="",
            catalog=cdm.LabelCatalog(()),
            included_annotation_types=[cdm.Annotation],
        )
        for native, expected_area in (
            (dm.Bbox(1, 2, 10, 20), 200),
            (dm.PolyLine([0, 0, 10, 20]), 0),
            (dm.Label(label=0), None),
            (dm.Cuboid3d(position=[0, 0, 0]), None),
        ):
            with self.subTest(annotation_type=native.type):
                annotation = adapt_annotation(native, reference_getter=mock.Mock())
                context = annotation_filter.build_shape_context_for_annotation(annotation)
                self.assertEqual(context.area, expected_area)

    def test_backend_requires_an_implementation(self):
        self.assertRaises(TypeError, QualityBackend)
        self.assertRaises(TypeError, JobDataProvider, 1)

    def test_common_handler_accepts_annotations_without_native_geometry(self):
        class PlainAnnotation(cdm.Rectangle):
            id = 1
            label = 0
            attributes = {}
            reference = cdm.AnnotationReference(1, 1, "shape", "rectangle")
            source = None
            group = 0
            score = 1.0

            def get_area(self):
                return 100.0

        gt = PlainAnnotation()
        ds = PlainAnnotation()
        ds.id = 2
        ds.reference = cdm.AnnotationReference(2, 2, "shape", "rectangle")
        backend = mock.Mock()
        backend.catalog = cdm.LabelCatalog((cdm.Label(1, "car", "rectangle"),))
        backend.ignored_attributes = ()
        backend.prepare_sample.side_effect = lambda sample, **kwargs: sample
        backend.compare.return_value = MatchingResults(
            all_ann_types=AnnotationMatches([(gt, ds)], [], [], [], {}),
            all_shape_ann_types=AnnotationMatches([(gt, ds)], [], [], [], {}),
            covered_annotations=[],
            group_comparisons=[],
        )
        handler = RequirementHandler.for_requirement(make_requirement(), backend=backend)
        result = handler.match_annotations(FrameComparisonSample([gt], [ds], frame_id=0))
        self.assertEqual(result.summary.score, 1)
        self.assertEqual(result.summary.conflicts, [])

    def test_handler_builds_group_and_coverage_conflicts_from_comparison_data(self):
        class PlainAnnotation(cdm.Rectangle):
            id = 1
            label = 0
            attributes = {}
            reference = cdm.AnnotationReference(1, 1, "shape", "rectangle")
            source = None
            group = 0
            score = 1.0

            def get_area(self):
                return 100.0

        gt = PlainAnnotation()
        ds = PlainAnnotation()
        ds.id = 2
        ds.reference = cdm.AnnotationReference(2, 2, "shape", "rectangle")
        backend = mock.Mock()
        backend.catalog = cdm.LabelCatalog((cdm.Label(1, "car", "rectangle"),))
        backend.ignored_attributes = ()
        backend.prepare_sample.side_effect = lambda sample, **kwargs: sample
        handler = RequirementHandler.for_requirement(make_requirement(), backend=backend)

        for gt_size, ds_size, groups_match, expected_conflict in (
            (1, 1, True, False),
            (2, 2, True, False),
            (2, 3, True, False),
            (1, 2, True, True),
            (2, 2, False, True),
            (1, 2, False, True),
        ):
            with self.subTest(gt_size=gt_size, ds_size=ds_size, groups_match=groups_match):
                backend.compare.return_value = MatchingResults(
                    all_ann_types=AnnotationMatches([(gt, ds)], [], [], [], {}),
                    all_shape_ann_types=AnnotationMatches([(gt, ds)], [], [], [], {}),
                    covered_annotations=[ds],
                    group_comparisons=[GroupComparison(gt, ds, gt_size, ds_size, groups_match)],
                )
                result = handler.match_annotations(FrameComparisonSample([gt], [ds], frame_id=7))
                conflicts = result.summary.conflicts
                expected_types = [models.AnnotationConflictType.COVERED_ANNOTATION]
                if expected_conflict:
                    expected_types.append(models.AnnotationConflictType.MISMATCHING_GROUPS)
                self.assertEqual([c.type for c in conflicts], expected_types)
                self.assertTrue(all(c.frame_id == 7 for c in conflicts))
                self.assertEqual(
                    [(a.job_id, a.obj_id) for a in conflicts[0].annotation_ids], [(2, 2)]
                )
                if expected_conflict:
                    self.assertEqual(
                        [(a.job_id, a.obj_id) for a in conflicts[1].annotation_ids],
                        [(2, 2), (1, 1)],
                    )

    def test_shared_modules_do_not_import_datumaro(self):
        for module in (data_providers, filters, quality_handlers):
            with self.subTest(module=module.__name__):
                tree = ast.parse(Path(module.__file__).read_text())
                for node in ast.walk(tree):
                    if isinstance(node, ast.Import):
                        self.assertFalse(
                            any(alias.name.startswith("datumaro") for alias in node.names)
                        )
                    elif isinstance(node, ast.ImportFrom):
                        self.assertFalse((node.module or "").startswith("datumaro"))
