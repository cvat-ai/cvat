# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from typing import Any
from unittest import mock

from django.db import connection
from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from cvat.apps.engine import models
from cvat.apps.engine.serializers import IssueWriteSerializer
from cvat.apps.iam.models import User


def patch_issue_concurrently(
    issue_id: int, username: str, updates: list[dict[str, Any]]
) -> list[int]:
    assert connection.vendor == "postgresql"
    reviewer = User.objects.get(username=username)
    ready_to_save = Barrier(len(updates), timeout=10)
    update = IssueWriteSerializer.update

    def synchronized_update(
        serializer: IssueWriteSerializer, instance: models.Issue, validated_data: dict[str, Any]
    ) -> models.Issue:
        # Both requests must read the issue before either takes the row lock.
        ready_to_save.wait()
        return update(serializer, instance, validated_data)

    def patch_issue(payload: dict[str, Any]) -> int:
        client = APIClient(HTTP_HOST="localhost")
        client.force_authenticate(user=reviewer)
        try:
            return client.patch(f"/api/issues/{issue_id}", payload, format="json").status_code
        finally:
            connection.close()

    with mock.patch.object(IssueWriteSerializer, "update", synchronized_update):
        with ThreadPoolExecutor(max_workers=len(updates)) as workers:
            return list(workers.map(patch_issue, updates, timeout=20))


class IssueReviewContextTest(APITestCase):
    def test_saving_a_view_returns_not_found_after_concurrent_issue_deletion(self) -> None:
        reviewer = User.objects.create_superuser(username="reviewer", email="", password=None)
        self.client.force_authenticate(user=reviewer)
        task = models.Task.objects.create(
            name="3D review",
            data=models.Data.objects.create(size=1, stop_frame=0),
            dimension=models.DimensionType.DIM_3D,
            media_type=models.MediaType.POINT_CLOUD,
        )
        segment = models.Segment.objects.create(task=task, start_frame=0, stop_frame=0)
        job = models.Job.objects.create(segment=segment)
        issue = self.client.post(
            "/api/issues",
            {"job": job.id, "frame": 0, "position": [0, 0, 1], "message": "Check this object"},
            format="json",
        )
        self.assertEqual(issue.status_code, status.HTTP_201_CREATED, issue.data)
        issue_url = f"/api/issues/{issue.data['id']}"
        view = {
            "format": "3d-perspective-v1",
            "position": [10, -5, 8],
            "target": [0, 0, 1],
            "up": [0, 0, 1],
            "zoom": 1.5,
        }
        update = IssueWriteSerializer.update

        def delete_before_update(
            serializer: IssueWriteSerializer, instance: models.Issue, validated_data: dict[str, Any]
        ) -> models.Issue:
            self.assertEqual(self.client.delete(issue_url).status_code, status.HTTP_204_NO_CONTENT)
            return update(serializer, instance, validated_data)

        with mock.patch.object(IssueWriteSerializer, "update", delete_before_update):
            response = self.client.patch(
                issue_url, {"metadata": {"views": {"perspective": view}}}, format="json"
            )

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND, response.data)
        self.assertEqual(self.client.get(issue_url).status_code, status.HTTP_404_NOT_FOUND)
