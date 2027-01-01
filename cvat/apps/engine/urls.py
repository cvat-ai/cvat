# Copyright (C) 2018-2022 Intel Corporation
# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from typing import Any, ClassVar

from django.conf import settings
from django.urls import include, path
from django.utils import translation
from django.views.generic import RedirectView
from drf_spectacular.generators import SchemaGenerator
from drf_spectacular.views import SpectacularAPIView, SpectacularRedocView, SpectacularSwaggerView
from rest_framework import routers

from . import views


class CachedSchemaGenerator(SchemaGenerator):
    """
    Generates the API schema once per process for each language and API version.

    The schema only changes with the server code, and it is the same for every user.
    Requests with the "lang" parameter are not cached, because it accepts any value.
    """

    _cache: ClassVar[dict[tuple, dict[str, Any]]] = {}

    def get_schema(self, request=None, public=False):
        if request is None or "lang" in request.query_params:
            return super().get_schema(request=request, public=public)

        key = (translation.get_language(), self.api_version, public)
        schema = self._cache.get(key)
        if schema is None:
            schema = super().get_schema(request=request, public=public)
            self._cache[key] = schema
        return schema


router = routers.DefaultRouter(trailing_slash=False)
router.register("projects", views.ProjectViewSet)
router.register("tasks", views.TaskViewSet)
router.register("jobs", views.JobViewSet)
router.register("users", views.UserViewSet)
router.register("server", views.ServerViewSet, basename="server")
router.register("issues", views.IssueViewSet)
router.register("comments", views.CommentViewSet)
router.register("labels", views.LabelViewSet)
router.register("cloudstorages", views.CloudStorageViewSet)
router.register("assets", views.AssetsViewSet)
router.register("guides", views.AnnotationGuidesViewSet)

urlpatterns = [
    # Entry point for a client
    path("", RedirectView.as_view(url=settings.UI_URL, permanent=True, query_string=True)),
    # documentation for API
    path(
        "api/schema/",
        SpectacularAPIView.as_view(
            permission_classes=[],  # This endpoint is available for everyone
            generator_class=CachedSchemaGenerator,
        ),
        name="schema",
    ),
    path(
        "api/swagger/",
        SpectacularSwaggerView.as_view(
            url_name="schema",
            permission_classes=[],  # This endpoint is available for everyone
        ),
        name="swagger",
    ),
    path(
        "api/docs/",
        SpectacularRedocView.as_view(
            url_name="schema",
            permission_classes=[],  # This endpoint is available for everyone
        ),
        name="redoc",
    ),
    # entry point for API
    path("api/", include("cvat.apps.iam.urls")),
    path("api/", include("cvat.apps.organizations.urls")),
    path("api/", include(router.urls)),
]
