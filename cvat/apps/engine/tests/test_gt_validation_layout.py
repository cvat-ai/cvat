# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from rest_framework import status

from cvat.apps.engine.tests.utils import ApiTestBase, generate_image_file
from cvat.apps.iam.models import User


class GroundTruthValidationLayoutTestCase(ApiTestBase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin = User.objects.create_superuser(username="admin", email="", password="admin")

    def test_can_exclude_a_relative_frame_from_api_created_ground_truth(self) -> None:
        # https://github.com/cvat-ai/cvat/pull/11557#discussion_r4800219743
        task = self._post_request(
            "/api/tasks", self.admin, data={"name": "Validation frame indices", "labels": []}
        )
        self.assertEqual(task.status_code, status.HTTP_201_CREATED, task.content)
        task_id = task.data["id"]
        upload = self._post_request(
            f"/api/tasks/{task_id}/data",
            self.admin,
            format="multipart",
            data={
                "image_quality": 70,
                "start_frame": 2,
                "frame_filter": "step=3",
                **{f"client_files[{i}]": generate_image_file(f"{i}.jpg") for i in range(9)},
            },
        )
        self.assertEqual(upload.status_code, status.HTTP_202_ACCEPTED, upload.content)
        self._check_request_status(self.admin, upload.data["rq_id"])
        job = self._post_request(
            "/api/jobs",
            self.admin,
            data={
                "task_id": task_id,
                "type": "ground_truth",
                "frame_selection_method": "manual",
                "frames": [0, 2],
            },
        )
        self.assertEqual(job.status_code, status.HTTP_201_CREATED, job.content)

        url = f"/api/tasks/{task_id}/validation_layout"
        layout = self._get_request(url, self.admin)
        self.assertEqual(layout.status_code, status.HTTP_200_OK, layout.content)
        self.assertEqual(layout.data["validation_frames"], [0, 2])
        updated = self._patch_request(url, self.admin, data={"disabled_frames": [0]})
        self.assertEqual(updated.status_code, status.HTTP_200_OK, updated.content)
        self.assertEqual(updated.data["disabled_frames"], [0])
