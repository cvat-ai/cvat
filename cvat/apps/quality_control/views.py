# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import textwrap
from datetime import datetime, timezone

from django.db.models import Q
from django.http import HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiParameter,
    OpenApiResponse,
    extend_schema,
    extend_schema_view,
)
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rq.job import JobStatus as RqJobStatus

from cvat.apps.engine.mixins import PartialUpdateModelMixin
from cvat.apps.engine.models import Job, Project, Task
from cvat.apps.engine.rq import BaseRQMeta
from cvat.apps.engine.types import ExtendedRequest
from cvat.apps.engine.view_utils import deprecate_response
from cvat.apps.quality_control.export import (
    QualityReportExportFormat,
    prepare_confusion_matrices_archive_for_downloading,
    prepare_report_for_downloading,
    prepare_requirement_confusion_matrix_for_downloading,
    prepare_requirement_confusion_matrix_json,
)
from cvat.apps.quality_control.models import (
    AnnotationConflict,
    QualityReport,
    QualityReportTarget,
    QualityReportVersion,
    QualityRequirement,
    QualitySettings,
)
from cvat.apps.quality_control.permissions import (
    AnnotationConflictPermission,
    QualityReportPermission,
    QualityRequirementPermission,
    QualitySettingPermission,
    get_iam_context,
)
from cvat.apps.quality_control.queue_manager import QualityReportQueueManager
from cvat.apps.quality_control.serializers import (
    AnnotationConflictSerializer,
    QualityConflictsListQuerySerializer,
    QualityReportConfusionMatrixSerializer,
    QualityReportCreateSerializer,
    QualityReportListQuerySerializer,
    QualityReportSerializer,
    QualityRequirementBulkCreateSerializer,
    QualityRequirementListItemSerializer,
    QualityRequirementSerializer,
    QualitySettingsParentType,
    QualitySettingsSerializer,
)
from cvat.apps.redis_handler.serializers import RqIdSerializer
from cvat.utils import django_database as db_utils


@extend_schema(tags=["quality"])
@extend_schema_view(
    list=extend_schema(
        summary="List annotation conflicts in a quality report",
        parameters=[
            QualityConflictsListQuerySerializer,
            # These filters are implemented differently from others
            OpenApiParameter(
                "report_id",
                type=OpenApiTypes.INT,
                description="A simple equality filter for report id",
            ),
        ],
        responses={
            "200": AnnotationConflictSerializer(many=True),
        },
    ),
)
class QualityConflictsViewSet(viewsets.GenericViewSet, mixins.ListModelMixin):
    queryset = AnnotationConflict.objects.prefetch_related("annotation_ids")

    iam_supports_organization_params = True
    iam_permission_class = AnnotationConflictPermission

    search_fields = []
    simple_filters = ("frame", "type", "job_id", "task_id", "project_id", "severity")
    filter_fields = (*simple_filters, "id")
    lookup_fields = {
        "job_id": "report__job__id",
        "task_id": "report__job__segment__task__id",  # task reports do not have own conflicts
        "project_id": "report__job__segment__task__project__id",  # project reports do not have own conflicts
    }
    ordering_fields = list(filter_fields)
    ordering = "-id"
    serializer_class = AnnotationConflictSerializer

    def get_queryset(self):
        queryset = super().get_queryset()

        if self.action == "list":
            query_serializer = QualityConflictsListQuerySerializer(data=self.request.query_params)
            query_serializer.is_valid(raise_exception=True)
            if requirement_id := query_serializer.validated_data.get("requirement_id"):
                queryset = queryset.filter(requirements__contains=[{"id": requirement_id}])

            if report_id := self.request.query_params.get("report_id", None):
                # NOTE: This filter is too complex to be implemented by other means,
                # it has a dependency on the report type
                report = db_utils.get_or_404(
                    QualityReport.objects.select_related(
                        "job__segment__task__organization",
                        "task__organization",
                    ),
                    report_id,
                )
                self.check_object_permissions(self.request, report)

                if report.target == QualityReportTarget.JOB:
                    queryset = queryset.filter(report=report)
                elif report.target == QualityReportTarget.TASK:
                    # Task reports do not have own conflicts
                    queryset = queryset.filter(report__parents=report)
                elif report.target == QualityReportTarget.PROJECT:
                    # Project reports do not have own conflicts
                    queryset = queryset.filter(report__parents__parents=report)
                else:
                    assert False

                queryset = AnnotationConflictPermission.add_org_filter_proof(queryset)
            else:
                perm = AnnotationConflictPermission.create_scope_list(self.request)
                queryset = perm.filter(queryset)

        return queryset


REPORT_TARGET_PARAM_NAME = "target"


@extend_schema(tags=["quality"])
@extend_schema_view(
    retrieve=extend_schema(
        operation_id="quality_retrieve_report",  # the default produces the plural
        summary="Get quality report details",
        responses={
            "200": QualityReportSerializer,
        },
    ),
    list=extend_schema(
        summary="Method returns a paginated list of quality reports.",
        description=textwrap.dedent("""\
            The "{}" parameter is required when the "task_id" or "project_id"
            filter is used.

            The "parent_id" filter requires the "{}" parameter. Valid parent
            report target to requested target combinations are: task to job,
            project to task, and project to job.

            Please note that a report can be reused in several parent reports,
            but the "parent_id" field in responses will include only the first parent report id.
            Filtering project report children with target "job" still returns all the relevant
            nested job reports, even though their response "parent_id" values refer to task reports.
        """).format(REPORT_TARGET_PARAM_NAME, REPORT_TARGET_PARAM_NAME),
        parameters=[
            # These filters are implemented differently from others
            OpenApiParameter(
                "task_id", type=OpenApiTypes.INT, description="A simple equality filter for task id"
            ),
            OpenApiParameter(
                "project_id",
                type=OpenApiTypes.INT,
                description="A simple equality filter for project id",
            ),
            OpenApiParameter(
                "parent_id",
                type=OpenApiTypes.INT,
                description="A parent report id filter. Requires a compatible target filter",
            ),
            OpenApiParameter(
                REPORT_TARGET_PARAM_NAME,
                type=OpenApiTypes.STR,
                description="A simple equality filter for target",
                enum=[v[0] for v in QualityReportTarget.choices()],
            ),
            OpenApiParameter(
                "include_legacy",
                type=OpenApiTypes.BOOL,
                required=False,
                default=False,
                description="Include reports stored in the legacy data format",
            ),
        ],
        responses={
            "200": QualityReportSerializer(many=True),
        },
    ),
)
class QualityReportViewSet(
    viewsets.GenericViewSet,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
):
    queryset = QualityReport.objects.prefetch_related("assignee")

    iam_supports_organization_params = True
    iam_permission_class = QualityReportPermission

    search_fields = []
    simple_filters = ["job_id"]
    filter_fields = (
        *simple_filters,
        "id",
        "task_id",
        "project_id",
        "created_date",
        "gt_last_updated",
        "target_last_updated",
    )
    ordering_fields = list(filter_fields)
    ordering = "-id"

    def get_serializer_class(self) -> type[QualityReportSerializer]:
        # a separate method is required for drf-spectacular to work
        return QualityReportSerializer

    def get_queryset(self):
        queryset = super().get_queryset()

        if self.action == "list":
            query_serializer = QualityReportListQuerySerializer(data=self.request.query_params)
            query_serializer.is_valid(raise_exception=True)
            iam_context = None
            target = self.request.query_params.get(REPORT_TARGET_PARAM_NAME, None)

            # NOTE: the parent_id filter requires a different queryset
            if parent_id := self.request.query_params.get("parent_id", None):
                parent_report = db_utils.get_or_404(QualityReport, parent_id)
                self.check_object_permissions(self.request, parent_report)
                iam_context = get_iam_context(self.request, parent_report)

                parent_filter = {
                    (QualityReportTarget.TASK, QualityReportTarget.JOB): "parents",
                    (QualityReportTarget.PROJECT, QualityReportTarget.TASK): "parents",
                    (QualityReportTarget.PROJECT, QualityReportTarget.JOB): "parents__parents",
                }.get((parent_report.target, target))
                if parent_filter is None:
                    raise ValidationError(
                        "Invalid combination of 'parent_id' and 'target' filters. "
                        "Valid parent target to requested target combinations are: "
                        "task to job, project to task, project to job."
                    )

                queryset = queryset.filter(**{parent_filter: parent_report})

            if job_id := self.request.query_params.get("job_id", None):
                job = db_utils.get_or_404(Job, job_id)
                self.check_object_permissions(self.request, job)
                iam_context = get_iam_context(self.request, job)

            if task_id := self.request.query_params.get("task_id", None):
                # NOTE: This filter is too complex to be implemented by other means
                task = db_utils.get_or_404(Task, task_id)
                self.check_object_permissions(self.request, task)
                iam_context = get_iam_context(self.request, task)

                if target == QualityReportTarget.JOB:
                    queryset = queryset.filter(job__segment__task_id=task_id)
                elif target == QualityReportTarget.TASK:
                    queryset = queryset.filter(task_id=task_id)
                elif target == QualityReportTarget.PROJECT:
                    queryset = queryset.none()
                else:
                    raise ValidationError(
                        "Unexpected '{}' filter value '{}'. Valid values are: {}".format(
                            REPORT_TARGET_PARAM_NAME,
                            target,
                            ", ".join(m[0] for m in QualityReportTarget.choices()),
                        )
                    )

            if project_id := self.request.query_params.get("project_id", None):
                # NOTE: This filter is too complex to be implemented by other means
                project = db_utils.get_or_404(Project, project_id)
                self.check_object_permissions(self.request, project)
                iam_context = get_iam_context(self.request, project)

                if target == QualityReportTarget.JOB:
                    queryset = queryset.filter(job__segment__task__project_id=project_id)
                elif target == QualityReportTarget.TASK:
                    queryset = queryset.filter(task__project_id=project_id)
                elif target == QualityReportTarget.PROJECT:
                    queryset = queryset.filter(project_id=project_id)
                else:
                    raise ValidationError(
                        "Unexpected '{}' filter value '{}'. Valid values are: {}".format(
                            REPORT_TARGET_PARAM_NAME,
                            target,
                            ", ".join(m[0] for m in QualityReportTarget.choices()),
                        )
                    )

            perm = QualityReportPermission.create_scope_list(self.request, iam_context=iam_context)
            queryset = perm.filter(queryset)

            if target is not None:
                if target == QualityReportTarget.JOB:
                    queryset = queryset.filter(job__isnull=False)
                elif target == QualityReportTarget.TASK:
                    queryset = queryset.filter(task__isnull=False)
                elif target == QualityReportTarget.PROJECT:
                    queryset = queryset.filter(project__isnull=False)
                else:
                    raise ValidationError(
                        "Unexpected '{}' filter value '{}'. Valid values are: {}".format(
                            REPORT_TARGET_PARAM_NAME,
                            target,
                            ", ".join(m[0] for m in QualityReportTarget.choices()),
                        )
                    )

            if not query_serializer.validated_data["include_legacy"]:
                # The new UI only understands generalized reports. Legacy reports remain
                # downloadable, and API clients can discover them with include_legacy=true.
                queryset = queryset.filter(version=QualityReportVersion.GENERALIZED)
            queryset = queryset.defer("data")  # heavy field, should be excluded from COUNT(*)

        if self.action != "list":
            queryset = queryset.select_related(
                "job",
                "job__segment",
                "job__segment__task",
                "job__segment__task__project",
                "task",
                "task__project",
                "project",
            )

        return queryset

    CREATE_REPORT_RQ_ID_PARAMETER = "rq_id"

    @extend_schema(
        operation_id="quality_create_report",
        summary="Create a quality report",
        description=textwrap.dedent("""\
            Deprecation warning: Utilizing this endpoint to check the computation status is no longer possible.
            Consider using common requests API: GET /api/requests/<rq_id>
            """),
        parameters=[
            OpenApiParameter(
                CREATE_REPORT_RQ_ID_PARAMETER,
                type=str,
                description=textwrap.dedent("""\
                    The report creation request id. Can be specified to check the report
                    creation status.
                """),
                deprecated=True,
            )
        ],
        request=QualityReportCreateSerializer(required=False),
        responses={
            "201": QualityReportSerializer,
            "202": OpenApiResponse(
                RqIdSerializer,
                description=textwrap.dedent("""\
                    A quality report request has been enqueued, the request id is returned.
                    The request status can be checked at this endpoint by passing the {}
                    as the query parameter. If the request id is specified, this response
                    means the quality report request is queued or is being processed.
                """.format(CREATE_REPORT_RQ_ID_PARAMETER)),
            ),
            "400": OpenApiResponse(
                description="Invalid or failed request, check the response data for details"
            ),
        },
    )
    def create(self, request: ExtendedRequest, *args, **kwargs):
        rq_id = request.query_params.get(self.CREATE_REPORT_RQ_ID_PARAMETER, None)

        if rq_id is None:
            input_serializer = QualityReportCreateSerializer(data=request.data)
            input_serializer.is_valid(raise_exception=True)

            if task_id := input_serializer.validated_data.get("task_id"):
                target = db_utils.get_or_404(Task, task_id)
            elif project_id := input_serializer.validated_data.get("project_id"):
                target = db_utils.get_or_404(Project, project_id)
            else:
                assert False

            manager = QualityReportQueueManager(request=request, db_instance=target)
            return manager.enqueue_job()

        else:
            deprecation_date = datetime(2025, 3, 17, tzinfo=timezone.utc)
            serializer = RqIdSerializer(data={"rq_id": rq_id})
            serializer.is_valid(raise_exception=True)
            rq_id = serializer.validated_data["rq_id"]
            rq_job = QualityReportQueueManager(request=request).get_job_by_id(rq_id)

            # FUTURE-TODO: move into permissions
            # and allow not only rq job owner to check the status
            if (
                not rq_job
                or not QualityReportPermission.create_scope_check_status(
                    request, rq_job_owner_id=BaseRQMeta.for_job(rq_job).user.id
                )
                .check_access()
                .allow
            ):
                # We should not provide job existence information to unauthorized users
                response = Response(
                    "Unknown request id",
                    status=status.HTTP_404_NOT_FOUND,
                )
                deprecate_response(response, deprecation_date=deprecation_date)
                return response

            rq_job_status = rq_job.get_status(refresh=False)

            if rq_job_status == RqJobStatus.FAILED:
                message = str(rq_job.exc_info)
                rq_job.delete()
                response = Response(
                    message,
                    status=status.HTTP_500_INTERNAL_SERVER_ERROR,
                )
                deprecate_response(response, deprecation_date=deprecation_date)
                return response

            elif rq_job_status in (
                RqJobStatus.QUEUED,
                RqJobStatus.STARTED,
                RqJobStatus.SCHEDULED,
                RqJobStatus.DEFERRED,
            ):
                response = Response(
                    serializer.data,
                    status=status.HTTP_202_ACCEPTED,
                )
                deprecate_response(response, deprecation_date=deprecation_date)
                return response

            elif rq_job_status == RqJobStatus.FINISHED:
                return_value = rq_job.return_value()
                rq_job.delete()
                if not return_value:
                    response = Response(
                        "No report has been computed",
                        status=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    )
                    deprecate_response(response, deprecation_date=deprecation_date)
                    return response

                report = self.get_queryset().get(pk=return_value)
                report_serializer = QualityReportSerializer(
                    instance=report, context={"request": request}
                )
                response = Response(
                    data=report_serializer.data,
                    status=status.HTTP_201_CREATED,
                    headers=self.get_success_headers(report_serializer.data),
                )
                deprecate_response(response, deprecation_date=deprecation_date)
                return response

            raise AssertionError(f"Unexpected rq job '{rq_id}' status '{rq_job_status}'")

    @extend_schema(
        operation_id="quality_retrieve_report_data",
        summary="Get quality report contents",
        parameters=[
            OpenApiParameter(
                "format",
                type=OpenApiTypes.STR,
                enum=[QualityReportExportFormat.JSON.value],
                default=QualityReportExportFormat.JSON.value,
            ),
        ],
        responses={"200": OpenApiTypes.BINARY},
    )
    @action(detail=True, methods=["GET"], url_path="data", serializer_class=None)
    def data(self, request: ExtendedRequest, pk):
        report = self.get_object()  # check permissions
        if not report.has_readable_data:
            raise NotFound("Quality report data is not readable")

        format_name = request.query_params.get(
            "format", default=QualityReportExportFormat.JSON.value
        )
        if format_name != QualityReportExportFormat.JSON.value:
            raise ValidationError(
                {"format": f"Expected one of: {QualityReportExportFormat.JSON.value}."}
            )

        report_data, content_type = prepare_report_for_downloading(
            report,
            host=request.build_absolute_uri("/"),
        )
        return HttpResponse(report_data, content_type=content_type)

    def _ensure_generalized_report_format(self, report: QualityReport):
        match report.version:
            case QualityReportVersion.GENERALIZED:
                pass
            case QualityReportVersion.LEGACY:
                raise NotFound("Confusion matrices are not available for this report format")
            case _:
                raise AssertionError(f"Unexpected quality report version {report.version}")

    @extend_schema(
        operation_id="quality_retrieve_report_confusion",
        summary="Download quality report confusion matrices",
        responses={
            "200": OpenApiResponse(
                response=OpenApiTypes.BINARY,
                description="ZIP archive with per-requirement confusion matrices",
            )
        },
    )
    @action(detail=True, methods=["GET"], url_path="confusion", serializer_class=None)
    def confusion(self, request, pk):
        report = self.get_object()  # check permissions
        self._ensure_generalized_report_format(report)

        archive = prepare_confusion_matrices_archive_for_downloading(report)
        response = HttpResponse(archive, content_type="application/zip")
        response["Content-Disposition"] = (
            f'attachment; filename="quality-report-{report.id}-confusion.zip"'
        )
        return response

    @extend_schema(
        operation_id="quality_retrieve_report_requirement_confusion",
        summary="Get a quality report requirement confusion matrix",
        parameters=[
            OpenApiParameter(
                "requirement",
                type=OpenApiTypes.INT,
                required=True,
                description="Quality requirement id in the report",
            ),
            OpenApiParameter(
                "format",
                type=OpenApiTypes.STR,
                enum=QualityReportExportFormat.values,
                default=QualityReportExportFormat.JSON.value,
            ),
        ],
        responses={
            (200, "application/json"): OpenApiResponse(
                response=QualityReportConfusionMatrixSerializer,
                description="JSON confusion matrix for the requested quality requirement",
            ),
            (200, "text/csv"): OpenApiResponse(
                response=OpenApiTypes.BINARY,
                description="CSV confusion matrix for the requested quality requirement",
            ),
            "404": OpenApiResponse(description="Requirement confusion matrix was not found"),
        },
    )
    @action(detail=True, methods=["GET"], url_path="confusion/matrix", serializer_class=None)
    def confusion_matrix(self, request, pk):
        report = self.get_object()  # check permissions
        self._ensure_generalized_report_format(report)

        requirement = request.query_params.get("requirement")
        if not requirement:
            raise ValidationError({"requirement": "This query parameter is required."})
        try:
            requirement_id = int(requirement)
        except ValueError as ex:
            raise ValidationError({"requirement": "A valid integer is required."}) from ex

        try:
            format_name = QualityReportExportFormat(
                request.query_params.get("format", default=QualityReportExportFormat.JSON.value)
            )
        except ValueError as ex:
            raise ValidationError(
                {"format": f"Expected one of: {', '.join(QualityReportExportFormat.values)}."}
            ) from ex

        match format_name:
            case QualityReportExportFormat.JSON:
                matrix_json = prepare_requirement_confusion_matrix_json(
                    report,
                    requirement_id=requirement_id,
                )
                if matrix_json is None:
                    raise NotFound(
                        f"Confusion matrix for quality requirement '{requirement_id}' was not found"
                    )

                return Response(matrix_json)
            case QualityReportExportFormat.CSV:
                matrix_csv = prepare_requirement_confusion_matrix_for_downloading(
                    report,
                    requirement_id=requirement_id,
                )
                if matrix_csv is None:
                    raise NotFound(
                        f"Confusion matrix for quality requirement '{requirement_id}' was not found"
                    )

                filename_requirement = f"requirement-{requirement_id}"
                response = HttpResponse(matrix_csv, content_type="text/csv")
                response["Content-Disposition"] = (
                    f'attachment; filename="quality-report-{report.id}-'
                    f'{filename_requirement}-confusion.csv"'
                )
                return response
            case _:
                raise AssertionError(f"Unsupported quality report export format '{format_name}'")


SETTINGS_PARENT_TYPE_PARAM_NAME = "parent_type"


@extend_schema(tags=["quality"])
@extend_schema_view(
    list=extend_schema(
        summary="List quality settings instances",
        description=textwrap.dedent("""\
            Please note that child task settings are included by default
            if the "project_id" filter is used.
            If you want to restrict results only to a specific parent type, use the "{}" parameter.
        """).format(SETTINGS_PARENT_TYPE_PARAM_NAME),
        parameters=[
            # These filters are implemented differently from others
            OpenApiParameter(
                "project_id",
                type=OpenApiTypes.INT,
                description="A simple equality filter for project id",
            ),
            OpenApiParameter(
                SETTINGS_PARENT_TYPE_PARAM_NAME,
                type=OpenApiTypes.STR,
                description="A simple equality filter for parent instance type",
                enum=[v[0] for v in QualitySettingsParentType.choices()],
            ),
        ],
        responses={
            "200": QualitySettingsSerializer(many=True),
        },
    ),
    retrieve=extend_schema(
        summary="Get quality settings instance details",
        parameters=[
            OpenApiParameter(
                "id",
                type=OpenApiTypes.INT,
                location="path",
                description="An id of a quality settings instance",
            )
        ],
        responses={
            "200": QualitySettingsSerializer,
        },
    ),
    partial_update=extend_schema(
        summary="Update a quality settings instance",
        parameters=[
            OpenApiParameter(
                "id",
                type=OpenApiTypes.INT,
                location="path",
                description="An id of a quality settings instance",
            )
        ],
        request=QualitySettingsSerializer(partial=True),
        responses={
            "200": QualitySettingsSerializer,
        },
    ),
    update=extend_schema(
        summary="Replace a quality settings instance",
        parameters=[
            OpenApiParameter(
                "id",
                type=OpenApiTypes.INT,
                location="path",
                description="An id of a quality settings instance",
            )
        ],
        request=QualitySettingsSerializer,
        responses={
            "200": QualitySettingsSerializer,
        },
    ),
)
class QualitySettingsViewSet(
    viewsets.GenericViewSet,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    PartialUpdateModelMixin,
):
    queryset = QualitySettings.objects.prefetch_related("requirements", "requirements__parent")

    iam_supports_organization_params = True
    iam_permission_class = QualitySettingPermission

    search_fields = []
    simple_filters = ("task_id", "inherit")
    filter_fields = (*simple_filters, "id", "project_id", "created_date", "updated_date")
    ordering_fields = list(filter_fields)
    ordering = "id"

    serializer_class = QualitySettingsSerializer

    def get_queryset(self):
        queryset = super().get_queryset()

        if self.action == "list":
            iam_context = None

            if task_id := self.request.query_params.get("task_id", None):
                # This filter requires extra checks
                task = db_utils.get_or_404(Task, task_id)
                self.check_object_permissions(self.request, task)
                iam_context = get_iam_context(self.request, task)
            elif project_id := self.request.query_params.get("project_id", None):
                # This filter requires extra checks
                project = db_utils.get_or_404(Project, project_id)
                self.check_object_permissions(self.request, project)
                iam_context = get_iam_context(self.request, project)

                # Include nested settings
                queryset = queryset.filter(
                    Q(task__project__id=project_id) | Q(project__id=project_id)
                )

            if parent_type := self.request.query_params.get(SETTINGS_PARENT_TYPE_PARAM_NAME, None):
                if parent_type == QualitySettingsParentType.TASK:
                    queryset = queryset.filter(task__isnull=False)
                elif parent_type == QualitySettingsParentType.PROJECT:
                    queryset = queryset.filter(project__isnull=False)
                else:
                    raise ValidationError(
                        "Unexpected '{}' filter value '{}'. Valid values are: {}".format(
                            SETTINGS_PARENT_TYPE_PARAM_NAME,
                            parent_type,
                            ", ".join(m[0] for m in QualitySettingsParentType.choices()),
                        )
                    )

            permissions = QualitySettingPermission.create_scope_list(
                self.request, iam_context=iam_context
            )
            queryset = permissions.filter(queryset)

        return queryset


@extend_schema(tags=["quality"])
@extend_schema_view(
    list=extend_schema(
        summary="List quality requirements",
        parameters=[
            OpenApiParameter("task_id", type=OpenApiTypes.INT, description="Task id filter"),
            OpenApiParameter("project_id", type=OpenApiTypes.INT, description="Project id filter"),
            OpenApiParameter(
                "settings_id", type=OpenApiTypes.INT, description="Settings id filter"
            ),
        ],
        responses={"200": QualityRequirementListItemSerializer(many=True)},
    ),
    create=extend_schema(
        summary="Create a quality requirement",
        request=QualityRequirementSerializer,
        responses={"201": QualityRequirementSerializer},
    ),
    retrieve=extend_schema(
        summary="Get quality requirement details",
        responses={"200": QualityRequirementSerializer},
    ),
    partial_update=extend_schema(
        summary="Update a quality requirement",
        request=QualityRequirementSerializer(partial=True),
        responses={"200": QualityRequirementSerializer},
    ),
    update=extend_schema(
        summary="Replace a quality requirement",
        request=QualityRequirementSerializer,
        responses={"200": QualityRequirementSerializer},
    ),
    destroy=extend_schema(
        summary="Delete a quality requirement",
        responses={"204": OpenApiResponse(description="Requirement deleted")},
    ),
)
class QualityRequirementViewSet(
    viewsets.GenericViewSet,
    mixins.ListModelMixin,
    mixins.CreateModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    PartialUpdateModelMixin,
    mixins.DestroyModelMixin,
):
    queryset = QualityRequirement.objects.all()

    iam_supports_organization_params = True
    iam_permission_class = QualityRequirementPermission

    search_fields = []
    simple_filters = ("annotation_type", "enabled")
    filter_fields = (
        *simple_filters,
        "id",
        "settings_id",
        "task_id",
        "project_id",
        "created_date",
        "updated_date",
    )
    lookup_fields = {
        "task_id": "settings__task_id",
        "project_id": "settings__project_id",
    }
    ordering_fields = list(filter_fields) + ["name", "sort_order"]
    ordering = "id"

    serializer_class = QualityRequirementSerializer

    def get_serializer_class(self) -> type[QualityRequirementSerializer]:
        if self.action == "list":
            return QualityRequirementListItemSerializer

        return super().get_serializer_class()

    def get_queryset(self):
        queryset = super().get_queryset()

        if self.action == "list":
            iam_context = None
            if settings_id := self.request.query_params.get("settings_id", None):
                settings = db_utils.get_or_404(QualitySettings, settings_id)
                self.check_object_permissions(self.request, settings)
                iam_context = get_iam_context(self.request, settings)
                queryset = queryset.filter(settings_id=settings_id)
            elif task_id := self.request.query_params.get("task_id", None):
                task = db_utils.get_or_404(Task, task_id)
                self.check_object_permissions(self.request, task)
                iam_context = get_iam_context(self.request, task)
                queryset = queryset.filter(settings__task_id=task_id)
            elif project_id := self.request.query_params.get("project_id", None):
                project = db_utils.get_or_404(Project, project_id)
                self.check_object_permissions(self.request, project)
                iam_context = get_iam_context(self.request, project)
                # Include requirements from both project settings and task settings under the project.
                queryset = queryset.filter(
                    Q(settings__project_id=project_id) | Q(settings__task__project_id=project_id)
                )

            permissions = QualityRequirementPermission.create_scope_list(
                self.request, iam_context=iam_context
            )
            queryset = permissions.filter(queryset)
            # NOTE @grigorii: Exclude the potentially large JSON field from the pagination
            # COUNT query. The page serializer loads it separately for returned objects.
            queryset = queryset.defer("attribute_comparison")
        else:
            queryset = queryset.select_related(
                "settings",
                "settings__task",
                "settings__task__project",
                "settings__project",
                "parent",
            )

        return queryset

    @extend_schema(
        summary="Create a hierarchy of quality requirements",
        request=QualityRequirementBulkCreateSerializer,
        responses={"201": QualityRequirementSerializer(many=True)},
    )
    @action(
        detail=False,
        methods=["POST"],
        url_path="bulk",
        serializer_class=QualityRequirementBulkCreateSerializer,
        pagination_class=None,
        filter_backends=[],
    )
    def bulk_create(self, request: ExtendedRequest) -> Response:
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        requirements = serializer.save()
        response_serializer = QualityRequirementSerializer(
            requirements,
            many=True,
            context=self.get_serializer_context(),
        )
        return Response(response_serializer.data, status=status.HTTP_201_CREATED)

    def perform_destroy(self, instance):
        if instance.is_base:
            raise ValidationError("Base quality requirements cannot be deleted.")

        if instance.children.exists():
            raise ValidationError(
                "A quality requirement with child requirements cannot be deleted."
            )

        settings = instance.settings
        result = super().perform_destroy(instance)
        settings.save()
        return result
