# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from typing import Any
from unittest import mock

from rest_framework import status
from rest_framework.response import Response
from rest_framework.test import APITestCase

from cvat.apps.engine import models
from cvat.apps.engine.serializers import IssueWriteSerializer
from cvat.apps.iam.models import User

CUBOID = [1, 2, 3, 0, 0, 0.2, 4, 5, 6, 0, 0, 0, 0, 0, 0, 0]
CAMERA_VIEW = {
    "format": "3d-perspective-v1",
    "position": [10, -5, 8],
    "target": [0, 0, 1],
    "up": [0, 0, 1],
    "zoom": 1.5,
}
IMAGE_VIEW = {
    "format": "2d-image-v1",
    "center": [100.5, 200.25],
    "scale": 2.5,
    "rotation": 90,
}


class IssueReviewContextTest(APITestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.reviewer = User.objects.create_superuser(username="reviewer", email="", password=None)
        data = models.Data.objects.create(
            size=6, start_frame=10, stop_frame=20, frame_filter="step=2"
        )
        task = models.Task.objects.create(
            name="3D review",
            data=data,
            dimension=models.DimensionType.DIM_3D,
            media_type=models.MediaType.POINT_CLOUD,
        )
        segment = models.Segment.objects.create(task=task, start_frame=0, stop_frame=5)
        cls.job = models.Job.objects.create(segment=segment)
        label = models.Label.objects.create(task=task, name="car", type=models.ShapeType.CUBOID)
        cls.shape = models.LabeledShape.objects.create(
            job=cls.job, frame=1, label=label, type=models.ShapeType.CUBOID, points=CUBOID
        )
        image_data = models.Data.objects.create(size=3, stop_frame=2)
        image_task = models.Task.objects.create(
            name="2D review",
            data=image_data,
            dimension=models.DimensionType.DIM_2D,
            media_type=models.MediaType.IMAGE,
        )
        image_segment = models.Segment.objects.create(task=image_task, start_frame=0, stop_frame=1)
        cls.image_job = models.Job.objects.create(segment=image_segment)

    def setUp(self) -> None:
        super().setUp()
        self.client.force_authenticate(user=self.reviewer)

    def create_issue(self, **context: Any) -> Response:
        return self.client.post(
            "/api/issues",
            {
                "job": self.job.id,
                "frame": 1,
                "position": [0, 0, 1],
                "message": "Check this object",
                **context,
            },
            format="json",
        )

    def test_can_create_point_issue_on_a_task_relative_frame(self) -> None:
        response = self.create_issue()

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(response.data["position"], [0, 0, 1])
        self.assertEqual(response.data["frame"], 1)
        self.assertIsNone(response.data["metadata"])
        comments = self.client.get(response.data["comments"]["url"])
        self.assertEqual(comments.data["results"][0]["message"], "Check this object")

    def test_cannot_create_a_3d_issue_outside_the_job(self) -> None:
        response = self.create_issue(frame=6)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("frame", response.data)

    def test_can_move_a_cuboid_issue_without_editing_the_annotation(self) -> None:
        metadata = {"views": {"perspective": CAMERA_VIEW}}
        response = self.create_issue(position=CUBOID, metadata=metadata)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(response.data["position"], CUBOID)
        updated = [7, 8, 9, *CUBOID[3:]]
        issue_url = f"/api/issues/{response.data['id']}"

        response = self.client.patch(issue_url, {"position": updated}, format="json")

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        saved = self.client.get(issue_url).data
        self.assertEqual(saved["position"], updated)
        self.assertEqual(response.data["metadata"], metadata)
        self.assertEqual(saved["metadata"], metadata)
        self.assertEqual(response.data["comments"]["count"], 1)
        annotation = self.client.get(f"/api/jobs/{self.job.id}/annotations").data["shapes"][0]
        self.assertEqual(annotation["points"], CUBOID)

    def test_cannot_save_invalid_3d_positions(self) -> None:
        for position in ([1, 2], [0, 0, "inf"], [*CUBOID[:6], 0, *CUBOID[7:]]):
            with self.subTest(position=position):
                response = self.create_issue(position=position)

                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn("position", response.data)

    def test_can_save_and_update_camera_views_without_changing_geometry(self) -> None:
        metadata = {
            "views": {
                "perspective": CAMERA_VIEW,
                "alternate": {**CAMERA_VIEW, "position": [5, -10, 8]},
            }
        }
        response = self.create_issue(position=CUBOID)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertIsNone(response.data["metadata"])
        issue_url = f"/api/issues/{response.data['id']}"
        updated_view = {**CAMERA_VIEW, "zoom": 2}

        initial = self.client.patch(issue_url, {"metadata": metadata}, format="json")
        updated = self.client.patch(
            issue_url,
            {"metadata": {"views": {"perspective": updated_view}}},
            format="json",
        )

        self.assertEqual(initial.status_code, status.HTTP_200_OK, initial.data)
        self.assertEqual(initial.data["metadata"], metadata)
        self.assertEqual(updated.status_code, status.HTTP_200_OK, updated.data)
        saved = self.client.get(issue_url).data
        self.assertEqual(saved["position"], CUBOID)
        self.assertEqual(
            saved["metadata"], {"views": {**metadata["views"], "perspective": updated_view}}
        )

    def test_saving_a_view_returns_not_found_after_concurrent_issue_deletion(self) -> None:
        issue = self.create_issue()
        self.assertEqual(issue.status_code, status.HTTP_201_CREATED, issue.data)
        issue_url = f"/api/issues/{issue.data['id']}"
        update = IssueWriteSerializer.update

        def delete_before_update(
            serializer: IssueWriteSerializer, instance: models.Issue, validated_data: dict[str, Any]
        ) -> models.Issue:
            self.assertEqual(self.client.delete(issue_url).status_code, status.HTTP_204_NO_CONTENT)
            return update(serializer, instance, validated_data)

        with mock.patch.object(IssueWriteSerializer, "update", delete_before_update):
            response = self.client.patch(
                issue_url, {"metadata": {"views": {"perspective": CAMERA_VIEW}}}, format="json"
            )

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND, response.data)
        self.assertEqual(self.client.get(issue_url).status_code, status.HTTP_404_NOT_FOUND)

    def test_cannot_save_an_image_view_on_a_3d_issue(self) -> None:
        issue = self.create_issue()
        self.assertEqual(issue.status_code, status.HTTP_201_CREATED, issue.data)

        response = self.client.patch(
            f"/api/issues/{issue.data['id']}",
            {"metadata": {"views": {"image": IMAGE_VIEW}}},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("format", response.data["metadata"]["views"]["image"])

    def test_cannot_save_invalid_camera_views(self) -> None:
        for changes in (
            {"format": "unknown-format"},
            {"format": []},
            {"position": [1, 2]},
            {"position": CAMERA_VIEW["target"]},
            {"up": [0, 0, 0]},
            {"zoom": 0},
            {"zoom": "inf"},
        ):
            with self.subTest(changes=changes):
                views = {"perspective": CAMERA_VIEW, "alternate": {**CAMERA_VIEW, **changes}}
                response = self.create_issue(metadata={"views": views})

                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn("alternate", response.data["metadata"]["views"])

    def test_can_set_a_2d_view_only_at_creation(self) -> None:
        metadata = {"views": {"image": IMAGE_VIEW}}
        response = self.create_issue(
            job=self.image_job.id, position=[0, 0, 1, 1], metadata=metadata
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(response.data["metadata"], metadata)
        issue_url = f"/api/issues/{response.data['id']}"

        response = self.client.patch(
            issue_url,
            {"metadata": {"views": {"image": {**IMAGE_VIEW, "scale": 3}}}},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.data)
        self.assertIn("metadata", response.data)

        response = self.client.patch(issue_url, {"resolved": True}, format="json")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertTrue(response.data["resolved"])
        self.assertEqual(self.client.get(issue_url).data["metadata"], metadata)

    def test_cannot_save_invalid_2d_views(self) -> None:
        for changes in (
            {"center": [1]},
            {"center": [1, "inf"]},
            {"scale": 0},
            {"scale": "inf"},
            {"rotation": 45},
        ):
            with self.subTest(changes=changes):
                response = self.create_issue(
                    job=self.image_job.id,
                    position=[0, 0, 1, 1],
                    metadata={"views": {"image": {**IMAGE_VIEW, **changes}}},
                )

                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn(next(iter(changes)), response.data["metadata"]["views"]["image"])

    def test_cannot_save_a_2d_view_outside_the_job(self) -> None:
        response = self.create_issue(
            job=self.image_job.id,
            frame=2,
            position=[0, 0, 1, 1],
            metadata={"views": {"image": IMAGE_VIEW}},
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("frame", response.data)

    def test_view_format_must_match_job_dimension(self) -> None:
        for job, position, view, incompatible in (
            (self.image_job, [0, 0, 1, 1], IMAGE_VIEW, CAMERA_VIEW),
            (self.job, [0, 0, 1], CAMERA_VIEW, IMAGE_VIEW),
        ):
            with self.subTest(view_format=incompatible["format"]):
                response = self.create_issue(
                    job=job.id,
                    position=position,
                    metadata={"views": {"primary": view, "other": incompatible}},
                )

                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn("format", response.data["metadata"]["views"]["other"])

    def test_annotation_edits_and_deletion_preserve_the_issue(self) -> None:
        response = self.create_issue(position=CUBOID)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        issue_url = f"/api/issues/{response.data['id']}"
        annotation_url = f"/api/jobs/{self.job.id}/annotations"
        annotation = self.client.get(annotation_url).data["shapes"][0]
        annotation["points"] = [2, 3, 4, *CUBOID[3:]]
        annotations = {"shapes": [annotation], "tracks": [], "tags": []}
        response = self.client.patch(f"{annotation_url}?action=update", annotations, format="json")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(response.data["shapes"][0]["id"], self.shape.id)
        self.assertEqual(self.client.get(issue_url).data["position"], CUBOID)

        response = self.client.patch(f"{annotation_url}?action=delete", annotations, format="json")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(self.client.get(annotation_url).data["shapes"], [])

        response = self.client.patch(issue_url, {"resolved": True}, format="json")

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(response.data["position"], CUBOID)
        self.assertTrue(response.data["resolved"])
