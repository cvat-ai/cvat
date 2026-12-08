# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from io import BytesIO
from zipfile import ZipFile

from django.test import override_settings
from PIL import Image
from rest_framework import status

from cvat.apps.engine.models import DataChoice, FrameQuality, Job, StorageMethodChoice, Task
from cvat.apps.engine.tests.utils import ApiTestBase, generate_image_file, generate_video_file
from cvat.apps.iam.models import User


@override_settings(MEDIA_CACHE_ALLOW_STATIC_CACHE=True)
class GroundTruthMediaTestCase(ApiTestBase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin = User.objects.create_superuser(username="admin", email="", password="admin")

    def _upload_task(self, media: str, *, use_cache: bool, create_gt: bool) -> int:
        match media:
            case "images":
                files = [
                    generate_image_file(f"{frame}.jpg", size=(32 + frame, 24)) for frame in range(4)
                ]
            case "video":
                _, video = generate_video_file("frames.mp4", width=32, height=24, fps=4)
                files = [video]
            case "point cloud":
                clouds = BytesIO()
                clouds.name = "frames.zip"
                with ZipFile(clouds, "w") as archive:
                    for frame in range(4):
                        archive.writestr(
                            f"{frame}.pcd",
                            "VERSION .7\nFIELDS x y z\nSIZE 4 4 4\nTYPE F F F\nCOUNT 1 1 1\n"
                            "WIDTH 1\nHEIGHT 1\nPOINTS 1\nDATA ascii\n"
                            f"{frame} 0 0\n",
                        )
                clouds.seek(0)
                files = [clouds]
            case _:
                raise AssertionError(f"Unexpected media {media}")

        response = self._post_request("/api/tasks", self.admin, data={"name": media, "labels": []})
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        task_id = response.data["id"]

        data = {
            "image_quality": 70,
            "chunk_size": 4,
            "use_cache": use_cache,
            **{f"client_files[{index}]": file for index, file in enumerate(files)},
        }
        if create_gt:
            data.update(
                {
                    "validation_params.mode": "gt",
                    "validation_params.frame_selection_method": "random_uniform",
                    "validation_params.frame_count": 2,
                    "validation_params.random_seed": 42,
                }
            )
        response = self._post_request(
            f"/api/tasks/{task_id}/data", self.admin, format="multipart", data=data
        )
        self.assertEqual(response.status_code, status.HTTP_202_ACCEPTED, response.content)
        self._check_request_status(self.admin, response.data["rq_id"])
        self.assertEqual(
            Task.objects.get(pk=task_id).data.storage_method,
            StorageMethodChoice.CACHE if use_cache else StorageMethodChoice.FILE_SYSTEM,
        )
        return task_id

    def _assert_job_media(self, job_id: int, frames: list[int], media: str) -> None:
        response = self._get_request(f"/api/jobs/{job_id}", self.admin)
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        path = f"/api/jobs/{job_id}/data"

        for quality in FrameQuality:
            self.assertEqual(
                response.data[f"data_{quality.name.lower()}_chunk_type"], DataChoice.IMAGESET
            )
            params = {"quality": quality.name.lower()}
            chunk = self._get_request(
                path, self.admin, query_params={**params, "type": "chunk", "index": 0}
            )
            self.assertEqual(chunk.status_code, status.HTTP_200_OK, chunk.content)
            self.assertEqual(chunk["Content-Type"], "application/zip")
            with ZipFile(BytesIO(chunk.content)) as archive:
                names = archive.namelist()
                self.assertEqual(len(names), len(frames))
                for frame, name in zip(frames, names):
                    response_frame = self._get_request(
                        path, self.admin, query_params={**params, "type": "frame", "number": frame}
                    )
                    self.assertEqual(response_frame.status_code, status.HTTP_200_OK)
                    self.assertEqual(response_frame.content, archive.read(name))
                    if media == "point cloud":
                        self.assertTrue(name.endswith(".pcd"))
                        self.assertTrue(response_frame.content.endswith(f"{frame} 0 0\n".encode()))
                    else:
                        with Image.open(BytesIO(response_frame.content)) as image:
                            self.assertEqual(
                                image.size, (32 + (frame if media == "images" else 0), 24)
                            )

    def test_can_read_gt_media_when_job_is_created_after_upload(self) -> None:
        # https://github.com/cvat-ai/cvat/pull/11557#discussion_r4800745266
        for media, use_cache in (
            ("images", False),
            ("video", False),
            ("point cloud", False),
            ("video", True),
        ):
            with self.subTest(media=media, use_cache=use_cache):
                task_id = self._upload_task(media, use_cache=use_cache, create_gt=False)
                frames = [1, 3]
                job = self._post_request(
                    "/api/jobs",
                    self.admin,
                    data={
                        "task_id": task_id,
                        "type": "ground_truth",
                        "frame_selection_method": "manual",
                        "frames": frames,
                    },
                )
                self.assertEqual(job.status_code, status.HTTP_201_CREATED, job.content)

                self._assert_job_media(job.data["id"], frames, media)

    def test_reads_prebuilt_gt_chunks_when_job_is_created_during_upload(self) -> None:
        for media in ("images", "video", "point cloud"):
            with self.subTest(media=media):
                task_id = self._upload_task(media, use_cache=False, create_gt=True)
                job = Job.objects.get(segment__task_id=task_id, type="ground_truth")
                for quality in FrameQuality:
                    chunk_file = job.segment.get_static_chunk_path(0, quality)
                    self.assertTrue(chunk_file.is_file())
                    response = self._get_request(
                        f"/api/jobs/{job.id}/data",
                        self.admin,
                        query_params={"type": "chunk", "index": 0, "quality": quality.name.lower()},
                    )
                    self.assertEqual(response.status_code, status.HTTP_200_OK)
                    self.assertEqual(response.content, chunk_file.read_bytes())

                self._assert_job_media(job.id, sorted(job.segment.frame_set), media)

    def test_gt_chunk_in_task_numbering_uses_pcd_placeholders(self) -> None:
        task_id = self._upload_task("point cloud", use_cache=False, create_gt=True)
        job = Job.objects.get(segment__task_id=task_id, type="ground_truth")
        gt_frames = job.segment.frame_set
        self.assertEqual(len(gt_frames), 2)

        response = self._get_request(
            f"/api/jobs/{job.id}/data",
            self.admin,
            query_params={"type": "chunk", "number": 0, "quality": "compressed"},
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        with ZipFile(BytesIO(response.content)) as archive:
            self.assertEqual(archive.namelist(), [f"{frame:06d}.pcd" for frame in range(4)])
            for frame, name in enumerate(archive.namelist()):
                self.assertIn(
                    b"POINTS 1\n" if frame in gt_frames else b"POINTS 0\n", archive.read(name)
                )
