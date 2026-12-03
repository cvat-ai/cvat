# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import math
import textwrap
from collections.abc import Iterable, Iterator, Mapping
from enum import Enum
from typing import Any

from django.conf import settings as django_settings
from django.db import models as django_models
from django.db import transaction
from drf_spectacular.utils import extend_schema_field, extend_schema_serializer
from rest_framework import fields, serializers

from cvat.apps.engine import field_validation
from cvat.apps.engine import serializers as engine_serializers
from cvat.apps.engine.filters import JsonLogicFilter
from cvat.apps.engine.models import AttributeSpec
from cvat.apps.engine.serializers import WriteOnceMixin
from cvat.apps.quality_control import models
from cvat.apps.quality_control.attribute_comparators import get_attribute_comparator_names
from cvat.apps.quality_control.attribute_comparison import (
    attribute_comparison_may_compare,
    normalize_attribute_comparison,
)
from cvat.apps.quality_control.backends.capabilities import get_backend_capabilities
from cvat.apps.quality_control.comparison_report import (
    RequirementCalculationReason,
    RequirementCalculationStatus,
)
from cvat.apps.quality_control.filters import RequirementJsonLogicFilter
from cvat.apps.quality_control.threshold_policy import (
    ADAPTIVE_IOU_TYPES,
    MAX_THRESHOLD_POINTS,
    ThresholdPolicyMode,
)
from cvat.utils import django_database as db_utils


class AnnotationIdSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.AnnotationId
        fields = ("obj_id", "job_id", "type", "shape_type")
        read_only_fields = fields


class AnnotationConflictRequirementSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(read_only=True)


class QualityConflictsListQuerySerializer(serializers.Serializer):
    requirement_id = serializers.IntegerField(
        min_value=1,
        required=False,
        help_text="Only include conflicts associated with this requirement id",
    )


class AnnotationConflictSerializer(serializers.ModelSerializer):
    annotation_ids = AnnotationIdSerializer(many=True)
    attribute_names = serializers.ListField(child=serializers.CharField(), read_only=True)
    requirements = AnnotationConflictRequirementSerializer(many=True, read_only=True)

    class Meta:
        model = models.AnnotationConflict
        fields = (
            "id",
            "frame",
            "type",
            "annotation_ids",
            "report_id",
            "severity",
            "attribute_names",
            "requirements",
        )
        read_only_fields = fields


class QualityReportTasksSummarySerializer(serializers.Serializer):
    total = serializers.IntegerField(source="total_count", help_text="Total task count")
    custom = serializers.IntegerField(
        source="custom_count", help_text="Tasks with individual settings"
    )
    not_configured = serializers.IntegerField(
        source="not_configured_count", help_text="Tasks with validation not configured"
    )
    excluded = serializers.IntegerField(
        source="excluded_count", help_text="Tasks excluded by filters"
    )
    included = serializers.IntegerField(
        source="included_count",
        help_text="Included task count = total - custom - non_configured - excluded",
    )
    completed = serializers.IntegerField(
        source="completed_count", help_text="Tasks with all enabled requirements met"
    )


class QualityReportJobsSummarySerializer(serializers.Serializer):
    total = serializers.IntegerField(
        source="total_count", help_text="Non-GT jobs in included tasks"
    )
    excluded = serializers.IntegerField(
        source="excluded_count", help_text="Jobs excluded by filters"
    )
    not_checkable = serializers.IntegerField(
        source="not_checkable_count", help_text="Included jobs without validation frames"
    )
    included = serializers.IntegerField(
        source="included_count", help_text="Included job count = total - excluded"
    )
    completed = serializers.IntegerField(
        source="completed_count", help_text="Jobs with all enabled requirements met"
    )


class QualityReportScoreComponentsSerializer(serializers.Serializer):
    valid_count = serializers.IntegerField()
    missing_count = serializers.IntegerField()
    extra_count = serializers.IntegerField()


class QualityReportRequirementCalculationSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=RequirementCalculationStatus)
    reason = serializers.ChoiceField(
        choices=RequirementCalculationReason,
        allow_null=True,
        required=False,
    )

    def to_representation(self, instance: object) -> dict[str, Any]:
        representation = super().to_representation(instance)
        if representation.get("reason") is None:
            representation.pop("reason", None)

        return representation


class QualityReportRequirementSummaryItemSerializer(serializers.Serializer):
    requirement_id = serializers.IntegerField(allow_null=True)
    name = serializers.CharField()
    metric = serializers.ChoiceField(choices=models.QUALITY_TARGET_METRIC_CHOICES)
    score = serializers.FloatField(allow_null=True)
    score_components = QualityReportScoreComponentsSerializer()
    calculation = QualityReportRequirementCalculationSerializer()
    threshold = serializers.FloatField()


class QualityReportRequirementsSummarySerializer(serializers.Serializer):
    total = serializers.IntegerField(source="total_count")
    enabled = serializers.IntegerField(source="enabled_count")
    completed = serializers.IntegerField(source="completed_count")
    not_computed = serializers.IntegerField(source="not_computed_count")
    items = QualityReportRequirementSummaryItemSerializer(many=True)


class QualityReportConfusionMatrixAxesSerializer(serializers.Serializer):
    cols = serializers.CharField()
    rows = serializers.CharField()


class QualityReportTargetMetricValuesSerializer(serializers.Serializer):
    micro = serializers.FloatField(allow_null=True)
    mean = serializers.FloatField(allow_null=True)
    label = serializers.FloatField(allow_null=True)


class QualityReportTargetMetricSummarySerializer(serializers.Serializer):
    metric = serializers.ChoiceField(choices=[metric.value for metric in models.QualityMetric])
    aggregation = serializers.ChoiceField(
        choices=[aggregation.value for aggregation in models.QualityMetricAggregation]
    )
    values = QualityReportTargetMetricValuesSerializer()
    worst_labels = serializers.ListField(child=serializers.CharField())


class QualityReportConfusionMatrixSerializer(serializers.Serializer):
    labels = serializers.ListField(child=serializers.CharField())
    rows = serializers.ListField(child=serializers.ListField(child=serializers.IntegerField()))
    axes = QualityReportConfusionMatrixAxesSerializer()
    precision = serializers.ListField(child=serializers.FloatField(), allow_null=True)
    recall = serializers.ListField(child=serializers.FloatField(), allow_null=True)
    accuracy = serializers.ListField(child=serializers.FloatField(), allow_null=True)
    jaccard_index = serializers.ListField(child=serializers.FloatField(), allow_null=True)
    dice = serializers.ListField(child=serializers.FloatField(), allow_null=True)
    target_metric_summary = QualityReportTargetMetricSummarySerializer()


class QualityReportTargetSerializer(serializers.ChoiceField):
    def __init__(self, **kwargs):
        super().__init__(choices=models.QualityReportTarget.choices(), **kwargs)


class QualityReportSummarySerializer(serializers.Serializer):
    total_frames = serializers.IntegerField()
    validation_frames = serializers.IntegerField()
    validation_frame_share = serializers.FloatField()

    conflict_count = serializers.IntegerField()
    error_count = serializers.IntegerField()
    conflicts_by_type = serializers.DictField(child=serializers.IntegerField())

    tasks = QualityReportTasksSummarySerializer(
        required=False, help_text="Included only in project reports"
    )
    jobs = QualityReportJobsSummarySerializer(
        required=False, help_text="Included only in task and project reports"
    )
    requirements = QualityReportRequirementsSummarySerializer(required=False)

    def to_representation(self, instance):
        representation = super().to_representation(instance)

        for optional_field in ("tasks", "jobs", "requirements"):
            if representation.get(optional_field) is None:
                representation.pop(optional_field, None)

        return representation


class QualityReportListSerializer(serializers.ListSerializer):
    def to_representation(self, data):
        if isinstance(data, list) and data:
            # Optimized prefetch only for the current page
            page: list[models.QualityReport] = data

            # Annotate page objects
            # We do it explicitly here and not in the LIST queryset to avoid
            # doing the same DB computations twice - one time for the page retrieval
            # and another one for the COUNT(*) request to get total count
            report_ids = set(report.id for report in page)
            report_fields = {
                report_id: {
                    "data": data,
                    "parent_id": parent_id,
                }
                for report_id, data, parent_id in models.QualityReport.objects.filter(
                    id__in=report_ids
                )
                .annotate(parent_id=django_models.Min("parents__id"))
                .values_list("id", "data", "parent_id")
            }

            for report in page:
                report.data = report_fields.get(report.id, {}).get("data")
                report.parent_id = report_fields.get(report.id, {}).get("parent_id")

            django_models.prefetch_related_objects(
                page,
                "job",
                "job__segment",
                "job__segment__task",
                "job__segment__task__project",
                "task",
                "task__project",
                "project",
            )

        return super().to_representation(data)


class QualityReportSerializer(serializers.ModelSerializer):
    target = QualityReportTargetSerializer()
    assignee = engine_serializers.BasicUserSerializer(allow_null=True, read_only=True)
    summary = QualityReportSummarySerializer()
    parent_id = serializers.IntegerField(default=None, allow_null=True, read_only=True)
    task_id = serializers.IntegerField(
        source="get_task.id", default=None, allow_null=True, read_only=True
    )
    project_id = serializers.IntegerField(
        source="get_project.id", default=None, allow_null=True, read_only=True
    )

    class Meta:
        model = models.QualityReport
        fields = (
            "id",
            "job_id",
            "task_id",
            "project_id",
            "parent_id",
            "target",
            "summary",
            "created_date",
            "target_last_updated",
            "gt_last_updated",
            "assignee",
        )
        read_only_fields = fields
        list_serializer_class = QualityReportListSerializer


class QualityReportListQuerySerializer(serializers.Serializer):
    include_legacy = serializers.BooleanField(required=False, default=False)


class QualityReportCreateSerializer(serializers.Serializer):
    task_id = serializers.IntegerField(write_only=True, required=False)
    project_id = serializers.IntegerField(write_only=True, required=False)

    def validate(self, attrs):
        field_validation.require_one_of_fields(attrs, ["task_id", "project_id"])
        return attrs


class QualitySettingsParentType(str, Enum):
    TASK = "task"
    PROJECT = "project"

    def __str__(self) -> str:
        return self.value

    @classmethod
    def choices(cls):
        return tuple((x.value, x.name) for x in cls)


class ThresholdPolicyPointSerializer(serializers.Serializer):
    x = serializers.FloatField(
        min_value=0, help_text="Finite GT shape area in px², strictly greater than zero."
    )
    y = serializers.FloatField(min_value=0, max_value=1)


class SimilarityThresholdPolicySerializer(serializers.Serializer):
    """An IoU threshold policy for rectangle, polygon, mask, and ellipse requirements.

    The `iou_threshold` field also accepts a finite number between 0 and 1, such as `0.7`.
    Existing numeric thresholds are returned as numbers.

    A constant policy uses one threshold for all shapes:

    ```json
    {"type": "iou", "mode": "constant", "value": 0.7}
    ```

    A linear policy chooses a threshold from the GT shape area in px²:

    ```json
    {
      "type": "iou",
      "mode": "linear",
      "input": "gt.shape_area",
      "extrapolation": "clamp",
      "points": [{"x": 100, "y": 0.4}, {"x": 1000, "y": 0.9}]
    }
    ```

    Linear policies require 2-200 points with unique positive areas sorted in ascending order
    and thresholds between 0 and 1. Outside the curve, the nearest endpoint applies.
    Policies without `type` are accepted as IoU for compatibility; responses include it.
    Other threshold types are not supported.

    Setting a child's threshold to `null` restores inheritance of the whole threshold.
    Root requirements cannot inherit their threshold.
    """

    type = serializers.ChoiceField(
        choices=["iou"],
        required=False,
        help_text=(
            "Threshold type. Omitted type is accepted as IoU for compatibility; "
            "responses always include it."
        ),
    )
    mode = serializers.ChoiceField(choices=ThresholdPolicyMode)
    value = serializers.FloatField(required=False, min_value=0, max_value=1)
    input = serializers.ChoiceField(choices=["gt.shape_area"], required=False)
    extrapolation = serializers.ChoiceField(choices=["clamp"], required=False)
    points = ThresholdPolicyPointSerializer(
        many=True,
        required=False,
        min_length=2,
        max_length=MAX_THRESHOLD_POINTS,
        help_text=(
            f"Required in linear mode: 2-{MAX_THRESHOLD_POINTS} points sorted by "
            "unique positive GT area."
        ),
    )

    def to_internal_value(self, data):
        from cvat.apps.quality_control.threshold_policy import parse_threshold_policy

        try:
            return parse_threshold_policy(data)
        except ValueError as error:
            raise serializers.ValidationError(str(error)) from error

    def to_representation(self, instance):
        from cvat.apps.quality_control.threshold_policy import (
            ThresholdPolicy,
            parse_threshold_policy,
        )

        policy = (
            instance if isinstance(instance, ThresholdPolicy) else parse_threshold_policy(instance)
        )
        return super().to_representation(policy)


class IoUThresholdField(serializers.Field):
    default_error_messages = {
        "invalid": "Expected a finite threshold between 0 and 1 or an IoU policy."
    }

    def to_internal_value(self, data):
        if isinstance(data, Mapping):
            return SimilarityThresholdPolicySerializer().run_validation(data).to_dict()
        if isinstance(data, bool) or not isinstance(data, (int, float)):
            self.fail("invalid")
        try:
            value = float(data)
        except OverflowError:
            self.fail("invalid")
        if not math.isfinite(value) or not 0 <= value <= 1:
            self.fail("invalid")
        return value

    def to_representation(self, value):
        from cvat.apps.quality_control.threshold_policy import ThresholdPolicy

        if isinstance(value, (Mapping, ThresholdPolicy)):
            return SimilarityThresholdPolicySerializer(value).data
        return value


@extend_schema_serializer(component_name="AttributeComparisonDefaultRule")
class AttributeComparisonDefaultSerializer(serializers.Serializer):
    enabled = serializers.BooleanField(required=False, allow_null=True)
    comparator = serializers.ChoiceField(
        choices=get_attribute_comparator_names(),
        required=False,
        allow_null=True,
    )
    threshold = serializers.FloatField(
        required=False,
        allow_null=True,
        min_value=0,
        max_value=1,
    )


class AttributeComparisonRuleSerializer(serializers.Serializer):
    spec_id = serializers.IntegerField(
        required=True,
        help_text="AttributeSpec id to override.",
    )
    enabled = serializers.BooleanField(required=True)
    comparator = serializers.ChoiceField(
        choices=get_attribute_comparator_names(),
        required=False,
        allow_null=True,
    )
    threshold = serializers.FloatField(
        required=False,
        allow_null=True,
        min_value=0,
        max_value=1,
    )


class AttributeComparisonSerializer(serializers.Serializer):
    default = AttributeComparisonDefaultSerializer(required=False, allow_null=True)
    rules = AttributeComparisonRuleSerializer(many=True, required=False)

    def to_representation(self, instance: Mapping[str, Any]) -> dict[str, Any]:
        return dict(instance)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        seen_spec_ids: set[int] = set()
        for index, rule in enumerate(attrs.get("rules", [])):
            spec_id = rule["spec_id"]
            if spec_id in seen_spec_ids:
                raise serializers.ValidationError(
                    {"rules": {index: {"spec_id": "Duplicate attribute rule."}}}
                )

            seen_spec_ids.add(spec_id)

        return normalize_attribute_comparison(attrs, fill_default=False)


class QualityRequirementListSerializer(serializers.ListSerializer):
    def to_representation(self, data: Any) -> list[dict[str, Any]]:
        if (request := self.context.get("request")) is not None and isinstance(data, list) and data:
            page: list[models.QualityRequirement] = data
            attribute_comparisons = dict(
                models.QualityRequirement.objects.filter(
                    id__in={requirement.id for requirement in page}
                ).values_list("id", "attribute_comparison")
            )
            for requirement in page:
                requirement.attribute_comparison = attribute_comparisons[requirement.id]

            django_models.prefetch_related_objects(
                page,
                "settings",
                "settings__task",
                "settings__task__project",
                "settings__project",
                "parent",
            )

        return super().to_representation(data)


# TODO: try to split into different types per annotation type?
class QualityRequirementSerializer(serializers.ModelSerializer):
    iou_threshold = IoUThresholdField(
        required=False,
        allow_null=True,
        help_text=(
            "The minimal IoU for distinction between matched / unmatched objects. "
            f"Only used with the '{models.ShapeSimilarityMetricType.IOU}' similarity metric. "
            "A constant threshold or an IoU policy by GT shape area "
            "(rectangle, polygon, mask, ellipse). "
            "Cuboids use a numeric threshold and volumetric IoU with rotations. "
            "Null inherits the whole threshold from the parent."
        ),
    )
    settings_id = serializers.PrimaryKeyRelatedField(
        source="settings",
        queryset=models.QualitySettings.objects.all(),
        required=False,
    )
    task_id = serializers.IntegerField(source="settings.task_id", read_only=True, allow_null=True)
    project_id = serializers.IntegerField(
        source="settings.project_id", read_only=True, allow_null=True
    )
    metric = serializers.ChoiceField(
        source="target_metric",
        choices=models.QUALITY_TARGET_METRIC_CHOICES,
        required=False,
        allow_null=True,
        help_text="The primary metric used for quality estimation",
    )
    required_score = serializers.FloatField(
        source="target_metric_threshold",
        required=False,
        allow_null=True,
        min_value=0,
        max_value=1,
        help_text=textwrap.dedent("""
            Defines the minimal quality requirements in terms of the selected target metric.
            """).strip(),
    )
    parent_requirement = serializers.PrimaryKeyRelatedField(
        source="parent",
        queryset=models.QualityRequirement.objects.all(),
        allow_null=True,
        required=False,
        help_text=textwrap.dedent("""
            The parent requirement. Child requirements inherit comparison settings from it.
            """).strip(),
    )
    point_size = serializers.FloatField(
        source="oks_sigma",
        required=False,
        allow_null=True,
        min_value=0,
        max_value=1,
        help_text=textwrap.dedent("""
            The point "size" (the OKS sigma), as a fraction of the object size, defined by
            the point size base. Corresponds to the standard deviation of the keypoint position.
            Larger values give larger areas around the GT points, where the checked points
            are accepted.
            Read more about the point matching in the documentation.
            """).strip(),
    )
    match_orientation = serializers.BooleanField(
        source="compare_line_orientation",
        required=False,
        allow_null=True,
        help_text="Enables or disables polyline orientation comparison",
    )
    match_groups = serializers.BooleanField(
        source="compare_groups",
        required=False,
        allow_null=True,
        help_text=(
            "Enables or disables annotation group checks. "
            "Only annotations of the same shape type can form matching groups."
        ),
    )
    attribute_comparison = AttributeComparisonSerializer(
        required=False,
        allow_null=True,
        help_text=(
            "Incremental attribute comparison settings. The default rule applies to "
            "attributes without an override; rules override behavior for individual "
            "AttributeSpec ids."
        ),
    )
    is_base = serializers.BooleanField(read_only=True)
    effective = serializers.SerializerMethodField(read_only=True)

    def __init__(self, instance=None, data=fields.empty, **kwargs):
        super().__init__(instance, data, **kwargs)

        if self.context:
            assert isinstance(self.context.get("known_used_attribute_ids"), Iterable | None)

    @staticmethod
    def _get_requirement_limit() -> int:
        return django_settings.MAX_QUALITY_REQUIREMENTS_PER_SETTINGS

    @classmethod
    def get_requirement_limit_error_message(cls) -> str:
        return (
            "No more than "
            f"{cls._get_requirement_limit()} quality requirements are allowed per task or project."
        )

    def _should_skip_requirement_limit_validation(self) -> bool:
        return self.context.get("skip_requirement_limit_validation", False)

    @staticmethod
    def _field_to_public_name(field_name: str) -> str:
        return {
            "target_metric": "metric",
            "target_metric_threshold": "required_score",
            "oks_sigma": "point_size",
            "compare_line_orientation": "match_orientation",
            "compare_groups": "match_groups",
        }.get(field_name, field_name)

    def _validate_requirement_limit_for_settings(
        self, quality_settings: models.QualitySettings
    ) -> None:
        if self._should_skip_requirement_limit_validation():
            return

        if self.instance is not None and self.instance.settings_id == quality_settings.id:
            return

        if quality_settings.requirements.count() >= self._get_requirement_limit():
            raise serializers.ValidationError(
                {"settings_id": self.get_requirement_limit_error_message()}
            )

    @staticmethod
    def _get_inherited_field_value(
        requirement: models.QualityRequirement | None, field_name: str
    ) -> Any:
        visited: set[int] = set()
        while requirement is not None:
            requirement_id = requirement.id
            if requirement_id is not None:
                if requirement_id in visited:
                    return None
                visited.add(requirement_id)

            value = getattr(requirement, field_name)
            if value is not None:
                return value

            requirement = requirement.parent

        return None

    def get_effective(self, obj: models.QualityRequirement) -> dict:
        from cvat.apps.quality_control.quality_handlers import (
            resolve_effective_requirement,
            serialize_requirement_parameters,
        )

        effective_requirement = resolve_effective_requirement(obj)
        return serialize_requirement_parameters(effective_requirement)

    def validate_name(self, value: str) -> str:
        if self.instance is not None and self.instance.is_base:
            if value != self.instance.name:
                raise serializers.ValidationError(
                    "Base quality requirement names cannot be changed."
                )
        elif value in {
            models.get_base_requirement_name(annotation_type)
            for annotation_type in models.QualityRequirementAnnotationType
        }:
            raise serializers.ValidationError(
                "This name is reserved for a base quality requirement."
            )
        return value

    def validate_filter(self, value):
        annotation_type = self.initial_data.get("annotation_type")
        if annotation_type is None and self.instance is not None:
            annotation_type = self.instance.annotation_type

        parent_requirement = self.initial_data.get("parent_requirement")
        if (
            parent_requirement is None
            and self.instance is not None
            and getattr(self.instance, "parent", None)
        ):
            parent_requirement = self.instance.parent

        if hasattr(parent_requirement, "annotation_type"):
            if annotation_type is None:
                annotation_type = self._get_inherited_field_value(
                    parent_requirement, "annotation_type"
                )
        elif parent_requirement:
            try:
                parent_requirement_obj = models.QualityRequirement.objects.select_related(
                    "parent"
                ).get(pk=parent_requirement)
                if annotation_type is None:
                    annotation_type = self._get_inherited_field_value(
                        parent_requirement_obj, "annotation_type"
                    )
            except (
                models.QualityRequirement.DoesNotExist,
                TypeError,
                ValueError,
            ):
                pass

        RequirementJsonLogicFilter.validate_expression(
            value,
            annotation_type=annotation_type,
        )
        return value

    @staticmethod
    def _get_allowed_attribute_spec_ids(
        quality_settings: models.QualitySettings,
    ) -> set[int] | None:
        if getattr(quality_settings, "task_id", None):
            task = quality_settings.task
            if task.project_id:
                label_filter = django_models.Q(label__project_id=task.project_id)
            else:
                label_filter = django_models.Q(label__task_id=task.id)
        elif getattr(quality_settings, "project_id", None):
            label_filter = django_models.Q(label__project_id=quality_settings.project_id)
        else:
            return None

        return set(AttributeSpec.objects.filter(label_filter).values_list("id", flat=True))

    @staticmethod
    def get_attribute_comparison_spec_ids(
        attribute_comparison: Mapping[str, Any] | None,
    ) -> set[int]:
        return {
            int(rule["spec_id"])
            for rule in (attribute_comparison or {}).get("rules", [])
            if rule.get("spec_id") is not None
        }

    @classmethod
    def _collect_used_attribute_spec_ids(cls, quality_settings: models.QualitySettings) -> set[int]:
        return set().union(
            *(
                cls.get_attribute_comparison_spec_ids(attribute_comparison)
                for attribute_comparison in quality_settings.requirements.values_list(
                    "attribute_comparison", flat=True
                )
            )
        )

    def _validate_attribute_comparison_spec_ids(
        self,
        attribute_comparison: Mapping[str, Any] | None,
        quality_settings: models.QualitySettings,
    ) -> None:
        if not attribute_comparison:
            return

        requested_spec_ids = self.get_attribute_comparison_spec_ids(attribute_comparison)
        if not requested_spec_ids:
            return

        allowed_spec_ids = self._get_allowed_attribute_spec_ids(quality_settings)
        if allowed_spec_ids is None:
            return

        unknown_spec_ids = requested_spec_ids - allowed_spec_ids
        if unknown_spec_ids:
            # The rules for the attributes deleted after the rules had been created are kept,
            # including the copies of such rules in the new requirements.
            # They are ignored, if disabled, or make the requirement not computed, if enabled.
            known_used_attribute_ids = self.context.get("known_used_attribute_ids")
            if known_used_attribute_ids is None:
                known_used_attribute_ids = self._collect_used_attribute_spec_ids(quality_settings)

            unknown_spec_ids.difference_update(known_used_attribute_ids)

        if unknown_spec_ids:
            raise serializers.ValidationError(
                {
                    "attribute_comparison": {
                        "rules": (
                            "Unknown attribute spec id(s): "
                            f"{', '.join(str(spec_id) for spec_id in sorted(unknown_spec_ids))}."
                        )
                    }
                }
            )

    class Meta:
        model = models.QualityRequirement
        fields = (
            "id",
            "settings_id",
            "task_id",
            "project_id",
            "name",
            "is_base",
            "sort_order",
            "filter",
            "enabled",
            "annotation_type",
            "metric",
            "required_score",
            "parent_requirement",
            "effective",
            "similarity_metric",
            "iou_threshold",
            "oks_threshold",
            "boundary_f_threshold",
            "boundary_f_tolerance",
            "point_size",
            "point_size_base",
            "line_thickness",
            "match_orientation",
            "line_orientation_threshold",
            "match_groups",
            "group_match_threshold",
            "check_covered_annotations",
            "object_visibility_threshold",
            "panoptic_comparison",
            "attribute_comparison",
            "created_date",
            "updated_date",
        )
        read_only_fields = (
            "id",
            "task_id",
            "project_id",
            "is_base",
            "effective",
            "created_date",
            "updated_date",
        )
        list_serializer_class = QualityRequirementListSerializer
        validators = []

        extra_kwargs = {k: {"required": False} for k in fields}

        for field_name, help_text in {
            "similarity_metric": textwrap.dedent("""
                The similarity metric used to match the objects. The supported metrics
                depend on the annotation type:
                {supported_metrics}
            """).format(
                supported_metrics=";\n".join(
                    "- {}: {}".format(
                        annotation_type,
                        ", ".join(
                            f"'{metric}' (default)" if metric == default_metric else f"'{metric}'"
                            for metric in sorted(metrics)
                        ),
                    )
                    for annotation_type, metrics in sorted(
                        models.QualityRequirement.get_supported_similarity_metrics().items(),
                        key=lambda item: item[0],
                    )
                    for default_metric in [
                        models.DefaultComparisonSettings.get_default_similarity_metric(
                            annotation_type
                        )
                    ]
                )
            ),
            "oks_threshold": """
                The minimal OKS for distinction between matched / unmatched objects.
                Only used with the '{oks}' similarity metric.
            """.format(
                oks=models.ShapeSimilarityMetricType.OKS
            ),
            "boundary_f_threshold": """
                The minimal Boundary F score for distinction between matched / unmatched
                objects. Only used with the '{boundary_f}' similarity metric.
            """.format(
                boundary_f=models.ShapeSimilarityMetricType.BOUNDARY_F
            ),
            "boundary_f_tolerance": """
                The maximum allowed boundary deviation, in pixels. The boundary points
                within this distance from the other object boundary are considered matching.
                Only used with the '{boundary_f}' similarity metric.
            """.format(
                boundary_f=models.ShapeSimilarityMetricType.BOUNDARY_F
            ),
            "point_size_base": """
                When comparing point groups, skeletons, and skeleton keypoints,
                the point size parameter defines matching area for each GT point based to the
                object size. The point size base parameter allows to configure how to determine
                the object size. Single points without a group are always compared
                using the image size.
                If {image_size}, the image size is used. Useful if each point
                annotation represents a separate object or boxes grouped with points do not
                represent object boundaries.
                If {group_bbox_size}, the object size is based on
                the point group or skeleton bbox size. Useful if each point group represents
                an object or there is a bbox grouped with points, representing the object size.
            """.format(
                image_size=models.PointSizeBase.IMAGE_SIZE,
                group_bbox_size=models.PointSizeBase.GROUP_BBOX_SIZE,
            ),
            "line_thickness": """
                Thickness of polylines, relatively to the (image area) ^ 0.5.
                The distance to the boundary around the GT line,
                inside of which the checked line points should be.
                With the '{boundary_f}' similarity metric, the boundary tolerance is used instead
            """.format(
                boundary_f=models.ShapeSimilarityMetricType.BOUNDARY_F
            ),
            "line_orientation_threshold": """
                The minimal gain in the GT IoU between the given and reversed line directions
                to consider the line inverted.
                Only used when the 'match_orientation' parameter is true
            """,
            "group_match_threshold": """
                Minimal IoU for groups to be considered matching.
                Only used when the 'match_groups' parameter is true
            """,
            "check_covered_annotations": """
                Check for partially-covered annotations, useful in segmentation tasks
            """,
            "object_visibility_threshold": """
                Minimal visible area percent of the spatial annotations (polygons, masks)
                for reporting covered annotations.
                Only used when the 'object_visibility_threshold' parameter is true
            """,
            "panoptic_comparison": """
                Use only the visible part of the masks and polygons in comparisons
            """,
        }.items():
            extra_kwargs.setdefault(field_name, {}).setdefault(
                "help_text", textwrap.dedent(help_text.lstrip("\n"))
            )

        for field_name in fields:
            if field_name.endswith("_threshold") or field_name in [
                "point_size",
                "line_thickness",
                "required_score",
            ]:
                extra_kwargs.setdefault(field_name, {}).setdefault("min_value", 0)
                extra_kwargs.setdefault(field_name, {}).setdefault("max_value", 1)

        extra_kwargs.setdefault("boundary_f_tolerance", {}).setdefault("min_value", 0)

    def _validate_similarity_metric(self, attrs: dict[str, Any], annotation_type: str) -> None:
        similarity_metric = attrs.get("similarity_metric")
        if similarity_metric is None:
            return

        supported_metrics = models.QualityRequirement.get_supported_similarity_metrics()[
            models.QualityRequirementAnnotationType(annotation_type)
        ]
        if similarity_metric not in supported_metrics:
            raise serializers.ValidationError(
                {
                    "similarity_metric": (
                        f"The '{similarity_metric}' similarity metric is not supported "
                        f"for '{annotation_type}' requirements. Supported metrics: "
                        + ", ".join(f"'{metric}'" for metric in sorted(supported_metrics))
                        + "."
                    )
                }
            )

    def _validate_similarity_threshold(self, attrs: dict[str, Any], annotation_type: str) -> None:
        if isinstance(attrs.get("iou_threshold"), dict):
            if annotation_type not in ADAPTIVE_IOU_TYPES:
                raise serializers.ValidationError(
                    {
                        "iou_threshold": (
                            "IoU policies only support {} requirements.".format(
                                ", ".join(t.value for t in ADAPTIVE_IOU_TYPES)
                            )
                        )
                    }
                )

    def _validate_annotation_dimension(
        self,
        attrs: dict[str, Any],
        annotation_type: str,
        *,
        quality_settings: models.QualitySettings,
    ) -> None:
        dimension = quality_settings.get_dimension()

        enabled = attrs.get("enabled", getattr(self.instance, "enabled", True))
        if not enabled or dimension not in ("2d", "3d"):
            return

        capabilities = get_backend_capabilities(annotation_type)
        if capabilities.dimension != dimension:
            raise serializers.ValidationError(
                {
                    "annotation_type": (
                        f"Annotation type '{annotation_type}' requires {capabilities.dimension} data."
                    )
                }
            )

    def _validate_backend_parameters(
        self,
        attrs: dict[str, Any],
        annotation_type: str,
        *,
        parent_requirement: models.QualityRequirement | None,
    ) -> None:
        capabilities = get_backend_capabilities(annotation_type)
        for field_name in models.INHERITED_REQUIREMENT_FIELDS:
            if field_name in capabilities.supported_parameters or field_name not in attrs:
                continue

            value = attrs[field_name]
            disabled_value = models.QualityRequirement.get_disabled_parameter_value(field_name)
            if value is None:
                if parent_requirement is None:
                    attrs[field_name] = disabled_value
            elif value is not disabled_value:
                raise serializers.ValidationError(
                    {
                        self._field_to_public_name(field_name): (
                            f"This setting is not supported for '{annotation_type}' requirements."
                        )
                    }
                )

    def validate(self, attrs):
        attrs = super().validate(attrs)

        if self.instance is None:
            quality_settings = attrs.get("settings")
            parent_requirement = attrs.get("parent")
            annotation_type = attrs.get("annotation_type")
            name = attrs.get("name")
        else:
            quality_settings = attrs.get("settings", self.instance.settings)
            parent_requirement = attrs.get("parent", self.instance.parent)
            annotation_type = attrs.get("annotation_type", self.instance.annotation_type)
            name = attrs.get("name", self.instance.name)

        if quality_settings is None:
            raise serializers.ValidationError({"settings_id": "This field is required."})

        if not name:
            raise serializers.ValidationError({"name": "This field is required."})

        if self.instance is None and parent_requirement is None:
            raise serializers.ValidationError(
                {"parent_requirement": "This field is required for custom requirements."}
            )
        elif self.instance is not None and self.instance.is_base:
            if parent_requirement is not None:
                raise serializers.ValidationError(
                    {"parent_requirement": "Base quality requirements cannot have a parent."}
                )
            if annotation_type != self.instance.annotation_type:
                raise serializers.ValidationError(
                    {"annotation_type": "Base quality requirement type cannot be changed."}
                )
        elif parent_requirement is None:
            raise serializers.ValidationError(
                {"parent_requirement": "Custom quality requirements must have a parent."}
            )

        if "attribute_comparison" in attrs:
            self._validate_attribute_comparison_spec_ids(
                attrs["attribute_comparison"],
                quality_settings,
            )
            attrs["compare_attributes"] = attribute_comparison_may_compare(
                attrs["attribute_comparison"]
            )

        if parent_requirement is not None and parent_requirement.settings_id != quality_settings.id:
            raise serializers.ValidationError(
                {
                    "parent_requirement": (
                        "Parent requirement must belong to the same quality settings."
                    )
                }
            )

        effective_annotation_type = annotation_type
        if parent_requirement is not None:
            parent_effective_annotation_type = self._get_inherited_field_value(
                parent_requirement, "annotation_type"
            )
            if annotation_type is not None:
                if annotation_type != parent_effective_annotation_type:
                    raise serializers.ValidationError(
                        {
                            "annotation_type": (
                                "Child requirements inherit annotation type from their parent."
                            )
                        }
                    )
                attrs["annotation_type"] = None

            effective_annotation_type = annotation_type or parent_effective_annotation_type
        elif annotation_type is None:
            raise serializers.ValidationError(
                {"annotation_type": "This field is required for root requirements."}
            )

        self._validate_similarity_metric(attrs, effective_annotation_type)
        self._validate_similarity_threshold(attrs, effective_annotation_type)
        self._validate_annotation_dimension(
            attrs, effective_annotation_type, quality_settings=quality_settings
        )
        self._validate_backend_parameters(
            attrs, effective_annotation_type, parent_requirement=parent_requirement
        )
        if effective_annotation_type == models.QualityRequirementAnnotationType.CUBOID:
            RequirementJsonLogicFilter.validate_expression(
                attrs.get("filter", getattr(self.instance, "filter", "")),
                annotation_type=effective_annotation_type,
            )

        if self.instance and parent_requirement is not None:
            current_parent = parent_requirement
            visited_parent_ids: set[int] = set()
            while current_parent is not None:
                if current_parent.id == self.instance.id:
                    raise serializers.ValidationError(
                        {"parent_requirement": "A requirement cannot reference itself as a parent."}
                    )

                if current_parent.id in visited_parent_ids:
                    raise serializers.ValidationError(
                        {"parent_requirement": "Requirement parent cycle is not allowed."}
                    )

                visited_parent_ids.add(current_parent.id)
                current_parent = current_parent.parent

        if parent_requirement is None:
            capabilities = get_backend_capabilities(effective_annotation_type)
            for field_name in models.INHERITED_REQUIREMENT_FIELDS:
                if field_name == "attribute_comparison":
                    continue
                if field_name not in capabilities.supported_parameters:
                    continue

                if field_name in attrs and attrs[field_name] is None:
                    raise serializers.ValidationError(
                        {
                            self._field_to_public_name(
                                field_name
                            ): "Root requirements cannot inherit."
                        }
                    )

        self._validate_requirement_limit_for_settings(quality_settings)

        if name:
            qs = models.QualityRequirement.objects.filter(settings=quality_settings, name=name)
            if self.instance:
                qs = qs.exclude(id=self.instance.id)

            retained_requirement_ids = self.context.get("retained_requirement_ids")
            if retained_requirement_ids is not None:
                qs = qs.filter(id__in=retained_requirement_ids)

            if qs.exists():
                raise serializers.ValidationError(
                    {"name": "Requirement with this name already exists in the selected settings."}
                )

        return attrs

    @staticmethod
    def _touch_settings(settings: models.QualitySettings) -> None:
        settings.save()

    def _should_touch_settings(self) -> bool:
        return self.context.get("touch_settings", True)

    def create(self, validated_data):
        instance = super().create(validated_data)
        if self._should_touch_settings():
            self._touch_settings(instance.settings)
        return instance

    def update(self, instance, validated_data):
        instance = super().update(instance, validated_data)
        if self._should_touch_settings():
            self._touch_settings(instance.settings)
        return instance


@extend_schema_field(
    {
        "type": "array",
        "items": {
            "$ref": "#/components/schemas/QualityRequirementBulkCreateNodeRequest",
        },
    }
)
class _QualityRequirementChildrenField(serializers.Field):
    def to_internal_value(self, data: Any) -> list[dict[str, Any]]:
        serializer = self.parent.__class__(
            data=data,
            many=True,
            context=self.context,
        )
        serializer.is_valid(raise_exception=True)
        return serializer.validated_data


# NOTE @grigorii: This serializer validates the recursive request shape. Validation that
# depends on the settings or implicit parent is repeated by QualityRequirementSerializer
# while the hierarchy is created parent-first.
class QualityRequirementBulkCreateNodeSerializer(QualityRequirementSerializer):
    name = serializers.CharField(max_length=250)
    children = _QualityRequirementChildrenField(
        required=False,
        help_text=(
            "Nested requirements to create. Their parent is determined by their position "
            "in the hierarchy."
        ),
    )

    class Meta(QualityRequirementSerializer.Meta):
        fields = (*QualityRequirementSerializer.Meta.fields, "children")

    def get_fields(self) -> dict[str, serializers.Field]:
        fields = super().get_fields()
        for field_name in (
            "id",
            "settings_id",
            "task_id",
            "project_id",
            "is_base",
            "effective",
            "created_date",
            "updated_date",
        ):
            fields.pop(field_name, None)

        fields["parent_requirement"].help_text = (
            "Required for root requirements and forbidden for nested requirements. "
            "Must identify an existing requirement from the selected quality settings."
        )
        return fields

    def validate_filter(self, value: str) -> str:
        return value

    def to_internal_value(self, data: Any) -> dict[str, Any]:
        validated_data = super().to_internal_value(data)
        result = dict(data)
        if "children" in validated_data:
            result["children"] = validated_data["children"]

        return result

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        return attrs


class QualityRequirementBulkCreateSerializer(serializers.Serializer):
    settings_id = serializers.PrimaryKeyRelatedField(
        source="settings",
        queryset=models.QualitySettings.objects.all(),
    )
    requirements = QualityRequirementBulkCreateNodeSerializer(many=True, allow_empty=False)

    @staticmethod
    def _iter_nodes(
        requirements: list[dict[str, Any]],
        *,
        collection_name: str = "requirements",
        parent_path: tuple[tuple[str, int], ...] = (),
    ) -> Iterator[tuple[tuple[tuple[str, int], ...], dict[str, Any]]]:
        for index, requirement in enumerate(requirements):
            path = (*parent_path, (collection_name, index))
            yield path, requirement
            yield from QualityRequirementBulkCreateSerializer._iter_nodes(
                requirement.get("children", []),
                collection_name="children",
                parent_path=path,
            )

    @staticmethod
    def _make_path_error(path: tuple[tuple[str, int], ...], detail: Any) -> dict[str, Any]:
        result = detail
        for collection_name, index in reversed(path):
            result = {collection_name: {index: result}}

        return result

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        attrs = super().validate(attrs)
        quality_settings = attrs["settings"]
        requirements = attrs["requirements"]
        nodes = list(self._iter_nodes(requirements))

        if (
            quality_settings.requirements.count() + len(nodes)
            > QualityRequirementSerializer._get_requirement_limit()
        ):
            raise serializers.ValidationError(
                {"requirements": QualityRequirementSerializer.get_requirement_limit_error_message()}
            )

        seen_names: set[str] = set()
        paths_by_name: dict[str, tuple[tuple[str, int], ...]] = {}
        for path, requirement in nodes:
            name = requirement.get("name")
            if not name:
                continue
            if name in seen_names:
                raise serializers.ValidationError(
                    self._make_path_error(path, {"name": "Requirement names must be unique."})
                )

            seen_names.add(name)
            paths_by_name[name] = path

        if (
            existing_name := quality_settings.requirements.filter(name__in=seen_names)
            .values_list("name", flat=True)
            .first()
        ):
            raise serializers.ValidationError(
                self._make_path_error(
                    paths_by_name[existing_name],
                    {"name": "Requirement with this name already exists in the selected settings."},
                )
            )

        root_parent_ids: dict[int, tuple[tuple[str, int], ...]] = {}
        for index, requirement in enumerate(requirements):
            path = (("requirements", index),)
            parent_id = requirement.get("parent_requirement")
            if parent_id is None:
                raise serializers.ValidationError(
                    self._make_path_error(
                        path,
                        {"parent_requirement": "This field is required for root requirements."},
                    )
                )

            root_parent_ids[int(parent_id)] = path

        available_parent_ids = set(
            quality_settings.requirements.filter(id__in=root_parent_ids).values_list(
                "id", flat=True
            )
        )
        if missing_parent_id := next(
            (parent_id for parent_id in root_parent_ids if parent_id not in available_parent_ids),
            None,
        ):
            raise serializers.ValidationError(
                self._make_path_error(
                    root_parent_ids[missing_parent_id],
                    {
                        "parent_requirement": (
                            "Parent requirement must belong to the selected quality settings."
                        )
                    },
                )
            )

        for path, requirement in nodes:
            if len(path) > 1 and "parent_requirement" in requirement:
                raise serializers.ValidationError(
                    self._make_path_error(
                        path,
                        {
                            "parent_requirement": (
                                "Nested requirements inherit their parent from the hierarchy."
                            )
                        },
                    )
                )

        return attrs

    def create(self, validated_data: dict[str, Any]) -> list[models.QualityRequirement]:
        quality_settings = validated_data["settings"]
        requirements = validated_data["requirements"]
        created_requirements: list[models.QualityRequirement] = []
        serializer_context = {
            **self.context,
            "touch_settings": False,
            "skip_requirement_limit_validation": True,
        }

        def create_node(
            requirement: dict[str, Any],
            *,
            parent_id: int,
            path: tuple[tuple[str, int], ...],
        ) -> None:
            requirement_data = dict(requirement)
            children = requirement_data.pop("children", [])
            requirement_data.update(
                settings_id=quality_settings.id,
                parent_requirement=parent_id,
            )
            serializer = QualityRequirementSerializer(
                data=requirement_data,
                context=serializer_context,
            )
            try:
                serializer.is_valid(raise_exception=True)
                instance = serializer.save()
            except serializers.ValidationError as exc:
                raise serializers.ValidationError(self._make_path_error(path, exc.detail)) from exc

            created_requirements.append(instance)
            for index, child in enumerate(children):
                create_node(
                    child,
                    parent_id=instance.id,
                    path=(*path, ("children", index)),
                )

        with transaction.atomic():
            for index, requirement in enumerate(requirements):
                create_node(
                    requirement,
                    parent_id=int(requirement["parent_requirement"]),
                    path=(("requirements", index),),
                )

            quality_settings.save()

        return created_requirements


class QualityRequirementListItemSerializer(QualityRequirementSerializer):
    def get_fields(self) -> dict[str, serializers.Field]:
        fields = super().get_fields()
        fields.pop("effective", None)
        return fields


@extend_schema_field(QualityRequirementListItemSerializer(many=True))
class QualitySettingsRequirementsSerializer(QualityRequirementListSerializer):
    child = serializers.DictField()

    def to_representation(self, data: Any) -> list[dict[str, Any]]:
        requirements = data.all() if hasattr(data, "all") else data
        child = QualityRequirementListItemSerializer(context=self.context)
        return [child.to_representation(requirement) for requirement in requirements]

    def validate(self, attrs: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not attrs:
            raise serializers.ValidationError("At least one quality requirement must be specified.")

        instance = getattr(self.parent, "instance", None)
        existing_count = instance.requirements.count() if instance is not None else 0
        if len(attrs) > max(QualityRequirementSerializer._get_requirement_limit(), existing_count):
            raise serializers.ValidationError(
                QualityRequirementSerializer.get_requirement_limit_error_message()
            )

        return attrs


class QualitySettingsSerializer(WriteOnceMixin, serializers.ModelSerializer):
    task_id = serializers.IntegerField(required=False, allow_null=True)
    project_id = serializers.IntegerField(required=False, allow_null=True)
    requirements = QualitySettingsRequirementsSerializer(required=False)

    class Meta:
        model = models.QualitySettings
        fields = (
            "id",
            "task_id",
            "project_id",
            "job_filter",
            "inherit",
            "max_validations_per_job",
            "requirements",
            "created_date",
            "updated_date",
        )
        read_only_fields = ("id", "created_date", "updated_date")
        write_once_fields = ("task_id", "project_id")

        extra_kwargs = {k: {"required": False} for k in fields}

        for field_name, help_text in {
            "inherit": """
                Allow using project settings when computing task quality.
                Only applicable to task quality settings inside projects
            """,
            "max_validations_per_job": """
                The maximum number of job validation attempts for the job assignee.
                The job can be automatically accepted if the job quality is above the required
                threshold, defined by the target threshold parameter.
            """,
        }.items():
            extra_kwargs.setdefault(field_name, {}).setdefault(
                "help_text", textwrap.dedent(help_text.lstrip("\n"))
            )

    job_filter = serializers.CharField(
        allow_blank=True,
        max_length=1024,
        required=False,
        help_text=textwrap.dedent("""\
            A JSON-based logic expression used to filter jobs for quality validation.
            The filter supports various terms to specify conditions on job: {}
        """.format(Meta.model.get_job_filter_terms())),
    )

    def validate_job_filter(self, value):
        if value:
            JsonLogicFilter().parse_query(value, raise_on_empty=False)
        return value

    def _make_requirement_serializer(
        self,
        *,
        settings: models.QualitySettings,
        data: dict,
        retained_requirement_ids: set[int],
        known_used_attribute_ids: set[int] | None = None,
        instance: models.QualityRequirement | None = None,
    ) -> QualityRequirementSerializer:
        serializer_context = {
            **self.context,
            "touch_settings": False,
            "retained_requirement_ids": retained_requirement_ids,
            "skip_requirement_limit_validation": True,
            "known_used_attribute_ids": known_used_attribute_ids,
        }
        serializer_data = {
            **data,
            "settings_id": settings.id,
        }
        return QualityRequirementSerializer(
            instance=instance,
            data=serializer_data,
            context=serializer_context,
        )

    @staticmethod
    def _parse_requirement_id(value: Any) -> int | None:
        if value is None:
            return None

        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    def _get_initial_requirement_parent_id(
        self, child_serializer: QualityRequirementSerializer
    ) -> int | None:
        if "parent_requirement" in child_serializer.initial_data:
            return self._parse_requirement_id(child_serializer.initial_data["parent_requirement"])

        parent = getattr(child_serializer.instance, "parent", None)
        return getattr(parent, "id", None)

    def _sort_requirement_serializers_for_save(
        self,
        child_serializers: list[QualityRequirementSerializer],
    ) -> list[QualityRequirementSerializer]:
        serializers_by_requirement_id = {
            child_serializer.instance.id: child_serializer
            for child_serializer in child_serializers
            if child_serializer.instance is not None
        }
        positions_by_serializer_id = {
            id(child_serializer): index for index, child_serializer in enumerate(child_serializers)
        }

        def serializer_key(
            child_serializer: QualityRequirementSerializer,
        ) -> tuple[str, int]:
            requirement_id = getattr(child_serializer.instance, "id", None)
            if requirement_id is not None:
                return ("existing", requirement_id)

            return ("new", positions_by_serializer_id[id(child_serializer)])

        ordered_serializers: list[QualityRequirementSerializer] = []
        visited_serializer_keys: set[tuple[str, int]] = set()
        visiting_serializer_keys: set[tuple[str, int]] = set()

        def visit(child_serializer: QualityRequirementSerializer) -> None:
            key = serializer_key(child_serializer)
            if key in visited_serializer_keys:
                return
            if key in visiting_serializer_keys:
                raise serializers.ValidationError(
                    {"requirements": "Requirement parent cycle is not allowed."}
                )

            visiting_serializer_keys.add(key)
            parent_id = self._get_initial_requirement_parent_id(child_serializer)
            if parent_serializer := serializers_by_requirement_id.get(parent_id):
                visit(parent_serializer)

            visiting_serializer_keys.remove(key)
            visited_serializer_keys.add(key)
            ordered_serializers.append(child_serializer)

        for child_serializer in child_serializers:
            visit(child_serializer)

        return ordered_serializers

    def _sync_requirements(
        self,
        instance: models.QualitySettings,
        requirements_data: list[dict],
    ) -> None:
        # The requirements payload replaces the whole current requirement set.
        existing_requirements: dict[int, models.QualityRequirement] = {
            requirement.id: requirement
            for requirement in instance.requirements.select_related("parent").all()
        }
        retained_requirement_ids: set[int] = set()
        seen_requirement_ids: set[int] = set()
        seen_requirement_names: set[str] = set()

        for index, requirement_data in enumerate(requirements_data):
            requirement_id = requirement_data.get("id")
            if requirement_id is None:
                continue

            try:
                requirement_id = int(requirement_id)
            except (TypeError, ValueError) as exc:
                raise serializers.ValidationError(
                    {"requirements": {index: {"id": "A valid integer is required."}}}
                ) from exc

            if requirement_id in seen_requirement_ids:
                raise serializers.ValidationError(
                    {"requirements": {index: {"id": "Requirement ids must be unique."}}}
                )

            requirement = existing_requirements.get(requirement_id)
            if requirement is None:
                raise serializers.ValidationError(
                    {
                        "requirements": {
                            index: {"id": "Requirement does not belong to the selected settings."}
                        }
                    }
                )

            seen_requirement_ids.add(requirement_id)
            retained_requirement_ids.add(requirement_id)

        obsolete_requirement_ids = set(existing_requirements) - retained_requirement_ids
        obsolete_base_requirements = [
            existing_requirements[requirement_id].name
            for requirement_id in obsolete_requirement_ids
            if existing_requirements[requirement_id].is_base
        ]
        if obsolete_base_requirements:
            raise serializers.ValidationError(
                {"requirements": "Base quality requirements cannot be deleted."}
            )

        # Collected before any changes are applied, as the requirements
        # with these rules can be updated or deleted in the same request
        known_used_attribute_ids = {
            attribute_id
            for requirement in existing_requirements.values()
            for attribute_id in QualityRequirementSerializer.get_attribute_comparison_spec_ids(
                requirement.attribute_comparison
            )
        }

        child_serializers: list[QualityRequirementSerializer] = []
        for index, requirement_data in enumerate(requirements_data):
            requirement_id = requirement_data.get("id")
            requirement_instance = None
            if requirement_id is not None:
                requirement_instance = existing_requirements[int(requirement_id)]

            child_serializer = self._make_requirement_serializer(
                settings=instance,
                data=requirement_data,
                retained_requirement_ids=retained_requirement_ids,
                known_used_attribute_ids=known_used_attribute_ids,
                instance=requirement_instance,
            )
            child_serializers.append(child_serializer)

        referenced_parent_ids = {
            parent_id
            for child_serializer in child_serializers
            if (parent_id := self._get_initial_requirement_parent_id(child_serializer)) is not None
        }
        missing_parent_ids = referenced_parent_ids - retained_requirement_ids
        if missing_parent_ids:
            raise serializers.ValidationError(
                {
                    "requirements": (
                        "Parent requirements must be included in the same bulk settings update."
                    )
                }
            )

        prospective_parent_ids = {}
        for child_serializer in child_serializers:
            if child_serializer.instance is None:
                continue

            prospective_parent_ids[child_serializer.instance.id] = (
                self._get_initial_requirement_parent_id(child_serializer)
            )

        for requirement_id in prospective_parent_ids:
            visited_requirement_ids = set()
            parent_id = prospective_parent_ids[requirement_id]
            while parent_id is not None and parent_id in prospective_parent_ids:
                if parent_id == requirement_id or parent_id in visited_requirement_ids:
                    raise serializers.ValidationError(
                        {"requirements": "Requirement parent cycle is not allowed."}
                    )

                visited_requirement_ids.add(parent_id)
                parent_id = prospective_parent_ids[parent_id]

        if obsolete_requirement_ids:
            instance.requirements.filter(id__in=obsolete_requirement_ids).delete()

        for child_serializer in self._sort_requirement_serializers_for_save(child_serializers):
            child_serializer.is_valid(raise_exception=True)

            requirement_name = child_serializer.validated_data.get(
                "name",
                getattr(child_serializer.instance, "name", None),
            )
            if requirement_name in seen_requirement_names:
                index = child_serializers.index(child_serializer)
                raise serializers.ValidationError(
                    {"requirements": {index: {"name": "Requirement names must be unique."}}}
                )

            seen_requirement_names.add(requirement_name)
            child_serializer.save()

    def update(self, instance, validated_data):
        requirements_data = validated_data.pop("requirements", serializers.empty)

        with transaction.atomic():
            instance = super().update(instance, validated_data)

            if requirements_data is not serializers.empty:
                self._sync_requirements(instance, requirements_data)
                db_utils.clear_prefetched_relation_cache(instance, "requirements")
                instance.touch()

            if instance.task_id:
                instance.task.touch()
            elif instance.project_id:
                instance.project.touch()

        return instance
