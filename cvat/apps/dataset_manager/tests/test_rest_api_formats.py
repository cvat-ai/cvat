# Copyright (C) 2021-2022 Intel Corporation
# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import copy
import itertools
import json
import multiprocessing
import os
import os.path as osp
import random
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Callable
from contextlib import ExitStack, contextmanager
from datetime import timedelta
from functools import partial
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from time import sleep
from typing import Any, ClassVar, overload
from unittest.mock import DEFAULT as MOCK_DEFAULT
from unittest.mock import patch

import av
import datumaro
import django_rq
import numpy as np
import rq.worker
from attr import define, field
from datumaro.components.comparator import EqualityComparator
from datumaro.components.dataset import Dataset
from django.conf import settings
from django.contrib.auth.models import Group
from django.test import override_settings
from PIL import Image
from rest_framework import status
from rq.job import JobStatus as RQJobStatus

import cvat.apps.dataset_manager as dm
from cvat.apps.dataset_manager.bindings import CvatDataExtractor, TaskData
from cvat.apps.dataset_manager.cron import ExportCacheDirectoryCleaner
from cvat.apps.dataset_manager.task import TaskAnnotation
from cvat.apps.dataset_manager.tests.utils import (
    TestDir,
    ensure_extractors_efficiency,
    ensure_streaming_importers,
)
from cvat.apps.dataset_manager.util import get_export_cache_lock
from cvat.apps.dataset_manager.views import export
from cvat.apps.engine.models import Task
from cvat.apps.engine.tests.utils import (
    ExportApiTestBase,
    ForceLogin,
    ImportApiTestBase,
    clear_rq_jobs,
    get_paginated_collection,
    set_rq_async_mode,
)
from cvat.apps.iam.models import User

projects_path = osp.join(osp.dirname(__file__), "assets", "projects.json")
with open(projects_path) as file:
    projects = json.load(file)

tasks_path = osp.join(osp.dirname(__file__), "assets", "tasks.json")
with open(tasks_path) as file:
    tasks = json.load(file)

annotation_path = osp.join(osp.dirname(__file__), "assets", "annotations.json")
with open(annotation_path) as file:
    annotations = json.load(file)

DEFAULT_ATTRIBUTES_FORMATS = [
    "VGGFace2 1.0",
    "WiderFace 1.0",
    "Ultralytics YOLO Classification 1.0",
    "YOLO 1.1",
    "Ultralytics YOLO Detection 1.0",
    "Ultralytics YOLO Detection Track 1.0",
    "Ultralytics YOLO Segmentation 1.0",
    "Ultralytics YOLO Oriented Bounding Boxes 1.0",
    "Ultralytics YOLO Pose 1.0",
    "PASCAL VOC 1.1",
    "Segmentation mask 1.1",
    "ImageNet 1.0",
    "Cityscapes 1.0",
    "MOTS PNG 1.0",
]


def generate_image_file(filename, size=(100, 50)):
    f = BytesIO()
    image = Image.new("RGB", size=size)
    image.save(f, "jpeg")
    f.name = filename
    f.seek(0)
    return f


def generate_video_file(filename, width=1280, height=720, duration=1, fps=25, codec_name="mpeg4"):
    f = BytesIO()
    total_frames = duration * fps
    file_ext = os.path.splitext(filename)[1][1:]
    container = av.open(f, mode="w", format=file_ext)

    stream = container.add_stream(codec_name=codec_name, rate=fps)
    stream.width = width
    stream.height = height
    stream.pix_fmt = "yuv420p"

    for frame_i in range(total_frames):
        img = np.empty((stream.width, stream.height, 3))
        img[:, :, 0] = 0.5 + 0.5 * np.sin(2 * np.pi * (0 / 3 + frame_i / total_frames))
        img[:, :, 1] = 0.5 + 0.5 * np.sin(2 * np.pi * (1 / 3 + frame_i / total_frames))
        img[:, :, 2] = 0.5 + 0.5 * np.sin(2 * np.pi * (2 / 3 + frame_i / total_frames))

        img = np.round(255 * img).astype(np.uint8)
        img = np.clip(img, 0, 255)

        frame = av.VideoFrame.from_ndarray(img, format="rgb24")
        for packet in stream.encode(frame):
            container.mux(packet)

    # Flush stream
    for packet in stream.encode():
        container.mux(packet)

    # Close the file
    container.close()
    f.name = filename
    f.seek(0)

    return [(width, height)] * total_frames, f


def compare_datasets(expected: Dataset, actual: Dataset):
    # we need this function to allow for a bit of variation in the rotation attribute
    comparator = EqualityComparator(ignored_attrs=["rotation"])

    output = comparator.compare_datasets(expected, actual)
    unmatched = output["mismatches"]
    expected_extra = output["a_extra_items"]
    actual_extra = output["b_extra_items"]
    errors = output["errors"]
    assert not unmatched, f"Datasets have unmatched items: {unmatched}"
    assert not actual_extra, f"Actual has following extra items: {actual_extra}"
    assert not expected_extra, f"Expected has following extra items: {expected_extra}"
    assert not errors, f"There were following errors while comparing datasets: {errors}"

    for item_a, item_b in zip(expected, actual):
        for ann_a, ann_b in zip(item_a.annotations, item_b.annotations):
            assert (
                abs(ann_a.attributes.get("rotation", 0) - ann_b.attributes.get("rotation", 0))
                < 0.01
            )


class _DbTestBase(ExportApiTestBase, ImportApiTestBase):
    @classmethod
    def setUpTestData(cls):
        cls.create_db_users()

    @classmethod
    def create_db_users(cls):
        group_admin, _ = Group.objects.get_or_create(name="admin")
        group_user, _ = Group.objects.get_or_create(name="user")

        user_admin = User.objects.create_superuser(username="admin", email="", password="admin")
        user_admin.groups.add(group_admin)
        user_dummy = User.objects.create_user(username="user", password="user")
        user_dummy.groups.add(group_user)

        cls.admin = user_admin
        cls.user = user_dummy

    def _put_api_v2_task_id_annotations(self, tid, data):
        with ForceLogin(self.admin, self.client):
            response = self.client.put(f"/api/tasks/{tid}/annotations", data=data, format="json")

        return response

    def _put_api_v2_job_id_annotations(self, jid, data):
        with ForceLogin(self.admin, self.client):
            response = self.client.put(f"/api/jobs/{jid}/annotations", data=data, format="json")

        return response

    @staticmethod
    def _generate_task_pcd():  # pylint: disable=no-self-use
        pcd_path = osp.join(osp.dirname(__file__), "assets", "test_pcd.pcd")
        with open(pcd_path, "rb") as f:
            buf = BytesIO(f.read())

        buf.name = "000001.pcd"
        buf.seek(0)

        return {"client_files[0]": buf, "image_quality": 75}

    @staticmethod
    def _generate_task_images(count, name_offsets=0):  # pylint: disable=no-self-use
        images = {
            f"client_files[{i}]": generate_image_file(f"image_{i + name_offsets}.jpg")
            for i in range(count)
        }
        images["image_quality"] = 75
        return images

    @staticmethod
    def _generate_task_videos(count):  # pylint: disable=no-self-use
        videos = {f"client_files[{i}]": generate_video_file(f"video_{i}.mp4") for i in range(count)}
        videos["image_quality"] = 75
        return videos

    def _create_task(self, data, image_data):
        with ForceLogin(self.user, self.client):
            response = self.client.post("/api/tasks", data=data, format="json")
            self.assertEqual(response.status_code, status.HTTP_201_CREATED)
            tid = response.data["id"]

            response = self.client.post(f"/api/tasks/{tid}/data", data=image_data)
            self.assertEqual(response.status_code, status.HTTP_202_ACCEPTED)
            rq_id = response.json()["rq_id"]

            response = self.client.get(f"/api/requests/{rq_id}")
            self.assertEqual(response.status_code, status.HTTP_200_OK)
            response_json = response.json()
            self.assertEqual(
                response_json["status"], "finished", msg=f"Message: {response_json['message']}"
            )

            response = self.client.get(f"/api/tasks/{tid}")

            if 200 <= response.status_code < 400:
                labels_response = list(
                    get_paginated_collection(
                        lambda page: self.client.get(
                            "/api/labels", query_params={"task_id": tid, "page": page}
                        )
                    )
                )
                response.data["labels"] = labels_response

            task = response.data

        return task

    def _create_project(self, data):
        with ForceLogin(self.user, self.client):
            response = self.client.post("/api/projects", data=data, format="json")
            self.assertEqual(response.status_code, status.HTTP_201_CREATED)
            project = response.data

        return project

    def _get_jobs(self, task_id):
        with ForceLogin(self.admin, self.client):
            values = get_paginated_collection(
                lambda page: self.client.get(
                    "/api/jobs", query_params={"task_id": task_id, "page": page}
                )
            )
        return values

    def _get_tasks(self, project_id):
        with ForceLogin(self.admin, self.client):
            values = get_paginated_collection(
                lambda page: self.client.get(
                    "/api/tasks", query_params={"project_id": project_id, "page": page}
                )
            )
        return values

    def _get_data_from_task(self, task_id, include_images):
        task_ann = TaskAnnotation(task_id)
        task_ann.init_from_db()
        task_data = TaskData(task_ann.ir_data, Task.objects.get(pk=task_id))
        extractor = CvatDataExtractor(task_data, include_images=include_images)
        return Dataset.from_extractors(extractor)

    def _delete_request(self, path, user):
        with ForceLogin(user, self.client):
            response = self.client.delete(path)
        return response

    @staticmethod
    def _make_attribute_value(key_get_values, attribute):
        assert key_get_values in ["default", "random"]
        if key_get_values == "random":
            if attribute["input_type"] == "number":
                start = int(attribute["values"][0])
                stop = int(attribute["values"][1]) + 1
                step = int(attribute["values"][2])
                return str(random.randrange(start, stop, step))  # nosec B311 NOSONAR
            return random.choice(attribute["values"])  # nosec B311 NOSONAR
        assert key_get_values == "default"
        return attribute["default_value"]

    @staticmethod
    def _make_annotations_for_task(task, name_ann, key_get_values):
        def fill_one_attribute_in_element(is_item_tracks, element, attribute):
            spec_id = attribute["id"]
            value = _DbTestBase._make_attribute_value(key_get_values, attribute)

            if is_item_tracks and attribute["mutable"]:
                for index_shape, _ in enumerate(element["shapes"]):
                    element["shapes"][index_shape]["attributes"].append(
                        {
                            "spec_id": spec_id,
                            "value": value,
                        }
                    )
            else:
                element["attributes"].append(
                    {
                        "spec_id": spec_id,
                        "value": value,
                    }
                )

        def fill_all_attributes_in_element(is_item_tracks, element, label):
            element["label_id"] = label["id"]

            for attribute in label["attributes"]:
                fill_one_attribute_in_element(is_item_tracks, element, attribute)

            sub_elements = element.get("elements", [])
            sub_labels = label.get("sublabels", [])
            for sub_element, sub_label in zip(sub_elements, sub_labels):
                fill_all_attributes_in_element(is_item_tracks, sub_element, sub_label)

        tmp_annotations = copy.deepcopy(annotations[name_ann])

        for item in ["tags", "shapes", "tracks"]:
            for _element in tmp_annotations.get(item, []):
                fill_all_attributes_in_element(item == "tracks", _element, task["labels"][0])

        return tmp_annotations

    def _create_annotations(self, task, name_ann, key_get_values):
        tmp_annotations = self._make_annotations_for_task(task, name_ann, key_get_values)
        response = self._put_api_v2_task_id_annotations(task["id"], tmp_annotations)
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def _create_annotations_in_job(self, task, job_id, name_ann, key_get_values):
        tmp_annotations = self._make_annotations_for_task(task, name_ann, key_get_values)
        response = self._put_api_v2_job_id_annotations(job_id, tmp_annotations)
        self.assertEqual(response.status_code, status.HTTP_200_OK, msg=response.json())

    def _check_downloaded_file(self, file_name):
        if not osp.exists(file_name):
            raise FileNotFoundError(f"File '{file_name}' was not downloaded")

    def _generate_url_remove_tasks_annotations(self, task_id):
        return f"/api/tasks/{task_id}/annotations"

    def _remove_annotations(self, url, user):
        response = self._delete_request(url, user)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        return response

    def _delete_project(self, project_id, user):
        response = self._delete_request(f"/api/projects/{project_id}", user)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        return response

    @staticmethod
    def _save_file_from_response(response, file_name):
        if response.status_code == status.HTTP_200_OK:
            content = b"".join(response.streaming_content)
            with open(file_name, "wb") as f:
                f.write(content)


@ensure_extractors_efficiency
@ensure_streaming_importers
class TaskDumpUploadTest(_DbTestBase):
    def test_api_v2_dump_and_upload_annotations_with_objects_type_is_shape(self):
        test_name = self._testMethodName
        dump_formats = dm.views.get_export_formats()
        upload_formats = dm.views.get_import_formats()
        expected = {
            self.admin: {"name": "admin", "file_exists": True, "annotation_loaded": True},
            self.user: {"name": "user", "file_exists": True, "annotation_loaded": True},
            None: {"name": "none", "file_exists": False, "annotation_loaded": False},
        }

        with TestDir() as test_dir:
            # Dump annotations with objects type is shape
            for dump_format in dump_formats:
                if not dump_format.ENABLED or dump_format.DISPLAY_NAME in [
                    "Kitti Raw Format 1.0",
                    "Sly Point Cloud Format 1.0",
                    "Datumaro 3D 1.0",
                    "Generic TSV 1.0",
                ]:
                    continue
                dump_format_name = dump_format.DISPLAY_NAME
                with self.subTest(format=dump_format_name):
                    images = self._generate_task_images(3)
                    # create task with annotations
                    if dump_format_name in [
                        "Cityscapes 1.0",
                        "COCO Keypoints 1.0",
                        "ICDAR Localization 1.0",
                        "ICDAR Recognition 1.0",
                        "ICDAR Segmentation 1.0",
                        "Market-1501 1.0",
                        "MOT 1.1",
                        "Ultralytics YOLO Pose 1.0",
                    ]:
                        task = self._create_task(tasks[dump_format_name], images)
                    else:
                        task = self._create_task(tasks["main"], images)
                    task_id = task["id"]
                    if dump_format_name in DEFAULT_ATTRIBUTES_FORMATS + [
                        "Datumaro 1.0",
                    ]:
                        self._create_annotations(task, dump_format_name, "default")
                    else:
                        self._create_annotations(task, dump_format_name, "random")

                    # dump annotations
                    export_params = {
                        "format": dump_format_name,
                    }

                    for user, edata in list(expected.items()):
                        self._clear_temp_data()  # clean up from previous tests and iterations

                        expected_4xx_status_code = None if user else status.HTTP_401_UNAUTHORIZED
                        user_name = edata["name"]
                        file_zip_name = osp.join(
                            test_dir, f"{test_name}_{user_name}_{dump_format_name}.zip"
                        )

                        response = self._export_task_annotations(
                            user,
                            task_id,
                            query_params=export_params,
                            expected_4xx_status_code=expected_4xx_status_code,
                        )
                        self._save_file_from_response(response, file_zip_name)
                        self.assertEqual(osp.exists(file_zip_name), edata["file_exists"])

            # Upload annotations with objects type is shape
            for upload_format in upload_formats:
                upload_format_name = upload_format.DISPLAY_NAME
                if upload_format_name == "CVAT 1.1":
                    file_zip_name = osp.join(test_dir, f"{test_name}_admin_CVAT for images 1.1.zip")
                else:
                    file_zip_name = osp.join(
                        test_dir, f"{test_name}_admin_{upload_format_name}.zip"
                    )
                if not upload_format.ENABLED or not osp.exists(file_zip_name):
                    continue
                with self.subTest(format=upload_format_name):
                    if upload_format_name in [
                        "MOTS PNG 1.0",  # issue #2925 and changed points values
                    ]:
                        self.skipTest("Format is fail")
                    if osp.exists(file_zip_name):
                        for user, edata in list(expected.items()):
                            # remove all annotations from task (create new task without annotation)
                            images = self._generate_task_images(3)
                            if upload_format_name in [
                                "Cityscapes 1.0",
                                "COCO Keypoints 1.0",
                                "ICDAR Localization 1.0",
                                "ICDAR Recognition 1.0",
                                "ICDAR Segmentation 1.0",
                                "Market-1501 1.0",
                                "MOT 1.1",
                                "Ultralytics YOLO Pose 1.0",
                            ]:
                                task = self._create_task(tasks[upload_format_name], images)
                            else:
                                task = self._create_task(tasks["main"], images)
                            task_id = task["id"]

                            expected_4xx_status_code = (
                                None if user else status.HTTP_401_UNAUTHORIZED
                            )

                            for repack_with_folder in [False, True]:
                                with self.subTest(repack_with_folder=repack_with_folder):
                                    if repack_with_folder:
                                        if upload_format_name in [
                                            "Open Images V6 1.0",
                                            "Cityscapes 1.0",
                                            "ICDAR Segmentation 1.0",
                                            "ICDAR Localization 1.0",
                                            "Market-1501 1.0",
                                            "VGGFace2 1.0",
                                            "ImageNet 1.0",
                                        ]:
                                            self.skipTest("Format is fail")
                                        file_to_send = osp.join(
                                            test_dir, f"repacked_{osp.basename(file_zip_name)}"
                                        )
                                        with zipfile.ZipFile(file_zip_name, "r") as old_zip:
                                            with zipfile.ZipFile(file_to_send, "w") as new_zip:
                                                for item in old_zip.infolist():
                                                    new_zip.writestr(
                                                        osp.join("folder", item.filename),
                                                        old_zip.read(item.filename),
                                                    )
                                    else:
                                        file_to_send = file_zip_name

                                    with open(file_to_send, "rb") as binary_file:
                                        self._import_task_annotations(
                                            user,
                                            task_id,
                                            binary_file,
                                            query_params={"format": upload_format_name},
                                            expected_4xx_status_code=expected_4xx_status_code,
                                        )

    def test_api_v2_dump_annotations_with_objects_type_is_track(self):
        test_name = self._testMethodName

        dump_formats = dm.views.get_export_formats()
        upload_formats = dm.views.get_import_formats()
        expected = {
            self.admin: {"name": "admin", "file_exists": True, "annotation_loaded": True},
            self.user: {"name": "user", "file_exists": True, "annotation_loaded": True},
            None: {"name": "none", "file_exists": False, "annotation_loaded": False},
        }

        with TestDir() as test_dir:
            # Dump annotations with objects type is track
            for dump_format in dump_formats:
                if not dump_format.ENABLED or dump_format.DISPLAY_NAME in [
                    "Kitti Raw Format 1.0",
                    "Sly Point Cloud Format 1.0",
                    "Datumaro 3D 1.0",
                    "Generic TSV 1.0",
                ]:
                    continue
                dump_format_name = dump_format.DISPLAY_NAME
                with self.subTest(format=dump_format_name):
                    # create task with annotations
                    video = self._generate_task_videos(1)
                    if dump_format_name in [
                        "Cityscapes 1.0",
                        "COCO Keypoints 1.0",
                        "ICDAR Localization 1.0",
                        "ICDAR Recognition 1.0",
                        "ICDAR Segmentation 1.0",
                        "Market-1501 1.0",
                        "MOT 1.1",
                        "Ultralytics YOLO Pose 1.0",
                    ]:
                        task = self._create_task(tasks[dump_format_name], video)
                    else:
                        task = self._create_task(tasks["main"], video)
                    task_id = task["id"]

                    if dump_format_name in DEFAULT_ATTRIBUTES_FORMATS:
                        self._create_annotations(task, dump_format_name, "default")
                    else:
                        self._create_annotations(task, dump_format_name, "random")

                    # dump annotations
                    export_params = {
                        "format": dump_format_name,
                    }

                    for user, edata in list(expected.items()):
                        self._clear_temp_data()  # clean up from previous tests and iterations

                        user_name = edata["name"]
                        file_zip_name = osp.join(
                            test_dir, f"{test_name}_{user_name}_{dump_format_name}.zip"
                        )
                        expected_4xx_status_code = None if user else status.HTTP_401_UNAUTHORIZED
                        response = self._export_task_annotations(
                            user,
                            task_id,
                            query_params=export_params,
                            expected_4xx_status_code=expected_4xx_status_code,
                        )
                        self._save_file_from_response(response, file_zip_name)
                        self.assertEqual(osp.exists(file_zip_name), edata["file_exists"])
            # Upload annotations with objects type is track
            for upload_format in upload_formats:
                upload_format_name = upload_format.DISPLAY_NAME
                if upload_format_name == "CVAT 1.1":
                    file_zip_name = osp.join(test_dir, f"{test_name}_admin_CVAT for video 1.1.zip")
                else:
                    file_zip_name = osp.join(
                        test_dir, f"{test_name}_admin_{upload_format_name}.zip"
                    )
                if not upload_format.ENABLED or not osp.exists(file_zip_name):
                    continue
                with self.subTest(format=upload_format_name):
                    if upload_format_name in [
                        "MOTS PNG 1.0",  # issue #2925 and changed points values
                    ]:
                        self.skipTest("Format is fail")
                    if osp.exists(file_zip_name):
                        for user, edata in list(expected.items()):
                            # remove all annotations from task (create new task without annotation)
                            video = self._generate_task_videos(1)
                            if upload_format_name in [
                                "Cityscapes 1.0",
                                "COCO Keypoints 1.0",
                                "ICDAR Localization 1.0",
                                "ICDAR Recognition 1.0",
                                "ICDAR Segmentation 1.0",
                                "Market-1501 1.0",
                                "MOT 1.1",
                                "Ultralytics YOLO Pose 1.0",
                            ]:
                                task = self._create_task(tasks[upload_format_name], video)
                            else:
                                task = self._create_task(tasks["main"], video)
                            task_id = task["id"]

                            with open(file_zip_name, "rb") as binary_file:
                                self._import_task_annotations(
                                    user,
                                    task_id,
                                    binary_file,
                                    query_params={"format": upload_format_name},
                                    expected_4xx_status_code=(
                                        None if user else status.HTTP_401_UNAUTHORIZED
                                    ),
                                )

    def test_api_v2_dump_tag_annotations(self):
        dump_format_name = "CVAT for images 1.1"
        test_cases = ["all", "first"]
        expected = {
            self.admin: {"name": "admin", "file_exists": True},
            self.user: {"name": "user", "file_exists": True},
            None: {"name": "none", "file_exists": False},
        }
        export_params = {
            "format": dump_format_name,
        }

        for test_case in test_cases:
            images = self._generate_task_images(10)
            task = self._create_task(tasks["change overlap and segment size"], images)
            task_id = task["id"]
            jobs = self._get_jobs(task_id)

            if test_case == "all":
                for job in jobs:
                    self._create_annotations_in_job(
                        task, job["id"], "CVAT for images 1.1 tag", "default"
                    )
            else:
                self._create_annotations_in_job(
                    task, jobs[0]["id"], "CVAT for images 1.1 tag", "default"
                )

            for user, edata in list(expected.items()):
                with self.subTest(format=f"{edata['name']}"):
                    with TestDir() as test_dir:
                        self._clear_temp_data()  # clean up from previous tests and iterations

                        user_name = edata["name"]
                        file_zip_name = osp.join(test_dir, f"{user_name}.zip")
                        expected_4xx_status_code = None if user else status.HTTP_401_UNAUTHORIZED
                        response = self._export_task_annotations(
                            user,
                            task_id,
                            query_params=export_params,
                            expected_4xx_status_code=expected_4xx_status_code,
                        )
                        self._save_file_from_response(response, file_zip_name)
                        self.assertEqual(osp.exists(file_zip_name), edata["file_exists"])

    def test_api_v2_dump_and_upload_annotations_with_objects_are_different_images(self):
        test_name = self._testMethodName
        dump_format_name = "CVAT for images 1.1"
        upload_types = ["task", "job"]

        images = self._generate_task_images(2)
        task = self._create_task(tasks["main"], images)
        task_id = task["id"]
        export_params = {
            "format": dump_format_name,
        }

        for upload_type in upload_types:
            with self.subTest(format=type):
                with TestDir() as test_dir:
                    if upload_type == "task":
                        self._create_annotations(
                            task, "CVAT for images 1.1 different types", "random"
                        )
                    else:
                        jobs = self._get_jobs(task_id)
                        job_id = jobs[0]["id"]
                        self._create_annotations_in_job(
                            task, job_id, "CVAT for images 1.1 different types", "random"
                        )

                    file_zip_name = osp.join(test_dir, f"{test_name}_{upload_type}.zip")
                    self._export_task_annotations(
                        self.admin, task_id, query_params=export_params, file_path=file_zip_name
                    )
                    self.assertEqual(osp.exists(file_zip_name), True)

                    url = self._generate_url_remove_tasks_annotations(task_id)
                    self._remove_annotations(url, self.admin)

                    if upload_type == "task":
                        with open(file_zip_name, "rb") as binary_file:
                            self._import_task_annotations(
                                self.admin,
                                task_id,
                                binary_file,
                                query_params={"format": "CVAT 1.1"},
                            )
                    else:
                        jobs = self._get_jobs(task_id)
                        with open(file_zip_name, "rb") as binary_file:
                            self._import_job_annotations(
                                self.admin,
                                jobs[0]["id"],
                                binary_file,
                                query_params={"format": "CVAT 1.1"},
                            )

                    response = self._get_request(f"/api/tasks/{task_id}/annotations", self.admin)
                    self.assertEqual(len(response.data["shapes"]), 2)
                    self.assertEqual(len(response.data["tracks"]), 0)

    def test_api_v2_dump_and_upload_annotations_with_objects_are_different_video(self):
        test_name = self._testMethodName
        dump_format_name = "CVAT for video 1.1"
        upload_types = ["task", "job"]

        video = self._generate_task_videos(1)
        task = self._create_task(tasks["main"], video)
        task_id = task["id"]

        export_params = {
            "format": dump_format_name,
        }

        for upload_type in upload_types:
            with self.subTest(format=type):
                with TestDir() as test_dir:
                    if upload_type == "task":
                        self._create_annotations(
                            task, "CVAT for images 1.1 different types", "random"
                        )
                    else:
                        jobs = self._get_jobs(task_id)
                        job_id = jobs[0]["id"]
                        self._create_annotations_in_job(
                            task, job_id, "CVAT for images 1.1 different types", "random"
                        )

                    file_zip_name = osp.join(test_dir, f"{test_name}_{upload_type}.zip")
                    self._export_task_annotations(
                        self.admin, task_id, query_params=export_params, file_path=file_zip_name
                    )
                    self.assertEqual(osp.exists(file_zip_name), True)
                    url = self._generate_url_remove_tasks_annotations(task_id)
                    self._remove_annotations(url, self.admin)
                    if upload_type == "task":
                        with open(file_zip_name, "rb") as binary_file:
                            self._import_task_annotations(
                                self.admin,
                                task_id,
                                binary_file,
                                query_params={"format": "CVAT 1.1"},
                            )
                    else:
                        jobs = self._get_jobs(task_id)
                        with open(file_zip_name, "rb") as binary_file:
                            self._import_job_annotations(
                                self.admin,
                                jobs[0]["id"],
                                binary_file,
                                query_params={"format": "CVAT 1.1"},
                            )

                    self.assertEqual(osp.exists(file_zip_name), True)
                    response = self._get_request(f"/api/tasks/{task_id}/annotations", self.admin)
                    self.assertEqual(len(response.data["shapes"]), 0)
                    self.assertEqual(len(response.data["tracks"]), 2)

    def test_api_v2_dump_and_upload_with_objects_type_is_track_and_outside_property(self):
        test_name = self._testMethodName
        dump_format_name = "CVAT for video 1.1"
        video = self._generate_task_videos(1)
        task = self._create_task(tasks["main"], video)
        self._create_annotations(task, "CVAT for video 1.1 slice track", "random")
        task_id = task["id"]

        with TestDir() as test_dir:
            file_zip_name = osp.join(test_dir, f"{test_name}.zip")
            data = {
                "format": dump_format_name,
            }
            self._export_task_annotations(
                self.admin, task_id, query_params=data, file_path=file_zip_name
            )
            self.assertEqual(osp.exists(file_zip_name), True)

            with open(file_zip_name, "rb") as binary_file:
                self._import_task_annotations(
                    self.admin,
                    task_id,
                    binary_file,
                    query_params={"format": "CVAT 1.1"},
                )

    def test_api_v2_dump_and_upload_with_objects_type_is_track_and_keyframe_property(self):
        test_name = self._testMethodName
        dump_format_name = "CVAT for video 1.1"

        video = self._generate_task_videos(1)
        task = self._create_task(tasks["main"], video)
        self._create_annotations(task, "CVAT for video 1.1 slice track keyframe", "random")
        task_id = task["id"]

        with TestDir() as test_dir:
            file_zip_name = osp.join(test_dir, f"{test_name}.zip")

            data = {
                "format": dump_format_name,
            }
            self._export_task_annotations(
                self.admin, task_id, query_params=data, file_path=file_zip_name
            )
            self.assertEqual(osp.exists(file_zip_name), True)

            with open(file_zip_name, "rb") as binary_file:
                self._import_task_annotations(
                    self.admin,
                    task_id,
                    binary_file,
                    query_params={"format": "CVAT 1.1"},
                )

    def test_api_v2_dump_upload_annotations_from_several_jobs(self):
        test_name = self._testMethodName
        dump_format_name = "CVAT for images 1.1"

        images = self._generate_task_images(10)
        task = self._create_task(tasks["change overlap and segment size"], images)
        task_id = task["id"]
        jobs = self._get_jobs(task_id)
        for job in jobs:
            self._create_annotations_in_job(task, job["id"], "CVAT for images 1.1 merge", "random")

        with TestDir() as test_dir:
            file_zip_name = osp.join(test_dir, f"{test_name}.zip")
            data = {
                "format": dump_format_name,
            }
            self._export_task_annotations(
                self.admin, task_id, query_params=data, file_path=file_zip_name
            )
            self.assertEqual(osp.exists(file_zip_name), True)

            # remove annotations
            url = self._generate_url_remove_tasks_annotations(task_id)
            self._remove_annotations(url, self.admin)
            with open(file_zip_name, "rb") as binary_file:
                self._import_task_annotations(
                    self.admin,
                    task_id,
                    binary_file,
                    query_params={"format": "CVAT 1.1"},
                )

    def test_api_v2_dump_annotations_from_several_jobs(self):
        test_name = self._testMethodName
        dump_formats = ["CVAT for images 1.1", "CVAT for video 1.1"]
        test_cases = ["all", "first"]

        for dump_format_name in dump_formats:
            images = self._generate_task_images(10)
            task = self._create_task(tasks["change overlap and segment size"], images)
            task_id = task["id"]

            for test_case in test_cases:
                with TestDir() as test_dir:
                    jobs = self._get_jobs(task_id)
                    if test_case == "all":
                        for job in jobs:
                            self._create_annotations_in_job(
                                task, job["id"], dump_format_name, "default"
                            )
                    else:
                        self._create_annotations_in_job(
                            task, jobs[0]["id"], dump_format_name, "default"
                        )

                    file_zip_name = osp.join(test_dir, f"{test_name}.zip")
                    data = {
                        "format": dump_format_name,
                    }
                    self._export_task_annotations(
                        self.admin, task_id, query_params=data, file_path=file_zip_name
                    )
                    self.assertEqual(osp.exists(file_zip_name), True)

                    # remove annotations
                    url = self._generate_url_remove_tasks_annotations(task_id)
                    self._remove_annotations(url, self.admin)
                    with open(file_zip_name, "rb") as binary_file:
                        self._import_task_annotations(
                            self.admin,
                            task_id,
                            binary_file,
                            query_params={"format": "CVAT 1.1"},
                        )

    def test_api_v2_export_dataset(self):
        test_name = self._testMethodName
        dump_formats = dm.views.get_export_formats()

        expected = {
            self.admin: {"name": "admin", "file_exists": True},
            self.user: {"name": "user", "file_exists": True},
            None: {"name": "none", "file_exists": False},
        }

        with TestDir() as test_dir:
            # Dump annotations with objects type is shape
            for dump_format in dump_formats:
                if not dump_format.ENABLED or dump_format.DISPLAY_NAME != "CVAT for images 1.1":
                    continue
                dump_format_name = dump_format.DISPLAY_NAME
                with self.subTest(format=dump_format_name):
                    images = self._generate_task_images(3)
                    # create task with annotations
                    if dump_format_name in [
                        "Cityscapes 1.0",
                        "COCO Keypoints 1.0",
                        "ICDAR Localization 1.0",
                        "ICDAR Recognition 1.0",
                        "ICDAR Segmentation 1.0",
                        "Market-1501 1.0",
                        "MOT 1.1",
                        "Ultralytics YOLO Pose 1.0",
                    ]:
                        task = self._create_task(tasks[dump_format_name], images)
                    else:
                        task = self._create_task(tasks["main"], images)
                    task_id = task["id"]
                    # dump annotations
                    for user, edata in list(expected.items()):
                        self._clear_temp_data()  # clean up from previous tests and iterations

                        user_name = edata["name"]
                        file_zip_name = osp.join(
                            test_dir, f"{test_name}_{user_name}_{dump_format_name}.zip"
                        )
                        data = {
                            "format": dump_format_name,
                        }
                        expected_4xx_status_code = None if user else status.HTTP_401_UNAUTHORIZED
                        self._export_task_dataset(
                            user,
                            task_id,
                            query_params=data,
                            file_path=file_zip_name,
                            expected_4xx_status_code=expected_4xx_status_code,
                        )
                        self.assertEqual(osp.exists(file_zip_name), edata["file_exists"])

    def test_api_v2_dump_empty_frames(self):
        dump_formats = dm.views.get_export_formats()
        upload_formats = dm.views.get_import_formats()

        with TestDir() as test_dir:
            for dump_format in dump_formats:
                if not dump_format.ENABLED or dump_format.DISPLAY_NAME == "Generic TSV 1.0":
                    continue

                dump_format_name = dump_format.DISPLAY_NAME
                with self.subTest(format=dump_format_name):
                    images = self._generate_task_images(3)
                    task = self._create_task(tasks["no attributes"], images)
                    task_id = task["id"]
                    self._create_annotations(task, "empty annotation", "default")

                    file_zip_name = osp.join(test_dir, f"empty_{dump_format_name}.zip")
                    data = {
                        "format": dump_format_name,
                    }
                    self._export_task_annotations(
                        self.admin, task_id, query_params=data, file_path=file_zip_name
                    )
                    self.assertEqual(osp.exists(file_zip_name), True)

            for upload_format in upload_formats:
                upload_format_name = upload_format.DISPLAY_NAME
                if upload_format_name == "CVAT 1.1":
                    file_zip_name = osp.join(test_dir, "empty_CVAT for images 1.1.zip")
                else:
                    file_zip_name = osp.join(test_dir, f"empty_{upload_format_name}.zip")
                if not osp.exists(file_zip_name) or not upload_format.ENABLED:
                    continue
                with self.subTest(format=upload_format_name):
                    if upload_format_name in [
                        "MOTS PNG 1.0",  # issue #2925 and changed points values
                        "KITTI 1.0",  # format does not support empty annotation
                        "Cityscapes 1.0",  # formats doesn't support empty annotations
                    ]:
                        self.skipTest("Format is fail")
                    images = self._generate_task_images(3)
                    task = self._create_task(tasks["no attributes"], images)
                    task_id = task["id"]

                    with open(file_zip_name, "rb") as binary_file:
                        self._import_task_annotations(
                            self.admin,
                            task_id,
                            binary_file,
                            query_params={"format": upload_format_name},
                        )

    def test_api_v2_rewriting_annotations(self):
        test_name = self._testMethodName
        dump_formats = dm.views.get_export_formats()
        with TestDir() as test_dir:
            for dump_format in dump_formats:
                if (
                    not dump_format.ENABLED
                    or dump_format.DIMENSION == dm.bindings.DimensionType.DIM_3D
                ):
                    continue
                dump_format_name = dump_format.DISPLAY_NAME

                with self.subTest(format=dump_format_name):
                    if dump_format_name in [
                        "MOTS PNG 1.0",  # issue #2925 and changed points values
                        "Cityscapes 1.0",  # expanding annotations due to background mask
                    ]:
                        self.skipTest("Format is fail")
                    elif dump_format_name == "Generic TSV 1.0":
                        self.skipTest("Not relevant")  # requires an audio task

                    images = self._generate_task_images(3)
                    if dump_format_name in [
                        "Market-1501 1.0",
                        "ICDAR Localization 1.0",
                        "ICDAR Recognition 1.0",
                        "ICDAR Segmentation 1.0",
                        "COCO Keypoints 1.0",
                        "Ultralytics YOLO Pose 1.0",
                    ]:
                        task = self._create_task(tasks[dump_format_name], images)
                    else:
                        task = self._create_task(tasks["main"], images)
                    task_id = task["id"]

                    if dump_format_name in DEFAULT_ATTRIBUTES_FORMATS + [
                        "MOT 1.1",
                        "Datumaro 1.0",
                        "Open Images V6 1.0",
                        "KITTI 1.0",
                    ]:
                        self._create_annotations(task, dump_format_name, "default")
                    else:
                        self._create_annotations(task, dump_format_name, "random")

                    task_ann = TaskAnnotation(task_id)
                    task_ann.init_from_db()
                    task_ann_prev_data = task_ann.data

                    file_zip_name = osp.join(test_dir, f"{test_name}_{dump_format_name}.zip")
                    data = {
                        "format": dump_format_name,
                    }
                    self._export_task_annotations(
                        self.admin, task_id, query_params=data, file_path=file_zip_name
                    )
                    self.assertEqual(osp.exists(file_zip_name), True)

                    url = self._generate_url_remove_tasks_annotations(task_id)
                    self._remove_annotations(url, self.admin)

                    self._create_annotations(task, "CVAT for images 1.1 many jobs", "default")

                    if (
                        dump_format_name == "CVAT for images 1.1"
                        or dump_format_name == "CVAT for video 1.1"
                    ):
                        dump_format_name = "CVAT 1.1"
                    elif dump_format_name == "Ultralytics YOLO Detection Track 1.0":
                        dump_format_name = "Ultralytics YOLO Detection 1.0"

                    with open(file_zip_name, "rb") as binary_file:
                        self._import_task_annotations(
                            self.admin,
                            task_id,
                            binary_file,
                            query_params={"format": dump_format_name},
                        )

                    task_ann = TaskAnnotation(task_id)
                    task_ann.init_from_db()
                    task_ann_data = task_ann.data
                    self.assertEqual(
                        len(task_ann_data["shapes"]), len(task_ann_prev_data["shapes"])
                    )

    def test_api_v2_tasks_annotations_dump_and_upload_many_jobs_with_datumaro(self):
        test_name = self._testMethodName
        upload_format_name = "CVAT 1.1"
        include_images_params = (False, True)
        dump_format_names = ("CVAT for images 1.1", "CVAT for video 1.1")

        for dump_format_name, include_images in itertools.product(
            dump_format_names, include_images_params
        ):
            with self.subTest(f"{dump_format_name}_include_images_{include_images}"):
                # create task with annotations
                images = self._generate_task_images(13)
                task = self._create_task(tasks["many jobs"], images)
                self._create_annotations(task, f"{dump_format_name} many jobs", "default")

                task_id = task["id"]
                data_from_task_before_upload = self._get_data_from_task(task_id, include_images)

                # dump annotations
                with TestDir() as test_dir:
                    file_zip_name = osp.join(test_dir, f"{test_name}_{dump_format_name}.zip")

                    data = {
                        "format": dump_format_name,
                    }
                    self._export_task_annotations(
                        self.admin, task_id, query_params=data, file_path=file_zip_name
                    )
                    self._check_downloaded_file(file_zip_name)

                    # remove annotations
                    url = self._generate_url_remove_tasks_annotations(task_id)
                    self._remove_annotations(url, self.admin)

                    # upload annotations
                    with open(file_zip_name, "rb") as binary_file:
                        self._import_task_annotations(
                            self.admin,
                            task_id,
                            binary_file,
                            query_params={"format": upload_format_name},
                        )

                    # equals annotations
                    data_from_task_after_upload = self._get_data_from_task(task_id, include_images)
                    compare_datasets(data_from_task_before_upload, data_from_task_after_upload)

    def test_api_v2_tasks_annotations_dump_and_upload_with_datumaro(self):
        test_name = self._testMethodName
        # get formats
        dump_formats = dm.views.get_export_formats()
        include_images_params = (False, True)
        for dump_format, include_images in itertools.product(dump_formats, include_images_params):
            if dump_format.ENABLED:
                dump_format_name = dump_format.DISPLAY_NAME
                with self.subTest(dump_format_name):
                    if dump_format_name in [
                        "MOT 1.1",
                        "CamVid 1.0",  # issue #2840 and changed points values
                        "MOTS PNG 1.0",  # changed points values
                        "Segmentation mask 1.1",  # changed points values
                        "ICDAR Segmentation 1.0",  # changed points values
                        "Open Images V6 1.0",  # changed points values
                        "Kitti Raw Format 1.0",
                        "Sly Point Cloud Format 1.0",
                        "KITTI 1.0",  # changed points values
                        "Cityscapes 1.0",  # changed points value
                        "Datumaro 3D 1.0",
                    ]:
                        self.skipTest("Format is fail")
                    elif dump_format_name == "Generic TSV 1.0":
                        self.skipTest(
                            "Not relevant"
                        )  # requires an audio task, not available in datumaro

                    # create task
                    images = self._generate_task_images(3)
                    if dump_format_name in [
                        "Market-1501 1.0",
                        "Cityscapes 1.0",
                        "ICDAR Localization 1.0",
                        "ICDAR Recognition 1.0",
                        "ICDAR Segmentation 1.0",
                        "COCO Keypoints 1.0",
                        "Ultralytics YOLO Pose 1.0",
                    ]:
                        task = self._create_task(tasks[dump_format_name], images)
                    else:
                        task = self._create_task(tasks["main"], images)

                    # create annotations
                    if dump_format_name in DEFAULT_ATTRIBUTES_FORMATS + [
                        "MOT 1.1",
                        "LFW 1.0",
                        "Open Images V6 1.0",
                        "Datumaro 1.0",
                        "KITTI 1.0",
                    ]:
                        self._create_annotations(task, dump_format_name, "default")
                    else:
                        self._create_annotations(task, dump_format_name, "random")

                    task_id = task["id"]
                    data_from_task_before_upload = self._get_data_from_task(task_id, include_images)

                    # dump annotations
                    with TestDir() as test_dir:
                        file_zip_name = osp.join(test_dir, f"{test_name}_{dump_format_name}.zip")
                        data = {
                            "format": dump_format_name,
                        }
                        self._export_task_annotations(
                            self.admin, task_id, query_params=data, file_path=file_zip_name
                        )
                        self._check_downloaded_file(file_zip_name)

                        # remove annotations
                        url = self._generate_url_remove_tasks_annotations(task_id)
                        self._remove_annotations(url, self.admin)

                        # upload annotations
                        if dump_format_name in ["CVAT for images 1.1", "CVAT for video 1.1"]:
                            upload_format_name = "CVAT 1.1"
                        elif dump_format_name in ["Ultralytics YOLO Detection Track 1.0"]:
                            upload_format_name = "Ultralytics YOLO Detection 1.0"
                        else:
                            upload_format_name = dump_format_name

                        with open(file_zip_name, "rb") as binary_file:
                            self._import_task_annotations(
                                self.admin,
                                task_id,
                                binary_file,
                                query_params={"format": upload_format_name},
                            )

                            # equals annotations
                        data_from_task_after_upload = self._get_data_from_task(
                            task_id, include_images
                        )
                        compare_datasets(data_from_task_before_upload, data_from_task_after_upload)

    def test_api_v2_check_duplicated_polygon_points(self):
        test_name = self._testMethodName
        images = self._generate_task_images(10)
        task = self._create_task(tasks["main"], images)
        task_id = task["id"]
        data = {
            "format": "CVAT for video 1.1",
        }
        annotation_name = "CVAT for video 1.1 polygon"
        self._create_annotations(task, annotation_name, "default")
        annotation_points = annotations[annotation_name]["tracks"][0]["shapes"][0]["points"]

        with TestDir() as test_dir:
            file_zip_name = osp.join(test_dir, f"{test_name}.zip")
            self._export_task_annotations(
                self.admin, task_id, query_params=data, file_path=file_zip_name
            )
            self._check_downloaded_file(file_zip_name)

            folder_name = osp.join(test_dir, f"{test_name}")
            with zipfile.ZipFile(file_zip_name, "r") as zip_ref:
                zip_ref.extractall(folder_name)

            tree = ET.parse(osp.join(folder_name, "annotations.xml"))
            root = tree.getroot()
            for polygon in root.findall("./track[@id='0']/polygon"):
                polygon_points = polygon.attrib["points"].replace(",", ";")
                polygon_points = [float(p) for p in polygon_points.split(";")]
                self.assertEqual(polygon_points, annotation_points)

    def test_api_v2_check_widerface_with_all_attributes(self):
        test_name = self._testMethodName
        dump_format_name = "WiderFace 1.0"
        upload_format_name = "WiderFace 1.0"

        for include_images in (False, True):
            with self.subTest():
                # create task with annotations
                images = self._generate_task_images(3)
                task = self._create_task(tasks["widerface with all attributes"], images)
                self._create_annotations(task, f"{dump_format_name}", "random")

                task_id = task["id"]
                data_from_task_before_upload = self._get_data_from_task(task_id, include_images)

                # dump annotations
                data = {
                    "format": dump_format_name,
                }
                with TestDir() as test_dir:
                    file_zip_name = osp.join(test_dir, f"{test_name}_{dump_format_name}.zip")
                    self._export_task_annotations(
                        self.admin, task_id, query_params=data, file_path=file_zip_name
                    )
                    self._check_downloaded_file(file_zip_name)

                    # remove annotations
                    url = self._generate_url_remove_tasks_annotations(task_id)
                    self._remove_annotations(url, self.admin)

                    # upload annotations
                    with open(file_zip_name, "rb") as binary_file:
                        self._import_task_annotations(
                            self.admin,
                            task_id,
                            binary_file,
                            query_params={"format": upload_format_name},
                        )

                    # equals annotations
                    data_from_task_after_upload = self._get_data_from_task(task_id, include_images)
                    compare_datasets(data_from_task_before_upload, data_from_task_after_upload)

    def test_api_v2_check_mot_with_shapes_only(self):
        test_name = self._testMethodName
        format_name = "MOT 1.1"

        for include_images in (False, True):
            with self.subTest():
                # create task with annotations
                images = self._generate_task_images(3)
                task = self._create_task(tasks[format_name], images)
                self._create_annotations(task, f"{format_name} shapes only", "default")

                task_id = task["id"]
                data_from_task_before_upload = self._get_data_from_task(task_id, include_images)

                # dump annotations
                data = {
                    "format": format_name,
                }
                with TestDir() as test_dir:
                    file_zip_name = osp.join(test_dir, f"{test_name}_{format_name}.zip")
                    self._export_task_annotations(
                        self.admin, task_id, query_params=data, file_path=file_zip_name
                    )
                    self._check_downloaded_file(file_zip_name)

                    # remove annotations
                    url = self._generate_url_remove_tasks_annotations(task_id)
                    self._remove_annotations(url, self.admin)

                    # upload annotations
                    with open(file_zip_name, "rb") as binary_file:
                        self._import_task_annotations(
                            self.admin,
                            task_id,
                            binary_file,
                            query_params={"format": format_name},
                        )

                    # equals annotations
                    data_from_task_after_upload = self._get_data_from_task(task_id, include_images)
                    compare_datasets(data_from_task_before_upload, data_from_task_after_upload)

    def test_api_v2_check_attribute_import_in_tracks(self):
        test_name = self._testMethodName
        dump_format_name = "CVAT for video 1.1"
        upload_format_name = "CVAT 1.1"

        for include_images in (False, True):
            with self.subTest():
                # create task with annotations
                images = self._generate_task_images(13)
                task = self._create_task(tasks["many jobs"], images)
                self._create_annotations(
                    task, f"{dump_format_name} attributes in tracks", "default"
                )

                task_id = task["id"]
                data_from_task_before_upload = self._get_data_from_task(task_id, include_images)

                # dump annotations
                data = {
                    "format": dump_format_name,
                }
                with TestDir() as test_dir:
                    file_zip_name = osp.join(test_dir, f"{test_name}_{dump_format_name}.zip")
                    self._export_task_annotations(
                        self.admin, task_id, query_params=data, file_path=file_zip_name
                    )
                    self._check_downloaded_file(file_zip_name)

                    # remove annotations
                    url = self._generate_url_remove_tasks_annotations(task_id)
                    self._remove_annotations(url, self.admin)

                    # upload annotations
                    with open(file_zip_name, "rb") as binary_file:
                        self._import_task_annotations(
                            self.admin,
                            task_id,
                            binary_file,
                            query_params={"format": upload_format_name},
                        )

                    # equals annotations
                    data_from_task_after_upload = self._get_data_from_task(task_id, include_images)
                    compare_datasets(data_from_task_before_upload, data_from_task_after_upload)

    def test_api_v2_check_skeleton_tracks_with_missing_shapes(self):
        test_name = self._testMethodName
        format_name = "COCO Keypoints 1.0"

        # create task with annotations
        for whole_task in (False, True):
            for name_ann in [
                "many jobs skeleton tracks with missing shapes",
                "many jobs skeleton tracks with missing shapes - skeleton is outside",
                "many jobs skeleton tracks with missing shapes - some points present",
            ]:
                with self.subTest():
                    images = self._generate_task_images(25)
                    task = self._create_task(tasks["many jobs skeleton"], images)
                    task_id = task["id"]

                    if whole_task:
                        self._create_annotations(task, name_ann, "default")
                    else:
                        job_id = next(
                            job["id"]
                            for job in self._get_jobs(task_id)
                            if job["start_frame"] == annotations[name_ann]["tracks"][0]["frame"]
                        )
                        self._create_annotations_in_job(task, job_id, name_ann, "default")

                    # dump annotations
                    data = {"format": format_name}
                    with TestDir() as test_dir:
                        file_zip_name = osp.join(test_dir, f"{test_name}_{format_name}.zip")
                        self._export_task_annotations(
                            self.admin, task_id, query_params=data, file_path=file_zip_name
                        )
                        self._check_downloaded_file(file_zip_name)

                        # remove annotations
                        url = self._generate_url_remove_tasks_annotations(task_id)
                        self._remove_annotations(url, self.admin)

                        # upload annotations
                        with open(file_zip_name, "rb") as binary_file:
                            self._import_task_annotations(
                                self.admin,
                                task_id,
                                binary_file,
                                query_params={"format": format_name},
                            )


class ExportBehaviorTest(_DbTestBase):
    @define
    class SharedBase:
        condition: multiprocessing.Condition = field(factory=multiprocessing.Condition, init=False)

    @define
    class SharedBool(SharedBase):
        value: multiprocessing.Value = field(
            factory=partial(multiprocessing.Value, "i", 0), init=False
        )

        def set(self, value: bool = True):
            self.value.value = int(value)

        def get(self) -> bool:
            return bool(self.value.value)

    @define
    class SharedString(SharedBase):
        MAX_LEN: ClassVar[int] = 2048

        value: multiprocessing.Value = field(
            factory=partial(multiprocessing.Array, "c", MAX_LEN), init=False
        )

        def set(self, value: str):
            self.value.get_obj().value = value.encode()[: self.MAX_LEN - 1]

        def get(self) -> str:
            return self.value.get_obj().value.decode()

    class _LockTimeoutError(Exception):
        pass

    def setUp(self):
        super().setUp()
        self.export_cache_lock = multiprocessing.Lock()

    @contextmanager
    def patched_get_export_cache_lock(
        self,
        export_path,
        *,
        ttl: int | timedelta,
        block: bool = True,
        acquire_timeout: int | timedelta,
    ):
        # fakeredis lock acquired in a subprocess won't be visible to other processes
        # just implement the lock here
        from cvat.apps.dataset_manager.util import LockNotAvailableError

        assert acquire_timeout
        assert ttl

        if isinstance(acquire_timeout, timedelta):
            acquire_timeout = acquire_timeout.total_seconds()

        acquired = self.export_cache_lock.acquire(block=block, timeout=acquire_timeout)

        if not acquired:
            raise LockNotAvailableError

        try:
            yield
        finally:
            self.export_cache_lock.release()

    @overload
    @classmethod
    def set_condition(cls, var: SharedBool, value: bool = True): ...

    @overload
    @classmethod
    def set_condition(cls, var: SharedBase, value: Any): ...

    _not_set = object()

    @classmethod
    def set_condition(cls, var: SharedBase, value: Any = _not_set):
        if isinstance(var, cls.SharedBool) and value is cls._not_set:
            value = True

        with var.condition:
            var.set(value)
            var.condition.notify()

    @classmethod
    def wait_condition(cls, var: SharedBase, timeout: int | None = 5):
        with var.condition:
            if not var.get() and not var.condition.wait(timeout):
                raise cls._LockTimeoutError

    @staticmethod
    def side_effect(f: Callable, *args, **kwargs) -> Callable:
        """
        Wraps the passed function to be executed with the given parameters
        and return the regular mock output
        """

        def wrapped(*_, **__):
            f(*args, **kwargs)
            return MOCK_DEFAULT

        return wrapped

    @staticmethod
    def chain_side_effects(*calls: Callable) -> Callable:
        """
        Makes a callable that calls all the passed functions sequentially,
        and returns the last call result
        """

        def wrapped(*args, **kwargs):
            result = MOCK_DEFAULT

            for f in calls:
                new_result = f(*args, **kwargs)
                if new_result is not MOCK_DEFAULT:
                    result = new_result

            return result

        return wrapped

    @staticmethod
    @contextmanager
    def process_closing(process: multiprocessing.Process, *, timeout: int | None = 10):
        try:
            yield process
        finally:
            if process.is_alive():
                process.terminate()

            process.join(timeout=timeout)
            process.close()

    def _setup_task_with_annotations(
        self,
        *,
        number_of_images: int = 3,
        format_name: str | None = None,
        name_ann: str | None = None,
    ):
        assert format_name or name_ann
        images = self._generate_task_images(number_of_images)
        task = self._create_task(tasks["main"], images)
        self._create_annotations(task, name_ann or f"{format_name} many jobs", "default")

        return task

    def test_concurrent_export_and_cleanup(self):
        side_effect = self.side_effect
        chain_side_effects = self.chain_side_effects
        set_condition = self.set_condition
        wait_condition = self.wait_condition
        _LockTimeoutError = self._LockTimeoutError
        process_closing = self.process_closing

        format_name = "CVAT for images 1.1"

        export_file_path = self.SharedString()
        export_checked_the_file = self.SharedBool()
        clear_has_been_finished = self.SharedBool()
        clear_removed_the_file = self.SharedBool()
        export_outdated_after = timedelta(seconds=4)

        EXPORT_CACHE_LOCK_TTL = 4
        EXPORT_CACHE_LOCK_ACQUISITION_TIMEOUT = EXPORT_CACHE_LOCK_TTL * 2

        def _export(*_, task_id: int):
            import sys
            from os import replace as original_replace
            from os.path import exists as original_exists

            from cvat.apps.dataset_manager.task import export_task as original_export_task
            from cvat.apps.dataset_manager.views import log_exception as original_log_exception

            def patched_log_exception(logger=None, exc_info=True):
                cur_exc_info = sys.exc_info() if exc_info is True else exc_info
                if (
                    cur_exc_info
                    and cur_exc_info[1]
                    and isinstance(cur_exc_info[1], _LockTimeoutError)
                ):
                    return  # don't spam in logs with expected errors

                original_log_exception(logger, exc_info)

            with (
                patch(
                    "cvat.apps.dataset_manager.views.EXPORT_CACHE_LOCK_TTL",
                    new=EXPORT_CACHE_LOCK_TTL,
                ),
                patch(
                    "cvat.apps.dataset_manager.views.EXPORT_CACHE_LOCK_ACQUISITION_TIMEOUT",
                    new=EXPORT_CACHE_LOCK_ACQUISITION_TIMEOUT,
                ),
                patch(
                    "cvat.apps.dataset_manager.views.get_export_cache_lock",
                    new=self.patched_get_export_cache_lock,
                ),
                # We need to mock the function directly imported into the module
                # to ensure that the `export_checked_the_file` condition is set
                # only after checking whether a file exists inside an acquired lock
                patch("cvat.apps.dataset_manager.views.osp_exists") as mock_osp_exists,
                patch(
                    "cvat.apps.dataset_manager.views.shutil.move", side_effect=original_replace
                ) as mock_os_replace,
                patch("cvat.apps.dataset_manager.views.log_exception", new=patched_log_exception),
                patch("cvat.apps.dataset_manager.views.task.export_task") as mock_export_fn,
            ):
                mock_osp_exists.side_effect = chain_side_effects(
                    original_exists,
                    side_effect(set_condition, export_checked_the_file),
                )
                mock_export_fn.side_effect = chain_side_effects(
                    original_export_task,
                    side_effect(wait_condition, clear_has_been_finished),
                )
                result_file = export(dst_format=format_name, task_id=task_id)
                set_condition(export_file_path, result_file)
                mock_os_replace.assert_not_called()

        def _clear(*_, file_path: str):
            from os import remove as original_remove

            with (
                patch(
                    "cvat.apps.dataset_manager.cron.EXPORT_CACHE_LOCK_TTL",
                    new=EXPORT_CACHE_LOCK_TTL,
                ),
                patch(
                    "cvat.apps.dataset_manager.cron.EXPORT_CACHE_LOCK_ACQUISITION_TIMEOUT",
                    new=EXPORT_CACHE_LOCK_ACQUISITION_TIMEOUT,
                ),
                patch(
                    "cvat.apps.dataset_manager.cron.get_export_cache_lock",
                    new=self.patched_get_export_cache_lock,
                ),
                patch("cvat.apps.dataset_manager.views.os.remove") as mock_os_remove,
                patch(
                    "cvat.apps.dataset_manager.views.TTL_CONSTS",
                    new={"task": export_outdated_after},
                ),
            ):
                mock_os_remove.side_effect = chain_side_effects(
                    original_remove,
                    side_effect(set_condition, clear_removed_the_file),
                )

                ExportCacheDirectoryCleaner().cron_cleanup()
                set_condition(clear_has_been_finished)

                mock_os_remove.assert_not_called()

        # The problem checked is TOCTOU / race condition for file existence check and
        # further file update / removal. There are several possible variants of the problem.
        # An example:
        # 1. export checks the file exists -> file is not outdated -> need to touch file's updated_date
        # 2. clear checks the file exists, and matches the creation timestamp
        # 3. export updates the files's modification date and does not run actual export
        # 4. remove removes the actual export file
        # Thus, we have no exported file after the successful export.

        # note: it is not possible to achieve the situation
        # when clear process deletes newly "re-created by export process"
        # file instead of the checked one since file names contain a timestamp.

        # Other variants can be variations on the intermediate calls, such as getmtime:
        # - export: exists()
        # - clear: remove()
        # - export: getmtime() -> an exception

        # - clear_1: exists()
        # - clear_2: remove()
        # - clear_1: getmtime() -> an exception
        # etc.

        task = self._setup_task_with_annotations(format_name=format_name)
        task_id = task["id"]

        # create a file in the export cache
        first_export_path = export(dst_format=format_name, task_id=task_id)

        initial_file_modification_time = os.path.getmtime(first_export_path)
        # make sure that a file in the export cache is outdated by timeout
        # and a file would have to be deleted if the export was not running in parallel
        sleep(export_outdated_after.seconds + 1)

        processes_finished_correctly = False
        with ExitStack() as es:
            # Run both operations concurrently
            # Threads could be faster, but they can't be terminated
            export_process = es.enter_context(
                process_closing(
                    multiprocessing.Process(
                        target=_export,
                        args=(
                            self.export_cache_lock,
                            export_checked_the_file,
                        ),
                        kwargs=dict(task_id=task_id),
                    )
                )
            )
            clear_process = es.enter_context(
                process_closing(
                    multiprocessing.Process(
                        target=_clear,
                        args=(
                            self.export_cache_lock,
                            export_checked_the_file,
                        ),
                        kwargs=dict(file_path=first_export_path),
                    )
                )
            )

            export_process.start()

            wait_condition(export_checked_the_file)  # ensure the expected execution order
            clear_process.start()

            # A deadlock (interrupted by a timeout error) is the positive outcome in this test,
            # if the problem is fixed.
            # clear() must wait for the export cache lock release (acquired by export()).
            # It must be finished by a timeout, as export() holds it, waiting
            clear_process.join(timeout=15)
            export_process.join(timeout=15)

            self.assertFalse(export_process.is_alive())
            self.assertFalse(clear_process.is_alive())

            # All the expected exceptions should be handled in the process callbacks.
            # This is to avoid passing the test with unexpected errors
            self.assertEqual(export_process.exitcode, 0)
            self.assertEqual(clear_process.exitcode, 0)

            processes_finished_correctly = True

        self.assertTrue(processes_finished_correctly)
        self.assertFalse(clear_removed_the_file.get())

        new_export_path = export_file_path.get()
        self.assertGreater(len(new_export_path), 0)
        self.assertTrue(osp.isfile(new_export_path))
        self.assertTrue(osp.isfile(first_export_path))
        self.assertGreater(os.path.getmtime(first_export_path), initial_file_modification_time)

        # terminate() may break the locks, don't try to acquire
        # https://docs.python.org/3/library/multiprocessing.html#multiprocessing.Process.terminate
        self.assertTrue(export_checked_the_file.get())

    def test_concurrent_download_and_cleanup(self):
        side_effect = self.side_effect
        chain_side_effects = self.chain_side_effects
        set_condition = self.set_condition
        wait_condition = self.wait_condition
        process_closing = self.process_closing

        format_name = "CVAT for images 1.1"

        download_checked_the_file = self.SharedBool()
        clear_removed_the_file = self.SharedBool()

        task = self._setup_task_with_annotations(format_name=format_name)
        task_id = task["id"]

        download_url: str | None = None

        def _download(*_, task_id: int, export_path: str):
            from os.path import exists as original_exists

            def patched_osp_exists(path: str):
                result = original_exists(path)

                if path == export_path:
                    set_condition(download_checked_the_file)
                    wait_condition(
                        clear_removed_the_file, timeout=20
                    )  # wait more than the process timeout

                return result

            with (
                patch(
                    "cvat.apps.engine.background.get_export_cache_lock",
                    new=self.patched_get_export_cache_lock,
                ),
                patch("cvat.apps.engine.background.osp.exists") as mock_osp_exists,
                TemporaryDirectory() as temp_dir,
            ):
                mock_osp_exists.side_effect = patched_osp_exists

                response = self._get_request(download_url, self.admin)
                self.assertEqual(response.status_code, status.HTTP_200_OK)

                self._save_file_from_response(response, osp.join(temp_dir, "export.zip"))

                mock_osp_exists.assert_called()

        def _clear(*_, file_path: str):
            import sys
            from os import remove as original_remove

            from cvat.apps.dataset_manager.util import LockNotAvailableError

            swallowed_exceptions = []

            def patched_log_exception(logger=None, exc_info=True):
                cur_exc_info = sys.exc_info() if exc_info is True else exc_info
                swallowed_exceptions.append(cur_exc_info[1] if cur_exc_info else None)

            with (
                patch(
                    "cvat.apps.dataset_manager.cron.EXPORT_CACHE_LOCK_ACQUISITION_TIMEOUT", new=3
                ),
                patch(
                    "cvat.apps.dataset_manager.cron.get_export_cache_lock",
                    new=self.patched_get_export_cache_lock,
                ),
                patch("cvat.apps.dataset_manager.cron.os.remove") as mock_os_remove,
                patch(
                    "cvat.apps.dataset_manager.views.TTL_CONSTS", new={"task": timedelta(seconds=0)}
                ),
                patch("cvat.apps.dataset_manager.cron.log_exception", new=patched_log_exception),
            ):
                mock_os_remove.side_effect = chain_side_effects(
                    original_remove,
                    side_effect(set_condition, clear_removed_the_file),
                )

                ExportCacheDirectoryCleaner().cron_cleanup()

                # should come from waiting for get_export_cache_lock
                assert any(
                    isinstance(e, LockNotAvailableError) for e in swallowed_exceptions
                ), "LockNotAvailableError should have been raised"
                mock_os_remove.assert_not_called()

        # The problem checked is TOCTOU / race condition for file existence check and
        # further file reading / removal. There are several possible variants of the problem.
        # An example:
        # 1. download exports the file
        # 2. download checks the export is still relevant
        # 3. clear checks the file exists
        # 4. clear removes the export file
        # 5. download checks if the file exists -> an exception
        #
        # There can be variations on the intermediate calls, such as:
        # - download: exists()
        # - clear: remove()
        # - download: open() -> an exception
        # etc.

        export_path = None

        def patched_export(*args, **kwargs):
            nonlocal export_path

            result = export(*args, **kwargs)
            export_path = result

            return result

        with patch("cvat.apps.dataset_manager.views.export", new=patched_export):
            response = self._export_task_annotations(
                self.admin, task_id, query_params={"format": format_name}, download_locally=False
            )
            download_url = response.json().get("result_url")
            assert download_url, "The result_url param was not found in the server response"

        processes_finished_correctly = False
        with ExitStack() as es:
            # Run both operations concurrently
            # Threads could be faster, but they can't be terminated
            download_process = es.enter_context(
                process_closing(
                    multiprocessing.Process(
                        target=_download,
                        args=(download_checked_the_file, clear_removed_the_file),
                        kwargs=dict(task_id=task_id, export_path=export_path),
                    )
                )
            )
            clear_process = es.enter_context(
                process_closing(
                    multiprocessing.Process(
                        target=_clear,
                        args=(download_checked_the_file, clear_removed_the_file),
                        kwargs=dict(file_path=export_path),
                    )
                )
            )

            download_process.start()

            wait_condition(download_checked_the_file)  # ensure the expected execution order
            clear_process.start()

            # A deadlock (interrupted by a timeout error) is the positive outcome in this test,
            # if the problem is fixed.
            # clear() must wait for the export cache lock release (acquired by download()).
            # It must be finished by a timeout, as download() holds it, waiting
            clear_process.join(timeout=10)

            # download() must wait for the clear() file existence check and fail because of timeout
            download_process.join(timeout=5)

            self.assertTrue(download_process.is_alive())
            self.assertFalse(clear_process.is_alive())

            download_process.terminate()
            download_process.join(timeout=5)

            # All the expected exceptions should be handled in the process callbacks.
            # This is to avoid passing the test with unexpected errors
            self.assertEqual(download_process.exitcode, -15)  # sigterm
            self.assertEqual(clear_process.exitcode, 0)

            processes_finished_correctly = True

        self.assertTrue(processes_finished_correctly)

        # terminate() may break the locks, don't try to acquire
        # https://docs.python.org/3/library/multiprocessing.html#multiprocessing.Process.terminate
        self.assertTrue(download_checked_the_file.get())

        self.assertFalse(clear_removed_the_file.get())

    def test_export_can_create_file(self):
        format_name = "CVAT for images 1.1"
        task = self._setup_task_with_annotations(format_name=format_name)
        task_id = task["id"]

        with (
            patch("cvat.apps.dataset_manager.views.TTL_CONSTS", new={"task": timedelta(seconds=0)}),
        ):
            export_path = export(dst_format=format_name, task_id=task_id)

        self.assertTrue(osp.isfile(export_path))

    def test_export_cache_lock_can_raise_on_releasing_expired_lock(self):
        from pottery import ReleaseUnlockedLock

        with self.assertRaises(ReleaseUnlockedLock):
            lock_time = 2
            with get_export_cache_lock("test_export_path", ttl=lock_time, acquire_timeout=5):
                sleep(lock_time + 1)

    def _run_export_job_via_worker(self, rq_id: str):
        queue = django_rq.get_queue(settings.CVAT_QUEUES.EXPORT_DATA.value)

        with patch.object(queue.connection, "client_list", return_value=[]):
            worker = rq.worker.SimpleWorker([queue], connection=queue.connection)

        worked = worker.work(burst=True)
        self.assertTrue(worked, "The worker did not process any job")
        return queue.fetch_job(rq_id)

    def test_export_can_request_retry_on_locking_failure(self):
        from cvat.apps.dataset_manager.util import LockNotAvailableError

        format_name = "CVAT for images 1.1"
        task = self._setup_task_with_annotations(format_name=format_name)
        task_id = task["id"]

        set_rq_async_mode(is_async=True)
        self.addCleanup(set_rq_async_mode, is_async=False)
        self.addCleanup(clear_rq_jobs)

        real_get_export_cache_lock = get_export_cache_lock
        lock_calls = []

        def flaky_get_export_cache_lock(*args, **kwargs):
            lock_calls.append((args, kwargs))
            if len(lock_calls) == 1:
                raise LockNotAvailableError
            return real_get_export_cache_lock(*args, **kwargs)

        with (
            patch(
                "cvat.apps.dataset_manager.views.get_export_cache_lock",
                side_effect=flaky_get_export_cache_lock,
            ),
            override_settings(EXPORT_JOB_RETRY_INTERVALS=[0]),
        ):
            response = self._post_request(
                f"/api/tasks/{task_id}/dataset/export",
                self.admin,
                query_params={"format": format_name, "save_images": True},
            )
            self.assertEqual(response.status_code, status.HTTP_202_ACCEPTED)
            rq_id = response.json()["rq_id"]

            job = self._run_export_job_via_worker(rq_id=rq_id)

        self.assertGreaterEqual(len(lock_calls), 2, "The lock error should have caused a retry")
        self.assertEqual(job.get_status(refresh=True), RQJobStatus.FINISHED)
        self.assertEqual(job.retries_left, 0)

        response = self._check_request_status(self.admin, rq_id)
        self.assertIsNotNone(response.json()["result_url"])

    def test_export_is_scheduled_for_retry_on_locking_failure(self):
        from cvat.apps.dataset_manager.util import LockNotAvailableError

        format_name = "CVAT for images 1.1"
        task = self._setup_task_with_annotations(format_name=format_name)
        task_id = task["id"]

        set_rq_async_mode(is_async=True)
        self.addCleanup(set_rq_async_mode, is_async=False)
        self.addCleanup(clear_rq_jobs)

        with (
            patch(
                "cvat.apps.dataset_manager.views.get_export_cache_lock",
                side_effect=LockNotAvailableError,
            ) as mock_get_export_cache_lock,
            override_settings(EXPORT_JOB_RETRY_INTERVALS=[60]),
        ):
            response = self._post_request(
                f"/api/tasks/{task_id}/dataset/export",
                self.admin,
                query_params={"format": format_name, "save_images": True},
            )
            self.assertEqual(response.status_code, status.HTTP_202_ACCEPTED)
            rq_id = response.json()["rq_id"]

            job = self._run_export_job_via_worker(rq_id=rq_id)

        mock_get_export_cache_lock.assert_called()
        self.assertEqual(job.get_status(refresh=True), RQJobStatus.SCHEDULED)
        self.assertEqual(job.retries_left, 0)
        self.assertIn(
            job.id,
            django_rq.get_queue(
                settings.CVAT_QUEUES.EXPORT_DATA.value
            ).scheduled_job_registry.get_job_ids(),
        )

        response = self._get_request(f"/api/requests/{rq_id}", self.admin)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.json()["status"], "queued")

    def test_export_can_reuse_older_file_if_still_relevant(self):
        format_name = "CVAT for images 1.1"
        task = self._setup_task_with_annotations(format_name=format_name)
        task_id = task["id"]

        first_export_path = export(dst_format=format_name, task_id=task_id)

        from os.path import exists as original_exists

        with (
            patch(
                "cvat.apps.dataset_manager.views.osp_exists", side_effect=original_exists
            ) as mock_osp_exists,
            patch("cvat.apps.dataset_manager.views.shutil.move") as mock_os_replace,
        ):
            second_export_path = export(dst_format=format_name, task_id=task_id)

        self.assertEqual(first_export_path, second_export_path)
        mock_osp_exists.assert_called_with(first_export_path)
        mock_os_replace.assert_not_called()

    def test_initiate_concurrent_export_by_different_users(self):
        side_effect = self.side_effect
        chain_side_effects = self.chain_side_effects
        process_closing = self.process_closing
        wait_condition = self.wait_condition
        set_condition = self.set_condition

        export_1_checked_file = self.SharedBool()
        export_1_made_export = self.SharedBool()
        export_1_replaced_file = self.SharedBool()

        export_2_checked_file = self.SharedBool()
        export_2_made_export = self.SharedBool()
        export_2_replaced_file = self.SharedBool()

        format_name = "CVAT for images 1.1"

        LOCK_TTL = 4
        LOCK_ACQUISITION_TIMEOUT = LOCK_TTL * 2

        def _export_1(
            *_,
            task_id: int,
            result_queue: multiprocessing.Queue,
        ):
            from os import replace as original_replace

            from cvat.apps.dataset_manager.task import export_task as original_export_task

            with (
                patch("cvat.apps.dataset_manager.views.EXPORT_CACHE_LOCK_TTL", new=LOCK_TTL),
                patch(
                    "cvat.apps.dataset_manager.views.EXPORT_CACHE_LOCK_ACQUISITION_TIMEOUT",
                    new=LOCK_ACQUISITION_TIMEOUT,
                ),
                patch(
                    "cvat.apps.dataset_manager.views.get_export_cache_lock",
                    new=self.patched_get_export_cache_lock,
                ),
                patch("cvat.apps.dataset_manager.views.shutil.move") as mock_os_replace,
                patch("cvat.apps.dataset_manager.views.task.export_task") as mock_export_fn,
            ):
                mock_export_fn.side_effect = chain_side_effects(
                    side_effect(set_condition, export_1_checked_file),
                    original_export_task,
                    side_effect(wait_condition, export_2_checked_file),
                    side_effect(set_condition, export_1_made_export),
                )

                mock_os_replace.side_effect = chain_side_effects(
                    original_replace,
                    side_effect(set_condition, export_1_replaced_file),
                )
                result_file_path = export(dst_format=format_name, task_id=task_id)
                result_queue.put(result_file_path)

                mock_export_fn.assert_called_once()
                mock_os_replace.assert_called_once()

        def _export_2(
            *_,
            task_id: int,
            result_queue: multiprocessing.Queue,
        ):
            from os import replace as original_replace

            from cvat.apps.dataset_manager.task import export_task as original_export_task

            with (
                patch("cvat.apps.dataset_manager.views.EXPORT_CACHE_LOCK_TTL", new=LOCK_TTL),
                patch(
                    "cvat.apps.dataset_manager.views.EXPORT_CACHE_LOCK_ACQUISITION_TIMEOUT",
                    new=LOCK_ACQUISITION_TIMEOUT,
                ),
                patch(
                    "cvat.apps.dataset_manager.views.get_export_cache_lock",
                    new=self.patched_get_export_cache_lock,
                ),
                patch("cvat.apps.dataset_manager.views.shutil.move") as mock_os_replace,
                patch("cvat.apps.dataset_manager.views.task.export_task") as mock_export_fn,
            ):
                mock_export_fn.side_effect = chain_side_effects(
                    side_effect(set_condition, export_2_checked_file),
                    original_export_task,
                    side_effect(wait_condition, export_1_replaced_file),
                    side_effect(set_condition, export_2_made_export),
                )

                mock_os_replace.side_effect = chain_side_effects(
                    original_replace,
                    side_effect(set_condition, export_2_replaced_file),
                )
                result_file_path = export(dst_format=format_name, task_id=task_id)
                result_queue.put(result_file_path)

                mock_export_fn.assert_called_once()
                mock_os_replace.assert_called_once()

        task = self._setup_task_with_annotations(format_name=format_name)

        with ExitStack() as es:
            result_queue = multiprocessing.Queue()
            number_of_processes = 2
            export_process_1 = es.enter_context(
                process_closing(
                    multiprocessing.Process(
                        target=_export_1,
                        kwargs=dict(
                            task_id=task["id"],
                            result_queue=result_queue,
                        ),
                    )
                )
            )
            export_process_2 = es.enter_context(
                process_closing(
                    multiprocessing.Process(
                        target=_export_2,
                        kwargs=dict(
                            task_id=task["id"],
                            result_queue=result_queue,
                        ),
                    )
                )
            )

            export_process_1.start()
            wait_condition(export_1_checked_file)

            export_process_2.start()
            export_process_2.join(timeout=20)
            export_process_1.join(timeout=20)

            self.assertFalse(export_process_1.is_alive())
            self.assertFalse(export_process_2.is_alive())

            self.assertEqual(export_process_1.exitcode, 0)
            self.assertEqual(export_process_2.exitcode, 0)
            paths = {result_queue.get() for _ in range(number_of_processes)}
            result_queue.close()

            self.assertTrue(len(paths) == 1)
            self.assertNotEqual(paths, {None})
            self.assertTrue(osp.isfile(list(paths)[0]))

            for cond in (
                export_1_checked_file,
                export_1_made_export,
                export_1_replaced_file,
                export_2_checked_file,
                export_2_made_export,
                export_2_replaced_file,
            ):
                self.assertTrue(cond.get())

    def test_cleanup_can_remove_file(self):
        format_name = "CVAT for images 1.1"
        task = self._setup_task_with_annotations(format_name=format_name)
        task_id = task["id"]

        export_path = export(dst_format=format_name, task_id=task_id)

        with (
            patch("cvat.apps.dataset_manager.views.TTL_CONSTS", new={"task": timedelta(seconds=0)}),
        ):
            export_path = export(dst_format=format_name, task_id=task_id)
            self.assertEqual(ExportCacheDirectoryCleaner().cron_cleanup(), 1)

        self.assertFalse(osp.isfile(export_path))

    def test_cleanup_can_skip_unparsable_files(self):
        from cvat.apps.dataset_manager.util import ExportCacheManager

        unparsable_file = Path(ExportCacheManager.ROOT) / "unparsable_file_name"
        unparsable_file.touch()
        try:
            self.assertEqual(ExportCacheDirectoryCleaner().cron_cleanup(), 0)
            self.assertTrue(unparsable_file.is_file())
        finally:
            unparsable_file.unlink(missing_ok=True)

    def test_cleanup_can_defer_removal_if_file_is_used_recently(self):
        from os import remove as original_remove

        format_name = "CVAT for images 1.1"
        task = self._setup_task_with_annotations(format_name=format_name)
        task_id = task["id"]

        export_path = export(dst_format=format_name, task_id=task_id)

        with (
            patch("cvat.apps.dataset_manager.views.TTL_CONSTS", new={"task": timedelta(hours=1)}),
            patch(
                "cvat.apps.dataset_manager.cron.os.remove", side_effect=original_remove
            ) as mock_os_remove,
        ):
            export_path = export(dst_format=format_name, task_id=task_id)
            self.assertEqual(ExportCacheDirectoryCleaner().cron_cleanup(), 0)
            mock_os_remove.assert_not_called()

        self.assertTrue(osp.isfile(export_path))

    def test_cleanup_cron_job_can_delete_cached_files(self):
        def _get_project_task_job_ids():
            project = self._create_project(projects["main"])
            project_id = project["id"]

            images = self._generate_task_images(3)
            task = self._create_task(
                data=tasks["task in project #1"],
                image_data=images,
            )
            task_id = task["id"]
            job_id = self._get_jobs(task_id)[0]["id"]
            return project_id, task_id, job_id

        # remove chunks from the cache
        self._clear_temp_data()
        project_id, task_id, job_id = _get_project_task_job_ids()

        for resource, rid in zip(("project", "task", "job"), (project_id, task_id, job_id)):
            for save_images in (True, False):
                export_path = export(
                    dst_format="CVAT for images 1.1",
                    save_images=save_images,
                    **{resource + "_id": rid},
                )
                self.assertTrue(osp.isfile(export_path))
                self.assertTrue(resource in export_path)

                with (
                    patch(
                        "cvat.apps.dataset_manager.views.TTL_CONSTS",
                        new={resource: timedelta(seconds=0)},
                    ),
                ):
                    self.assertEqual(ExportCacheDirectoryCleaner().cron_cleanup(), 1)

                self.assertFalse(osp.exists(export_path))


@ensure_extractors_efficiency
@ensure_streaming_importers
class ProjectDumpUpload(_DbTestBase):
    def test_api_v2_export_import_dataset(self):
        test_name = self._testMethodName
        dump_formats = dm.views.get_export_formats()
        upload_formats = dm.views.get_import_formats()

        expected = {
            self.admin: {"name": "admin", "file_exists": True},
            self.user: {"name": "user", "file_exists": True},
            None: {"name": "none", "file_exists": False},
        }

        with TestDir() as test_dir:
            for dump_format in dump_formats:
                if not dump_format.ENABLED or dump_format.DISPLAY_NAME in [
                    "Kitti Raw Format 1.0",
                    "Generic TSV 1.0",
                ]:
                    continue
                dump_format_name = dump_format.DISPLAY_NAME
                if dump_format_name in [
                    "Cityscapes 1.0",
                    "LFW 1.0",
                    "Market-1501 1.0",
                    "MOT 1.1",
                ]:
                    # TO-DO: fix bug for this formats
                    continue
                project = copy.deepcopy(projects["main"])
                if dump_format_name in tasks:
                    project["labels"] = tasks[dump_format_name]["labels"]
                project = self._create_project(project)
                tasks["task in project #1"]["project_id"] = project["id"]
                if dump_format.DIMENSION == dm.bindings.DimensionType.DIM_3D:
                    media = self._generate_task_pcd()
                else:
                    media = self._generate_task_images(3)
                task = self._create_task(tasks["task in project #1"], media)

                export_params = {
                    "format": dump_format_name,
                }

                if dump_format_name in DEFAULT_ATTRIBUTES_FORMATS + [
                    "Datumaro 1.0",
                    "MOT 1.1",
                ]:
                    self._create_annotations(task, dump_format_name, "default")
                else:
                    self._create_annotations(task, dump_format_name, "random")

                for user, edata in list(expected.items()):
                    self._clear_temp_data()  # clean up from previous tests and iterations

                    user_name = edata["name"]
                    file_zip_name = osp.join(
                        test_dir, f"{test_name}_{user_name}_{dump_format_name}.zip"
                    )
                    expected_4xx_status_code = None if user else status.HTTP_401_UNAUTHORIZED
                    self._export_project_dataset(
                        user,
                        project["id"],
                        query_params=export_params,
                        file_path=file_zip_name,
                        expected_4xx_status_code=expected_4xx_status_code,
                    )
                    self.assertEqual(osp.exists(file_zip_name), edata["file_exists"])

            for upload_format in upload_formats:
                if not dump_format.ENABLED or dump_format.DISPLAY_NAME in [
                    "Kitti Raw Format 1.0",
                ]:
                    continue
                upload_format_name = upload_format.DISPLAY_NAME
                if upload_format_name in [
                    "Cityscapes 1.0",
                    "LFW 1.0",
                    "Market-1501 1.0",
                    "MOT 1.1",
                ]:
                    # TO-DO: fix bug for this formats
                    continue
                if upload_format_name == "Ultralytics YOLO Classification 1.0":
                    # FUTURE-FIXME:
                    # cvat.apps.dataset_manager.bindings.CvatImportError:
                    # Could not match item id: \'image_1\' with any task frame
                    continue
                for user, edata in list(expected.items()):
                    project = copy.deepcopy(projects["main"])
                    if upload_format_name in tasks:
                        project["labels"] = tasks[upload_format_name]["labels"]
                    project = self._create_project(project)
                    file_zip_name = osp.join(
                        test_dir, f"{test_name}_{edata['name']}_{upload_format_name}.zip"
                    )

                    if osp.exists(file_zip_name):
                        with open(file_zip_name, "rb") as binary_file:
                            self._import_project_dataset(
                                self.admin,
                                project["id"],
                                binary_file,
                                query_params={"format": upload_format_name},
                            )

    def test_api_v2_can_export_3d_annotations(self):
        dump_format_name = "Datumaro 3D 1.0"
        project = self._create_project(projects["main"])
        tasks["task in project #1"]["project_id"] = project["id"]
        task = self._create_task(tasks["task in project #1"], self._generate_task_pcd())
        self._create_annotations(task, dump_format_name, "default")

        with TestDir() as test_dir:
            file_zip_name = osp.join(test_dir, "exported.zip")

            self._export_project_dataset(
                self.admin,
                project["id"],
                query_params={"format": dump_format_name},
                file_path=file_zip_name,
            )
            folder_name = osp.join(test_dir, f"folder")
            with zipfile.ZipFile(file_zip_name, "r") as zip_ref:
                zip_ref.extractall(folder_name)
            dataset = Dataset.import_from(folder_name, "datumaro")

            assert any(bool(item.annotations) for item in dataset)

    def test_api_v2_export_annotations(self):
        test_name = self._testMethodName
        dump_formats = dm.views.get_export_formats()

        expected = {
            self.admin: {"name": "admin", "file_exists": True},
            self.user: {"name": "user", "file_exists": True},
            None: {"name": "none", "file_exists": False},
        }

        with TestDir() as test_dir:
            for dump_format in dump_formats:
                if (
                    not dump_format.ENABLED
                    or dump_format.DIMENSION != dm.bindings.DimensionType.DIM_2D
                ):
                    continue
                dump_format_name = dump_format.DISPLAY_NAME
                with self.subTest(format=dump_format_name):
                    project = self._create_project(projects["main"])
                    pid = project["id"]
                    images = self._generate_task_images(3)
                    tasks["task in project #1"]["project_id"] = pid
                    self._create_task(tasks["task in project #1"], images)
                    images = self._generate_task_images(3, 3)
                    tasks["task in project #2"]["project_id"] = pid
                    self._create_task(tasks["task in project #2"], images)

                    for user, edata in list(expected.items()):
                        self._clear_temp_data()  # clean up from previous tests and iterations

                        user_name = edata["name"]
                        file_zip_name = osp.join(
                            test_dir, f"{test_name}_{user_name}_{dump_format_name}.zip"
                        )

                        expected_4xx_status_code = None if user else status.HTTP_401_UNAUTHORIZED
                        self._export_project_dataset(
                            user,
                            project["id"],
                            query_params={"format": dump_format_name},
                            file_path=file_zip_name,
                            expected_4xx_status_code=expected_4xx_status_code,
                        )
                        self.assertEqual(osp.exists(file_zip_name), edata["file_exists"])

    def test_api_v2_dump_upload_annotations_with_objects_type_is_track(self):
        test_name = self._testMethodName
        upload_format_name = dump_format_name = "COCO Keypoints 1.0"
        user = self.admin

        with TestDir() as test_dir:
            # Clean up from previous tests and iterations
            self._clear_rq_jobs()

            # Create task with annotations
            project_dict = copy.deepcopy(projects["main"])
            task_dict = copy.deepcopy(tasks[dump_format_name])
            project_dict["labels"] = task_dict["labels"]
            del task_dict["labels"]
            for label in project_dict["labels"]:
                label["attributes"] = [
                    {
                        "name": "is_crowd",
                        "mutable": False,
                        "input_type": "checkbox",
                        "default_value": "false",
                        "values": ["false", "true"],
                    }
                ]
            project = self._create_project(project_dict)
            pid = project["id"]
            video = self._generate_task_videos(1)
            task_dict["project_id"] = pid
            task = self._create_task(task_dict, video)
            task_id = task["id"]
            self._create_annotations(task, "skeleton track", "default")

            # Export annotations
            file_zip_name = osp.join(test_dir, f"{test_name}_{dump_format_name}.zip")
            self._export_project_dataset(
                user,
                project["id"],
                query_params={"format": dump_format_name},
                file_path=file_zip_name,
            )
            self.assertEqual(osp.exists(file_zip_name), True)

            data_from_task_before_upload = self._get_data_from_task(task_id, True)

            # Import annotations
            project = self._create_project(project_dict)

            with open(file_zip_name, "rb") as binary_file:
                self._import_project_dataset(
                    user,
                    project["id"],
                    binary_file,
                    query_params={"format": upload_format_name},
                )

            # Check annotations
            expected_dataset = datumaro.Dataset(data_from_task_before_upload)
            expected_dataset.init_cache()

            # The imported annotations are expected to contain only keyframes in tracks,
            # even if the annotations were interpolated originally.
            self.assertEqual(len(expected_dataset), task["size"])
            for item in expected_dataset:
                for ann in item.annotations:
                    if "keyframe" in ann.attributes:
                        ann.attributes["keyframe"] = True

                    if isinstance(ann, datumaro.Skeleton):
                        for point in ann.elements:
                            if "keyframe" in ann.attributes:
                                point.attributes["keyframe"] = True

            new_task = self._get_tasks(project["id"])[0]
            data_from_task_after_upload = self._get_data_from_task(new_task["id"], True)
            compare_datasets(expected_dataset, data_from_task_after_upload)

    def test_api_v2_can_reimport_dataset_in_imagenet_format_after_label_change(self):
        # https://github.com/cvat-ai/cvat/issues/5143
        def get_image_labels(project_id: int) -> dict[str, list[str]]:
            (task,) = self._get_tasks(project_id)
            meta = self._get_request(f"/api/tasks/{task['id']}/data/meta", self.admin).data
            dataset = self._get_data_from_task(task["id"], include_images=False)
            labels = dataset.categories()[datumaro.AnnotationType.label]
            image_labels = {
                item.id: [labels[ann.label].name for ann in item.annotations] for item in dataset
            }
            self.assertEqual(len(image_labels), len(meta["frames"]))
            return image_labels

        params = {"format": "ImageNet 1.0"}
        source_project = self._create_project(projects["main"])
        reimported_project = self._create_project(projects["main"])

        with TestDir() as test_dir:
            source_path = osp.join(test_dir, "source.zip")
            with zipfile.ZipFile(source_path, "w") as zip_file:
                for name in ["car/0.jpg", "car/1.jpg", "person/0.jpg"]:
                    zip_file.writestr(name, generate_image_file(name).getvalue())
            with open(source_path, "rb") as source_file:
                self._import_project_dataset(
                    self.admin, source_project["id"], source_file, query_params=params
                )
            self.assertEqual(
                get_image_labels(source_project["id"]),
                {"car/0": ["car"], "car/1": ["car"], "person/0": ["person"]},
            )

            # Move car/0 to the label that already has an image with the same name
            (task,) = self._get_tasks(source_project["id"])
            response = self._get_request(f"/api/tasks/{task['id']}/annotations", self.admin)
            label_ids = {tag["frame"]: tag["label_id"] for tag in response.data["tags"]}
            label_ids[0] = label_ids[2]
            task_annotations = {
                "version": 0,
                "tags": [
                    {"frame": frame, "label_id": label_id, "group": 0, "attributes": []}
                    for frame, label_id in label_ids.items()
                ],
                "shapes": [],
                "tracks": [],
            }
            response = self._put_api_v2_task_id_annotations(task["id"], task_annotations)
            self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
            self.assertEqual(
                get_image_labels(source_project["id"]),
                {"car/0": ["person"], "car/1": ["car"], "person/0": ["person"]},
            )

            exported_path = osp.join(test_dir, "exported.zip")
            self._export_project_dataset(
                self.admin, source_project["id"], query_params=params, file_path=exported_path
            )
            with open(exported_path, "rb") as exported_file:
                self._import_project_dataset(
                    self.admin, reimported_project["id"], exported_file, query_params=params
                )

        self.assertEqual(
            get_image_labels(reimported_project["id"]),
            {"car/1": ["car"], "person/0": ["person"], "person/0_1": ["person"]},
        )


class ImportErrorMessageTest(_DbTestBase):
    def test_api_v2_can_include_underlying_reason_in_import_error_message(self):
        # A YOLO 1.1 archive that passes format detection (obj.data is present)
        # but fails during import (obj.names is missing): the reported message
        # must contain the underlying reason, not only the generic
        # "Failed to import dataset" text
        images = self._generate_task_images(1)
        task = self._create_task(tasks["main"], images)

        with TemporaryDirectory() as tmp_dir:
            archive_path = osp.join(tmp_dir, "dataset.zip")
            with zipfile.ZipFile(archive_path, "w") as archive:
                archive.writestr(
                    "obj.data",
                    "classes = 1\ntrain = train.txt\nnames = obj.names\nbackup = backup/\n",
                )
                archive.writestr("train.txt", "obj_train_data/image_0.jpg\n")

            with self.assertRaisesRegex(dm.bindings.CvatImportError, "obj\\.names"):
                dm.task.import_task_annotations(
                    archive_path, task["id"], "YOLO 1.1", conv_mask_to_poly=False
                )
