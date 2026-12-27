# Copyright (C) 2020-2022 Intel Corporation
# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT


import copy
import io
import json
import logging
import os
import random
import shutil
import tarfile
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from collections import defaultdict
from collections.abc import Sequence
from contextlib import ExitStack
from datetime import timedelta
from enum import Enum
from glob import glob
from io import BytesIO, IOBase
from itertools import product
from pathlib import Path, PurePath
from pprint import pformat
from time import sleep
from typing import BinaryIO, NamedTuple
from unittest import mock

import av
import django_rq
import numpy as np
from azure.core.exceptions import HttpResponseError, ServiceRequestError
from botocore.exceptions import ClientError, EndpointConnectionError
from django.conf import settings
from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import CommandError, call_command
from django.http import FileResponse, HttpResponse
from django.test import SimpleTestCase, override_settings
from pdf2image import convert_from_bytes
from PIL import Image
from pycocotools import coco as coco_loader
from rest_framework import status
from rest_framework.test import APIClient
from rq.job import Job as RQJob
from rq.queue import Queue as RQQueue

from cvat.apps.dataset_manager.tests.utils import TestDir
from cvat.apps.dataset_manager.util import current_function_name
from cvat.apps.engine.cache import MediaCache
from cvat.apps.engine.cloud_provider import (
    AzureBlobCloudStorageClient,
    S3CloudStorageClient,
    Status,
)
from cvat.apps.engine.media_extractors import ValidateDimension, get_mime, sort
from cvat.apps.engine.models import (
    AnnotationGuide,
    AttributeSpec,
    AttributeType,
    CloudStorage,
    Data,
    DimensionType,
    Job,
    Label,
    MediaType,
    Project,
    RelatedFile,
    Segment,
    SortingMethod,
    StageChoice,
    StatusChoice,
    StorageChoice,
    StorageMethodChoice,
    Task,
    TaskMode,
)
from cvat.apps.engine.tests.utils import (
    ApiTestBase,
    ExportApiTestBase,
    ForceLogin,
    ImportApiTestBase,
    generate_image_file,
    generate_video_file,
    get_paginated_collection,
)
from cvat.apps.engine.utils import extract_with_patool
from cvat.apps.iam.models import User
from cvat.apps.redis_handler.serializers import RequestStatus
from utils.dataset_manifest import ImageManifestManager, VideoManifestManager
from utils.dataset_manifest.utils import MemOpenable, PcdReader, find_related_images

from .utils import ASSETS_DIR, check_annotation_response, compare_objects

# suppress av warnings
logging.getLogger("libav").setLevel(logging.ERROR)


def create_db_users(
    cls: type[ApiTestBase],
    *,
    admin: bool = True,
    primary: bool = True,
    extra: bool = True,
):
    if admin:
        user_admin = User.objects.create_superuser(username="admin", email="", password="admin")
        cls.admin = user_admin

    if primary:
        group_worker, _ = Group.objects.get_or_create(name="worker")
        user_owner = User.objects.create_user(username="user1", password="user1")
        user_assignee = User.objects.create_user(username="user2", password="user2")
        user_assignee.groups.set([group_worker])
        user_annotator = User.objects.create_user(username="user3", password="user3")
        user_annotator.groups.set([group_worker])
        cls.owner = cls.user1 = user_owner
        cls.assignee = cls.user2 = user_assignee
        cls.annotator = cls.user3 = user_annotator

    if extra:
        group_somebody, _ = Group.objects.get_or_create(name="somebody")
        user_somebody = User.objects.create_user(username="user4", password="user4")
        user_somebody.groups.add(group_somebody)
        user_dummy = User.objects.create_user(username="user5", password="user5")
        cls.somebody = cls.user4 = user_somebody
        cls.user = cls.user5 = user_dummy


def create_db_task(data):
    data_settings = {
        "size": data.pop("size"),
        "image_quality": data.pop("image_quality"),
    }

    db_data = Data.objects.create(**data_settings)

    if db_data.stop_frame == 0:
        frame_step = int((db_data.frame_filter or "step=1").split("=")[-1])
        db_data.stop_frame = db_data.start_frame + (db_data.size - 1) * frame_step
        db_data.save()

    shutil.rmtree(db_data.get_data_dirname(), ignore_errors=True)
    os.makedirs(db_data.get_data_dirname())
    os.makedirs(db_data.get_upload_dirname())

    labels = data.pop("labels", None)
    db_task = Task.objects.create(**data)
    shutil.rmtree(db_task.get_dirname(), ignore_errors=True)
    os.makedirs(db_task.get_dirname())
    db_task.data = db_data
    db_task.save()

    if not labels is None:
        for label_data in labels:
            attributes = label_data.pop("attributes", None)
            db_label = Label(task=db_task, **label_data)
            db_label.save()

            if not attributes is None:
                for attribute_data in attributes:
                    db_attribute = AttributeSpec(label=db_label, **attribute_data)
                    db_attribute.save()

    for x in range(0, db_task.data.size, db_task.segment_size):
        start_frame = x
        stop_frame = min(x + db_task.segment_size - 1, db_task.data.size - 1)

        db_segment = Segment()
        db_segment.task = db_task
        db_segment.start_frame = start_frame
        db_segment.stop_frame = stop_frame
        db_segment.save()

        db_job = Job()
        db_job.segment = db_segment
        db_job.save()

    return db_task


def create_db_project(data):
    labels = data.pop("labels", None)
    db_project = Project.objects.create(**data)
    shutil.rmtree(db_project.get_dirname(), ignore_errors=True)
    os.makedirs(db_project.get_dirname())

    if not labels is None:
        for label_data in labels:
            attributes = label_data.pop("attributes", None)
            db_label = Label(project=db_project, **label_data)
            db_label.save()

            if not attributes is None:
                for attribute_data in attributes:
                    db_attribute = AttributeSpec(label=db_label, **attribute_data)
                    db_attribute.save()

    return db_project


def create_dummy_db_tasks(obj, project=None):
    tasks = []

    data = {
        "name": "my task #1",
        "owner": obj.owner,
        "assignee": obj.assignee,
        "overlap": 0,
        "segment_size": 100,
        "image_quality": 75,
        "size": 100,
        "project": project,
        "media_type": MediaType.IMAGE,
        "mode": TaskMode.ANNOTATION,
    }
    db_task = create_db_task(data)
    tasks.append(db_task)

    data = {
        "name": "my multijob task",
        "owner": obj.user,
        "overlap": 0,
        "segment_size": 100,
        "image_quality": 50,
        "size": 200,
        "project": project,
        "media_type": MediaType.IMAGE,
        "mode": TaskMode.ANNOTATION,
    }
    db_task = create_db_task(data)
    tasks.append(db_task)

    data = {
        "name": "my task #2",
        "owner": obj.owner,
        "assignee": obj.assignee,
        "overlap": 0,
        "segment_size": 100,
        "image_quality": 75,
        "size": 100,
        "project": project,
        "media_type": MediaType.POINT_CLOUD,
        "mode": TaskMode.ANNOTATION,
    }
    db_task = create_db_task(data)
    tasks.append(db_task)

    data = {
        "name": "super task",
        "owner": obj.admin,
        "overlap": 0,
        "segment_size": 50,
        "image_quality": 95,
        "size": 50,
        "project": project,
        "media_type": MediaType.IMAGE,
        "mode": TaskMode.INTERPOLATION,
    }
    db_task = create_db_task(data)
    tasks.append(db_task)

    return tasks


def create_dummy_db_projects(obj):
    projects = []

    data = {
        "name": "my empty project",
        "owner": obj.owner,
        "assignee": obj.assignee,
    }
    db_project = create_db_project(data)
    projects.append(db_project)

    data = {
        "name": "my project without assignee",
        "owner": obj.user,
    }
    db_project = create_db_project(data)
    create_dummy_db_tasks(obj, db_project)
    projects.append(db_project)

    data = {
        "name": "my big project",
        "owner": obj.owner,
        "assignee": obj.assignee,
    }
    db_project = create_db_project(data)
    create_dummy_db_tasks(obj, db_project)
    projects.append(db_project)

    data = {
        "name": "public project",
    }
    db_project = create_db_project(data)
    create_dummy_db_tasks(obj, db_project)
    projects.append(db_project)

    data = {
        "name": "super project",
        "owner": obj.admin,
        "assignee": obj.assignee,
    }
    db_project = create_db_project(data)
    create_dummy_db_tasks(obj, db_project)
    projects.append(db_project)

    return projects


class JobGetAPITestCase(ApiTestBase):
    @classmethod
    def setUpTestData(cls):
        create_db_users(cls)
        cls.task = create_dummy_db_tasks(cls)[0]
        cls.job = Job.objects.filter(segment__task_id=cls.task.id).first()
        cls.job.assignee = cls.annotator
        cls.job.save()

    def _run_api_v2_jobs_id(self, jid, user):
        with ForceLogin(user, self.client):
            response = self.client.get(f"/api/jobs/{jid}")

        return response

    def _check_request(self, response):
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["id"], self.job.id)
        self.assertEqual(response.data["status"], StatusChoice.ANNOTATION)
        self.assertEqual(response.data["start_frame"], self.job.segment.start_frame)
        self.assertEqual(response.data["stop_frame"], self.job.segment.stop_frame)

    def test_api_v2_jobs_id_admin(self):
        response = self._run_api_v2_jobs_id(self.job.id, self.admin)
        self._check_request(response)
        response = self._run_api_v2_jobs_id(self.job.id + 10, self.admin)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_api_v2_jobs_id_owner(self):
        response = self._run_api_v2_jobs_id(self.job.id, self.owner)
        self._check_request(response)
        response = self._run_api_v2_jobs_id(self.job.id + 10, self.owner)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_api_v2_jobs_id_annotator(self):
        response = self._run_api_v2_jobs_id(self.job.id, self.annotator)
        self._check_request(response)
        response = self._run_api_v2_jobs_id(self.job.id + 10, self.annotator)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_api_v2_jobs_id_somebody(self):
        response = self._run_api_v2_jobs_id(self.job.id, self.somebody)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        response = self._run_api_v2_jobs_id(self.job.id + 10, self.somebody)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_api_v2_jobs_id_user(self):
        response = self._run_api_v2_jobs_id(self.job.id, self.user)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        response = self._run_api_v2_jobs_id(self.job.id + 10, self.user)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_api_v2_jobs_id_no_auth(self):
        response = self._run_api_v2_jobs_id(self.job.id, None)
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        response = self._run_api_v2_jobs_id(self.job.id + 10, None)
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)


class JobPartialUpdateAPITestCase(ApiTestBase):
    def setUp(self):
        super().setUp()
        self.task = create_dummy_db_tasks(self)[0]
        self.job = Job.objects.filter(segment__task_id=self.task.id).first()
        self.job.assignee = self.annotator
        self.job.save()

    @classmethod
    def setUpTestData(cls):
        create_db_users(cls)

    def _run_api_v2_jobs_id(self, jid, user, data):
        with ForceLogin(user, self.client):
            response = self.client.patch(f"/api/jobs/{jid}", data=data, format="json")

        return response

    def _check_request(self, response, data):
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["id"], self.job.id)
        self.assertEqual(response.data["stage"], data.get("stage", self.job.status))
        assignee = self.job.assignee.id if self.job.assignee else None
        self.assertEqual(response.data["assignee"]["id"], data.get("assignee", assignee))
        self.assertEqual(response.data["start_frame"], self.job.segment.start_frame)
        self.assertEqual(response.data["stop_frame"], self.job.segment.stop_frame)

    def test_api_v2_jobs_id_admin(self):
        data = {"stage": StageChoice.ANNOTATION, "assignee": self.owner.id}
        response = self._run_api_v2_jobs_id(self.job.id, self.admin, data)
        self._check_request(response, data)
        response = self._run_api_v2_jobs_id(self.job.id + 10, self.admin, data)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_api_v2_jobs_id_owner(self):
        data = {"stage": StageChoice.ANNOTATION, "assignee": self.owner.id}
        response = self._run_api_v2_jobs_id(self.job.id, self.owner, data)
        self._check_request(response, data)
        response = self._run_api_v2_jobs_id(self.job.id + 10, self.owner, data)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_api_v2_jobs_id_annotator(self):
        data = {"stage": StageChoice.ANNOTATION, "assignee": self.annotator.id}
        response = self._run_api_v2_jobs_id(self.job.id, self.annotator, data)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        response = self._run_api_v2_jobs_id(self.job.id + 10, self.annotator, data)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_api_v2_jobs_id_somebody(self):
        data = {"stage": StageChoice.ANNOTATION, "assignee": self.admin.id}
        response = self._run_api_v2_jobs_id(self.job.id, self.somebody, data)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        response = self._run_api_v2_jobs_id(self.job.id + 10, self.somebody, data)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_api_v2_jobs_id_user(self):
        data = {"stage": StageChoice.ANNOTATION, "assignee": self.user.id}
        response = self._run_api_v2_jobs_id(self.job.id, self.user, data)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        response = self._run_api_v2_jobs_id(self.job.id + 10, self.user, data)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_api_v2_jobs_id_no_auth(self):
        data = {"stage": StageChoice.ANNOTATION, "assignee": self.user.id}
        response = self._run_api_v2_jobs_id(self.job.id, None, data)
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        response = self._run_api_v2_jobs_id(self.job.id + 10, None, data)
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_api_v2_jobs_id_annotator_partial(self):
        data = {"stage": StageChoice.ANNOTATION}
        response = self._run_api_v2_jobs_id(self.job.id, self.annotator, data)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN, response)

    def test_api_v2_jobs_id_admin_partial(self):
        data = {"assignee": self.user.id}
        response = self._run_api_v2_jobs_id(self.job.id, self.admin, data)
        self._check_request(response, data)

    def test_api_v2_jobs_id_unknown_field(self):
        data = {"foo": "bar"}
        response = self._run_api_v2_jobs_id(self.job.id, self.admin, data)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN, response)


class JobUpdateAPITestCase(ApiTestBase):
    def setUp(self):
        super().setUp()
        self.task = create_dummy_db_tasks(self)[0]
        self.job = Job.objects.filter(segment__task_id=self.task.id).first()
        self.job.assignee = self.annotator
        self.job.save()

    @classmethod
    def setUpTestData(cls):
        create_db_users(cls)

    def _run_api_v2_jobs_id(self, jid, user, data):
        with ForceLogin(user, self.client):
            response = self.client.put(f"/api/jobs/{jid}", data=data, format="json")

        return response

    def test_api_v2_jobs_id_annotator(self):
        data = {"stage": StageChoice.ANNOTATION}
        response = self._run_api_v2_jobs_id(self.job.id, self.annotator, data)
        self.assertEqual(response.status_code, status.HTTP_405_METHOD_NOT_ALLOWED, response)

    def test_api_v2_jobs_id_admin(self):
        data = {"assignee_id": self.user.id}
        response = self._run_api_v2_jobs_id(self.job.id, self.owner, data)
        self.assertEqual(response.status_code, status.HTTP_405_METHOD_NOT_ALLOWED, response)


class JobDataMetaPartialUpdateAPITestCase(ApiTestBase):
    def setUp(self):
        super().setUp()
        self.task = create_dummy_db_tasks(self)[0]
        self.job = Job.objects.filter(segment__task_id=self.task.id).first()
        self.job.assignee = self.annotator
        self.job.save()

    @classmethod
    def setUpTestData(cls):
        create_db_users(cls)

    def _run_api_v1_jobs_data_meta_id(self, jid, user, data):
        with ForceLogin(user, self.client):
            response = self.client.patch(f"/api/jobs/{jid}/data/meta", data=data, format="json")

        return response

    def _check_response(self, response, db_data, data):
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        deleted_frames = data.get("deleted_frames", db_data.deleted_frames)
        self.assertEqual(response.data["deleted_frames"], deleted_frames)

    def _check_api_v1_jobs_data_meta_id(self, user, data):
        response = self._run_api_v1_jobs_data_meta_id(self.job.id, user, data)

        if user is None:
            self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        elif (
            user == self.job.segment.task.owner
            or user == self.job.segment.task.assignee
            or user == self.job.assignee
            or user.is_superuser
        ):
            self._check_response(response, self.job.segment.task.data, data)
        else:
            self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_api_v1_jobs_data_meta(self):
        data = {
            "deleted_frames": list(
                range(self.job.segment.start_frame, self.job.segment.stop_frame + 1)
            )
        }
        self._check_api_v1_jobs_data_meta_id(self.admin, data)

        data = {"deleted_frames": []}
        self._check_api_v1_jobs_data_meta_id(self.admin, data)

    def test_api_v1_jobs_data_meta_updated_date(self):
        with ForceLogin(self.admin, self.client):
            res = self.client.get(f"/api/tasks/{self.task.id}")
            data = {"deleted_frames": [1]}
            self.client.patch(f"/api/jobs/{self.job.id}/data/meta", data=data, format="json")
            res2 = self.client.get(f"/api/tasks/{self.task.id}")
            self.assertLess(res.data["updated_date"], res2.data["updated_date"])

    def test_api_v1_jobs_data_meta_contains_calibrated_related_files_metadata(self):
        task = create_dummy_db_tasks(self)[2]
        job = Job.objects.get(segment__task=task)
        frame = task.data.images.create(
            frame=0,
            path="frame_0001.pcd",
            width=0,
            height=0,
        )
        calibrated_related_file = RelatedFile.objects.create(
            data=task.data,
            path="related_images/frame_0001_pcd/front.jpg",
            intrinsic_matrix=[721.5, 0, 609.6, 0, 721.5, 172.9, 0, 0, 1],
            extrinsic_matrix=[1, 0, 0, 0.2, 0, 1, 0, 0, 0, 0, 1, 1.7],
        )
        uncalibrated_related_file = RelatedFile.objects.create(
            data=task.data,
            path="related_images/frame_0001_pcd/rear.jpg",
        )
        frame.related_files.add(calibrated_related_file, uncalibrated_related_file)

        with ForceLogin(self.admin, self.client):
            response = self.client.get(f"/api/jobs/{job.id}/data/meta")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["frames"][0]["related_files"], 2)
        self.assertEqual(
            response.data["frames"][0]["related_files_metadata"],
            [
                {
                    "name": "related_images/frame_0001_pcd/front.jpg",
                    "type": "related_image",
                    "intrinsic_matrix": [
                        [721.5, 0.0, 609.6],
                        [0.0, 721.5, 172.9],
                        [0.0, 0.0, 1.0],
                    ],
                    "extrinsic_matrix": [
                        [1.0, 0.0, 0.0, 0.2],
                        [0.0, 1.0, 0.0, 0.0],
                        [0.0, 0.0, 1.0, 1.7],
                    ],
                },
                {
                    "name": "related_images/frame_0001_pcd/rear.jpg",
                    "type": "related_image",
                },
            ],
        )


class AssetCreateAPITestCase(ApiTestBase):
    @classmethod
    def setUpTestData(cls):
        create_db_users(cls)
        cls.project = create_db_project({"name": "project", "owner": cls.admin})
        cls.guide = AnnotationGuide.objects.create(project=cls.project)

    def test_filename_content_type_mismatch(self):
        asset_file = SimpleUploadedFile("evil.html", b"<script></script>", content_type="image/gif")

        with ForceLogin(self.admin, self.client):
            response = self.client.post(
                "/api/assets",
                data={"guide_id": self.guide.id, "file": asset_file},
                format="multipart",
            )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn(b"Content-Type does not match", response.content)

        self.assertEqual(self.guide.assets.count(), 0)


class ServerAboutAPITestCase(ApiTestBase):
    ACCEPT_HEADER_TEMPLATE = "application/vnd.cvat+json; version={}"

    @classmethod
    def setUpTestData(cls):
        create_db_users(cls)

    def _run_api_v2_server_about(self, user):
        with ForceLogin(user, self.client):
            response = self.client.get("/api/server/about")

        return response

    def _run_api_server_about(self, user, version):
        with ForceLogin(user, self.client):
            response = self.client.get(
                "/api/server/about", headers={"Accept": self.ACCEPT_HEADER_TEMPLATE.format(version)}
            )
        return response

    def _check_response_version(self, response, version):
        self.assertEqual(response.accepted_media_type, self.ACCEPT_HEADER_TEMPLATE.format(version))

    def _check_request(self, response):
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIsNotNone(response.data.get("name", None))
        self.assertIsNotNone(response.data.get("description", None))
        self.assertIsNotNone(response.data.get("version", None))

    def test_api_v2_server_about_admin(self):
        response = self._run_api_v2_server_about(self.admin)
        self._check_request(response)

    def test_api_v2_server_about_user(self):
        response = self._run_api_v2_server_about(self.user)
        self._check_request(response)

    def test_api_v2_server_about_no_auth(self):
        response = self._run_api_v2_server_about(None)
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_api_server_about_versions_admin(self):
        for version in settings.REST_FRAMEWORK["ALLOWED_VERSIONS"]:
            response = self._run_api_server_about(self.admin, version)
            self._check_response_version(response, version)


class ServerExceptionAPITestCase(ApiTestBase):
    @classmethod
    def setUpTestData(cls):
        create_db_users(cls)
        cls.data = {
            "events": [
                {
                    "scope": "send:exception",
                    "timestamp": "2019-01-29T12:34:56.000000Z",
                    "payload": json.dumps(
                        {
                            "system": "Linux",
                            "client": "rest_framework.APIClient",
                            "task_id": 1,
                            "job_id": 1,
                            "proj_id": 2,
                            "client_id": 12321235123,
                            "message": "just test message",
                            "filename": "http://localhost/my_file.js",
                            "line": 1,
                            "column": 1,
                            "stack": "",
                        }
                    ),
                }
            ],
            "timestamp": "2019-01-29T12:34:57.000000Z",
        }

    def _run_api_v2_server_exception(self, user):
        with ForceLogin(user, self.client):
            # pylint: disable=unused-variable
            with mock.patch("cvat.apps.events.views.vlogger") as vlogger:
                response = self.client.post("/api/events", self.data, format="json")

        return response

    def test_api_v2_server_exception_admin(self):
        response = self._run_api_v2_server_exception(self.admin)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

    def test_api_v2_server_exception_user(self):
        response = self._run_api_v2_server_exception(self.user)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

    def test_api_v2_server_exception_no_auth(self):
        response = self._run_api_v2_server_exception(None)
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)


class ServerLogsAPITestCase(ApiTestBase):
    @classmethod
    def setUpTestData(cls):
        create_db_users(cls)
        cls.data = {
            "events": [
                {
                    "scope": "debug:info",
                    "timestamp": "2024-05-30T17:05:13.776Z",
                    "task_id": 1,
                    "job_id": 1,
                    "project_id": 2,
                    "organization": 2,
                    "count": 1,
                    "payload": json.dumps(
                        {
                            "client_id": 123456,
                            "message": "just test message",
                            "name": "add point",
                            "is_active": True,
                        }
                    ),
                },
                {
                    "timestamp": "2024-05-30T17:05:14.776Z",
                    "scope": "debug:info",
                },
            ],
            "timestamp": "2024-05-30T17:05:15.776Z",
        }

    def _run_api_v2_server_logs(self, user):
        with ForceLogin(user, self.client):
            # pylint: disable=unused-variable
            with mock.patch("cvat.apps.events.views.vlogger") as vlogger:
                response = self.client.post("/api/events", self.data, format="json")

        return response

    def test_api_v2_server_logs_admin(self):
        response = self._run_api_v2_server_logs(self.admin)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

    def test_api_v2_server_logs_user(self):
        response = self._run_api_v2_server_logs(self.user)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

    def test_api_v2_server_logs_no_auth(self):
        response = self._run_api_v2_server_logs(None)
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)


class UserAPITestCase(ApiTestBase):
    def setUp(self):
        super().setUp()
        create_db_users(self)

    def _check_response(self, user, response, is_full=True):
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self._check_data(user, response.data, is_full)

    def _check_data(self, user, data, is_full):
        self.assertEqual(data["id"], user.id)
        self.assertEqual(data["username"], user.username)
        self.assertEqual(data["first_name"], user.first_name)
        self.assertEqual(data["last_name"], user.last_name)
        extra_check = self.assertIn if is_full else self.assertNotIn
        extra_check("email", data)
        extra_check("groups", data)
        extra_check("is_staff", data)
        extra_check("is_superuser", data)
        extra_check("is_active", data)
        extra_check("last_login", data)
        extra_check("date_joined", data)
        extra_check("has_analytics_access", data)
        extra_check("cvat_usage_reason", data)
        extra_check("primary_role", data)
        extra_check("planned_activities", data)
        extra_check("data_types", data)
        extra_check("discovery_source", data)


class UserListAPITestCase(UserAPITestCase):
    def _run_api_v2_users(self, user):
        with ForceLogin(user, self.client):
            response = self.client.get("/api/users")

        return response

    def _check_response(self, user, response, is_full=True):
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        for user_info in response.data["results"]:
            db_user = getattr(self, user_info["username"])
            self._check_data(db_user, user_info, is_full)

    def test_api_v2_users_admin(self):
        response = self._run_api_v2_users(self.admin)
        self._check_response(self.admin, response, True)

    def test_api_v2_users_user(self):
        response = self._run_api_v2_users(self.user)
        self._check_response(self.user, response, False)

    def test_api_v2_users_annotator(self):
        response = self._run_api_v2_users(self.annotator)
        self._check_response(self.annotator, response, False)

    def test_api_v2_users_somebody(self):
        response = self._run_api_v2_users(self.somebody)
        self._check_response(self.somebody, response, False)

    def test_api_v2_users_no_auth(self):
        response = self._run_api_v2_users(None)
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)


class UserSelfAPITestCase(UserAPITestCase):
    def _run_api_v2_users_self(self, user):
        with ForceLogin(user, self.client):
            response = self.client.get("/api/users/self")

        return response

    def test_api_v2_users_self_admin(self):
        response = self._run_api_v2_users_self(self.admin)
        self._check_response(self.admin, response)

    def test_api_v2_users_self_user(self):
        response = self._run_api_v2_users_self(self.user)
        self._check_response(self.user, response)

    def test_api_v2_users_self_annotator(self):
        response = self._run_api_v2_users_self(self.annotator)
        self._check_response(self.annotator, response)

    def test_api_v2_users_self_somebody(self):
        response = self._run_api_v2_users_self(self.somebody)
        self._check_response(self.somebody, response)

    def test_api_v2_users_self_no_auth(self):
        response = self._run_api_v2_users_self(None)
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)


class UserGetAPITestCase(UserAPITestCase):
    def _run_api_v2_users_id(self, user, user_id):
        with ForceLogin(user, self.client):
            response = self.client.get(f"/api/users/{user_id}")

        return response

    def test_api_v2_users_id_admin(self):
        response = self._run_api_v2_users_id(self.admin, self.user.id)
        self._check_response(self.user, response, True)

        response = self._run_api_v2_users_id(self.admin, self.admin.id)
        self._check_response(self.admin, response, True)

        response = self._run_api_v2_users_id(self.admin, self.owner.id)
        self._check_response(self.owner, response, True)

    def test_api_v2_users_id_user(self):
        response = self._run_api_v2_users_id(self.user, self.user.id)
        self._check_response(self.user, response, True)

        response = self._run_api_v2_users_id(self.user, self.owner.id)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_api_v2_users_id_annotator(self):
        response = self._run_api_v2_users_id(self.annotator, self.annotator.id)
        self._check_response(self.annotator, response, True)

        response = self._run_api_v2_users_id(self.annotator, self.user.id)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_api_v2_users_id_somebody(self):
        response = self._run_api_v2_users_id(self.somebody, self.somebody.id)
        self._check_response(self.somebody, response, True)

        response = self._run_api_v2_users_id(self.somebody, self.user.id)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_api_v2_users_id_no_auth(self):
        response = self._run_api_v2_users_id(None, self.user.id)
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)


class UserPartialUpdateAPITestCase(UserAPITestCase):
    def _run_api_v2_users_id(self, user, user_id, data):
        with ForceLogin(user, self.client):
            response = self.client.patch(f"/api/users/{user_id}", data=data, format="json")

        return response

    def _check_response_with_data(self, user, response, data, is_full):
        # refresh information about the user from DB
        user = User.objects.get(id=user.id)
        for k, v in data.items():
            self.assertEqual(response.data[k], v)
        self._check_response(user, response, is_full)

    def test_api_v2_users_id_admin_partial(self):
        data = {"username": "user09", "last_name": "my last name"}
        response = self._run_api_v2_users_id(self.admin, self.user.id, data)
        self._check_response_with_data(self.user, response, data, True)

        data = {"is_staff": True, "is_superuser": True, "is_active": False, "groups": ["admin"]}
        response = self._run_api_v2_users_id(self.admin, self.user.id, data)
        self._check_response_with_data(self.user, response, data, True)

    def test_api_v2_users_id_user_partial(self):
        data = {"username": "user10", "first_name": "my name"}
        response = self._run_api_v2_users_id(self.user, self.user.id, data)
        self._check_response_with_data(self.user, response, data, True)

        data = {"email": "unverified@example.com"}
        response = self._run_api_v2_users_id(self.user, self.user.id, data)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

        data = {"is_staff": True}
        response = self._run_api_v2_users_id(self.user, self.user.id, data)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

        data = {"username": "admin", "is_superuser": True}
        response = self._run_api_v2_users_id(self.user, self.user.id, data)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

        data = {"username": "non_active", "is_active": False}
        response = self._run_api_v2_users_id(self.user, self.user.id, data)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

        data = {"username": "annotator01", "first_name": "slave"}
        response = self._run_api_v2_users_id(self.user, self.annotator.id, data)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_api_v2_users_id_user_can_update_registration_survey(self):
        data = {
            "cvat_usage_reason": "work_project",
            "primary_role": "ml_engineer",
            "planned_activities": ["annotate_data", "review_quality"],
            "data_types": ["images", "video"],
            "discovery_source": "search_engine",
        }

        response = self._run_api_v2_users_id(self.user, self.user.id, data)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        for field_name, value in data.items():
            self.assertEqual(response.data[field_name], value)

        self.user.profile.refresh_from_db()
        for field_name, value in data.items():
            self.assertEqual(getattr(self.user.profile, field_name), value)

    def test_api_v2_users_id_user_can_clear_survey_text_fields(self):
        answers = {
            "cvat_usage_reason": "work_project",
            "primary_role": "ml_engineer",
            "discovery_source": "search_engine",
        }
        self.user.profile.refresh_from_db()
        for field_name, value in answers.items():
            self.assertEqual(getattr(self.user.profile, field_name), "")
            setattr(self.user.profile, field_name, value)
        self.user.profile.save(update_fields=answers.keys())

        data = dict.fromkeys(answers, "")
        response = self._run_api_v2_users_id(self.user, self.user.id, data)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.user.profile.refresh_from_db()
        for field_name in data:
            self.assertEqual(response.data[field_name], "")
            self.assertEqual(getattr(self.user.profile, field_name), "")

    def test_api_v2_users_id_rejects_invalid_registration_survey_values(self):
        invalid_payloads = (
            {"cvat_usage_reason": None},
            {"primary_role": None},
            {"discovery_source": None},
            {"cvat_usage_reason": "invalid"},
            {"planned_activities": ["invalid"]},
            {"data_types": ["not_sure", "images"]},
            {"data_types": ["Custom one", "Custom two"]},
            {"discovery_source": "other"},
            {
                "cvat_usage_reason": "teaching_or_coursework",
                "primary_role": "project_manager",
            },
        )

        for data in invalid_payloads:
            with self.subTest(data=data):
                response = self._run_api_v2_users_id(self.user, self.user.id, data)
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_api_v2_users_id_invalid_survey_update_is_atomic(self):
        old_username = self.user.username

        response = self._run_api_v2_users_id(
            self.user,
            self.user.id,
            {"username": "changed-name", "planned_activities": ["invalid"]},
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.user.refresh_from_db()
        self.assertEqual(self.user.username, old_username)

    def test_api_v2_users_id_no_auth_partial(self):
        data = {"username": "user12"}
        response = self._run_api_v2_users_id(None, self.user.id, data)
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)


class UserDeleteAPITestCase(UserAPITestCase):
    def _run_api_v2_users_id(self, user, user_id):
        with ForceLogin(user, self.client):
            response = self.client.delete(f"/api/users/{user_id}")

        return response

    def test_api_v2_users_id_admin(self):
        response = self._run_api_v2_users_id(self.admin, self.user.id)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)

        response = self._run_api_v2_users_id(self.admin, self.admin.id)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)

    def test_api_v2_users_id_user(self):
        response = self._run_api_v2_users_id(self.user, self.owner.id)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

        response = self._run_api_v2_users_id(self.user, self.user.id)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)

    def test_api_v2_users_id_annotator(self):
        response = self._run_api_v2_users_id(self.annotator, self.user.id)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

        response = self._run_api_v2_users_id(self.annotator, self.annotator.id)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)

    def test_api_v2_users_id_somebody(self):
        response = self._run_api_v2_users_id(self.somebody, self.user.id)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

        response = self._run_api_v2_users_id(self.somebody, self.somebody.id)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)

    def test_api_v2_users_id_no_auth(self):
        response = self._run_api_v2_users_id(None, self.user.id)
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)


class ProjectListAPITestCase(ApiTestBase):
    @classmethod
    def setUpTestData(cls):
        create_db_users(cls)
        cls.projects = create_dummy_db_projects(cls)

    def _run_api_v2_projects(self, user):
        with ForceLogin(user, self.client):
            response = self.client.get("/api/projects")

        return response

    def test_api_v2_projects_admin(self):
        response = self._run_api_v2_projects(self.admin)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertListEqual(
            sorted([project.name for project in self.projects]),
            sorted([res["name"] for res in response.data["results"]]),
        )

    def test_api_v2_projects_user(self):
        response = self._run_api_v2_projects(self.user)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertListEqual(
            sorted(
                [
                    project.name
                    for project in self.projects
                    if self.user in [project.owner, project.assignee]
                ]
            ),
            sorted([res["name"] for res in response.data["results"]]),
        )

    def test_api_v2_projects_somebody(self):
        response = self._run_api_v2_projects(self.somebody)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertListEqual([], [res["name"] for res in response.data["results"]])

    def test_api_v2_projects_no_auth(self):
        response = self._run_api_v2_projects(None)
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)


class ProjectGetAPITestCase(ApiTestBase):
    @classmethod
    def setUpTestData(cls):
        create_db_users(cls)
        cls.projects = create_dummy_db_projects(cls)

    def _run_api_v2_projects_id(self, pid, user):
        with ForceLogin(user, self.client):
            response = self.client.get(f"/api/projects/{pid}")

        return response

    def _check_response(self, response, db_project):
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["name"], db_project.name)
        owner = db_project.owner.id if db_project.owner else None
        response_owner = response.data["owner"]["id"] if response.data["owner"] else None
        self.assertEqual(response_owner, owner)
        assignee = db_project.assignee.id if db_project.assignee else None
        response_assignee = response.data["assignee"]["id"] if response.data["assignee"] else None
        self.assertEqual(response_assignee, assignee)
        self.assertEqual(response.data["status"], db_project.status)
        self.assertEqual(response.data["bug_tracker"], db_project.bug_tracker)

    def _check_api_v2_projects_id(self, user):
        for db_project in self.projects:
            response = self._run_api_v2_projects_id(db_project.id, user)
            if user is None:
                self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
            elif user == db_project.owner or user == db_project.assignee or user.is_superuser:
                self._check_response(response, db_project)
            else:
                self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_api_v2_projects_id_admin(self):
        self._check_api_v2_projects_id(self.admin)

    def test_api_v2_projects_id_user(self):
        self._check_api_v2_projects_id(self.user)

    def test_api_v2_projects_id_somebody(self):
        self._check_api_v2_projects_id(self.somebody)

    def test_api_v2_projects_id_no_auth(self):
        self._check_api_v2_projects_id(None)


class ProjectDeleteAPITestCase(ApiTestBase):
    @classmethod
    def setUpTestData(cls):
        create_db_users(cls)
        cls.projects = create_dummy_db_projects(cls)

    def _run_api_v2_projects_id(self, pid, user):
        with ForceLogin(user, self.client):
            response = self.client.delete(f"/api/projects/{pid}", format="json")

        return response

    def _check_api_v2_projects_id(self, user):
        for db_project in self.projects:
            response = self._run_api_v2_projects_id(db_project.id, user)
            if user is None:
                self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
            elif user == db_project.owner or user.is_superuser:
                self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
            else:
                self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_api_v2_projects_id_admin(self):
        self._check_api_v2_projects_id(self.admin)

    def test_api_v2_projects_id_user(self):
        self._check_api_v2_projects_id(self.user)

    def test_api_v2_projects_id_somebody(self):
        self._check_api_v2_projects_id(self.somebody)

    def test_api_v2_projects_id_no_auth(self):
        self._check_api_v2_projects_id(None)

    def test_api_v2_projects_delete_project_data_after_delete_project(self):
        tasks = {}
        for project in self.projects:
            tasks[project.name] = create_dummy_db_tasks(self.__class__, project)

            project_dir = project.get_dirname()
            self.assertTrue(os.path.exists(project_dir))

            for task in tasks[project.name]:
                task_dir = task.get_dirname()
                self.assertTrue(os.path.exists(task_dir))

        with self.captureOnCommitCallbacks(execute=True):
            self._check_api_v2_projects_id(self.admin)

        for project in self.projects:
            project_dir = project.get_dirname()
            self.assertFalse(os.path.exists(project_dir))

            for task in tasks[project.name]:
                task_dir = task.get_dirname()
                self.assertFalse(os.path.exists(task_dir))


class ProjectCreateAPITestCase(ApiTestBase):
    @classmethod
    def setUpTestData(cls):
        create_db_users(cls)

    def _run_api_v2_projects(self, user, data):
        with ForceLogin(user, self.client):
            response = self.client.post("/api/projects", data=data, format="json")

            if 200 <= response.status_code < 400:
                labels_response = list(
                    get_paginated_collection(
                        lambda page: self.client.get(
                            "/api/labels",
                            query_params={"project_id": response.data["id"], "page": page},
                        )
                    )
                )
                response.data["labels"] = labels_response

        return response

    def _check_response(self, response, user, data):
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["name"], data["name"])
        self.assertEqual(response.data["owner"]["id"], data.get("owner_id", user.id))
        response_assignee = response.data["assignee"]["id"] if response.data["assignee"] else None
        self.assertEqual(response_assignee, data.get("assignee_id", None))
        self.assertEqual(response.data["bug_tracker"], data.get("bug_tracker", ""))
        self.assertEqual(response.data["status"], StatusChoice.ANNOTATION)
        self.assertListEqual(
            [label["name"] for label in data.get("labels", [])],
            [label["name"] for label in response.data["labels"]],
        )

    def _check_api_v2_projects(self, user, data):
        response = self._run_api_v2_projects(user, data)
        if user:
            self._check_response(response, user, data)
        else:
            self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_api_v2_projects_admin(self):
        data = {"name": "new name for the project", "bug_tracker": "http://example.com"}
        self._check_api_v2_projects(self.admin, data)

        data = {
            "owner_id": self.owner.id,
            "assignee_id": self.assignee.id,
            "name": "new name for the project",
        }
        self._check_api_v2_projects(self.admin, data)

        data = {"owner_id": self.admin.id, "name": "2"}
        self._check_api_v2_projects(self.admin, data)

        data = {
            "name": "Project with labels",
            "labels": [
                {
                    "name": "car",
                }
            ],
        }
        self._check_api_v2_projects(self.admin, data)

    def test_api_v2_projects_user(self):
        data = {"name": "Dummy name", "bug_tracker": "it is just text"}
        self._check_api_v2_projects(self.user, data)

        data = {
            "owner_id": self.user.id,
            "assignee_id": self.user.id,
            "name": "My import project with data",
        }
        self._check_api_v2_projects(self.user, data)

    def test_api_v2_projects_somebody(self):
        data = {
            "name": "My Project #1",
            "owner_id": self.somebody.id,
            "assignee_id": self.somebody.id,
        }
        self._check_api_v2_projects(self.somebody, data)

    def test_api_v2_projects_no_auth(self):
        data = {
            "name": "My Project #2",
            "owner_id": self.admin.id,
        }
        self._check_api_v2_projects(None, data)


class ProjectPartialUpdateAPITestCase(ApiTestBase):
    @classmethod
    def setUpTestData(cls):
        create_db_users(cls)
        cls.projects = create_dummy_db_projects(cls)

    def _run_api_v2_projects_id(self, pid, user, data):
        with ForceLogin(user, self.client):
            response = self.client.patch(f"/api/projects/{pid}", data=data, format="json")

            if 200 <= response.status_code < 400:
                labels_response = list(
                    get_paginated_collection(
                        lambda page: self.client.get(
                            "/api/labels", query_params={"project_id": pid, "page": page}
                        )
                    )
                )
                response.data["labels"] = labels_response

        return response

    def _check_response(self, response, db_project, data):
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        name = data.get("name", db_project.name)
        self.assertEqual(response.data["name"], name)
        response_owner = response.data["owner"]["id"] if response.data["owner"] else None
        db_owner = db_project.owner.id if db_project.owner else None
        self.assertEqual(response_owner, data.get("owner_id", db_owner))
        response_assignee = response.data["assignee"]["id"] if response.data["assignee"] else None
        db_assignee = db_project.assignee.id if db_project.assignee else None
        self.assertEqual(response_assignee, data.get("assignee_id", db_assignee))
        self.assertEqual(response.data["status"], data.get("status", db_project.status))
        self.assertEqual(
            response.data["bug_tracker"], data.get("bug_tracker", db_project.bug_tracker)
        )
        if data.get("labels"):
            self.assertListEqual(
                [label["name"] for label in data.get("labels") if not label.get("deleted", False)],
                [label["name"] for label in response.data["labels"]],
            )
        else:
            self.assertListEqual(
                [label.name for label in db_project.label_set.all()],
                [label["name"] for label in response.data["labels"]],
            )

    def _check_api_v2_projects_id(self, user, data):
        for db_project in self.projects:
            response = self._run_api_v2_projects_id(db_project.id, user, data)
            if user and user.has_perm("engine.project.change", db_project):
                self._check_response(response, db_project, data)
            elif user:
                self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
            else:
                self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_api_v2_projects_id_admin(self):
        data = {
            "name": "project with some labels",
            "owner_id": self.owner.id,
            "bug_tracker": "https://new.bug.tracker",
            "labels": [{"name": "car"}, {"name": "person"}],
        }
        self._check_api_v2_projects_id(self.admin, data)

    def test_api_v2_projects_id_user(self):
        data = {
            "name": "new name for the project",
            "owner_id": self.assignee.id,
        }
        self._check_api_v2_projects_id(self.user, data)

    def test_api_v2_projects_id_somebody(self):
        data = {
            "name": "new name for the project",
        }
        self._check_api_v2_projects_id(self.somebody, data)

    def test_api_v2_projects_id_no_auth(self):
        data = {
            "name": "new name for the project",
        }
        self._check_api_v2_projects_id(None, data)

    def test_api_v2_projects_id_unknown_field(self):
        data = {"foo": "bar"}
        response = self._run_api_v2_projects_id(self.projects[0].id, self.admin, data)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN, response)


class UpdateLabelsAPITestCase(ApiTestBase):
    def assertLabelsEqual(self, label1, label2):
        self.assertEqual(label1.get("name", label2.get("name")), label2.get("name"))
        self.assertEqual(label1.get("color", label2.get("color")), label2.get("color"))

    def _check_response(self, response, db_object, data):
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        db_labels = db_object.label_set.all()
        response_labels = response.data["labels"]
        for label in data["labels"]:
            if label.get("id", None) is None:
                self.assertLabelsEqual(
                    label,
                    [l for l in response_labels if label.get("name") == l.get("name")][0],
                )
                db_labels = [l for l in db_labels if label.get("name") != l.name]
                response_labels = [l for l in response_labels if label.get("name") != l.get("name")]
            else:
                if not label.get("deleted", False):
                    self.assertLabelsEqual(
                        label,
                        [l for l in response_labels if label.get("id") == l.get("id")][0],
                    )
                    response_labels = [l for l in response_labels if label.get("id") != l.get("id")]
                    db_labels = [l for l in db_labels if label.get("id") != l.id]
                else:
                    self.assertEqual(
                        len([l for l in response_labels if label.get("id") == l.get("id")]), 0
                    )
            self.assertEqual(len(response_labels), len(db_labels))


class ProjectUpdateLabelsAPITestCase(UpdateLabelsAPITestCase):
    @classmethod
    def setUpTestData(cls):
        project_data = {
            "name": "Project with labels",
            "bug_tracker": "https://new.bug.tracker",
            "labels": [
                {
                    "name": "car",
                    "color": "#ff00ff",
                    "attributes": [
                        {
                            "name": "bool_attribute",
                            "mutable": True,
                            "input_type": AttributeType.CHECKBOX,
                            "default_value": "true",
                        }
                    ],
                },
                {
                    "name": "person",
                },
            ],
        }

        create_db_users(cls)
        db_project = create_db_project(project_data)
        create_dummy_db_tasks(cls, db_project)
        cls.project = db_project

    def _check_api_v2_project(self, data):
        response = self._run_api_v2_project_id(self.project.id, self.admin, data)
        self._check_response(response, self.project, data)

    def _run_api_v2_project_id(self, pid, user, data):
        with ForceLogin(user, self.client):
            response = self.client.patch(f"/api/projects/{pid}", data=data, format="json")

            if 200 <= response.status_code < 400:
                labels_response = list(
                    get_paginated_collection(
                        lambda page: self.client.get(
                            "/api/labels", query_params={"project_id": pid, "page": page}
                        )
                    )
                )
                response.data["labels"] = labels_response

        return response

    def test_api_v2_projects_create_label(self):
        data = {
            "labels": [
                {
                    "name": "new label",
                }
            ],
        }
        self._check_api_v2_project(data)

    def test_api_v2_projects_edit_label(self):
        data = {
            "labels": [
                {
                    "id": 1,
                    "name": "New name for label",
                    "color": "#fefefe",
                }
            ],
        }
        self._check_api_v2_project(data)

    def test_api_v2_projects_delete_label(self):
        data = {"labels": [{"id": 2, "name": "Label for deletion", "deleted": True}]}
        self._check_api_v2_project(data)


class ProjectListOfTasksAPITestCase(ApiTestBase):
    @classmethod
    def setUpTestData(cls):
        create_db_users(cls)
        cls.projects = create_dummy_db_projects(cls)

    def _run_api_v2_projects_id_tasks(self, user, pid):
        with ForceLogin(user, self.client):
            response = self.client.get("/api/tasks", query_params={"project_id": pid})

        return response

    def test_api_v2_projects_id_tasks_admin(self):
        project = self.projects[1]
        response = self._run_api_v2_projects_id_tasks(self.admin, project.id)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertListEqual(
            sorted([task.name for task in project.tasks.all()]),
            sorted([res["name"] for res in response.data["results"]]),
        )

    def test_api_v2_projects_id_tasks_user(self):
        project = self.projects[1]  # the user is owner of the project
        response = self._run_api_v2_projects_id_tasks(self.user, project.id)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertListEqual(
            sorted([task.name for task in project.tasks.all()]),
            sorted([res["name"] for res in response.data["results"]]),
        )

    def test_api_v2_projects_id_tasks_somebody(self):
        project = self.projects[1]
        response = self._run_api_v2_projects_id_tasks(self.somebody, project.id)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual([], response.data["results"])

    def test_api_v2_projects_id_tasks_no_auth(self):
        project = self.projects[1]
        response = self._run_api_v2_projects_id_tasks(None, project.id)
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)


class ProjectBackupAPITestCase(ExportApiTestBase, ImportApiTestBase):
    @classmethod
    def setUpTestData(cls):
        create_db_users(cls)
        cls._create_media()
        cls.client = APIClient()
        cls._create_projects()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        for task in cls.tasks:
            shutil.rmtree(os.path.join(settings.TASKS_ROOT, str(task["id"])))
            shutil.rmtree(os.path.join(settings.MEDIA_DATA_ROOT, str(task["data_id"])))

        for f in cls.media["files"]:
            os.remove(f)
        for d in cls.media["dirs"]:
            shutil.rmtree(d)

    @classmethod
    def _create_media(cls):
        share_root: Path = settings.SHARE_ROOT
        cls.media_data = []
        cls.media = {
            "files": [],
            "dirs": [],
        }
        image_count = 10
        imagename_pattern = "test_{}.jpg"

        share_root: Path = settings.SHARE_ROOT

        for i in range(image_count):
            filename = imagename_pattern.format(i)
            path = share_root / filename
            cls.media["files"].append(path)
            _, data = generate_random_image_file(filename)
            path.write_bytes(data.read())

        cls.media_data.append(
            {
                "image_quality": 75,
                "copy_data": True,
                "start_frame": 2,
                "stop_frame": 9,
                "frame_filter": "step=2",
                **{f"server_files[{i}]": imagename_pattern.format(i) for i in range(image_count)},
            }
        )

        filename = "test_video_1.mp4"
        path = share_root / filename
        cls.media["files"].append(path)
        _, data = generate_video_file(filename, width=1280, height=720)
        path.write_bytes(data.read())
        cls.media_data.append(
            {
                "image_quality": 75,
                "copy_data": True,
                "start_frame": 2,
                "stop_frame": 24,
                "frame_filter": "step=2",
                "server_files[0]": filename,
            }
        )

        filename = os.path.join("test_archive_1.zip")
        path = share_root / filename
        cls.media["files"].append(path)
        _, data = generate_zip_archive_file(filename, count=5)
        path.write_bytes(data.read())
        cls.media_data.append(
            {
                "image_quality": 75,
                "server_files[0]": filename,
            }
        )

        filename = os.path.join("videos", "test_video_1.mp4")
        path = share_root / filename
        cls.media["dirs"].append(os.path.dirname(path))
        os.makedirs(os.path.dirname(path))
        _, data = generate_video_file(filename, width=1280, height=720)
        path.write_bytes(data.read())

        manifest_path = share_root / "videos" / "manifest.jsonl"
        generate_manifest_file(
            data_type=ManifestDataType.video, manifest_path=manifest_path, sources=[path]
        )

        cls.media_data.append(
            {
                "image_quality": 70,
                "copy_data": True,
                "server_files[0]": filename,
                "server_files[1]": os.path.join("videos", "manifest.jsonl"),
                "use_cache": True,
            }
        )

        manifest_path = share_root / "manifest.jsonl"
        generate_manifest_file(
            data_type=ManifestDataType.images,
            manifest_path=manifest_path,
            sources=[share_root / imagename_pattern.format(i) for i in range(1, 8)],
            root_dir=share_root,
        )
        cls.media["files"].append(manifest_path)
        cls.media_data.append(
            {
                "image_quality": 70,
                "copy_data": True,
                "use_cache": True,
                "frame_filter": "step=2",
                "server_files[0]": "manifest.jsonl",
                **{f"server_files[{i}]": imagename_pattern.format(i) for i in range(1, 8)},
            }
        )

        cls.media_data.extend(
            [
                # image list local
                {
                    "client_files[0]": generate_random_image_file("test_1.jpg")[1],
                    "client_files[1]": generate_random_image_file("test_2.jpg")[1],
                    "client_files[2]": generate_random_image_file("test_3.jpg")[1],
                    "image_quality": 75,
                },
                # video local
                {
                    "client_files[0]": generate_video_file("test_video.mp4")[1],
                    "image_quality": 75,
                },
                # zip archive local
                {
                    "client_files[0]": generate_zip_archive_file("test_archive_1.zip", 10)[1],
                    "image_quality": 50,
                },
                # pdf local
                {
                    "client_files[0]": generate_pdf_file("test_pdf_1.pdf", 7)[1],
                    "image_quality": 54,
                },
            ]
        )

    @classmethod
    def _create_tasks(cls, project):
        def _create_task(task_data, media_data):
            response = cls.client.post("/api/tasks", data=task_data, format="json")
            assert response.status_code == status.HTTP_201_CREATED
            tid = response.data["id"]

            for media in media_data.values():
                if isinstance(media, io.BytesIO):
                    media.seek(0)
            response = cls.client.post(f"/api/tasks/{tid}/data", data=media_data)
            assert response.status_code == status.HTTP_202_ACCEPTED, response.status_code
            rq_id = response.json()["rq_id"]

            response = cls.client.get(f"/api/requests/{rq_id}")
            assert response.status_code == status.HTTP_200_OK, response.status_code
            response_json = response.json()
            rqjob_status, msg = response_json["status"], response_json["message"]
            assert rqjob_status == "finished", f"{rqjob_status=}\n{msg=}"

            response = cls.client.get(f"/api/tasks/{tid}")
            data_id = response.data["data"]
            cls.tasks.append(
                {
                    "id": tid,
                    "data_id": data_id,
                }
            )

        task_data = [
            {
                "name": "my task #1",
                "owner_id": project.owner.id,
                "overlap": 0,
                "segment_size": 100,
                "project_id": project.id,
            },
            {
                "name": "my task #2",
                "owner_id": project.owner.id,
                "overlap": 1,
                "segment_size": 3,
                "project_id": project.id,
            },
        ]

        with ForceLogin(project.owner, cls.client):
            for data in task_data:
                for media in cls.media_data:
                    _create_task(data, media)

    @classmethod
    def _create_projects(cls):
        cls.projects = []
        cls.tasks = []
        data = {
            "name": "my empty project",
            "owner": cls.owner,
            "labels": [
                {
                    "name": "car",
                    "color": "#ff00ff",
                    "attributes": [
                        {
                            "name": "bool_attribute",
                            "mutable": True,
                            "input_type": AttributeType.CHECKBOX,
                            "default_value": "true",
                        }
                    ],
                },
                {
                    "name": "person",
                },
            ],
        }
        db_project = create_db_project(data)
        cls.projects.append(db_project)

        data = {
            "name": "my project without assignee",
            "owner": cls.owner,
            "labels": [
                {
                    "name": "car",
                    "color": "#ff00ff",
                    "attributes": [
                        {
                            "name": "bool_attribute",
                            "mutable": True,
                            "input_type": AttributeType.CHECKBOX,
                            "default_value": "true",
                        }
                    ],
                },
                {
                    "name": "person",
                },
            ],
        }
        db_project = create_db_project(data)
        cls._create_tasks(db_project)
        cls.projects.append(db_project)

        data = {
            "name": "my big project",
            "owner": cls.owner,
            "labels": [
                {
                    "name": "car",
                    "color": "#ff00ff",
                    "attributes": [
                        {
                            "name": "bool_attribute",
                            "mutable": True,
                            "input_type": AttributeType.CHECKBOX,
                            "default_value": "true",
                        }
                    ],
                },
                {
                    "name": "person",
                },
            ],
        }
        db_project = create_db_project(data)
        cls._create_tasks(db_project)
        cls.projects.append(db_project)

        data = {
            "name": "public project",
            "owner": cls.owner,
            "labels": [
                {
                    "name": "car",
                    "color": "#ff00ff",
                    "attributes": [
                        {
                            "name": "bool_attribute",
                            "mutable": True,
                            "input_type": AttributeType.CHECKBOX,
                            "default_value": "true",
                        }
                    ],
                },
                {
                    "name": "person",
                },
            ],
        }
        db_project = create_db_project(data)
        cls._create_tasks(db_project)
        cls.projects.append(db_project)

        data = {
            "name": "super project",
            "owner": cls.admin,
            "labels": [
                {
                    "name": "car",
                    "color": "#ff00ff",
                    "attributes": [
                        {
                            "name": "bool_attribute",
                            "mutable": True,
                            "input_type": AttributeType.CHECKBOX,
                            "default_value": "true",
                        }
                    ],
                },
                {
                    "name": "person",
                },
            ],
        }
        db_project = create_db_project(data)
        cls._create_tasks(db_project)
        cls.projects.append(db_project)

    def _run_api_v2_projects_id(self, pid, user):
        with ForceLogin(user, self.client):
            response = self.client.get(f"/api/projects/{pid}", format="json")

        return response.data

    def _get_tasks_for_project(self, user, pid):
        with ForceLogin(user, self.client):
            response = self.client.get("/api/tasks", query_params={"project_id": pid})

        return sorted(response.data["results"], key=lambda task: task["name"])

    def _compare_tasks(self, original_task, imported_task):
        compare_objects(
            self=self,
            obj1=original_task,
            obj2=imported_task,
            ignore_keys=(
                "id",
                "url",
                "created_date",
                "updated_date",
                "username",
                "project_id",
                "data",
                # backup does not store overlap explicitly
                "overlap",
            ),
        )

    def _export_backup(self, user, pid, expected_4xx_status_code=None):
        return self._export_project_backup(
            user,
            pid,
            expected_4xx_status_code=expected_4xx_status_code,
        )

    def _run_api_v2_projects_id_export_import(self, user):
        for project in self.projects:
            expected_4xx_status_code = None

            if not user:
                expected_4xx_status_code = status.HTTP_401_UNAUTHORIZED
            elif user not in {project.assignee, project.owner, self.admin}:
                expected_4xx_status_code = status.HTTP_403_FORBIDDEN

            pid = project.id
            response = self._export_backup(
                user, pid, expected_4xx_status_code=expected_4xx_status_code
            )

            if response.status_code == status.HTTP_200_OK:
                self.assertTrue(response.streaming)
                content = io.BytesIO(b"".join(response.streaming_content))
                content.seek(0)
                content.name = "file.zip"

                created_project_id = self._import_project_backup(
                    user, content, expected_4xx_status_code=expected_4xx_status_code
                )

                if not expected_4xx_status_code:
                    original_project = self._run_api_v2_projects_id(pid, user)
                    imported_project = self._run_api_v2_projects_id(created_project_id, user)
                    compare_objects(
                        self=self,
                        obj1=original_project,
                        obj2=imported_project,
                        ignore_keys=(
                            "data",
                            "id",
                            "url",
                            "owner",
                            "assignee",
                            "created_date",
                            "updated_date",
                            "project_id",
                            "tasks",
                        ),
                    )
                    self.assertEqual(
                        original_project["tasks"]["count"], imported_project["tasks"]["count"]
                    )
                    original_tasks = self._get_tasks_for_project(user, original_project["id"])
                    imported_tasks = self._get_tasks_for_project(user, imported_project["id"])
                    for original_task, imported_task in zip(original_tasks, imported_tasks):
                        compare_objects(
                            self=self,
                            obj1=original_task,
                            obj2=imported_task,
                            ignore_keys=(
                                "id",
                                "url",
                                "created_date",
                                "updated_date",
                                "username",
                                "project_id",
                                "data_cloud_storage_id",
                                "data",
                                # backup does not store overlap explicitly
                                "overlap",
                            ),
                        )

    def test_api_v2_projects_id_export_admin(self):
        self._run_api_v2_projects_id_export_import(self.admin)

    def test_api_v2_projects_id_export_user(self):
        self._run_api_v2_projects_id_export_import(self.user)

    def test_api_v2_projects_id_export_somebody(self):
        self._run_api_v2_projects_id_export_import(self.somebody)

    def test_api_v2_projects_id_export_no_auth(self):
        self._run_api_v2_projects_id_export_import(None)


class _CloudStorageTestBase(ApiTestBase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.mock_aws = cls._start_aws_patch()
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls._stop_aws_patch()

    @classmethod
    def _start_aws_patch(cls):
        class MockS3Client(S3CloudStorageClient):
            _files = {}

            def get_status(self):
                return Status.AVAILABLE

            @classmethod
            def create_file(cls, key: str, _bytes: bytes) -> None:
                cls._files[key] = _bytes

            @classmethod
            def retrieve_file(cls, key: str) -> bytes:
                return cls._files[key]

            @classmethod
            def file_exists(cls, key: str) -> bool:
                return key in cls._files

            def get_file_status(self, key: str, /):
                return Status.AVAILABLE if key in self._files else Status.NOT_FOUND

            def _download_range_of_bytes(self, key: str, /, *, stop_byte: int, start_byte: int):
                return self._files[key][start_byte : stop_byte + 1]

            def _download_fileobj_to_stream(self, key: str, stream: BinaryIO, /):
                stream.write(self._files[key])

            def upload_file(self, file_path: Path, key: str | None = None, /) -> None:
                self._files[key] = file_path.read_bytes()

            def get_file_stream(self, key: str, /, *, offset: int) -> tuple[BytesIO, int]:
                stream = io.BytesIO(self._files[key])
                stream.seek(offset)
                return stream, len(self._files[key])

            def bulk_delete(self, files: Sequence[str]) -> None:
                for key in files:
                    del self._files[key]

            def _list_raw_content_on_one_page(
                self,
                prefix: str = "",
                *,
                next_token: str | None = None,
                page_size: int = settings.BUCKET_CONTENT_MAX_PAGE_SIZE,
            ) -> dict:
                start = int(next_token or 0)
                entries = []
                seen_directories = set()

                for key in sorted(k for k in self._files if k.startswith(prefix)):
                    suffix = key[len(prefix) :]
                    match suffix.split("/", maxsplit=1):
                        case [dirname, _]:
                            directory = prefix + dirname + "/"
                            if directory not in seen_directories:
                                entries.append(directory)
                                seen_directories.add(directory)
                        case _:
                            entries.append(key)

                page = entries[start : start + page_size]
                next_page_start = start + page_size

                return {
                    "files": [name for name in page if not name.endswith("/")],
                    "directories": [name for name in page if name.endswith("/")],
                    "next": str(next_page_start) if next_page_start < len(entries) else None,
                }

        cls._aws_patch = mock.patch(
            "cvat.apps.engine.cloud_provider.S3CloudStorageClient", MockS3Client
        )
        cls._aws_patch.start()

        return MockS3Client

    @classmethod
    def _stop_aws_patch(cls):
        cls._aws_patch.stop()

    @classmethod
    def _create_cloud_storage(cls):
        data = {
            "provider_type": "AWS_S3_BUCKET",
            "resource": "test",
            "display_name": "Bucket",
            "credentials_type": "KEY_SECRET_KEY_PAIR",
            "key": "moto_access_key",
            "secret_key": "moto_secret_key",
            "specific_attributes": "endpoint_url=http://moto:9000",
            "description": "Some description",
            "manifests": [],
        }

        with ForceLogin(cls.owner, cls.client):
            response = cls.client.post("/api/cloudstorages", data=data, format="json")
            assert response.status_code == status.HTTP_201_CREATED, (
                response.status_code,
                response.content,
            )
            return response.json()["id"]

    def _create_task(self, data, image_data):
        with ForceLogin(self.owner, self.client):
            response = self.client.post("/api/tasks", data=data, format="json")
            self.assertEqual(response.status_code, status.HTTP_201_CREATED)
            tid = response.data["id"]

            response = self.client.post(f"/api/tasks/{tid}/data", data=image_data)
            self.assertEqual(response.status_code, status.HTTP_202_ACCEPTED)
            rq_id = response.data["rq_id"]

            response = self.client.get(f"/api/requests/{rq_id}")
            self.assertEqual(response.status_code, status.HTTP_200_OK)
            self.assertEqual(
                response.data["status"], "finished", "Message: " + response.data["message"]
            )

            response = self.client.get(f"/api/tasks/{tid}")
            task = response.data

        return task


class CloudStorageTestCase(_CloudStorageTestBase):
    @classmethod
    def setUpTestData(cls):
        create_db_users(cls)
        cls.client = APIClient()
        cls.mock_aws.create_file("../manifest.jsonl", b"evil manifest")

    def test_add_with_unsafe_manifest_path(self):
        data = {
            "provider_type": "AWS_S3_BUCKET",
            "resource": "test",
            "display_name": "Bucket",
            "credentials_type": "ANONYMOUS_ACCESS",
            "manifests": ["../manifest.jsonl"],
        }

        with ForceLogin(self.owner, self.client):
            response = self.client.post("/api/cloudstorages", data=data, format="json")
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
            self.assertIn(b"'..' segment", response.content)

    def test_update_with_unsafe_manifest_path(self):
        cloud_storage_id = self._create_cloud_storage()
        with ForceLogin(self.owner, self.client):
            response = self.client.patch(
                f"/api/cloudstorages/{cloud_storage_id}",
                data={"manifests": ["/manifest.jsonl"]},
                format="json",
            )
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
            self.assertIn(b"not relative", response.content)

    def test_contents_with_unsafe_manifest_path(self):
        cloud_storage_id = self._create_cloud_storage()

        with ForceLogin(self.owner, self.client):
            response = self.client.get(
                f"/api/cloudstorages/{cloud_storage_id}/content-v2",
                data={"manifest_path": "../manifest.jsonl"},
            )
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
            self.assertIn(b"'..' segment", response.content)


class TaskCloudStorageTestCase(_CloudStorageTestBase, ExportApiTestBase, ImportApiTestBase):
    @classmethod
    def setUpTestData(cls):
        create_db_users(cls)
        cls.client = APIClient()
        cls.mock_aws.create_file("a/test.jpg", generate_image_file("test.jpg", (8, 8)).read())
        cls.mock_aws.create_file("a/../evil.jpg", generate_image_file("evil.jpg", (8, 8)).read())

    def _upload_pointcloud_pcd_dataset(
        self,
        prefix: str = "",
        *,
        include_auxiliary_file: bool = True,
    ):
        with zipfile.ZipFile(ASSETS_DIR / "test_pointcloud_pcd.zip") as archive:
            for entry in archive.infolist():
                if entry.is_dir() or (
                    not include_auxiliary_file and entry.filename.endswith(".json")
                ):
                    continue

                path = f"{prefix}/{entry.filename}" if prefix else entry.filename
                self.mock_aws.create_file(path, archive.read(entry))

    def _upload_image_manifest(self, path: str, entries: Sequence[dict[str, object]]) -> None:
        self.mock_aws.create_file(
            path,
            "\n".join(
                json.dumps(entry, separators=(",", ":"))
                for entry in (
                    {"version": "1.1"},
                    {"type": "images"},
                    *entries,
                )
            ).encode(),
        )

    def _get_related_image_metadata(self, task_id, frame_name, related_image_path):
        jobs_response = self._get_request(
            "/api/jobs",
            self.owner,
            query_params={"task_id": task_id},
        )
        self.assertEqual(jobs_response.status_code, status.HTTP_200_OK)

        for job in jobs_response.data["results"]:
            meta_response = self._get_request(f"/api/jobs/{job['id']}/data/meta", self.owner)
            self.assertEqual(meta_response.status_code, status.HTTP_200_OK)

            for frame in meta_response.data["frames"]:
                if frame["name"] != frame_name:
                    continue

                related_files_metadata = {
                    related_file_metadata["name"]: related_file_metadata
                    for related_file_metadata in frame.get("related_files_metadata", [])
                }
                self.assertIn(related_image_path, related_files_metadata)
                return related_files_metadata[related_image_path]

        self.fail(
            f"Related image metadata for {related_image_path} was not found in frame {frame_name}"
        )

    @override_settings(MEDIA_CACHE_ALLOW_STATIC_CACHE=True)
    def test_create_local_3d_task_with_calibrated_related_image(self):
        self._upload_pointcloud_pcd_dataset()

        cloud_storage_id = self._create_cloud_storage()
        task = self._create_task(
            {"name": "3D task with calibration"},
            {
                "server_files[0]": "test_pointcloud_pcd/",
                "image_quality": 100,
                "cloud_storage_id": cloud_storage_id,
            },
        )

        db_data = Task.objects.get(pk=task["id"]).require_data()

        self.assertEqual(db_data.storage_method, StorageMethodChoice.FILE_SYSTEM)
        self.assertTrue(
            (
                db_data.get_upload_dirname()
                / "test_pointcloud_pcd/related_images/000001_pcd/000001.png.json"
            ).is_file()
        )
        related_file_metadata = self._get_related_image_metadata(
            task["id"],
            "test_pointcloud_pcd/pointcloud/000001.pcd",
            "test_pointcloud_pcd/related_images/000001_pcd/000001.png",
        )
        self.assertEqual(
            related_file_metadata["intrinsic_matrix"],
            [[721.5, 0.0, 609.6], [0.0, 721.5, 172.9], [0.0, 0.0, 1.0]],
        )
        self.assertEqual(
            related_file_metadata["extrinsic_matrix"],
            [[1.0, 0.0, 0.0, 0.2], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 1.7]],
        )

    def test_create_cached_3d_task_with_calibrated_related_image(self):
        self._upload_pointcloud_pcd_dataset()

        cloud_storage_id = self._create_cloud_storage()
        task = self._create_task(
            {"name": "Cached 3D task with calibration"},
            {
                "server_files[0]": "test_pointcloud_pcd/",
                "image_quality": 100,
                "cloud_storage_id": cloud_storage_id,
                "use_cache": True,
            },
        )

        db_data = Task.objects.get(pk=task["id"]).require_data()
        self.assertEqual(db_data.storage_method, StorageMethodChoice.CACHE)
        self.assertFalse(
            (
                db_data.get_upload_dirname()
                / "test_pointcloud_pcd/related_images/000001_pcd/000001.png.json"
            ).exists()
        )
        related_file_metadata = self._get_related_image_metadata(
            task["id"],
            "test_pointcloud_pcd/pointcloud/000001.pcd",
            "test_pointcloud_pcd/related_images/000001_pcd/000001.png",
        )
        self.assertEqual(
            related_file_metadata["intrinsic_matrix"],
            [[721.5, 0.0, 609.6], [0.0, 721.5, 172.9], [0.0, 0.0, 1.0]],
        )
        self.assertEqual(
            related_file_metadata["extrinsic_matrix"],
            [[1.0, 0.0, 0.0, 0.2], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 1.7]],
        )
        manifest = ImageManifestManager(db_data.get_manifest_path())
        manifest_entry = next(iter(manifest))[1]
        self.assertEqual(
            manifest_entry["meta"]["auxiliary_files"],
            ["test_pointcloud_pcd/related_images/000001_pcd/000001.png.json"],
        )

    def test_import_cloud_3d_task_backup_with_calibration(self):
        self._upload_pointcloud_pcd_dataset()
        cloud_storage_id = self._create_cloud_storage()
        pointcloud_path = "test_pointcloud_pcd/pointcloud/000001.pcd"
        sidecar_path = "test_pointcloud_pcd/related_images/000001_pcd/000001.png.json"
        related_image_path = sidecar_path.removesuffix(".json")
        manifest_intrinsic_matrix = [1, 0, 0, 0, 1, 0, 0, 0, 1]
        sidecar_intrinsic_matrix = [721.5, 0, 609.6, 0, 721.5, 172.9, 0, 0, 1]
        self._upload_image_manifest(
            "manifest.jsonl",
            [
                {
                    "name": "test_pointcloud_pcd/pointcloud/000001",
                    "extension": ".pcd",
                    "width": 100,
                    "height": 1,
                    "meta": {
                        "related_images": [related_image_path],
                        "auxiliary_files": [sidecar_path],
                        "related_image_metadata": {
                            related_image_path: {
                                "intrinsic_matrix": manifest_intrinsic_matrix,
                                "extrinsic_matrix": [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 1.7],
                            },
                        },
                    },
                },
            ],
        )

        task = self._create_task(
            {"name": "Cached 3D task with calibration"},
            {
                "server_files[0]": "manifest.jsonl",
                "server_files[1]": "test_pointcloud_pcd/",
                "image_quality": 100,
                "cloud_storage_id": cloud_storage_id,
                "use_cache": True,
            },
        )

        source_related_file_metadata = self._get_related_image_metadata(
            task["id"],
            pointcloud_path,
            related_image_path,
        )
        self.assertEqual(
            source_related_file_metadata["intrinsic_matrix"],
            [
                sidecar_intrinsic_matrix[index : index + 3]
                for index in range(0, len(sidecar_intrinsic_matrix), 3)
            ],
        )

        for lightweight in (True, False):
            with self.subTest(lightweight=lightweight):
                response = self._export_task_backup(
                    self.owner,
                    task["id"],
                    query_params={"lightweight": lightweight},
                )
                backup_file = io.BytesIO(b"".join(response.streaming_content))
                with zipfile.ZipFile(backup_file) as backup_zip:
                    self.assertEqual(
                        f"data/{sidecar_path}" in backup_zip.namelist(),
                        not lightweight,
                    )
                backup_file.seek(0)
                backup_file.name = "task-backup.zip"
                restored_task_id = self._import_task_backup(self.owner, backup_file)

                restored_related_file_metadata = self._get_related_image_metadata(
                    restored_task_id,
                    pointcloud_path,
                    related_image_path,
                )
                self.assertEqual(
                    restored_related_file_metadata["intrinsic_matrix"],
                    source_related_file_metadata["intrinsic_matrix"],
                )

    def test_import_lightweight_cloud_3d_task_backup_with_manifest_sidecar(self):
        self._upload_pointcloud_pcd_dataset()
        cloud_storage_id = self._create_cloud_storage()
        pointcloud_path = "test_pointcloud_pcd/pointcloud/000001.pcd"
        related_image_path = "test_pointcloud_pcd/related_images/000001_pcd/000001.png"
        sidecar_path = f"{related_image_path}.json"
        calibration = {
            "intrinsic_matrix": [721.5, 0, 609.6, 0, 721.5, 172.9, 0, 0, 1],
            "extrinsic_matrix": [1, 0, 0, 0.2, 0, 1, 0, 0, 0, 0, 1, 1.7],
        }
        self._upload_image_manifest(
            "manifest.jsonl",
            [
                {
                    "name": "test_pointcloud_pcd/pointcloud/000001",
                    "extension": ".pcd",
                    "width": 100,
                    "height": 1,
                    "meta": {
                        "related_images": [related_image_path],
                        "auxiliary_files": [sidecar_path],
                    },
                },
            ],
        )
        task = self._create_task(
            {"name": "Cached 3D task with manifest sidecar"},
            {
                "server_files[0]": "manifest.jsonl",
                "server_files[1]": "test_pointcloud_pcd/",
                "image_quality": 100,
                "cloud_storage_id": cloud_storage_id,
                "use_cache": True,
            },
        )
        source_related_file_metadata = self._get_related_image_metadata(
            task["id"],
            pointcloud_path,
            related_image_path,
        )
        self.assertEqual(
            source_related_file_metadata["intrinsic_matrix"],
            [
                calibration["intrinsic_matrix"][index : index + 3]
                for index in range(0, len(calibration["intrinsic_matrix"]), 3)
            ],
        )
        self.assertEqual(
            source_related_file_metadata["extrinsic_matrix"],
            [
                calibration["extrinsic_matrix"][index : index + 4]
                for index in range(0, len(calibration["extrinsic_matrix"]), 4)
            ],
        )

        response = self._export_task_backup(
            self.owner,
            task["id"],
            query_params={"lightweight": True},
        )
        backup_file = io.BytesIO(b"".join(response.streaming_content))
        with zipfile.ZipFile(backup_file) as backup_zip:
            self.assertNotIn(f"data/{sidecar_path}", backup_zip.namelist())
        backup_file.seek(0)
        backup_file.name = "task-backup.zip"
        restored_task_id = self._import_task_backup(self.owner, backup_file)

        restored_related_file_metadata = self._get_related_image_metadata(
            restored_task_id,
            pointcloud_path,
            related_image_path,
        )
        self.assertEqual(restored_related_file_metadata, source_related_file_metadata)

    @override_settings(MEDIA_CACHE_ALLOW_STATIC_CACHE=True)
    def test_create_3d_task_with_calibration_referenced_by_manifest(self):
        class ManifestCase(NamedTuple):
            name: str
            prefix: str
            include_calibration: bool
            include_auxiliary_file: bool
            selection: str
            use_cache: bool

        calibration = {
            "intrinsic_matrix": [721.5, 0, 609.6, 0, 721.5, 172.9, 0, 0, 1],
            "extrinsic_matrix": [1, 0, 0, 0.2, 0, 1, 0, 0, 0, 0, 1, 1.7],
        }

        def upload_dataset(
            prefix: str,
            *,
            include_calibration: bool,
            include_auxiliary_file: bool,
        ) -> tuple[str, str, str]:
            self._upload_pointcloud_pcd_dataset(
                prefix,
                include_auxiliary_file=include_auxiliary_file,
            )

            related_image_path = "test_pointcloud_pcd/related_images/000001_pcd/000001.png"
            auxiliary_file_path = f"{related_image_path}.json"
            unrelated_json_path = "test_pointcloud_pcd/unrelated.json"
            metadata = {
                "related_images": [related_image_path],
            }
            if include_auxiliary_file:
                metadata["auxiliary_files"] = [auxiliary_file_path]
            if include_calibration:
                metadata["related_image_metadata"] = {related_image_path: calibration}

            self._upload_image_manifest(
                f"{prefix}/manifest.jsonl" if prefix else "manifest.jsonl",
                [
                    {
                        "name": "test_pointcloud_pcd/pointcloud/000001",
                        "extension": ".pcd",
                        "width": 100,
                        "height": 1,
                        "meta": metadata,
                    },
                ],
            )
            self.mock_aws.create_file(
                f"{prefix}/{unrelated_json_path}" if prefix else unrelated_json_path,
                b"{}",
            )

            return related_image_path, auxiliary_file_path, unrelated_json_path

        cloud_storage_id = self._create_cloud_storage()
        cases = (
            ManifestCase("cached root manifest calibration", "", True, False, "manifest", True),
            ManifestCase(
                "static manifest calibration in a subdirectory",
                "static-manifest-calibration",
                True,
                False,
                "directory",
                False,
            ),
            ManifestCase(
                "static manifest sidecar",
                "static-manifest-sidecar",
                False,
                True,
                "directory",
                False,
            ),
            ManifestCase(
                "cached manifest sidecar in a directory",
                "cached-manifest-sidecar-directory",
                False,
                True,
                "directory",
                True,
            ),
            ManifestCase(
                "cached manifest sidecar selected explicitly",
                "cached-manifest-sidecar-explicit",
                False,
                True,
                "explicit",
                True,
            ),
            ManifestCase(
                "static manifest skips unrelated explicitly selected JSON",
                "static-manifest-unrelated-json",
                False,
                True,
                "explicit-unrelated-json",
                False,
            ),
        )

        for case in cases:
            with self.subTest(case.name):
                related_image_path, auxiliary_file_path, unrelated_json_path = upload_dataset(
                    case.prefix,
                    include_calibration=case.include_calibration,
                    include_auxiliary_file=case.include_auxiliary_file,
                )
                prefix = case.prefix
                manifest_path = f"{prefix}/manifest.jsonl" if prefix else "manifest.jsonl"
                server_files = [manifest_path]
                if case.selection == "directory":
                    server_files.append(f"{prefix}/")
                elif case.selection.startswith("explicit"):
                    server_files.extend(
                        [
                            f"{prefix}/test_pointcloud_pcd/pointcloud/000001.pcd",
                            f"{prefix}/{related_image_path}",
                            f"{prefix}/{auxiliary_file_path}",
                        ]
                    )
                    if case.selection == "explicit-unrelated-json":
                        server_files.append(f"{prefix}/{unrelated_json_path}")
                image_data = {
                    f"server_files[{index}]": server_file
                    for index, server_file in enumerate(server_files)
                }
                image_data.update(
                    {
                        "image_quality": 100,
                        "cloud_storage_id": cloud_storage_id,
                    }
                )
                if case.use_cache:
                    image_data["use_cache"] = True

                task = self._create_task({"name": case.name}, image_data)
                db_data = Task.objects.get(pk=task["id"]).require_data()
                expected_related_image_path = (
                    f"{prefix}/{related_image_path}" if prefix else related_image_path
                )
                expected_pointcloud_path = (
                    f"{prefix}/test_pointcloud_pcd/pointcloud/000001.pcd"
                    if prefix
                    else "test_pointcloud_pcd/pointcloud/000001.pcd"
                )
                expected_auxiliary_file_path = (
                    f"{prefix}/{auxiliary_file_path}" if prefix else auxiliary_file_path
                )

                self.assertEqual(
                    db_data.storage_method,
                    (
                        StorageMethodChoice.CACHE
                        if case.use_cache
                        else StorageMethodChoice.FILE_SYSTEM
                    ),
                )
                related_file_metadata = self._get_related_image_metadata(
                    task["id"],
                    expected_pointcloud_path,
                    expected_related_image_path,
                )
                self.assertEqual(
                    related_file_metadata["intrinsic_matrix"],
                    [
                        calibration["intrinsic_matrix"][index : index + 3]
                        for index in range(0, len(calibration["intrinsic_matrix"]), 3)
                    ],
                )
                self.assertEqual(
                    related_file_metadata["extrinsic_matrix"],
                    [
                        calibration["extrinsic_matrix"][index : index + 4]
                        for index in range(0, len(calibration["extrinsic_matrix"]), 4)
                    ],
                )

                manifest_entry = next(iter(ImageManifestManager(db_data.get_manifest_path())))[1]
                if case.include_auxiliary_file:
                    self.assertEqual(
                        manifest_entry["meta"]["auxiliary_files"],
                        [expected_auxiliary_file_path],
                    )
                if case.include_calibration:
                    self.assertEqual(
                        manifest_entry["meta"]["related_image_metadata"],
                        {expected_related_image_path: calibration},
                    )
                if case.use_cache:
                    self.assertFalse(
                        (db_data.get_upload_dirname() / expected_auxiliary_file_path).exists()
                    )
                elif case.include_auxiliary_file:
                    self.assertTrue(
                        (db_data.get_upload_dirname() / expected_auxiliary_file_path).is_file()
                    )
                if not case.use_cache:
                    expected_unrelated_json_path = (
                        f"{prefix}/{unrelated_json_path}" if prefix else unrelated_json_path
                    )
                    self.assertFalse(
                        (db_data.get_upload_dirname() / expected_unrelated_json_path).exists()
                    )

    def _upload_images_with_manifest(self, directory: str, *, widths: Sequence[int]) -> None:
        """Each image is named after its width, so it is easy to check the size of a frame"""

        for width in widths:
            image = generate_image_file("image.jpg", (width, 8))
            self.mock_aws.create_file(f"{directory}/{width}.jpg", image.read())

        self._upload_image_manifest(
            f"{directory}/manifest.jsonl",
            [
                {"name": str(width), "extension": ".jpg", "width": width, "height": 8}
                for width in widths
            ],
        )

    def _get_frames(self, task_id: int) -> list[tuple[str, int]]:
        response = self._get_request(f"/api/tasks/{task_id}/data/meta", self.owner)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        return [(frame["name"], frame["width"]) for frame in response.data["frames"]]

    def test_can_create_task_with_manifest_and_predefined_sorting(self):
        self._upload_images_with_manifest("sorting", widths=[10, 11, 12])

        task = self._create_task(
            {"name": "task with predefined sorting"},
            {
                "server_files[0]": "sorting/manifest.jsonl",
                "server_files[1]": "sorting/12.jpg",
                "server_files[2]": "sorting/10.jpg",
                "server_files[3]": "sorting/11.jpg",
                "sorting_method": SortingMethod.PREDEFINED,
                "image_quality": 70,
                "cloud_storage_id": self._create_cloud_storage(),
                "use_cache": True,
            },
        )

        self.assertEqual(
            self._get_frames(task["id"]),
            [("sorting/12.jpg", 12), ("sorting/10.jpg", 10), ("sorting/11.jpg", 11)],
        )

    def test_can_create_task_with_manifest_and_job_file_mapping(self):
        self._upload_images_with_manifest("mapping", widths=[10, 11, 12, 13])

        task = self._create_task(
            {"name": "task with job file mapping"},
            {
                "server_files[0]": "mapping/manifest.jsonl",
                "server_files[1]": "mapping/",
                "job_file_mapping[0][0]": "mapping/13.jpg",
                "job_file_mapping[0][1]": "mapping/10.jpg",
                "job_file_mapping[1][0]": "mapping/11.jpg",
                "image_quality": 70,
                "cloud_storage_id": self._create_cloud_storage(),
                "use_cache": True,
            },
        )

        self.assertEqual(
            self._get_frames(task["id"]),
            [("mapping/13.jpg", 13), ("mapping/10.jpg", 10), ("mapping/11.jpg", 11)],
        )
        segments = Segment.objects.filter(task_id=task["id"]).order_by("start_frame")
        self.assertEqual(
            list(segments.values_list("start_frame", "stop_frame")),
            [(0, 1), (2, 2)],
        )

    def test_cannot_create_task_with_unknown_file_in_job_file_mapping(self):
        self._upload_images_with_manifest("mapping", widths=[10])

        response = self._post_request("/api/tasks", self.owner, data={"name": "unknown job file"})
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        response = self._post_request(
            f"/api/tasks/{response.data['id']}/data",
            self.owner,
            data={
                "server_files": ["mapping/manifest.jsonl", "mapping/10.jpg"],
                "job_file_mapping": [["mapping/10.jpg", "mapping/11.jpg"]],
                "image_quality": 70,
                "cloud_storage_id": self._create_cloud_storage(),
                "use_cache": True,
            },
        )
        self.assertEqual(response.status_code, status.HTTP_202_ACCEPTED)

        response = self._get_request(f"/api/requests/{response.data['rq_id']}", self.owner)
        self.assertEqual(response.data["status"], RequestStatus.FAILED)
        self.assertIn(
            "Job mapping file mapping/11.jpg is not specified in input files",
            response.data["message"],
        )

    def test_unsafe_paths_in_directory(self):
        cloud_storage_id = self._create_cloud_storage()

        tid = self._create_task(
            {"name": "test task"},
            {
                "server_files[0]": "a/",
                "image_quality": 75,
                "cloud_storage_id": cloud_storage_id,
            },
        )["id"]

        with ForceLogin(self.owner, self.client):
            response = self.client.get(f"/api/tasks/{tid}/data/meta")
            self.assertEqual(response.status_code, status.HTTP_200_OK)
            self.assertEqual(len(response.data["frames"]), 1)
            self.assertEqual(response.data["frames"][0]["name"], "a/test.jpg")

    def test_unsafe_paths_in_pattern_expansion(self):
        cloud_storage_id = self._create_cloud_storage()

        tid = self._create_task(
            {"name": "test task"},
            {
                "filename_pattern": "a/*",
                "image_quality": 75,
                "cloud_storage_id": cloud_storage_id,
            },
        )["id"]

        with ForceLogin(self.owner, self.client):
            response = self.client.get(f"/api/tasks/{tid}/data/meta")
            self.assertEqual(response.status_code, status.HTTP_200_OK)
            self.assertEqual(len(response.data["frames"]), 1)
            self.assertEqual(response.data["frames"][0]["name"], "a/test.jpg")


@override_settings(MEDIA_CACHE_ALLOW_STATIC_CACHE=False)
class ProjectCloudBackupAPINoStaticChunksTestCase(ProjectBackupAPITestCase, _CloudStorageTestBase):
    MAKE_LIGHTWEIGHT_BACKUP = False

    @classmethod
    def setUpTestData(cls):
        create_db_users(cls)
        cls.client = APIClient()
        cls.cloud_storage_id = cls._create_cloud_storage()
        cls._create_media()
        cls._create_projects()

        if cls.MAKE_LIGHTWEIGHT_BACKUP or settings.MEDIA_CACHE_ALLOW_STATIC_CACHE:
            # should not load anything from CS anymore

            def disabled(*args, **kwargs):
                raise RuntimeError("Disabled!")

            cls.mock_aws._download_fileobj_to_stream = disabled
            cls.mock_aws._download_range_of_bytes = disabled
            cls.mock_aws.get_file_stream = disabled

    def _compare_tasks(self, original_task, imported_task):
        super()._compare_tasks(original_task, imported_task)

        expected_location = "local"
        if self.MAKE_LIGHTWEIGHT_BACKUP:
            original_meta_response = self._get_request(
                f"/api/tasks/{original_task['id']}/data/meta", self.admin
            )
            expected_location = original_meta_response.data["storage"]

        imported_meta_response = self._get_request(
            f"/api/tasks/{imported_task['id']}/data/meta", self.admin
        )
        self.assertEqual(imported_meta_response.data["storage"], expected_location)
        self.assertEqual(imported_meta_response.data["cloud_storage_id"], None)

    @classmethod
    def _create_media(cls):
        cls.media_data = []
        cls.media = {"files": [], "dirs": []}
        for file in [
            generate_random_image_file("test_1.jpg")[1],
            generate_random_image_file("test_2.jpg")[1],
            generate_pdf_file("test_pdf_1.pdf", 7)[1],
            generate_zip_archive_file("test_archive_1.zip", 10)[1],
            generate_video_file("test_video.mp4")[1],
        ]:
            cls.mock_aws.create_file(file.name, file.getvalue())

        cls.media_data.extend(
            [
                # image list cloud
                {
                    "server_files[0]": "test_1.jpg",
                    "server_files[1]": "test_2.jpg",
                    "image_quality": 75,
                    "cloud_storage_id": cls.cloud_storage_id,
                    "storage": StorageChoice.CLOUD_STORAGE,
                },
                # video cloud
                {
                    "server_files[0]": "test_video.mp4",
                    "image_quality": 75,
                    "cloud_storage_id": cls.cloud_storage_id,
                    "storage": StorageChoice.CLOUD_STORAGE,
                },
                # zip archive cloud
                {
                    "server_files[0]": "test_archive_1.zip",
                    "image_quality": 50,
                    "cloud_storage_id": cls.cloud_storage_id,
                    "storage": StorageChoice.CLOUD_STORAGE,
                },
                # pdf cloud
                {
                    "server_files[0]": "test_pdf_1.pdf",
                    "image_quality": 54,
                    "cloud_storage_id": cls.cloud_storage_id,
                    "storage": StorageChoice.CLOUD_STORAGE,
                },
            ]
        )

    def _export_backup(self, user, pid, expected_4xx_status_code=None):
        query_params = {"lightweight": self.MAKE_LIGHTWEIGHT_BACKUP}
        return self._export_project_backup(
            user,
            pid,
            expected_4xx_status_code=expected_4xx_status_code,
            query_params=query_params,
        )


@override_settings(MEDIA_CACHE_ALLOW_STATIC_CACHE=True)
class ProjectCloudBackupAPIStaticChunksTestCase(ProjectCloudBackupAPINoStaticChunksTestCase):
    pass


class ProjectCloudBackupLightWeightTestCase(ProjectCloudBackupAPINoStaticChunksTestCase):
    MAKE_LIGHTWEIGHT_BACKUP = True


class ProjectCloudBackupAPIStaticChunksLightWeightTestCase(
    ProjectCloudBackupAPIStaticChunksTestCase
):
    MAKE_LIGHTWEIGHT_BACKUP = True


class ProjectExportAPITestCase(ExportApiTestBase):
    @classmethod
    def setUpTestData(cls):
        create_db_users(cls)
        project_data = {
            "name": "Project for check tasks in a xml",
            "owner": cls.admin,
            "labels": [{"name": "car"}],
        }

        db_project = create_db_project(project_data)
        create_dummy_db_tasks(cls, db_project)
        cls.project = db_project

    def _run_api_v2_tasks_id_delete(self, tid, user):
        with ForceLogin(user, self.client):
            response = self.client.delete(f"/api/tasks/{tid}", format="json")
        return response

    def _check_tasks_count(self, project, expected_result):
        tasks_id = [task.id for task in project.tasks.all()]
        self.assertEqual(len(tasks_id), expected_result)

    def _check_xml(self, pid, user, expected_result):
        export_params = {"format": "CVAT for images 1.1"}
        response = self._export_project_annotations(user, pid, query_params=export_params)
        content = io.BytesIO(b"".join(response.streaming_content))
        content.seek(0)

        with tempfile.TemporaryDirectory() as tmp_dir:
            zipfile.ZipFile(content).extractall(tmp_dir)
            xml = os.path.join(tmp_dir, "annotations.xml")
            self.assertTrue(xml)
            root = ET.parse(xml).getroot()
            tasks = root.findall("meta/project/tasks/task/name")
            self.assertEqual(len(tasks), expected_result)

    def test_api_v2_projects_remove_task_export(self):
        project = self.project
        pid = project.id
        user = self.admin

        self._check_tasks_count(project, 4)
        self._check_xml(pid, user, 4)

        tasks_id = [task.id for task in project.tasks.all()]
        response = self._run_api_v2_tasks_id_delete(tasks_id[0], self.admin)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)

        self._check_tasks_count(project, 3)
        self._check_xml(pid, user, 3)


class ProjectImportExportAPITestCase(ExportApiTestBase, ImportApiTestBase):
    def setUp(self) -> None:
        super().setUp()
        self.tasks = []
        self.projects = []

    @classmethod
    def setUpTestData(cls) -> None:
        create_db_users(cls)

        cls.media_data = [
            {
                **{
                    f"client_files[{i}]": generate_random_image_file(f"test_{i}.jpg")[1]
                    for i in range(10)
                },
                "image_quality": 75,
            },
            {
                **{
                    f"client_files[{i}]": generate_random_image_file(f"test_{i}.jpg")[1]
                    for i in range(10)
                },
                "image_quality": 75,
            },
        ]

    def _create_tasks(self):
        self.tasks = []

        def _create_task(task_data, media_data):
            response = self.client.post("/api/tasks", data=task_data, format="json")
            self.assertEqual(response.status_code, status.HTTP_201_CREATED)
            tid = response.data["id"]

            for media in media_data.values():
                if isinstance(media, io.BytesIO):
                    media.seek(0)
            response = self.client.post(f"/api/tasks/{tid}/data", data=media_data)
            self.assertEqual(response.status_code, status.HTTP_202_ACCEPTED)
            rq_id = response.json()["rq_id"]

            response = self.client.get(f"/api/requests/{rq_id}")
            self.assertEqual(response.status_code, status.HTTP_200_OK)
            response_json = response.json()
            rqjob_status, msg = response_json["status"], response_json["message"]
            self.assertEqual(rqjob_status, "finished", f"Message: {msg}")

            response = self.client.get(f"/api/tasks/{tid}")
            data_id = response.data["data"]
            self.tasks.append(
                {
                    "id": tid,
                    "data_id": data_id,
                }
            )

        task_data = [
            {
                "name": "my task #1",
                "owner_id": self.owner.id,
                "overlap": 0,
                "segment_size": 100,
                "project_id": self.projects[0]["id"],
            },
            {
                "name": "my task #2",
                "owner_id": self.owner.id,
                "overlap": 1,
                "segment_size": 3,
                "project_id": self.projects[0]["id"],
            },
        ]

        with ForceLogin(self.owner, self.client):
            for data, media in zip(task_data, self.media_data):
                _create_task(data, media)

    def _create_projects(self):
        self.projects = []

        def _create_project(project_data):
            response = self.client.post("/api/projects", data=project_data, format="json")
            self.assertEqual(response.status_code, status.HTTP_201_CREATED)
            self.projects.append(response.data)

        project_data = [
            {
                "name": "Project for export",
                "owner_id": self.owner.id,
                "labels": [
                    {
                        "name": "car",
                        "color": "#ff00ff",
                        "attributes": [
                            {
                                "name": "bool_attribute",
                                "mutable": True,
                                "input_type": AttributeType.CHECKBOX,
                                "default_value": "true",
                                "values": [],
                            }
                        ],
                    },
                    {
                        "name": "person",
                    },
                ],
            },
            {
                "name": "Project for import",
                "owner_id": self.owner.id,
            },
        ]

        with ForceLogin(self.owner, self.client):
            for data in project_data:
                _create_project(data)

    def test_api_v2_projects_id_export_import(self):
        self._create_projects()
        self._create_tasks()
        pid_export, pid_import = self.projects[0]["id"], self.projects[1]["id"]

        export_params = {"format": "CVAT for images 1.1"}

        response = self._export_project_dataset(self.owner, pid_export, query_params=export_params)

        self.assertTrue(response.streaming)
        tmp_file = tempfile.NamedTemporaryFile(suffix=".zip")
        tmp_file.write(b"".join(response.streaming_content))
        tmp_file.seek(0)

        self._import_project_dataset(
            self.owner, pid_import, tmp_file, query_params={"format": "CVAT 1.1"}
        )

    def tearDown(self):
        for task in self.tasks:
            shutil.rmtree(os.path.join(settings.TASKS_ROOT, str(task["id"])))
            shutil.rmtree(os.path.join(settings.MEDIA_DATA_ROOT, str(task["data_id"])))
        for project in self.projects:
            shutil.rmtree(os.path.join(settings.PROJECTS_ROOT, str(project["id"])))
        return super().tearDown()


class TaskListAPITestCase(ApiTestBase):
    @classmethod
    def setUpTestData(cls):
        create_db_users(cls)
        cls.tasks = create_dummy_db_tasks(cls)

    def _run_api_v2_tasks(self, user):
        with ForceLogin(user, self.client):
            response = self.client.get("/api/tasks")

        return response

    def test_api_v2_tasks_admin(self):
        response = self._run_api_v2_tasks(self.admin)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertListEqual(
            sorted([task.name for task in self.tasks]),
            sorted([res["name"] for res in response.data["results"]]),
        )

    def test_api_v2_tasks_user(self):
        response = self._run_api_v2_tasks(self.user)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertListEqual(
            sorted([task.name for task in self.tasks if self.user in [task.owner, task.assignee]]),
            sorted([res["name"] for res in response.data["results"]]),
        )

    def test_api_v2_tasks_somebody(self):
        response = self._run_api_v2_tasks(self.somebody)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertListEqual([], [res["name"] for res in response.data["results"]])

    def test_api_v2_tasks_no_auth(self):
        response = self._run_api_v2_tasks(None)
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)


class TaskGetAPITestCase(ApiTestBase):
    @classmethod
    def setUpTestData(cls):
        create_db_users(cls)
        cls.tasks = create_dummy_db_tasks(cls)

    def _run_api_v2_tasks_id(self, tid, user):
        with ForceLogin(user, self.client):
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

        return response

    def _check_response(self, response, db_task):
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["name"], db_task.name)
        self.assertEqual(response.data["size"], db_task.data.size)
        self.assertEqual(response.data["mode"], db_task.mode)
        owner = db_task.owner.id if db_task.owner else None
        response_owner = response.data["owner"]["id"] if response.data["owner"] else None
        self.assertEqual(response_owner, owner)
        assignee = db_task.assignee.id if db_task.assignee else None
        response_assignee = response.data["assignee"]["id"] if response.data["assignee"] else None
        self.assertEqual(response_assignee, assignee)
        self.assertEqual(response.data["overlap"], db_task.overlap)
        self.assertEqual(response.data["segment_size"], db_task.segment_size)
        if db_task.data.size:
            self.assertEqual(response.data["image_quality"], db_task.data.image_quality)
        self.assertEqual(response.data["status"], db_task.status)
        self.assertListEqual(
            [label.name for label in db_task.label_set.all()],
            [label["name"] for label in response.data["labels"]],
        )

    def _check_api_v2_tasks_id(self, user):
        for db_task in self.tasks:
            response = self._run_api_v2_tasks_id(db_task.id, user)
            if user is None:
                self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
            elif user == db_task.owner or user.is_superuser:
                self._check_response(response, db_task)
            else:
                self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_api_v2_tasks_id_admin(self):
        self._check_api_v2_tasks_id(self.admin)

    def test_api_v2_tasks_id_user(self):
        self._check_api_v2_tasks_id(self.user)

    def test_api_v2_tasks_id_somebody(self):
        self._check_api_v2_tasks_id(self.somebody)

    def test_api_v2_tasks_id_no_auth(self):
        self._check_api_v2_tasks_id(None)


class TaskDeleteAPITestCase(ApiTestBase):
    @classmethod
    def setUpTestData(cls):
        create_db_users(cls)
        cls.tasks = create_dummy_db_tasks(cls)

    def _run_api_v2_tasks_id(self, tid, user):
        with ForceLogin(user, self.client):
            response = self.client.delete(f"/api/tasks/{tid}", format="json")

        return response

    def _check_api_v2_tasks_id(self, user):
        for db_task in self.tasks:
            response = self._run_api_v2_tasks_id(db_task.id, user)
            if user is None:
                self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
            elif user == db_task.owner or user.is_superuser:
                self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
            else:
                self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_api_v2_tasks_id_admin(self):
        self._check_api_v2_tasks_id(self.admin)

    def test_api_v2_tasks_id_user(self):
        self._check_api_v2_tasks_id(self.user)

    def test_api_v2_tasks_id_somebody(self):
        self._check_api_v2_tasks_id(self.somebody)

    def test_api_v2_tasks_id_no_auth(self):
        self._check_api_v2_tasks_id(None)

    def test_api_v2_tasks_delete_task_data_after_delete_task(self):
        for task in self.tasks:
            task_dir = task.get_dirname()
            self.assertTrue(os.path.exists(task_dir))

        with self.captureOnCommitCallbacks(execute=True):
            self._check_api_v2_tasks_id(self.admin)

        for task in self.tasks:
            task_dir = task.get_dirname()
            self.assertFalse(os.path.exists(task_dir))


class TaskUpdateAPITestCase(ApiTestBase):
    @classmethod
    def setUpTestData(cls):
        create_db_users(cls)
        cls.tasks = create_dummy_db_tasks(cls)

    def _run_api_v2_tasks_id(self, tid, user, data):
        with ForceLogin(user, self.client):
            response = self.client.put(f"/api/tasks/{tid}", data=data, format="json")

        return response

    def _check_api_v2_tasks_id(self, user, data):
        for db_task in self.tasks:
            response = self._run_api_v2_tasks_id(db_task.id, user, data)
            if user is None:
                self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
            else:
                self.assertEqual(response.status_code, status.HTTP_405_METHOD_NOT_ALLOWED)

    def test_api_v2_tasks_id_admin(self):
        data = {"name": "new name for the task"}
        self._check_api_v2_tasks_id(self.admin, data)

    def test_api_v2_tasks_id_user(self):
        data = {"name": "new name for the task"}
        self._check_api_v2_tasks_id(self.user, data)

    def test_api_v2_tasks_id_somebody(self):
        data = {"name": "new name for the task"}
        self._check_api_v2_tasks_id(self.somebody, data)

    def test_api_v2_tasks_id_no_auth(self):
        data = {"name": "new name for the task"}
        self._check_api_v2_tasks_id(None, data)


class TaskPartialUpdateAPITestCase(ApiTestBase):
    @classmethod
    def setUpTestData(cls):
        create_db_users(cls)
        cls.tasks = create_dummy_db_tasks(cls)

    def _check_response(self, response, db_task, data):
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        name = data.get("name", db_task.name)
        self.assertEqual(response.data["name"], name)
        self.assertEqual(response.data["size"], db_task.data.size)
        mode = data.get("mode", db_task.mode)
        self.assertEqual(response.data["mode"], mode)
        owner = db_task.owner.id if db_task.owner else None
        owner = data.get("owner_id", owner)
        response_owner = response.data["owner"]["id"] if response.data["owner"] else None
        self.assertEqual(response_owner, owner)
        assignee = db_task.assignee.id if db_task.assignee else None
        assignee = data.get("assignee_id", assignee)
        response_assignee = response.data["assignee"]["id"] if response.data["assignee"] else None
        self.assertEqual(response_assignee, assignee)
        self.assertEqual(response.data["overlap"], db_task.overlap)
        self.assertEqual(response.data["segment_size"], db_task.segment_size)
        image_quality = data.get("image_quality", db_task.data.image_quality)
        self.assertEqual(response.data["image_quality"], image_quality)
        self.assertEqual(response.data["status"], db_task.status)
        if data.get("labels"):
            self.assertListEqual(
                [label["name"] for label in data.get("labels")],
                [label["name"] for label in response.data["labels"]],
            )
        else:
            self.assertListEqual(
                [label.name for label in db_task.label_set.all()],
                [label["name"] for label in response.data["labels"]],
            )

    def _run_api_v2_tasks_id(self, tid, user, data):
        with ForceLogin(user, self.client):
            response = self.client.patch(f"/api/tasks/{tid}", data=data, format="json")

            if 200 <= response.status_code < 400:
                labels_response = list(
                    get_paginated_collection(
                        lambda page: self.client.get(
                            "/api/labels", query_params={"task_id": tid, "page": page}
                        )
                    )
                )
                response.data["labels"] = labels_response

        return response

    def _check_api_v2_tasks_id(self, user, data):
        for db_task in self.tasks:
            response = self._run_api_v2_tasks_id(db_task.id, user, data)
            if user is None:
                self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
            elif user == db_task.owner or user == db_task.assignee or user.is_superuser:
                self._check_response(response, db_task, data)
            else:
                self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_api_v2_tasks_id_admin(self):
        data = {
            "name": "new name for the task",
            "owner_id": self.owner.id,
            "labels": [
                {
                    "name": "non-vehicle",
                    "attributes": [
                        {
                            "name": "my_attribute",
                            "mutable": True,
                            "input_type": AttributeType.CHECKBOX,
                            "default_value": "true",
                        }
                    ],
                }
            ],
        }
        self._check_api_v2_tasks_id(self.admin, data)

    def test_api_v2_tasks_id_user(self):
        data = {
            "name": "new name for the task",
            "owner_id": self.user.id,
            "labels": [
                {
                    "name": "car",
                    "attributes": [
                        {
                            "name": "color",
                            "mutable": False,
                            "input_type": AttributeType.SELECT,
                            "default_value": "white",
                            "values": ["white", "yellow", "green", "red"],
                        }
                    ],
                }
            ],
        }
        self._check_api_v2_tasks_id(self.user, data)

    def test_api_v2_tasks_id_admin_partial(self):
        data = {
            "name": "new name for the task #2",
        }
        self._check_api_v2_tasks_id(self.admin, data)

        data = {"name": "new name for the task", "owner_id": self.owner.id}
        self._check_api_v2_tasks_id(self.admin, data)
        # Now owner is updated, but self.db_tasks are obsolete
        # We can't do any tests without owner in data below

    def test_api_v2_tasks_id_user_partial(self):
        data = {
            "labels": [
                {
                    "name": "car",
                    "attributes": [
                        {
                            "name": "color",
                            "mutable": False,
                            "input_type": AttributeType.SELECT,
                            "default_value": "white",
                            "values": ["white", "yellow", "green", "red"],
                        }
                    ],
                }
            ]
        }
        self._check_api_v2_tasks_id(self.user, data)

        data = {"owner_id": self.user.id, "assignee_id": self.user.id}
        self._check_api_v2_tasks_id(self.user, data)

    def test_api_v2_tasks_id_somebody(self):
        data = {"name": "my task #3"}
        self._check_api_v2_tasks_id(self.somebody, data)

    def test_api_v2_tasks_id_no_auth(self):
        data = {
            "name": "new name for the task",
            "labels": [
                {
                    "name": "test",
                }
            ],
        }
        self._check_api_v2_tasks_id(None, data)

    def test_api_v2_tasks_id_unknown_field(self):
        data = {"foo": "bar"}
        response = self._run_api_v2_tasks_id(self.tasks[0].id, self.admin, data)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN, response)


class TaskDataMetaPartialUpdateAPITestCase(ApiTestBase):
    @classmethod
    def setUpTestData(cls):
        create_db_users(cls)
        cls.tasks = create_dummy_db_tasks(cls)

    def _run_api_v1_task_data_meta_id(self, tid, user, data):
        with ForceLogin(user, self.client):
            response = self.client.patch(f"/api/tasks/{tid}/data/meta", data=data, format="json")

        return response

    def _check_response(self, response, db_data, data):
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        deleted_frames = data.get("deleted_frames", db_data.deleted_frames)
        self.assertEqual(response.data["deleted_frames"], deleted_frames)

    def _check_api_v1_task_data_id(self, user, data):
        for db_task in self.tasks:
            response = self._run_api_v1_task_data_meta_id(db_task.id, user, data)
            if user is None:
                self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
            elif user == db_task.owner or user == db_task.assignee or user.is_superuser:
                self._check_response(response, db_task.data, data)
            else:
                self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_api_v1_tasks_data_meta(self):
        data = {"deleted_frames": [1, 2, 3]}
        self._check_api_v1_task_data_id(self.user, data)

        data = {"deleted_frames": []}
        self._check_api_v1_task_data_id(self.user, data)

    def test_api_v1_tasks_data_meta_updated_date(self):
        with ForceLogin(self.admin, self.client):
            res = self.client.get(f"/api/tasks/{self.tasks[0].id}")
            data = {"deleted_frames": [1, 2, 3]}
            self.client.patch(f"/api/tasks/{self.tasks[0].id}/data/meta", data=data, format="json")
            res2 = self.client.get(f"/api/tasks/{self.tasks[0].id}")
            self.assertLess(res.data["updated_date"], res2.data["updated_date"])


class TaskUpdateLabelsAPITestCase(UpdateLabelsAPITestCase):
    @classmethod
    def setUpTestData(cls):
        task_data = {
            "name": "Project with labels",
            "bug_tracker": "https://new.bug.tracker",
            "overlap": 0,
            "segment_size": 100,
            "image_quality": 75,
            "size": 100,
            "labels": [
                {
                    "name": "car",
                    "color": "#ff00ff",
                    "attributes": [
                        {
                            "name": "bool_attribute",
                            "mutable": True,
                            "input_type": AttributeType.CHECKBOX,
                            "default_value": "true",
                        },
                        {
                            "name": "second_bool_attribute",
                            "mutable": True,
                            "input_type": AttributeType.CHECKBOX,
                            "default_value": "false",
                        },
                    ],
                },
                {
                    "name": "person",
                },
            ],
        }

        create_db_users(cls)
        db_task = create_db_task(task_data)
        cls.task = db_task

    def _check_api_v2_task(self, data):
        response = self._run_api_v2_task_id(self.task.id, self.admin, data)
        self._check_response(response, self.task, data)

    @staticmethod
    def _attribute_data(attribute, *, name):
        return {
            "id": attribute.id,
            "name": name,
            "mutable": attribute.mutable,
            "input_type": attribute.input_type,
            "default_value": attribute.default_value,
            "values": [],
        }

    def _run_api_v2_task_id(self, tid, user, data):
        with ForceLogin(user, self.client):
            response = self.client.patch(f"/api/tasks/{tid}", data=data, format="json")

            if 200 <= response.status_code < 400:
                labels_response = list(
                    get_paginated_collection(
                        lambda page: self.client.get(
                            "/api/labels", query_params={"task_id": tid, "page": page}
                        )
                    )
                )
                response.data["labels"] = labels_response

        return response

    def test_api_v2_tasks_create_label(self):
        data = {
            "labels": [
                {
                    "name": "new label",
                }
            ],
        }
        self._check_api_v2_task(data)

    def test_api_v2_tasks_edit_label(self):
        data = {
            "labels": [
                {
                    "id": 1,
                    "name": "New name for label",
                    "color": "#fefefe",
                }
            ],
        }
        self._check_api_v2_task(data)

    def test_api_v2_tasks_delete_label(self):
        data = {"labels": [{"id": 2, "name": "Label for deletion", "deleted": True}]}
        self._check_api_v2_task(data)

    def test_api_v2_tasks_reject_attribute_name_swap(self):
        label = self.task.label_set.get(name="car")
        other_label = self.task.label_set.get(name="person")
        first_attribute = label.attributespec_set.get(name="bool_attribute")
        second_attribute = label.attributespec_set.get(name="second_bool_attribute")

        data = {
            "labels": [
                {
                    "id": other_label.id,
                    "name": "updated person",
                },
                {
                    "id": label.id,
                    "name": label.name,
                    "attributes": [
                        self._attribute_data(first_attribute, name=second_attribute.name),
                        self._attribute_data(second_attribute, name=first_attribute.name),
                    ],
                },
            ],
        }

        response = self._run_api_v2_task_id(self.task.id, self.admin, data)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("Cannot swap attribute names", str(response.data))
        self.assertIn("bool_attribute", str(response.data))
        self.assertIn("second_bool_attribute", str(response.data))
        self.assertEqual(self.task.label_set.get(id=other_label.id).name, "person")
        self.assertEqual(
            label.attributespec_set.get(id=first_attribute.id).name,
            "bool_attribute",
        )
        self.assertEqual(
            label.attributespec_set.get(id=second_attribute.id).name,
            "second_bool_attribute",
        )

    def test_api_v2_tasks_reject_attribute_name_conflict_with_database(self):
        label = self.task.label_set.get(name="car")
        first_attribute = label.attributespec_set.get(name="bool_attribute")
        second_attribute = label.attributespec_set.get(name="second_bool_attribute")

        data = {
            "labels": [
                {
                    "id": label.id,
                    "name": label.name,
                    "attributes": [
                        self._attribute_data(first_attribute, name=second_attribute.name),
                    ],
                }
            ],
        }

        response = self._run_api_v2_task_id(self.task.id, self.admin, data)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("Attribute names are already used by this label", str(response.data))
        self.assertIn("second_bool_attribute", str(response.data))
        self.assertEqual(
            label.attributespec_set.get(id=first_attribute.id).name,
            "bool_attribute",
        )
        self.assertEqual(
            label.attributespec_set.get(id=second_attribute.id).name,
            "second_bool_attribute",
        )

    def test_api_v2_tasks_allow_attribute_rename_to_deleted_attribute_name(self):
        label = self.task.label_set.get(name="car")
        first_attribute = label.attributespec_set.get(name="bool_attribute")
        second_attribute = label.attributespec_set.get(name="second_bool_attribute")

        data = {
            "labels": [
                {
                    "id": label.id,
                    "name": label.name,
                    "attributes": [
                        {"id": second_attribute.id, "deleted": True},
                        self._attribute_data(first_attribute, name=second_attribute.name),
                    ],
                }
            ],
        }

        response = self._run_api_v2_task_id(self.task.id, self.admin, data)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            label.attributespec_set.get(id=first_attribute.id).name,
            "second_bool_attribute",
        )
        self.assertFalse(label.attributespec_set.filter(id=second_attribute.id).exists())


class TaskMoveAPITestCase(ApiTestBase):
    def setUp(self):
        super().setUp()
        self._run_api_v2_job_id_annotation(
            self.task.segment_set.first().job_set.first().id, self.annotation_data
        )

    @classmethod
    def setUpTestData(cls):
        create_db_users(cls)

        projects = []

        project_data = {
            "name": "Project for task move 1",
            "owner": cls.admin,
            "labels": [
                {
                    "name": "car",
                    "attributes": [
                        {
                            "name": "color",
                            "mutable": False,
                            "input_type": AttributeType.SELECT,
                            "default_value": "white",
                            "values": ["white", "yellow", "green", "red"],
                        }
                    ],
                },
                {"name": "person"},
            ],
        }
        db_project = create_db_project(project_data)
        projects.append(db_project)

        project_data = {
            "name": "Project for task move 2",
            "owner": cls.admin,
            "labels": [
                {
                    "name": "car",
                    "attributes": [
                        {
                            "name": "color",
                            "mutable": False,
                            "input_type": AttributeType.SELECT,
                            "default_value": "white",
                            "values": ["white", "yellow", "green", "red"],
                        }
                    ],
                },
                {"name": "test"},
                {"name": "other.label"},
            ],
        }

        db_project = create_db_project(project_data)
        projects.append(db_project)

        cls.projects = projects

        task_data = {
            "name": "Task for moving",
            "owner": cls.admin,
            "overlap": 0,
            "segment_size": 100,
            "image_quality": 75,
            "size": 100,
            "project": None,
            "labels": [
                {
                    "name": "car",
                    "attributes": [
                        {
                            "name": "color",
                            "mutable": False,
                            "input_type": AttributeType.SELECT,
                            "default_value": "white",
                            "values": ["white", "yellow", "green", "red"],
                        }
                    ],
                }
            ],
        }
        db_task = create_db_task(task_data)
        cls.task = db_task

        cls.annotation_data = {
            "version": 1,
            "tags": [
                {
                    "frame": 0,
                    "label_id": cls.task.label_set.first().id,
                    "group": 0,
                    "source": "manual",
                    "attributes": [],
                }
            ],
            "shapes": [
                {
                    "frame": 0,
                    "label_id": cls.task.label_set.first().id,
                    "group": 0,
                    "source": "manual",
                    "score": 1.0,
                    "attributes": [
                        {
                            "spec_id": cls.task.label_set.first().attributespec_set.first().id,
                            "value": cls.task.label_set.first()
                            .attributespec_set.first()
                            .values.split("'")[1],
                        }
                    ],
                    "points": [1.0, 2.1, 100, 300.222],
                    "type": "rectangle",
                    "occluded": False,
                }
            ],
            "tracks": [
                {
                    "frame": 0,
                    "label_id": cls.task.label_set.first().id,
                    "group": 0,
                    "source": "manual",
                    "attributes": [
                        {
                            "spec_id": cls.task.label_set.first().attributespec_set.first().id,
                            "value": cls.task.label_set.first()
                            .attributespec_set.first()
                            .values.split("'")[1],
                        }
                    ],
                    "shapes": [
                        {
                            "frame": 0,
                            "attributes": [],
                            "points": [1.0, 2.1, 100, 300.222],
                            "type": "rectangle",
                            "occluded": False,
                            "outside": False,
                        },
                        {
                            "frame": 2,
                            "attributes": [],
                            "points": [2.0, 2.1, 100, 300.222],
                            "type": "rectangle",
                            "occluded": True,
                            "outside": True,
                        },
                    ],
                }
            ],
        }

    def _run_api_v2_tasks_id(self, tid, data):
        with ForceLogin(self.admin, self.client):
            response = self.client.patch(f"/api/tasks/{tid}", data=data, format="json")

        return response

    def _run_api_v2_job_id_annotation(self, jid, data):
        with ForceLogin(self.admin, self.client):
            response = self.client.patch(
                f"/api/jobs/{jid}/annotations?action=create", data=data, format="json"
            )

        return response

    def _check_response(self, response, data):
        self.assertEqual(response.data["project_id"], data["project_id"])

    def _check_api_v2_tasks(self, tid, data, expected_status=status.HTTP_200_OK):
        response = self._run_api_v2_tasks_id(tid, data)
        self.assertEqual(response.status_code, expected_status)
        if expected_status == status.HTTP_200_OK:
            self._check_response(response, data)

    def test_move_task_bad_request(self):
        # Try to move task without proper label mapping
        data = {
            "project_id": self.projects[0].id,
            "labels": [{"id": self.task.label_set.first().id, "name": "some.other.label"}],
        }
        self._check_api_v2_tasks(self.task.id, data, status.HTTP_400_BAD_REQUEST)

    def test_move_task(self):
        # Try to move single task to the project
        data = {"project_id": self.projects[0].id}
        self._check_api_v2_tasks(self.task.id, data)

        # Try to move task from project to the other project
        data = {
            "project_id": self.projects[1].id,
            "labels": [{"id": self.projects[0].label_set.all()[1].id, "name": "test"}],
        }
        self._check_api_v2_tasks(self.task.id, data)


class TaskCreateAPITestCase(ApiTestBase):
    def setUp(self):
        super().setUp()
        project = {
            "name": "Project for task creation",
            "owner": self.user,
        }
        self.project = Project.objects.create(**project)
        label = {"name": "car", "project": self.project}
        Label.objects.create(**label)

    @classmethod
    def setUpTestData(cls):
        create_db_users(cls)

    def _run_api_v2_tasks(self, user, data):
        with ForceLogin(user, self.client):
            response = self.client.post("/api/tasks", data=data, format="json")

            if 200 <= response.status_code < 400:
                labels_response = list(
                    get_paginated_collection(
                        lambda page: self.client.get(
                            "/api/labels",
                            query_params={"task_id": response.data["id"], "page": page},
                        )
                    )
                )
                response.data["labels"] = labels_response

        return response

    def _check_response(self, response, user, data):
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["name"], data["name"])
        self.assertEqual(response.data["mode"], "")
        self.assertEqual(response.data["project_id"], data.get("project_id", None))
        self.assertEqual(response.data["owner"]["id"], data.get("owner_id", user.id))
        assignee = response.data["assignee"]["id"] if response.data["assignee"] else None
        self.assertEqual(assignee, data.get("assignee_id", None))
        self.assertEqual(response.data["bug_tracker"], data.get("bug_tracker", ""))
        self.assertEqual(response.data["overlap"], data.get("overlap", None))
        self.assertEqual(response.data["segment_size"], data.get("segment_size", 0))
        self.assertEqual(response.data["status"], StatusChoice.ANNOTATION)
        self.assertListEqual(
            [label["name"] for label in data.get("labels")],
            [label["name"] for label in response.data["labels"]],
        )

    def _check_api_v2_tasks(self, user, data):
        response = self._run_api_v2_tasks(user, data)
        if user is None:
            self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        else:
            self._check_response(response, user, data)

    def test_api_v2_tasks_admin(self):
        data = {
            "name": "new name for the task",
            "labels": [
                {
                    "name": "non-vehicle",
                    "attributes": [
                        {
                            "name": "my_attribute",
                            "mutable": True,
                            "input_type": AttributeType.CHECKBOX,
                            "default_value": "true",
                            "values": [],
                        }
                    ],
                }
            ],
        }
        self._check_api_v2_tasks(self.admin, data)

    def test_api_v2_tasks_user(self):
        data = {
            "name": "new name for the task",
            "owner_id": self.user.id,
            "labels": [
                {
                    "name": "car",
                    "attributes": [
                        {
                            "name": "color",
                            "mutable": False,
                            "input_type": AttributeType.SELECT,
                            "default_value": "white",
                            "values": ["white", "yellow", "green", "red"],
                        }
                    ],
                }
            ],
        }
        self._check_api_v2_tasks(self.user, data)

    def test_api_vi_tasks_user_project(self):
        data = {
            "name": "new name for the task",
            "project_id": self.project.id,
        }
        response = self._run_api_v2_tasks(self.user, data)
        data["labels"] = [{"name": "car"}]
        self._check_response(response, self.user, data)

    def test_api_v2_tasks_somebody(self):
        data = {
            "name": "new name for the task",
            "labels": [
                {
                    "name": "test",
                }
            ],
        }
        self._check_api_v2_tasks(self.somebody, data)

    def test_api_v2_tasks_no_auth(self):
        data = {
            "name": "new name for the task",
            "labels": [
                {
                    "name": "test",
                }
            ],
        }
        self._check_api_v2_tasks(None, data)


class TaskImportExportAPITestCase(ExportApiTestBase, ImportApiTestBase):
    def setUp(self):
        super().setUp()
        self.tasks = []

    @classmethod
    def setUpTestData(cls):
        create_db_users(cls)
        share_root: Path = settings.SHARE_ROOT

        cls.media_data = []

        image_count = 10
        imagename_pattern = "test_{}.jpg"
        for i in range(image_count):
            filename = imagename_pattern.format(i)
            path = os.path.join(settings.SHARE_ROOT, filename)
            _, data = generate_random_image_file(filename)
            with open(path, "wb") as image:
                image.write(data.read())

        data = {
            "image_quality": 75,
            "copy_data": True,
            "start_frame": 2,
            "stop_frame": 9,
            "frame_filter": "step=2",
            **{f"server_files[{i}]": imagename_pattern.format(i) for i in range(image_count)},
        }
        use_cache_data = {
            **data,
            "use_cache": True,
        }
        cls.media_data.append(data)

        data["sorting_method"] = SortingMethod.NATURAL
        cls.media_data.append(data)
        cls.media_data.append(use_cache_data)

        use_cache_data["sorting_method"] = SortingMethod.NATURAL
        cls.media_data.append(use_cache_data)

        use_cache_data["sorting_method"] = SortingMethod.RANDOM
        cls.media_data.append(use_cache_data)

        filename = "test_video_1.mp4"
        path = os.path.join(settings.SHARE_ROOT, filename)
        _, data = generate_video_file(filename, width=1280, height=720)
        with open(path, "wb") as video:
            video.write(data.read())
        cls.media_data.append(
            {
                "image_quality": 75,
                "copy_data": True,
                "start_frame": 2,
                "stop_frame": 24,
                "frame_filter": "step=2",
                "server_files[0]": filename,
            }
        )

        filename = os.path.join("test_archive_1.zip")
        path = os.path.join(settings.SHARE_ROOT, filename)
        _, data = generate_zip_archive_file(filename, count=5)
        with open(path, "wb") as zip_archive:
            zip_archive.write(data.read())
        cls.media_data.append(
            {
                "image_quality": 75,
                "server_files[0]": filename,
            }
        )

        filename = "test_pointcloud_pcd.zip"
        path = os.path.join(settings.SHARE_ROOT, filename)
        shutil.copyfile(ASSETS_DIR / filename, path)
        cls.media_data.append(
            {
                "image_quality": 75,
                "server_files[0]": filename,
            }
        )

        filename = "test_velodyne_points.zip"
        path = settings.SHARE_ROOT / filename
        shutil.copyfile(ASSETS_DIR / filename, path)
        cls.media_data.append(
            {
                "image_quality": 75,
                "server_files[0]": filename,
            }
        )

        for sorting, _ in SortingMethod.choices():
            cls.media_data.append(
                {
                    "image_quality": 75,
                    "server_files[0]": filename,
                    "use_cache": True,
                    "sorting_method": sorting,
                }
            )

            if sorting == SortingMethod.PREDEFINED:
                # Manifest is required for predefined sorting with an archive
                manifest_path = path.with_suffix(".jsonl")
                with (
                    tempfile.TemporaryDirectory() as temp_dir,
                    zipfile.ZipFile(path, "r") as zip_file,
                ):
                    zip_file.extractall(temp_dir)

                    generate_manifest_file(
                        ManifestDataType.point_clouds,
                        manifest_path,
                        list(Path(temp_dir).glob("**/*.*")),
                        sorting_method=SortingMethod.PREDEFINED,
                        root_dir=temp_dir,
                    )

                cls.media_data[-1]["server_files[1]"] = manifest_path.name

        filename = os.path.join("videos", "test_video_1.mp4")
        path = share_root / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        _, data = generate_video_file(filename, width=1280, height=720)
        path.write_bytes(data.read())

        generate_manifest_file(
            data_type=ManifestDataType.video,
            manifest_path=share_root / "videos" / "manifest.jsonl",
            sources=[path],
        )

        cls.media_data.append(
            {
                "image_quality": 70,
                "copy_data": True,
                "server_files[0]": filename,
                "server_files[1]": os.path.join("videos", "manifest.jsonl"),
                "use_cache": True,
            }
        )

        generate_manifest_file(
            data_type=ManifestDataType.images,
            manifest_path=share_root / "manifest.jsonl",
            sources=[share_root / imagename_pattern.format(i) for i in range(1, 8)],
            root_dir=share_root,
        )
        cls.media_data.append(
            {
                "image_quality": 70,
                "copy_data": True,
                "use_cache": True,
                "frame_filter": "step=2",
                "server_files[0]": "manifest.jsonl",
                **{f"server_files[{i}]": imagename_pattern.format(i) for i in range(1, 8)},
            }
        )

        data = {
            "client_files[0]": generate_random_image_file("test_1.jpg")[1],
            "client_files[1]": generate_random_image_file("test_2.jpg")[1],
            "client_files[2]": generate_random_image_file("test_10.jpg")[1],
            "client_files[3]": generate_random_image_file("test_3.jpg")[1],
            "image_quality": 75,
        }
        use_cache_data = {
            **data,
            "use_cache": True,
        }
        cls.media_data.extend(
            [
                # image list local
                # sorted data
                # natural: test_1.jpg, test_2.jpg, test_3.jpg, test_10.jpg
                {
                    **use_cache_data,
                    "sorting_method": SortingMethod.NATURAL,
                },
                {
                    **data,
                    "sorting_method": SortingMethod.NATURAL,
                },
                # random
                {
                    **use_cache_data,
                    "sorting_method": SortingMethod.RANDOM,
                },
                # predefined: test_1.jpg, test_2.jpg, test_10.jpg, test_3.jpg
                {
                    **use_cache_data,
                    "sorting_method": SortingMethod.PREDEFINED,
                },
                # lexicographical: test_1.jpg, test_10.jpg, test_2.jpg, test_3.jpg
                {
                    **use_cache_data,
                    "sorting_method": SortingMethod.LEXICOGRAPHICAL,
                },
                {
                    **data,
                    "sorting_method": SortingMethod.LEXICOGRAPHICAL,
                },
                # video local
                {
                    "client_files[0]": generate_video_file("test_video.mp4")[1],
                    "image_quality": 75,
                },
                # zip archive local
                {
                    "client_files[0]": generate_zip_archive_file("test_archive_1.zip", 10)[1],
                    "image_quality": 50,
                },
                # pdf local
                {
                    "client_files[0]": generate_pdf_file("test_pdf_1.pdf", 7)[1],
                    "image_quality": 54,
                },
            ]
        )

    def tearDown(self):
        for task in self.tasks:
            shutil.rmtree(os.path.join(settings.TASKS_ROOT, str(task["id"])))
            shutil.rmtree(os.path.join(settings.MEDIA_DATA_ROOT, str(task["data_id"])))

        return super().tearDown()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        path = os.path.join(settings.SHARE_ROOT, "test_1.jpg")
        os.remove(path)

        path = os.path.join(settings.SHARE_ROOT, "test_2.jpg")
        os.remove(path)

        path = os.path.join(settings.SHARE_ROOT, "test_3.jpg")
        os.remove(path)

        path = os.path.join(settings.SHARE_ROOT, "test_video_1.mp4")
        os.remove(path)

        path = os.path.join(settings.SHARE_ROOT, "videos", "test_video_1.mp4")
        os.remove(path)

        path = os.path.join(settings.SHARE_ROOT, "videos", "manifest.jsonl")
        os.remove(path)
        os.rmdir(os.path.dirname(path))

        path = os.path.join(settings.SHARE_ROOT, "test_pointcloud_pcd.zip")
        os.remove(path)

        path = os.path.join(settings.SHARE_ROOT, "test_velodyne_points.zip")
        os.remove(path)

        path = os.path.join(settings.SHARE_ROOT, "manifest.jsonl")
        os.remove(path)

    def _create_tasks(self):
        self.tasks = []

        def _create_task(task_data, media_data):
            response = self.client.post("/api/tasks", data=task_data, format="json")
            self.assertEqual(response.status_code, status.HTTP_201_CREATED)
            tid = response.data["id"]

            for media in media_data.values():
                if isinstance(media, io.BytesIO):
                    media.seek(0)
            response = self.client.post(f"/api/tasks/{tid}/data", data=media_data)
            self.assertEqual(response.status_code, status.HTTP_202_ACCEPTED)
            rq_id = response.json()["rq_id"]

            response = self.client.get(f"/api/requests/{rq_id}")
            self.assertEqual(response.status_code, status.HTTP_200_OK)
            response_json = response.json()
            rqjob_status, msg = response_json["status"], response_json["message"]
            self.assertEqual(rqjob_status, "finished", f"Message: {msg}")

            response = self.client.get(f"/api/tasks/{tid}")
            data_id = response.data["data"]
            self.tasks.append(
                {
                    "id": tid,
                    "data_id": data_id,
                }
            )

        task_data = [
            {
                "name": "my task #1",
                "owner_id": self.owner.id,
                "assignee_id": self.owner.id,
                "overlap": 0,
                "segment_size": 100,
                "labels": [
                    {
                        "name": "car",
                        "color": "#ff00ff",
                        "attributes": [
                            {
                                "name": "bool_attribute",
                                "mutable": True,
                                "input_type": AttributeType.CHECKBOX,
                                "default_value": "true",
                                "values": [],
                            }
                        ],
                    },
                    {
                        "name": "person",
                    },
                ],
            },
            {
                "name": "my task #2",
                "owner_id": self.owner.id,
                "assignee_id": self.owner.id,
                "overlap": 1,
                "segment_size": 3,
                "labels": [
                    {
                        "name": "car",
                        "color": "#ff00ff",
                        "attributes": [
                            {
                                "name": "bool_attribute",
                                "mutable": True,
                                "input_type": AttributeType.CHECKBOX,
                                "default_value": "true",
                                "values": [],
                            }
                        ],
                    },
                    {
                        "name": "person",
                    },
                ],
            },
        ]

        with ForceLogin(self.owner, self.client):
            for data in task_data:
                for media in self.media_data:
                    _create_task(data, media)

    def _run_api_v2_tasks_id(self, tid, user):
        with ForceLogin(user, self.client):
            response = self.client.get(f"/api/tasks/{tid}", format="json")

        return response.data

    @staticmethod
    def _get_related_image_calibrations(task_id):
        task_data = Task.objects.get(pk=task_id).require_data()

        return {
            related_file.path: (
                list(related_file.intrinsic_matrix),
                list(related_file.extrinsic_matrix),
            )
            for related_file in RelatedFile.objects.filter(data=task_data)
            if related_file.intrinsic_matrix and related_file.extrinsic_matrix
        }

    def _run_api_v2_tasks_id_export_import(self, user):
        if user:
            expected_4xx_status_code = (
                None if (user == self.owner or user.is_superuser) else status.HTTP_403_FORBIDDEN
            )
        else:
            expected_4xx_status_code = status.HTTP_401_UNAUTHORIZED

        self._create_tasks()
        for task in self.tasks:
            tid = task["id"]
            response = self._export_task_backup(
                user, tid, expected_4xx_status_code=expected_4xx_status_code
            )

            if (
                user
                and user is not self.somebody
                and user is not self.user
                and user is not self.annotator
            ):
                self.assertTrue(response.streaming)
                content = io.BytesIO(b"".join(response.streaming_content))
                content.seek(0)
                content.name = "file.zip"

                created_task_id = self._import_task_backup(
                    user, content, expected_4xx_status_code=expected_4xx_status_code
                )

                if (
                    user is not self.somebody
                    and user is not self.user
                    and user is not self.annotator
                ):
                    original_task = self._run_api_v2_tasks_id(tid, user)
                    imported_task = self._run_api_v2_tasks_id(created_task_id, user)
                    compare_objects(
                        self=self,
                        obj1=original_task,
                        obj2=imported_task,
                        ignore_keys=(
                            "id",
                            "url",
                            "owner",
                            "project_id",
                            "assignee",
                            "assignee_updated_date",
                            "created_date",
                            "updated_date",
                            "data",
                            "source_storage",
                            "target_storage",
                            "jobs",
                        ),
                    )

                    original_calibrations = self._get_related_image_calibrations(tid)
                    if original_calibrations:
                        self.assertEqual(
                            self._get_related_image_calibrations(created_task_id),
                            original_calibrations,
                        )
                        expected_job_calibrations = {
                            path: {
                                "intrinsic_matrix": [
                                    intrinsic_matrix[index : index + 3]
                                    for index in range(0, len(intrinsic_matrix), 3)
                                ],
                                "extrinsic_matrix": [
                                    extrinsic_matrix[index : index + 4]
                                    for index in range(0, len(extrinsic_matrix), 4)
                                ],
                            }
                            for path, (
                                intrinsic_matrix,
                                extrinsic_matrix,
                            ) in original_calibrations.items()
                        }

                        restored_job = Job.objects.get(segment__task_id=created_task_id)
                        with ForceLogin(user, self.client):
                            response = self.client.get(f"/api/jobs/{restored_job.id}/data/meta")

                        self.assertEqual(response.status_code, status.HTTP_200_OK)
                        self.assertEqual(
                            {
                                related_file_metadata["name"]: {
                                    "intrinsic_matrix": related_file_metadata["intrinsic_matrix"],
                                    "extrinsic_matrix": related_file_metadata["extrinsic_matrix"],
                                }
                                for frame in response.data["frames"]
                                for related_file_metadata in frame.get("related_files_metadata", [])
                                if (
                                    related_file_metadata["type"] == "related_image"
                                    and "intrinsic_matrix" in related_file_metadata
                                    and "extrinsic_matrix" in related_file_metadata
                                )
                            },
                            expected_job_calibrations,
                        )

    def test_api_v2_tasks_id_export_admin(self):
        self._run_api_v2_tasks_id_export_import(self.admin)

    def test_api_v2_tasks_id_export_user(self):
        self._run_api_v2_tasks_id_export_import(self.user)

    def test_api_v2_tasks_id_export_annotator(self):
        self._run_api_v2_tasks_id_export_import(self.annotator)

    def test_api_v2_tasks_id_export_somebody(self):
        self._run_api_v2_tasks_id_export_import(self.somebody)

    def test_api_v2_tasks_id_export_no_auth(self):
        self._run_api_v2_tasks_id_export_import(None)

    def test_can_remove_export_cache_automatically_after_successful_export(self):
        from cvat.apps.dataset_manager.cron import ExportCacheDirectoryCleaner

        self._create_tasks()
        task_id = self.tasks[0]["id"]
        user = self.admin

        TASK_CACHE_TTL = timedelta(hours=1)
        for lightweight_backup in [True, False]:
            with (
                self.subTest(lightweight_backup=lightweight_backup),
                mock.patch("cvat.apps.dataset_manager.views.TASK_CACHE_TTL", new=TASK_CACHE_TTL),
                mock.patch(
                    "cvat.apps.dataset_manager.views.TTL_CONSTS", new={"task": TASK_CACHE_TTL}
                ),
            ):
                self.assertEqual(ExportCacheDirectoryCleaner().cron_cleanup(), 0)

                self._export_task_backup(
                    user,
                    task_id,
                    download_locally=False,
                    query_params={"lightweight": lightweight_backup},
                )

                queue: RQQueue = django_rq.get_queue(settings.CVAT_QUEUES.EXPORT_DATA.value)
                rq_job_ids = queue.finished_job_registry.get_job_ids()
                self.assertEqual(len(rq_job_ids), 1)
                job: RQJob | None = queue.fetch_job(rq_job_ids[0])
                self.assertFalse(job is None)
                file_path = job.return_value()
                self.assertTrue(os.path.isfile(file_path))

                with (
                    mock.patch(
                        "cvat.apps.dataset_manager.views.TASK_CACHE_TTL", new=timedelta(seconds=0)
                    ),
                    mock.patch(
                        "cvat.apps.dataset_manager.views.TTL_CONSTS",
                        new={"task": timedelta(seconds=0)},
                    ),
                ):
                    self.assertEqual(ExportCacheDirectoryCleaner().cron_cleanup(), 1)
                self.assertFalse(os.path.exists(file_path))
                queue.finished_job_registry.remove(rq_job_ids[0], delete_job=True)


def generate_random_image_file(filename):
    gen = random.SystemRandom()
    width = gen.randint(100, 800)
    height = gen.randint(100, 800)
    f = generate_image_file(filename, size=(width, height))
    return (width, height), f


def generate_random_image_files(*filenames):
    images = []
    image_sizes = []
    for image_name in filenames:
        img_size, image = generate_random_image_file(image_name)
        image_sizes.append(img_size)
        images.append(image)

    return image_sizes, images


def generate_zip_archive_file(filename, count):
    image_sizes = []
    zip_buf = BytesIO()
    with zipfile.ZipFile(zip_buf, "w") as zip_chunk:
        for idx in range(count):
            image_name = f"image_{idx:6d}.jpg"
            size, image_buf = generate_random_image_file(image_name)
            image_sizes.append(size)
            zip_chunk.writestr(image_name, image_buf.getvalue())

    zip_buf.name = filename
    zip_buf.seek(0)
    return image_sizes, zip_buf


def generate_pdf_file(filename, page_count=1):
    images = [Image.fromarray(np.ones((50, 100, 3), dtype=np.uint8)) for _ in range(page_count)]
    image_sizes = [img.size for img in images]

    file_buf = BytesIO()
    images[0].save(file_buf, "pdf", save_all=True, resolution=200, append_images=images[1:])

    file_buf.name = filename
    file_buf.seek(0)
    return image_sizes, file_buf


class ManifestDataType(str, Enum):
    video = "video"
    images = "images"
    point_clouds = "point_clouds"


def generate_manifest_file(
    data_type: ManifestDataType,
    manifest_path: Path,
    sources: list[Path],
    *,
    sorting_method=SortingMethod.LEXICOGRAPHICAL,
    root_dir: Path | None = None,
):
    if data_type == "video":
        manifest = VideoManifestManager(manifest_path, create_index=False)
        manifest.link(media_file=sources[0], force=True)
    else:
        assert root_dir

        scenes, related_images, _, _ = find_related_images(sources, root_path=root_dir)

        manifest = ImageManifestManager(manifest_path, create_index=False)
        manifest.link(
            sources=[p for p in sources if p.relative_to(root_dir) in scenes],
            sorting_method=sorting_method,
            use_image_hash=True,
            data_dir=root_dir,
            DIM_3D=data_type == ManifestDataType.point_clouds,
            meta={k: {"related_images": related_images[k]} for k in related_images},
        )

    manifest.create()


def get_manifest_images_list(manifest_path: Path):
    return list(ImageManifestManager(manifest_path, create_index=False).data)


class TaskDataAPITestCase(ApiTestBase):
    _share_image_sizes = {}
    _client_images = {}
    _client_mp4_video = {}
    _client_archive = {}
    _client_pdf = {}
    _client_mxf_video = {}

    class ChunkType(str, Enum):
        IMAGESET = "imageset"
        VIDEO = "video"

        def __str__(self):
            return self.value

    @classmethod
    def setUpTestData(cls):
        create_db_users(cls)

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        share_root: Path = settings.SHARE_ROOT

        cls._share_image_sizes = {}
        cls._share_files = []

        for filename in [
            "test_1.jpg",
            "test_2.jpg",
            "test_3.jpg",
            "test_10.jpg",
            "test_qwe.jpg",
            "subdir2/subdir3/test_zxc.jpg",
            "data/test_3.jpg",
        ]:
            path = os.path.join(settings.SHARE_ROOT, filename)
            img_size, data = generate_random_image_file(filename)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as image:
                image.write(data.read())
            cls._share_image_sizes[filename] = img_size
            cls._share_files.append(filename)

        filename = "test_video_1.mp4"
        path = os.path.join(settings.SHARE_ROOT, filename)
        img_sizes, data = generate_video_file(filename, width=1280, height=720)
        with open(path, "wb") as video:
            video.write(data.read())
        cls._share_image_sizes[filename] = img_sizes
        cls._share_files.append(filename)

        filename = "test_rotated_90_video.mp4"
        with av.open(ASSETS_DIR / "test_rotated_90_video.mp4", "r") as container:
            for frame in container.decode(video=0):
                # pyav ignores rotation record in metadata when decoding frames
                img_sizes = [(frame.height, frame.width)] * container.streams.video[0].frames
                break
        cls._share_image_sizes[filename] = img_sizes

        filename = os.path.join("videos", "test_video_1.mp4")
        path = os.path.join(settings.SHARE_ROOT, filename)
        os.makedirs(os.path.dirname(path))
        img_sizes, data = generate_video_file(filename, width=1280, height=720)
        with open(path, "wb") as video:
            video.write(data.read())
        cls._share_image_sizes[filename] = img_sizes
        cls._share_files.append(filename)

        filename = os.path.join("test_archive_1.zip")
        path = os.path.join(settings.SHARE_ROOT, filename)
        img_sizes, data = generate_zip_archive_file(filename, count=5)
        with open(path, "wb") as zip_archive:
            zip_archive.write(data.read())
        cls._share_image_sizes[filename] = img_sizes
        cls._share_files.append(filename)

        filename = "test_pointcloud_pcd.zip"
        image_sizes = []
        with zipfile.ZipFile(ASSETS_DIR / filename) as zip_file:
            for info in zip_file.namelist():
                if not info.endswith(".pcd"):
                    continue

                pcd_properties = ValidateDimension.get_pcd_properties(zipfile.Path(zip_file, info))

                image_sizes.append((int(pcd_properties["WIDTH"]), int(pcd_properties["HEIGHT"])))

        cls._share_image_sizes[filename] = image_sizes

        pointcloud_share_files = [
            "test_pointcloud_pcd/pointcloud/000001.pcd",
            "test_pointcloud_pcd/related_images/000001_pcd/000001.png",
            "test_pointcloud_pcd/related_images/000001_pcd/000001.png.json",
        ]
        with zipfile.ZipFile(ASSETS_DIR / filename) as zip_file:
            for pointcloud_share_file in pointcloud_share_files:
                zip_file.extract(pointcloud_share_file, share_root)
        cls._share_files.extend(pointcloud_share_files)

        filename = "test_rar.rar"
        source_path = ASSETS_DIR / filename
        path = os.path.join(settings.SHARE_ROOT, filename)
        shutil.copyfile(source_path, path)
        image_sizes = []
        images = cls._extract_rar_archive(source_path)
        for [f, image] in images:
            width, height = image.size
            image_sizes.append((width, height))
        cls._share_image_sizes[filename] = image_sizes
        cls._share_files.append(filename)

        filename = "test_velodyne_points.zip"
        image_sizes = []
        with zipfile.ZipFile(ASSETS_DIR / filename) as zip_file:
            for info in zip_file.namelist():
                if not info.endswith(".bin"):
                    continue

                pcd_bytes = PcdReader.convert_bin_to_pcd_buffer(zipfile.Path(zip_file, info))

                pcd_properties = ValidateDimension.get_pcd_properties(MemOpenable(pcd_bytes))
                image_sizes.append((int(pcd_properties["WIDTH"]), int(pcd_properties["HEIGHT"])))

        cls._share_image_sizes[filename] = image_sizes

        filename = "test_1.pdf"
        path = os.path.join(settings.SHARE_ROOT, filename)
        img_sizes, data = generate_pdf_file(filename, page_count=5)
        with open(path, "wb") as pdf_file:
            pdf_file.write(data.read())
        cls._share_image_sizes[filename] = img_sizes
        cls._share_files.append(filename)

        filename = "videos/manifest.jsonl"
        generate_manifest_file(
            data_type=ManifestDataType.video,
            manifest_path=share_root / filename,
            sources=[share_root / "videos" / "test_video_1.mp4"],
        )
        cls._share_files.append(filename)

        image_files = [
            "test_1.jpg",
            "subdir2/subdir3/test_zxc.jpg",
            "test_qwe.jpg",
            "test_3.jpg",
            "test_10.jpg",
            "data/test_3.jpg",
            "test_2.jpg",
        ]
        for ordered in [True, False]:
            filename = "images_manifest{}.jsonl".format("_sorted" if ordered else "")
            generate_manifest_file(
                data_type=ManifestDataType.images,
                manifest_path=share_root / filename,
                sources=[share_root / fn for fn in image_files],
                sorting_method=(
                    SortingMethod.LEXICOGRAPHICAL if ordered else SortingMethod.PREDEFINED
                ),
                root_dir=share_root,
            )
            cls._share_files.append(filename)

        filename = "test_archive_2.zip"
        with zipfile.ZipFile(os.path.join(settings.SHARE_ROOT, filename), "x") as f:
            for fn in image_files:
                f.write(os.path.join(settings.SHARE_ROOT, fn), fn)
        cls._share_files.append(filename)

        filename = "test_archive_2_sorted.zip"
        with zipfile.ZipFile(os.path.join(settings.SHARE_ROOT, filename), "x") as f:
            for fn in sorted(image_files):
                f.write(os.path.join(settings.SHARE_ROOT, fn), fn)
        cls._share_files.append(filename)

        image_sizes, images = generate_random_image_files("test_1.jpg", "test_2.jpg", "test_3.jpg")
        cls._client_images = {
            "images": images,
            "image_sizes": image_sizes,
        }

        image_sizes, video = generate_video_file(
            filename="test_video_1.mp4", width=1280, height=720
        )
        cls._client_mp4_video = {
            "video": video,
            "image_sizes": image_sizes,
        }

        image_sizes, archive = generate_zip_archive_file("test_archive_2.zip", 7)
        cls._client_archive = {"archive": archive, "image_sizes": image_sizes}

        image_sizes, document = generate_pdf_file("test_pdf_1.pdf", 5)
        cls._client_pdf = {"pdf": document, "image_sizes": image_sizes}

        image_sizes, video = generate_video_file(
            filename="test_video_1.mxf", width=1280, height=720, codec_name="mpeg2video"
        )
        cls._client_mxf_video = {
            "video": video,
            "image_sizes": image_sizes,
        }

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()

        dirs = set()
        for filename in cls._share_files:
            dirs.add(os.path.dirname(filename))
            os.remove(os.path.join(settings.SHARE_ROOT, filename))

        for dirname in sorted(dirs, reverse=True):
            path = os.path.join(settings.SHARE_ROOT, dirname)
            if not os.listdir(path):
                os.rmdir(path)

    def _run_api_v2_tasks_id_data_post(self, tid, user, data, *, headers=None):
        with ForceLogin(user, self.client):
            response = self.client.post(f"/api/tasks/{tid}/data", data=data, headers=headers)

        return response

    def _get_task_creation_status(self, tid, user, *, headers=None):
        with ForceLogin(user, self.client):
            response = self.client.get(f"/api/tasks/{tid}/status", headers=headers)

        return response

    def _create_task(self, user, data):
        with ForceLogin(user, self.client):
            response = self.client.post("/api/tasks", data=data, format="json")
        return response

    def _get_task(self, user, tid):
        with ForceLogin(user, self.client):
            return self.client.get(f"/api/tasks/{tid}")

    def _run_api_v2_task_id_data_get(
        self, tid, user, data_type, data_quality=None, data_number=None
    ):
        query_params = {"type": data_type}
        if data_quality is not None:
            query_params["quality"] = data_quality
        if data_number is not None:
            query_params["number"] = data_number
        with ForceLogin(user, self.client):
            return self.client.get(f"/api/tasks/{tid}/data", query_params=query_params)

    def _get_preview(self, tid, user):
        url = f"/api/tasks/{tid}/preview"
        with ForceLogin(user, self.client):
            return self.client.get(url)

    def _get_compressed_chunk(self, tid, user, number):
        return self._run_api_v2_task_id_data_get(tid, user, "chunk", "compressed", number)

    def _get_original_chunk(self, tid, user, number):
        return self._run_api_v2_task_id_data_get(tid, user, "chunk", "original", number)

    def _get_compressed_frame(self, tid, user, number):
        return self._run_api_v2_task_id_data_get(tid, user, "frame", "compressed", number)

    def _get_original_frame(self, tid, user, number):
        return self._run_api_v2_task_id_data_get(tid, user, "frame", "original", number)

    @staticmethod
    def _extract_zip_archive(archive, dimension=DimensionType.DIM_2D):
        chunk = zipfile.ZipFile(archive, mode="r")
        if dimension == DimensionType.DIM_3D:
            return [
                (f, chunk.read(f))
                for f in sorted(chunk.namelist())
                if f.rsplit(".", maxsplit=1)[-1] == "pcd"
            ]
        return [(f, Image.open(BytesIO(chunk.read(f)))) for f in sorted(chunk.namelist())]

    @staticmethod
    def _extract_rar_archive(archive):
        with tempfile.TemporaryDirectory(dir=settings.TMP_FILES_ROOT) as archive_dir:
            extract_with_patool(archive, archive_dir)

            images = [
                (image, Image.open(os.path.join(archive_dir, image)))
                for image in os.listdir(archive_dir)
            ]
            return images

    @classmethod
    def _extract_zip_chunk(cls, chunk_buffer, dimension=DimensionType.DIM_2D):
        return [f[1] for f in cls._extract_zip_archive(chunk_buffer, dimension=dimension)]

    @staticmethod
    def _extract_video_chunk(chunk_buffer):
        container = av.open(chunk_buffer)
        stream = container.streams.video[0]
        return [f.to_image() for f in container.decode(stream)]

    def _test_api_v2_tasks_id_data_spec(
        self,
        user,
        spec,
        data,
        expected_compressed_type,
        expected_original_type,
        expected_image_sizes,
        expected_storage_method=None,
        expected_uploaded_data_location=StorageChoice.LOCAL,
        dimension=DimensionType.DIM_2D,
        expected_task_creation_status_state="Finished",
        expected_task_creation_status_reason=None,
        *,
        send_data_callback=None,
        get_status_callback=None,
        expected_related_image_calibrations=None,
    ):
        if send_data_callback is None:
            send_data_callback = self._run_api_v2_tasks_id_data_post

        if get_status_callback is None:
            get_status_callback = self._get_task_creation_status

        if expected_storage_method is None:
            if settings.MEDIA_CACHE_ALLOW_STATIC_CACHE:
                expected_storage_method = StorageMethodChoice.FILE_SYSTEM
            else:
                expected_storage_method = StorageMethodChoice.CACHE

        # create task
        response = self._create_task(user, spec)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

        task_id = response.data["id"]

        # post data for the task
        response = send_data_callback(task_id, user, data)
        self.assertEqual(response.status_code, status.HTTP_202_ACCEPTED, response.reason_phrase)

        if get_status_callback:
            max_number_of_attempt = 100
            state = None
            while state not in ("Failed", "Finished"):
                assert max_number_of_attempt, "Too much time to create a task"
                response = get_status_callback(task_id, user)
                state = response.data["state"]
                sleep(0.1)
                max_number_of_attempt -= 1
            self.assertEqual(state, expected_task_creation_status_state)
            if expected_task_creation_status_state == "Failed":
                self.assertIn(expected_task_creation_status_reason, response.data["message"])
                return

        response = self._get_task(user, task_id)

        expected_status_code = status.HTTP_200_OK
        if (
            user == self.user
            and "owner_id" in spec
            and spec["owner_id"] != user.id
            and "assignee_id" in spec
            and spec["assignee_id"] != user.id
        ):
            expected_status_code = status.HTTP_403_FORBIDDEN
        self.assertEqual(response.status_code, expected_status_code)

        if expected_status_code == status.HTTP_200_OK:
            task = response.json()
            self.assertEqual(expected_compressed_type, task["data_compressed_chunk_type"])
            self.assertEqual(expected_original_type, task["data_original_chunk_type"])
            self.assertEqual(len(expected_image_sizes), task["size"])
            db_data = Task.objects.get(pk=task_id).require_data()
            self.assertEqual(expected_storage_method, db_data.storage_method)
            self.assertEqual(expected_uploaded_data_location, db_data.storage)
            if expected_related_image_calibrations is not None:
                related_files = {
                    related_file.path: related_file
                    for related_file in RelatedFile.objects.filter(data=db_data)
                }
                for path, calibration in expected_related_image_calibrations.items():
                    with self.subTest(path=path):
                        related_file = related_files.get(path)
                        self.assertIsNotNone(related_file)
                        self.assertEqual(
                            related_file.intrinsic_matrix,
                            calibration["intrinsic_matrix"],
                        )
                        self.assertEqual(
                            related_file.extrinsic_matrix,
                            calibration["extrinsic_matrix"],
                        )
            # check if used share without copying inside and files doesn`t exist in ../raw/ and exist in share
            if expected_uploaded_data_location is StorageChoice.SHARE:
                filename = next((v for k, v in data.items() if k.startswith("server_files[")), None)
                raw_file_path = os.path.join(db_data.get_upload_dirname(), filename)
                share_file_path = os.path.join(settings.SHARE_ROOT, filename)
                self.assertEqual(False, os.path.exists(raw_file_path))
                self.assertEqual(True, os.path.exists(share_file_path))

        # check preview
        response = self._get_preview(task_id, user)
        self.assertEqual(response.status_code, expected_status_code)
        if expected_status_code == status.HTTP_200_OK:
            if dimension == DimensionType.DIM_2D:
                preview = Image.open(io.BytesIO(response.content))
                self.assertLessEqual(preview.size, expected_image_sizes[0])

        # check compressed chunk
        response = self._get_compressed_chunk(task_id, user, 0)
        self.assertEqual(response.status_code, expected_status_code)
        if expected_status_code == status.HTTP_200_OK:
            if isinstance(response, HttpResponse):
                compressed_chunk = io.BytesIO(response.content)
            else:
                compressed_chunk = io.BytesIO(b"".join(response.streaming_content))
            if task["data_compressed_chunk_type"] == self.ChunkType.IMAGESET:
                images = self._extract_zip_chunk(compressed_chunk, dimension=dimension)
            else:
                images = self._extract_video_chunk(compressed_chunk)

            self.assertEqual(len(images), min(task["data_chunk_size"], len(expected_image_sizes)))

            for image_idx, received_image in enumerate(images):
                if dimension == DimensionType.DIM_3D:
                    properties = ValidateDimension.get_pcd_properties(MemOpenable(received_image))
                    self.assertEqual(
                        (int(properties["WIDTH"]), int(properties["HEIGHT"])),
                        expected_image_sizes[image_idx],
                    )
                else:
                    self.assertEqual(received_image.size, expected_image_sizes[image_idx])

        # check original chunk
        response = self._get_original_chunk(task_id, user, 0)
        self.assertEqual(response.status_code, expected_status_code)
        if expected_status_code == status.HTTP_200_OK:
            if isinstance(response, HttpResponse):
                original_chunk = io.BytesIO(response.getvalue())
            else:
                original_chunk = io.BytesIO(b"".join(response.streaming_content))
            if task["data_original_chunk_type"] == self.ChunkType.IMAGESET:
                images = self._extract_zip_chunk(original_chunk, dimension=dimension)
            else:
                images = self._extract_video_chunk(original_chunk)

            for image_idx, received_image in enumerate(images):
                if dimension == DimensionType.DIM_3D:
                    properties = ValidateDimension.get_pcd_properties(MemOpenable(received_image))
                    self.assertEqual(
                        (int(properties["WIDTH"]), int(properties["HEIGHT"])),
                        expected_image_sizes[image_idx],
                    )
                else:
                    self.assertEqual(received_image.size, expected_image_sizes[image_idx])

            self.assertEqual(len(images), min(task["data_chunk_size"], len(expected_image_sizes)))

            if task["data_original_chunk_type"] == self.ChunkType.IMAGESET:
                # don't include server_files_exclude key
                server_files = [img for key, img in data.items() if key.startswith("server_files[")]
                client_files = [img for key, img in data.items() if key.startswith("client_files")]

                _name_key = lambda x: getattr(x, "name", x)

                if server_files:
                    _add_prefix = lambda x: os.path.join(settings.SHARE_ROOT, x)
                    source_files = server_files
                else:
                    _add_prefix = lambda x: x
                    source_files = client_files

                manifest = next((v for v in source_files if _name_key(v).endswith(".jsonl")), None)
                source_files = [
                    _add_prefix(f) for f in source_files if not _name_key(f).endswith("jsonl")
                ]

                expanded_source_files = []
                for source_file in source_files:
                    if isinstance(source_file, str) and os.path.isdir(source_file):
                        # Match task creation, which expands selected shared directories.
                        expanded_source_files.extend(
                            os.fspath(path)
                            for path in Path(source_file).rglob("*")
                            if get_mime(path) == "image"
                        )
                    else:
                        expanded_source_files.append(source_file)
                source_files = expanded_source_files

                # Load images
                source_images = {}
                for f in source_files:
                    if zipfile.is_zipfile(f):
                        for frame_name, frame in self._extract_zip_archive(f, dimension=dimension):
                            source_images[frame_name] = frame
                    elif isinstance(f, str) and f.endswith(".rar"):
                        archive_frames = self._extract_rar_archive(f)
                        for fn, frame in archive_frames:
                            source_images[fn] = frame
                    elif isinstance(f, str) and f.endswith(".pdf"):
                        with open(f, "rb") as pdf_file:
                            for i, frame in enumerate(
                                convert_from_bytes(pdf_file.read(), fmt="png")
                            ):
                                source_images[f"frame_{i}"] = frame
                    elif isinstance(f, IOBase) and getattr(f, "name", "").endswith(".pdf"):
                        for i, frame in enumerate(convert_from_bytes(f.getvalue(), fmt="png")):
                            source_images[f"frame_{i}"] = frame
                    elif isinstance(f, str) and f.endswith(".pcd"):
                        with open(f, "rb") as pointcloud_file:
                            source_images[f] = pointcloud_file.read()
                    elif isinstance(f, str) and not f.endswith(".jsonl"):
                        source_images[f] = Image.open(f)
                    elif isinstance(f, IOBase) and not f.name.endswith(".jsonl"):
                        source_images[f.name] = Image.open(f)

                # Apply the requested sorting to the expected results
                sorting = data.get("sorting_method", SortingMethod.LEXICOGRAPHICAL)
                if sorting == SortingMethod.PREDEFINED and manifest:
                    manifest = Path(_add_prefix(_name_key(manifest)))
                    manifest_root = os.path.dirname(manifest)
                    manifest_files = get_manifest_images_list(manifest)
                    assert len(manifest_files) == len(source_images)
                    source_images = [
                        source_images.get(os.path.join(manifest_root, f)) or source_images[f]
                        for f in manifest_files
                    ]
                else:
                    source_images = [
                        v[1]
                        for v in sort(
                            source_images.items(),
                            sorting_method=sorting,
                            func=lambda e: _name_key(e[0]),
                        )
                    ]

                for received_image, source_image in zip(images, source_images):
                    server_image = np.array(received_image)
                    source_image = np.array(source_image)
                    self.assertTrue(np.array_equal(source_image, server_image))

    def _test_api_v2_tasks_id_data_create_can_upload_local_images(self, user):
        task_spec = {
            "name": "my task #1",
            "owner_id": user.id,
            "assignee_id": user.id,
            "overlap": 0,
            "segment_size": 100,
            "labels": [
                {"name": "car"},
                {"name": "person"},
            ],
        }

        images = copy.deepcopy(self._client_images["images"])
        image_sizes = self._client_images["image_sizes"]
        task_data = {
            "client_files[0]": images[0],
            "client_files[1]": images[1],
            "client_files[2]": images[2],
            "image_quality": 75,
        }

        self._test_api_v2_tasks_id_data_spec(
            user,
            task_spec,
            task_data,
            self.ChunkType.IMAGESET,
            self.ChunkType.IMAGESET,
            image_sizes,
        )

    def _test_api_v2_tasks_id_data_create_can_use_server_images(self, user):
        task_spec = {
            "name": "my task without copying #2",
            "overlap": 0,
            "segment_size": 0,
            "labels": [
                {"name": "car"},
                {"name": "person"},
            ],
        }

        task_data = {
            "server_files[0]": "test_1.jpg",
            "server_files[1]": "test_2.jpg",
            "server_files[2]": "test_3.jpg",
            "server_files[3]": os.path.join("data", "test_3.jpg"),
            "image_quality": 75,
        }
        image_sizes = [
            self._share_image_sizes[task_data["server_files[3]"]],
            self._share_image_sizes[task_data["server_files[0]"]],
            self._share_image_sizes[task_data["server_files[1]"]],
            self._share_image_sizes[task_data["server_files[2]"]],
        ]

        with self.subTest(current_function_name() + " no copy"):
            self._test_api_v2_tasks_id_data_spec(
                user,
                task_spec,
                task_data,
                self.ChunkType.IMAGESET,
                self.ChunkType.IMAGESET,
                image_sizes,
                expected_uploaded_data_location=StorageChoice.SHARE,
            )

        with self.subTest(current_function_name() + " with copy"):
            task_spec.update([("name", "my task #3")])
            task_data.update([("copy_data", True)])
            self._test_api_v2_tasks_id_data_spec(
                user,
                task_spec,
                task_data,
                self.ChunkType.IMAGESET,
                self.ChunkType.IMAGESET,
                image_sizes,
                expected_uploaded_data_location=StorageChoice.LOCAL,
            )

    def _test_api_v2_tasks_id_data_create_can_use_local_video(self, user):
        task_spec = {
            "name": "my video task #4",
            "overlap": 0,
            "segment_size": 100,
            "labels": [
                {"name": "car"},
                {"name": "person"},
            ],
        }
        video = copy.deepcopy(self._client_mp4_video["video"])
        image_sizes = self._client_mp4_video["image_sizes"]
        task_data = {
            "client_files[0]": video,
            "image_quality": 43,
        }

        self._test_api_v2_tasks_id_data_spec(
            user, task_spec, task_data, self.ChunkType.VIDEO, self.ChunkType.VIDEO, image_sizes
        )

    def _test_api_v2_tasks_id_data_create_can_use_server_video(self, user):
        task_spec = {
            "name": "my video task without copying #5",
            "overlap": 0,
            "segment_size": 5,
            "labels": [
                {"name": "car"},
                {"name": "person"},
            ],
        }

        task_data = {
            "server_files[0]": "test_video_1.mp4",
            "image_quality": 57,
        }
        image_sizes = self._share_image_sizes[task_data["server_files[0]"]]

        with self.subTest(current_function_name() + " no copy"):
            self._test_api_v2_tasks_id_data_spec(
                user,
                task_spec,
                task_data,
                self.ChunkType.VIDEO,
                self.ChunkType.VIDEO,
                image_sizes,
                expected_uploaded_data_location=StorageChoice.SHARE,
            )

        with self.subTest(current_function_name() + " with copy"):
            task_spec.update([("name", "my video task #6")])
            task_data.update([("copy_data", True)])
            self._test_api_v2_tasks_id_data_spec(
                user,
                task_spec,
                task_data,
                self.ChunkType.VIDEO,
                self.ChunkType.VIDEO,
                image_sizes,
                expected_uploaded_data_location=StorageChoice.LOCAL,
            )

    def _test_api_v2_tasks_id_data_create_can_use_server_video_default_segment_size(self, user):
        task_spec = {
            "name": "my video task without copying #7",
            "overlap": 0,
            "segment_size": 0,
            "labels": [
                {"name": "car"},
                {"name": "person"},
            ],
        }
        task_data = {
            "server_files[0]": os.path.join("videos", "test_video_1.mp4"),
            "image_quality": 57,
        }
        image_sizes = self._share_image_sizes[task_data["server_files[0]"]]

        with self.subTest(current_function_name() + " no copy"):
            self._test_api_v2_tasks_id_data_spec(
                user,
                task_spec,
                task_data,
                self.ChunkType.VIDEO,
                self.ChunkType.VIDEO,
                image_sizes,
                expected_uploaded_data_location=StorageChoice.SHARE,
            )

        with self.subTest(current_function_name() + " with copy"):
            task_spec.update([("name", "my video task #8")])
            task_data.update([("copy_data", True)])
            self._test_api_v2_tasks_id_data_spec(
                user,
                task_spec,
                task_data,
                self.ChunkType.VIDEO,
                self.ChunkType.VIDEO,
                image_sizes,
                expected_uploaded_data_location=StorageChoice.LOCAL,
            )

    def _test_api_v2_tasks_id_data_create_can_compress_server_video(self, user):
        task_spec = {
            "name": "my video task without copying #9",
            "overlap": 0,
            "segment_size": 5,
            "labels": [
                {"name": "car"},
                {"name": "person"},
            ],
        }

        task_data = {
            "server_files[0]": "test_video_1.mp4",
            "image_quality": 12,
            "use_zip_chunks": True,
        }
        image_sizes = self._share_image_sizes[task_data["server_files[0]"]]

        with self.subTest(current_function_name() + " no copy"):
            self._test_api_v2_tasks_id_data_spec(
                user,
                task_spec,
                task_data,
                self.ChunkType.IMAGESET,
                self.ChunkType.VIDEO,
                image_sizes,
                expected_uploaded_data_location=StorageChoice.SHARE,
            )

        with self.subTest(current_function_name() + " with copy"):
            task_spec.update([("name", "my video task #10")])
            task_data.update([("copy_data", True)])
            self._test_api_v2_tasks_id_data_spec(
                user,
                task_spec,
                task_data,
                self.ChunkType.IMAGESET,
                self.ChunkType.VIDEO,
                image_sizes,
                expected_uploaded_data_location=StorageChoice.LOCAL,
            )

    def _test_api_v2_tasks_id_data_create_can_use_server_zip_archive(self, user):
        task_spec = {
            "name": "my archive task without copying #11",
            "overlap": 0,
            "segment_size": 0,
            "labels": [
                {"name": "car"},
                {"name": "person"},
            ],
        }
        task_data = {
            "server_files[0]": "test_archive_1.zip",
            "image_quality": 88,
        }
        image_sizes = self._share_image_sizes[task_data["server_files[0]"]]

        with self.subTest(current_function_name() + " no copy"):
            self._test_api_v2_tasks_id_data_spec(
                user,
                task_spec,
                task_data,
                self.ChunkType.IMAGESET,
                self.ChunkType.IMAGESET,
                image_sizes,
                expected_uploaded_data_location=StorageChoice.LOCAL,
            )

        with self.subTest(current_function_name() + " with copy"):
            task_spec.update([("name", "my archive task #12")])
            task_data.update([("copy_data", True)])
            self._test_api_v2_tasks_id_data_spec(
                user,
                task_spec,
                task_data,
                self.ChunkType.IMAGESET,
                self.ChunkType.IMAGESET,
                image_sizes,
                expected_uploaded_data_location=StorageChoice.LOCAL,
            )

    def _test_api_v2_tasks_id_data_create_can_use_local_archive(self, user):
        task_spec = {
            "name": "my archive task #13",
            "overlap": 0,
            "segment_size": 0,
            "labels": [
                {"name": "car"},
                {"name": "person"},
            ],
        }
        archive = copy.deepcopy(self._client_archive["archive"])
        image_sizes = self._client_archive["image_sizes"]
        task_data = {
            "client_files[0]": archive,
            "image_quality": 100,
        }

        self._test_api_v2_tasks_id_data_spec(
            user,
            task_spec,
            task_data,
            self.ChunkType.IMAGESET,
            self.ChunkType.IMAGESET,
            image_sizes,
        )

    def test_irregular_files_are_deleted(self):
        _, image_file = generate_random_image_file("image.jpg")

        archive_file = BytesIO()
        with tarfile.open(fileobj=archive_file, mode="w") as tar:
            image_info = tarfile.TarInfo("image.jpg")
            image_info.size = len(image_file.getbuffer())
            tar.addfile(image_info, image_file)

            symlink_info = tarfile.TarInfo("symlink.jpg")
            symlink_info.type = tarfile.SYMTYPE
            symlink_info.linkname = "image.jpg"
            tar.addfile(symlink_info)

            fifo_info = tarfile.TarInfo("pipe.jpg")
            fifo_info.type = tarfile.FIFOTYPE
            tar.addfile(fifo_info)

        archive_file.name = "test.tar"
        archive_file.seek(0)

        response = self._create_task(self.admin, {"name": "symlink test"})
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        task_id = response.data["id"]

        response = self._run_api_v2_tasks_id_data_post(
            task_id,
            self.admin,
            {"client_files[0]": archive_file, "image_quality": 75},
        )
        self.assertEqual(response.status_code, status.HTTP_202_ACCEPTED)

        response = self._get_task_creation_status(task_id, self.admin)
        self.assertEqual(response.data["state"], "Finished")

        upload_dir = Data.objects.get(task__id=task_id).get_upload_dirname()
        jpegs = list(upload_dir.glob("*.jpg"))
        self.assertEqual(len(jpegs), 1)
        self.assertEqual(jpegs[0].name, "image.jpg")

    def _test_api_v2_tasks_id_data_create_can_use_cached_server_video(self, user):
        task_spec = {
            "name": "cached video task without copying #14",
            "overlap": 0,
            "segment_size": 0,
            "labels": [
                {"name": "car"},
                {"name": "person"},
            ],
        }

        task_data = {
            "server_files[0]": "test_video_1.mp4",
            "image_quality": 70,
            "use_cache": True,
        }

        image_sizes = self._share_image_sizes[task_data["server_files[0]"]]

        with self.subTest(current_function_name() + " no copy"):
            self._test_api_v2_tasks_id_data_spec(
                user,
                task_spec,
                task_data,
                self.ChunkType.VIDEO,
                self.ChunkType.VIDEO,
                image_sizes,
                StorageMethodChoice.CACHE,
                StorageChoice.SHARE,
            )

        with self.subTest(current_function_name() + " with copy"):
            task_spec.update([("name", "cached video task #15")])
            task_data.update([("copy_data", True)])
            self._test_api_v2_tasks_id_data_spec(
                user,
                task_spec,
                task_data,
                self.ChunkType.VIDEO,
                self.ChunkType.VIDEO,
                image_sizes,
                StorageMethodChoice.CACHE,
                StorageChoice.LOCAL,
            )

    def _test_api_v2_tasks_id_data_create_can_use_cached_server_images(self, user):
        task_spec = {
            "name": "cached images task with default sorting data and without copying #16",
            "overlap": 0,
            "segment_size": 0,
            "labels": [
                {"name": "car"},
                {"name": "person"},
            ],
        }

        task_data = {
            "server_files[0]": "test_1.jpg",
            "server_files[1]": "test_2.jpg",
            "server_files[2]": "test_10.jpg",
            "image_quality": 70,
            "use_cache": True,
        }
        image_sizes = [
            self._share_image_sizes[task_data["server_files[0]"]],
            self._share_image_sizes[task_data["server_files[2]"]],
            self._share_image_sizes[task_data["server_files[1]"]],
        ]

        with self.subTest(current_function_name() + " no copy"):
            self._test_api_v2_tasks_id_data_spec(
                user,
                task_spec,
                task_data,
                self.ChunkType.IMAGESET,
                self.ChunkType.IMAGESET,
                image_sizes,
                StorageMethodChoice.CACHE,
                StorageChoice.SHARE,
            )

        with self.subTest(current_function_name() + " with copy"):
            task_spec.update([("name", "cached images task #17")])
            task_data.update([("copy_data", True)])
            self._test_api_v2_tasks_id_data_spec(
                user,
                task_spec,
                task_data,
                self.ChunkType.IMAGESET,
                self.ChunkType.IMAGESET,
                image_sizes,
                StorageMethodChoice.CACHE,
                StorageChoice.LOCAL,
            )

    def _test_api_v2_tasks_id_data_create_can_use_cached_server_zip_archive(self, user):
        task_spec = {
            "name": "my cached zip archive task without copying #18",
            "overlap": 0,
            "segment_size": 0,
            "labels": [
                {"name": "car"},
                {"name": "person"},
            ],
        }

        task_data = {
            "server_files[0]": "test_archive_1.zip",
            "image_quality": 70,
            "use_cache": True,
        }

        image_sizes = self._share_image_sizes[task_data["server_files[0]"]]

        with self.subTest(current_function_name() + " no copy"):
            self._test_api_v2_tasks_id_data_spec(
                user,
                task_spec,
                task_data,
                self.ChunkType.IMAGESET,
                self.ChunkType.IMAGESET,
                image_sizes,
                StorageMethodChoice.CACHE,
                StorageChoice.LOCAL,
            )

        with self.subTest(current_function_name() + " with copy"):
            task_spec.update([("name", "my cached zip archive task #19")])
            task_data.update([("copy_data", True)])
            self._test_api_v2_tasks_id_data_spec(
                user,
                task_spec,
                task_data,
                self.ChunkType.IMAGESET,
                self.ChunkType.IMAGESET,
                image_sizes,
                StorageMethodChoice.CACHE,
                StorageChoice.LOCAL,
            )

    def _test_api_v2_tasks_id_data_create_can_use_cached_local_pdf(self, user):
        task_spec = {
            "name": "my cached pdf task #20",
            "overlap": 0,
            "segment_size": 0,
            "labels": [
                {"name": "car"},
                {"name": "person"},
            ],
        }

        document = copy.deepcopy(self._client_pdf["pdf"])
        image_sizes = self._client_pdf["image_sizes"]

        task_data = {"client_files[0]": document, "image_quality": 70, "use_cache": True}

        self._test_api_v2_tasks_id_data_spec(
            user,
            task_spec,
            task_data,
            self.ChunkType.IMAGESET,
            self.ChunkType.IMAGESET,
            image_sizes,
            StorageMethodChoice.CACHE,
        )

    def _test_api_v2_tasks_id_data_create_can_use_local_pdf(self, user):
        task_spec = {
            "name": "my pdf task #21",
            "overlap": 0,
            "segment_size": 0,
            "labels": [
                {"name": "car"},
                {"name": "person"},
            ],
        }

        document = copy.deepcopy(self._client_pdf["pdf"])
        image_sizes = self._client_pdf["image_sizes"]
        task_data = {
            "client_files[0]": document,
            "image_quality": 70,
        }

        self._test_api_v2_tasks_id_data_spec(
            user,
            task_spec,
            task_data,
            self.ChunkType.IMAGESET,
            self.ChunkType.IMAGESET,
            image_sizes,
        )

    def _test_api_v2_tasks_id_data_create_can_use_server_video_with_meta(self, user):
        task_spec = {
            "name": "my video with meta info task without copying #22",
            "overlap": 0,
            "segment_size": 0,
            "labels": [
                {"name": "car"},
                {"name": "person"},
            ],
        }
        task_data = {
            "server_files[0]": os.path.join("videos", "test_video_1.mp4"),
            "server_files[1]": os.path.join("videos", "manifest.jsonl"),
            "image_quality": 70,
            "use_cache": True,
        }
        image_sizes = self._share_image_sizes[task_data["server_files[0]"]]

        with self.subTest(current_function_name() + " no copy"):
            self._test_api_v2_tasks_id_data_spec(
                user,
                task_spec,
                task_data,
                self.ChunkType.VIDEO,
                self.ChunkType.VIDEO,
                image_sizes,
                StorageMethodChoice.CACHE,
                StorageChoice.SHARE,
            )

        with self.subTest(current_function_name() + " with copy"):
            task_spec.update([("name", "my video with meta info task #23")])
            task_data.update([("copy_data", True)])
            self._test_api_v2_tasks_id_data_spec(
                user,
                task_spec,
                task_data,
                self.ChunkType.VIDEO,
                self.ChunkType.VIDEO,
                image_sizes,
                StorageMethodChoice.CACHE,
                StorageChoice.LOCAL,
            )

    def _test_api_v2_tasks_id_data_create_can_use_chunked_local_video(self, user):
        task_spec = {
            "name": "my cached video task #14",
            "overlap": 0,
            "segment_size": 0,
            "labels": [
                {"name": "car"},
                {"name": "person"},
            ],
        }

        image_sizes = self._share_image_sizes["test_rotated_90_video.mp4"]

        with open(ASSETS_DIR / "test_rotated_90_video.mp4", "rb") as video_file:
            task_data = {
                "client_files[0]": video_file,
                "image_quality": 70,
                "use_zip_chunks": True,
            }

            self._test_api_v2_tasks_id_data_spec(
                user,
                task_spec,
                task_data,
                self.ChunkType.IMAGESET,
                self.ChunkType.VIDEO,
                image_sizes,
                StorageMethodChoice.CACHE,
            )

    def _test_api_v2_tasks_id_data_create_can_use_chunked_cached_local_video(self, user):
        task_spec = {
            "name": "my video task #15",
            "overlap": 0,
            "segment_size": 0,
            "labels": [
                {"name": "car"},
                {"name": "person"},
            ],
        }

        image_sizes = self._share_image_sizes["test_rotated_90_video.mp4"]

        with open(ASSETS_DIR / "test_rotated_90_video.mp4", "rb") as video_file:
            task_data = {
                "client_files[0]": video_file,
                "image_quality": 70,
                "use_cache": True,
                "use_zip_chunks": True,
            }

            self._test_api_v2_tasks_id_data_spec(
                user,
                task_spec,
                task_data,
                self.ChunkType.IMAGESET,
                self.ChunkType.VIDEO,
                image_sizes,
                StorageMethodChoice.CACHE,
            )

    def _test_api_v2_tasks_id_data_create_can_use_mxf_video(self, user):
        task_spec = {
            "name": "test mxf format",
            "use_zip_chunks": False,
            "labels": [
                {"name": "car"},
                {"name": "person"},
            ],
        }

        video = copy.deepcopy(self._client_mxf_video["video"])
        image_sizes = self._client_mxf_video["image_sizes"]
        task_data = {
            "client_files[0]": video,
            "image_quality": 51,
        }

        self._test_api_v2_tasks_id_data_spec(
            user, task_spec, task_data, self.ChunkType.VIDEO, self.ChunkType.VIDEO, image_sizes
        )

    def _test_api_v2_tasks_id_data_create_can_use_local_pcd_zip(self, user):
        task_spec = {
            "name": "my archive task #24",
            "overlap": 0,
            "segment_size": 0,
            "labels": [
                {"name": "car"},
                {"name": "person"},
            ],
        }

        image_sizes = self._share_image_sizes["test_pointcloud_pcd.zip"]

        with open(ASSETS_DIR / "test_pointcloud_pcd.zip", "rb") as pcd_file:
            task_data = {
                "client_files[0]": pcd_file,
                "image_quality": 100,
            }
            self._test_api_v2_tasks_id_data_spec(
                user,
                task_spec,
                task_data,
                self.ChunkType.IMAGESET,
                self.ChunkType.IMAGESET,
                image_sizes,
                dimension=DimensionType.DIM_3D,
                expected_related_image_calibrations={
                    "test_pointcloud_pcd/related_images/000001_pcd/000001.png": {
                        "intrinsic_matrix": [721.5, 0, 609.6, 0, 721.5, 172.9, 0, 0, 1],
                        "extrinsic_matrix": [1, 0, 0, 0.2, 0, 1, 0, 0, 0, 0, 1, 1.7],
                    },
                },
            )

    def _test_api_v2_tasks_id_data_create_can_use_local_pcd_kitti(self, user):
        task_spec = {
            "name": "my archive task #25",
            "overlap": 0,
            "segment_size": 0,
            "labels": [
                {"name": "car"},
                {"name": "person"},
            ],
        }

        image_sizes = self._share_image_sizes["test_velodyne_points.zip"]

        with open(ASSETS_DIR / "test_velodyne_points.zip", "rb") as pcd_file:
            task_data = {
                "client_files[0]": pcd_file,
                "image_quality": 100,
            }
            self._test_api_v2_tasks_id_data_spec(
                user,
                task_spec,
                task_data,
                self.ChunkType.IMAGESET,
                self.ChunkType.IMAGESET,
                image_sizes,
                dimension=DimensionType.DIM_3D,
            )

    def _test_api_v2_tasks_id_data_create_can_use_server_images_and_manifest(self, user):
        task_spec_common = {
            "name": "images+manifest #26",
            "overlap": 0,
            "segment_size": 0,
            "labels": [
                {"name": "car"},
                {"name": "person"},
            ],
        }

        task_data = {
            "image_quality": 70,
        }

        manifest_name = "images_manifest_sorted.jsonl"
        images = get_manifest_images_list(settings.SHARE_ROOT / manifest_name)
        image_sizes = [self._share_image_sizes[fn] for fn in images]
        task_data.update(
            {f"server_files[{i}]": fn for i, fn in enumerate(images + [manifest_name])}
        )

        for use_cache in [True, False]:
            task_data["use_cache"] = use_cache

            for copy_data in [True, False]:
                with self.subTest(current_function_name(), copy=copy_data, use_cache=use_cache):
                    task_spec = task_spec_common.copy()
                    task_spec["name"] = task_spec["name"] + f" copy={copy_data}"
                    task_data_copy = task_data.copy()
                    task_data_copy["copy_data"] = copy_data
                    self._test_api_v2_tasks_id_data_spec(
                        user,
                        task_spec,
                        task_data_copy,
                        self.ChunkType.IMAGESET,
                        self.ChunkType.IMAGESET,
                        image_sizes,
                        expected_uploaded_data_location=(
                            StorageChoice.LOCAL if copy_data else StorageChoice.SHARE
                        ),
                    )

            with self.subTest(
                current_function_name() + " file order mismatch", use_cache=use_cache
            ):
                task_spec = task_spec_common.copy()
                task_spec["name"] = task_spec["name"] + f" mismatching file order"
                task_data_copy = task_data.copy()
                task_data_copy[f"server_files[{len(images)}]"] = "images_manifest.jsonl"
                self._test_api_v2_tasks_id_data_spec(
                    user,
                    task_spec,
                    task_data_copy,
                    self.ChunkType.IMAGESET,
                    self.ChunkType.IMAGESET,
                    image_sizes,
                    expected_uploaded_data_location=StorageChoice.SHARE,
                    expected_task_creation_status_state="Failed",
                    expected_task_creation_status_reason="Incorrect file mapping to manifest content",
                )

    def _test_api_v2_tasks_id_data_create_can_use_server_images_with_predefined_sorting(self, user):
        task_spec = {
            "name": "task custom data sequence server files #28-1",
            "overlap": 0,
            "segment_size": 0,
            "labels": [
                {"name": "car"},
                {"name": "person"},
            ],
        }

        task_data_common = {"image_quality": 70, "sorting_method": SortingMethod.PREDEFINED}

        manifest_name = "images_manifest.jsonl"
        images = get_manifest_images_list(settings.SHARE_ROOT / manifest_name)
        image_sizes = [self._share_image_sizes[v] for v in images]

        for caching_enabled, manifest in product([True, False], [True, False]):
            with self.subTest(
                current_function_name(),
                manifest=manifest,
                caching_enabled=caching_enabled,
            ):
                task_data = task_data_common.copy()

                task_data["use_cache"] = caching_enabled
                if caching_enabled or not settings.MEDIA_CACHE_ALLOW_STATIC_CACHE:
                    storage_method = StorageMethodChoice.CACHE
                else:
                    storage_method = StorageMethodChoice.FILE_SYSTEM

                if manifest:
                    task_data.update(
                        (f"server_files[{i}]", f)
                        for i, f in enumerate(reversed(images + [manifest_name]))
                        # Use a different order from what we have in the manifest.
                        # The files should be sorted during the task creation.
                        # Then we compare them with the original manifest order
                    )
                else:
                    task_data.update((f"server_files[{i}]", f) for i, f in enumerate(images))

                self._test_api_v2_tasks_id_data_spec(
                    user,
                    task_spec,
                    task_data,
                    self.ChunkType.IMAGESET,
                    self.ChunkType.IMAGESET,
                    image_sizes,
                    storage_method,
                    StorageChoice.SHARE,
                )

    def _test_api_v2_tasks_id_data_create_can_use_local_images_with_predefined_sorting(self, user):
        task_spec = {
            "name": "task custom data sequence client files single request #28-2",
            "overlap": 0,
            "segment_size": 0,
            "labels": [
                {"name": "car"},
                {"name": "person"},
            ],
        }

        with TestDir() as test_dir:
            image_sizes, image_files = generate_random_image_files(
                "test_1.jpg", "test_3.jpg", "test_5.jpg", "test_4.jpg", "test_2.jpg"
            )
            image_paths: list[Path] = []
            for image in image_files:
                fp = Path(test_dir, image.name)
                with open(fp, "wb") as f:
                    f.write(image.getvalue())
                image_paths.append(fp)
            del image_files

            task_data_common = {"image_quality": 75, "sorting_method": SortingMethod.PREDEFINED}

            for caching_enabled, manifest in product([True, False], [True, False]):
                manifest_path = Path(test_dir, "manifest.jsonl")
                generate_manifest_file(
                    ManifestDataType.images,
                    manifest_path,
                    image_paths,
                    sorting_method=SortingMethod.PREDEFINED,
                    root_dir=Path(test_dir),
                )

                task_data_common["use_cache"] = caching_enabled
                if caching_enabled or not settings.MEDIA_CACHE_ALLOW_STATIC_CACHE:
                    storage_method = StorageMethodChoice.CACHE
                else:
                    storage_method = StorageMethodChoice.FILE_SYSTEM

                with (
                    self.subTest(
                        current_function_name(),
                        manifest=manifest,
                        caching_enabled=caching_enabled,
                    ),
                    ExitStack() as es,
                ):
                    images = [es.enter_context(open(p, "rb")) for p in image_paths]

                    task_data = task_data_common.copy()
                    expected_image_sizes = image_sizes

                    if manifest:
                        manifest_file = es.enter_context(open(manifest_path))
                        task_data.update(
                            (f"client_files[{i}]", f)
                            for i, f in enumerate(reversed(images))
                            # Use a different order from what we have in the manifest.
                            # The files should be sorted during the task creation.
                            # Then we compare them with the original manifest order
                        )
                        task_data[f"client_files[{len(images)}]"] = manifest_file
                    else:
                        task_data.update((f"client_files[{i}]", f) for i, f in enumerate(images))

                    self._test_api_v2_tasks_id_data_spec(
                        user,
                        task_spec,
                        task_data,
                        self.ChunkType.IMAGESET,
                        self.ChunkType.IMAGESET,
                        expected_image_sizes,
                        storage_method,
                        StorageChoice.LOCAL,
                    )

    def _test_api_v2_tasks_id_data_create_can_use_server_archive_with_predefined_sorting(
        self, user
    ):
        task_spec = {
            "name": "task custom data sequence server files single request #28-3",
            "overlap": 0,
            "segment_size": 0,
            "labels": [
                {"name": "car"},
                {"name": "person"},
            ],
        }

        task_data_common = {
            "image_quality": 75,
            "sorting_method": SortingMethod.PREDEFINED,
        }
        archive_name = "test_archive_2.zip"

        for caching_enabled, manifest in product([True, False], [True, False]):
            with self.subTest(
                current_function_name(),
                manifest=manifest,
                caching_enabled=caching_enabled,
            ):
                task_data = task_data_common.copy()

                task_data["use_cache"] = caching_enabled
                if caching_enabled or not settings.MEDIA_CACHE_ALLOW_STATIC_CACHE:
                    storage_method = StorageMethodChoice.CACHE
                else:
                    storage_method = StorageMethodChoice.FILE_SYSTEM

                task_data["server_files[0]"] = archive_name

                manifest_name = "images_manifest.jsonl"
                images = get_manifest_images_list(settings.SHARE_ROOT / manifest_name)
                image_sizes = [self._share_image_sizes[v] for v in images]

                kwargs = {}
                if manifest:
                    task_data["server_files[1]"] = manifest_name
                else:
                    kwargs.update(
                        {
                            "expected_task_creation_status_state": "Failed",
                            "expected_task_creation_status_reason": "Can't find upload manifest file",
                        }
                    )

                self._test_api_v2_tasks_id_data_spec(
                    user,
                    task_spec,
                    task_data,
                    self.ChunkType.IMAGESET,
                    self.ChunkType.IMAGESET,
                    image_sizes,
                    storage_method,
                    StorageChoice.LOCAL,
                    **kwargs,
                )

    def _test_api_v2_tasks_id_data_create_can_use_local_archive_with_predefined_sorting(self, user):
        task_spec = {
            "name": "task custom data sequence client files single request #28-4",
            "overlap": 0,
            "segment_size": 0,
            "labels": [
                {"name": "car"},
                {"name": "person"},
            ],
        }

        with TestDir() as test_dir:
            image_sizes, image_files = generate_random_image_files(
                "test_1.jpg", "test_3.jpg", "test_5.jpg", "test_4.jpg", "test_2.jpg"
            )
            image_paths: list[Path] = []
            for image in image_files:
                fp = Path(test_dir, image.name)
                with open(fp, "wb") as f:
                    f.write(image.getvalue())
                image_paths.append(fp)

            archive_path = os.path.join(test_dir, "archive.zip")
            with zipfile.ZipFile(archive_path, "x") as archive:
                for image_path in image_paths:
                    archive.write(image_path, os.path.relpath(image_path, test_dir))

            del image_files

            task_data_common = {
                "image_quality": 75,
                "sorting_method": SortingMethod.PREDEFINED,
            }

            for caching_enabled, include_image_info, manifest in product(
                [True, False], [True, False], [True, False]
            ):
                with (
                    self.subTest(
                        current_function_name(),
                        manifest=manifest,
                        caching_enabled=caching_enabled,
                        include_image_info=include_image_info,
                    ),
                    ExitStack() as es,
                ):
                    task_data = task_data_common.copy()

                    manifest_path = Path(test_dir, "manifest.jsonl")
                    generate_manifest_file(
                        ManifestDataType.images,
                        manifest_path,
                        image_paths,
                        sorting_method=SortingMethod.PREDEFINED,
                        root_dir=test_dir,
                    )

                    task_data["use_cache"] = caching_enabled
                    if caching_enabled or not settings.MEDIA_CACHE_ALLOW_STATIC_CACHE:
                        storage_method = StorageMethodChoice.CACHE
                    else:
                        storage_method = StorageMethodChoice.FILE_SYSTEM

                    task_data[f"client_files[0]"] = es.enter_context(open(archive_path, "rb"))

                    kwargs = {}
                    if manifest:
                        task_data[f"client_files[1]"] = es.enter_context(open(manifest_path))
                    else:
                        kwargs.update(
                            {
                                "expected_task_creation_status_state": "Failed",
                                "expected_task_creation_status_reason": "Can't find upload manifest file",
                            }
                        )
                    self._test_api_v2_tasks_id_data_spec(
                        user,
                        task_spec,
                        task_data,
                        self.ChunkType.IMAGESET,
                        self.ChunkType.IMAGESET,
                        image_sizes,
                        storage_method,
                        StorageChoice.LOCAL,
                        **kwargs,
                    )

    def _test_api_v2_tasks_id_data_create_can_use_server_images_with_natural_sorting(self, user):
        task_spec = {
            "name": "task native data sequence #29",
            "overlap": 0,
            "segment_size": 0,
            "labels": [
                {"name": "car"},
                {"name": "person"},
            ],
        }

        task_data = {
            "server_files[0]": "test_10.jpg",
            "server_files[1]": "test_2.jpg",
            "server_files[2]": "test_1.jpg",
            "image_quality": 70,
            "use_cache": True,
            "sorting_method": SortingMethod.NATURAL,
        }
        image_sizes = [
            self._share_image_sizes[task_data["server_files[2]"]],
            self._share_image_sizes[task_data["server_files[1]"]],
            self._share_image_sizes[task_data["server_files[0]"]],
        ]

        self._test_api_v2_tasks_id_data_spec(
            user,
            task_spec,
            task_data,
            self.ChunkType.IMAGESET,
            self.ChunkType.IMAGESET,
            image_sizes,
            StorageMethodChoice.CACHE,
            StorageChoice.SHARE,
        )

    def _test_api_v2_tasks_id_data_create_can_use_server_pdf(self, user):
        task_spec = {
            "name": "task pdf in the shared folder #30",
            "overlap": 0,
            "segment_size": 0,
            "labels": [
                {"name": "car"},
                {"name": "person"},
            ],
        }

        task_data = {
            "server_files[0]": "test_1.pdf",
            "image_quality": 70,
            "copy_data": False,
            "use_cache": True,
        }
        image_sizes = self._share_image_sizes[task_data["server_files[0]"]]

        self._test_api_v2_tasks_id_data_spec(
            user,
            task_spec,
            task_data,
            self.ChunkType.IMAGESET,
            self.ChunkType.IMAGESET,
            image_sizes,
            StorageMethodChoice.CACHE,
            StorageChoice.LOCAL,
        )

    def _test_api_v2_tasks_id_data_create_can_send_ordered_images_with_multifile_requests(
        self, user
    ):
        task_spec = {
            "name": "task custom data sequence client files multi request #31",
            "overlap": 0,
            "segment_size": 0,
            "labels": [
                {"name": "car"},
                {"name": "person"},
            ],
        }

        task_data_common = {
            "image_quality": 70,
            "sorting_method": SortingMethod.PREDEFINED,
        }

        def _send_data(tid, user, data):
            response = self._run_api_v2_tasks_id_data_post(
                tid,
                user,
                data={"image_quality": task_data["image_quality"]},
                headers={"Upload-Start": True},
            )
            self.assertEqual(response.status_code, status.HTTP_202_ACCEPTED)

            for group_idx, file_group in enumerate(file_groups):
                request_data = {k: v for k, v in data.items() if "_files" not in k}
                request_data.update(
                    {f"client_files[{i}]": images[f] for i, f in enumerate(file_group)}
                )

                if group_idx == len(file_groups) - 1:
                    headers = {"Upload-Finish": True}
                    request_data["upload_file_order"] = upload_info
                else:
                    headers = {"Upload-Multiple": True}

                response = self._run_api_v2_tasks_id_data_post(
                    tid, user, data=request_data, headers=headers
                )

                if group_idx != len(file_groups) - 1:
                    self.assertEqual(response.status_code, status.HTTP_200_OK)
            return response

        def _send_data_and_fail(*args, **kwargs):
            response = _send_data(*args, **kwargs)
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
            raise Exception(response.data)

        filenames = [
            "test_1.jpg",
            "test_3.jpg",
            "test_5.jpg",
            "test_qwe.jpg",
            "test_4.jpg",
            "test_2.jpg",
        ]

        for name, upload_info, file_groups in (
            (
                "input ordering, multiple requests, the last one has data",
                [],
                [
                    [0, 1, 2],
                    [3, 4],
                    [
                        5,
                    ],
                ],
            ),
            (
                "input ordering, multiple requests, the last one has no data",
                [],
                [
                    [0, 1, 2],
                    [3, 4, 5],
                    [],
                ],
            ),
            (
                "input ordering, multiple requests, the last one has data, has an empty request",
                [],
                [
                    [0, 1, 2],
                    [],
                    [3, 4, 5],
                ],
            ),
            (
                "custom ordering, multiple requests, the last one has no data, files unordered",
                filenames,
                [
                    [2, 4, 0],
                    [3, 5, 1],
                    [],
                ],
            ),
            (
                "custom ordering, multiple requests, the last one has data, files unordered",
                filenames,
                [
                    [2, 0],
                    [3, 5, 4],
                    [
                        1,
                    ],
                ],
            ),
        ):
            with self.subTest(current_function_name() + " " + name):
                image_sizes, images = generate_random_image_files(*filenames)

                task_data = task_data_common.copy()
                task_data.update((f"client_files[{i}]", f) for i, f in enumerate(images))

                self._test_api_v2_tasks_id_data_spec(
                    user,
                    task_spec,
                    task_data,
                    self.ChunkType.IMAGESET,
                    self.ChunkType.IMAGESET,
                    image_sizes,
                    expected_uploaded_data_location=StorageChoice.LOCAL,
                    send_data_callback=_send_data,
                )

        with self.subTest(current_function_name() + " mismatching file sets - extra files"):
            upload_info = [filenames[0]]
            file_groups = [[0, 1]]
            image_sizes, images = generate_random_image_files(*filenames[:2])

            task_data = task_data_common.copy()
            task_data.update((f"client_files[{i}]", f) for i, f in enumerate(images))

            with self.assertRaisesMessage(Exception, "(extra)"):
                self._test_api_v2_tasks_id_data_spec(
                    user,
                    task_spec,
                    task_data,
                    self.ChunkType.IMAGESET,
                    self.ChunkType.IMAGESET,
                    image_sizes,
                    expected_uploaded_data_location=StorageChoice.LOCAL,
                    send_data_callback=_send_data_and_fail,
                )

        with self.subTest(current_function_name() + " mismatching file sets - missing files"):
            upload_info = filenames[0:3]
            file_groups = [[0, 1]]
            image_sizes, images = generate_random_image_files(*upload_info)

            task_data = task_data_common.copy()
            task_data.update((f"client_files[{i}]", f) for i, f in enumerate(images))

            with self.assertRaisesMessage(Exception, "(missing)"):
                self._test_api_v2_tasks_id_data_spec(
                    user,
                    task_spec,
                    task_data,
                    self.ChunkType.IMAGESET,
                    self.ChunkType.IMAGESET,
                    image_sizes,
                    expected_uploaded_data_location=StorageChoice.LOCAL,
                    send_data_callback=_send_data_and_fail,
                )

    def _test_api_v2_tasks_id_data_create_can_use_server_rar(self, user):
        task_spec = {
            "name": "task rar in the shared folder #32",
            "overlap": 0,
            "segment_size": 0,
            "labels": [
                {"name": "car"},
                {"name": "person"},
            ],
        }

        task_data = {
            "server_files[0]": "test_rar.rar",
            "image_quality": 75,
            "copy_data": False,
            "use_cache": True,
        }
        image_sizes = self._share_image_sizes[task_data["server_files[0]"]]

        self._test_api_v2_tasks_id_data_spec(
            user,
            task_spec,
            task_data,
            self.ChunkType.IMAGESET,
            self.ChunkType.IMAGESET,
            image_sizes,
            StorageMethodChoice.CACHE,
            StorageChoice.LOCAL,
        )

    def _test_api_v2_tasks_id_data_create(self, user):
        method_list = {
            func: getattr(self, func)
            for func in dir(self)
            if func.startswith("_test_api_v2_tasks_id_data_create_")
            and callable(getattr(self, func))
        }
        assert method_list
        for name, func in method_list.items():
            with self.subTest(name):
                func(user)

    def test_api_v2_tasks_id_data_admin(self):
        self._test_api_v2_tasks_id_data_create(self.admin)

    def test_api_v2_tasks_id_data_owner(self):
        self._test_api_v2_tasks_id_data_create(self.owner)

    def test_api_v2_tasks_id_data_user(self):
        self._test_api_v2_tasks_id_data_create(self.user)

    def test_api_v2_tasks_id_data_no_auth(self):
        data = {
            "name": "my task #3",
            "owner_id": self.owner.id,
            "overlap": 0,
            "segment_size": 100,
            "labels": [
                {"name": "car"},
                {"name": "person"},
            ],
        }
        response = self._create_task(None, data)
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_api_v2_tasks_id_data_unsafe_server_files(self):
        response = self._create_task(self.admin, {"name": "my task"})
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        task_id = response.data["id"]

        response = self._run_api_v2_tasks_id_data_post(
            task_id, self.admin, data={"server_files[0]": "../test.jpg"}
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        assert b"'..' segment" in response.content

    def test_api_v2_tasks_id_data_unsafe_server_files_exclude(self):
        response = self._create_task(self.admin, {"name": "my task"})
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        task_id = response.data["id"]

        response = self._run_api_v2_tasks_id_data_post(
            task_id,
            self.admin,
            data={"server_files[0]": "test/", "server_files_exclude[0]": "test/./test.jpg"},
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        assert b"not in canonical form" in response.content

    def test_api_v2_tasks_id_data_does_not_read_excluded_calibration_sidecar_from_share(self):
        pointcloud_path = "test_pointcloud_pcd/pointcloud/000001.pcd"
        related_image_path = "test_pointcloud_pcd/related_images/000001_pcd/000001.png"
        self._test_api_v2_tasks_id_data_spec(
            self.admin,
            {"name": "3D task with excluded calibration"},
            {
                "server_files[0]": pointcloud_path,
                "server_files[1]": related_image_path,
                "copy_data": False,
                "image_quality": 100,
            },
            self.ChunkType.IMAGESET,
            self.ChunkType.IMAGESET,
            self._share_image_sizes["test_pointcloud_pcd.zip"],
            expected_uploaded_data_location=StorageChoice.SHARE,
            dimension=DimensionType.DIM_3D,
            expected_related_image_calibrations={
                related_image_path: {
                    "intrinsic_matrix": [],
                    "extrinsic_matrix": [],
                },
            },
        )

    def test_api_v2_tasks_id_data_reads_calibration_sidecar_from_selected_share_directory(self):
        related_image_path = "test_pointcloud_pcd/related_images/000001_pcd/000001.png"
        self._test_api_v2_tasks_id_data_spec(
            self.admin,
            {"name": "3D task with selected calibration"},
            {
                "server_files[0]": "test_pointcloud_pcd/",
                "copy_data": False,
                "image_quality": 100,
            },
            self.ChunkType.IMAGESET,
            self.ChunkType.IMAGESET,
            self._share_image_sizes["test_pointcloud_pcd.zip"],
            expected_uploaded_data_location=StorageChoice.SHARE,
            dimension=DimensionType.DIM_3D,
            expected_related_image_calibrations={
                related_image_path: {
                    "intrinsic_matrix": [721.5, 0, 609.6, 0, 721.5, 172.9, 0, 0, 1],
                    "extrinsic_matrix": [1, 0, 0, 0.2, 0, 1, 0, 0, 0, 0, 1, 1.7],
                },
            },
        )

    @override_settings(MEDIA_CACHE_ALLOW_STATIC_CACHE=False)
    def test_use_cache_false_falls_back_to_cache(self):
        task_spec = {
            "name": "task falls back to cache",
            "owner_id": self.user.id,
            "assignee_id": self.user.id,
            "overlap": 0,
            "segment_size": 100,
            "labels": [
                {"name": "car"},
                {"name": "person"},
            ],
        }

        images = copy.deepcopy(self._client_images["images"])
        n = 3
        image_sizes = self._client_images["image_sizes"][:n]
        task_data = {
            **{f"client_files[{i}]": images[i] for i in range(n)},
            "image_quality": 75,
            "use_cache": False,
        }
        self._test_api_v2_tasks_id_data_spec(
            self.user,
            task_spec,
            task_data,
            self.ChunkType.IMAGESET,
            self.ChunkType.IMAGESET,
            image_sizes,
            expected_storage_method=StorageMethodChoice.CACHE.value,
        )

    def _create_task_from_local_pdf(self, user, **data_params) -> dict:
        task_spec = {
            "name": "pdf task with frame range",
        }
        response = self._create_task(user, task_spec)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        task_id = response.data["id"]

        task_data = {
            "client_files[0]": copy.deepcopy(self._client_pdf["pdf"]),
            "image_quality": 70,
            **data_params,
        }
        response = self._run_api_v2_tasks_id_data_post(task_id, user, task_data)
        self.assertEqual(response.status_code, status.HTTP_202_ACCEPTED, response.reason_phrase)

        response = self._get_task_creation_status(task_id, user)
        self.assertEqual(response.data["state"], "Finished", response.data.get("message"))

        with ForceLogin(user, self.client):
            response = self.client.get(f"/api/tasks/{task_id}/data/meta")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        return response.json()

    def test_can_create_task_from_pdf_without_stop_frame(self):
        page_count = len(self._client_pdf["image_sizes"])

        data_meta = self._create_task_from_local_pdf(self.admin)

        self.assertEqual(data_meta["size"], page_count)
        self.assertEqual(len(data_meta["frames"]), page_count)

    def test_can_create_task_from_pdf_with_stop_frame(self):
        # Check for regressions on https://github.com/cvat-ai/cvat/issues/11175

        page_count = len(self._client_pdf["image_sizes"])

        for stop_frame in [1, 4]:
            assert stop_frame < page_count

            with self.subTest(stop_frame=stop_frame):
                data_meta = self._create_task_from_local_pdf(self.admin, stop_frame=stop_frame)

                self.assertEqual(data_meta["size"], stop_frame + 1)
                self.assertEqual(len(data_meta["frames"]), stop_frame + 1)
                self.assertEqual(data_meta["stop_frame"], stop_frame)

    def test_can_create_task_from_pdf_with_zero_stop_frame(self):
        # Like for other media types, an explicit 0 means "up to the last frame"
        page_count = len(self._client_pdf["image_sizes"])

        data_meta = self._create_task_from_local_pdf(self.admin, stop_frame=0)

        self.assertEqual(data_meta["size"], page_count)
        self.assertEqual(data_meta["stop_frame"], page_count - 1)

    def test_can_create_task_from_pdf_with_stop_frame_beyond_last_page(self):
        page_count = len(self._client_pdf["image_sizes"])

        data_meta = self._create_task_from_local_pdf(self.admin, stop_frame=page_count + 5)

        self.assertEqual(data_meta["size"], page_count)
        self.assertEqual(data_meta["stop_frame"], page_count - 1)

    def test_can_create_task_from_pdf_with_start_and_stop_frame(self):
        data_meta = self._create_task_from_local_pdf(self.admin, start_frame=1, stop_frame=3)

        self.assertEqual(data_meta["size"], 3)
        self.assertEqual(data_meta["start_frame"], 1)
        self.assertEqual(data_meta["stop_frame"], 3)


class JobAnnotationAPITestCase(ApiTestBase):
    @classmethod
    def setUpTestData(cls):
        create_db_users(cls)

    def _create_task(self, owner, assignee, annotation_format=""):
        dimension = DimensionType.DIM_2D
        data = {
            "name": "my task #1",
            "owner_id": owner.id,
            "assignee_id": assignee.id,
            "overlap": 0,
            "segment_size": 100,
            "labels": [
                {
                    "name": "car",
                    "attributes": [
                        {
                            "name": "model",
                            "mutable": False,
                            "input_type": "select",
                            "default_value": "mazda",
                            "values": ["bmw", "mazda", "renault"],
                        },
                        {
                            "name": "parked",
                            "mutable": True,
                            "input_type": "checkbox",
                            "default_value": "false",
                            "values": [],
                        },
                    ],
                },
                {"name": "person"},
                {
                    "name": "widerface",
                    "attributes": [
                        {
                            "name": "blur",
                            "mutable": False,
                            "input_type": "select",
                            "default_value": "0",
                            "values": ["0", "1", "2"],
                        },
                        {
                            "name": "expression",
                            "mutable": False,
                            "input_type": "select",
                            "default_value": "0",
                            "values": ["0", "1"],
                        },
                        {
                            "name": "illumination",
                            "mutable": False,
                            "input_type": "select",
                            "default_value": "0",
                            "values": ["0", "1"],
                        },
                    ],
                },
            ],
        }
        if annotation_format == "Market-1501 1.0":
            data["labels"] = [
                {
                    "name": "market-1501",
                    "attributes": [
                        {
                            "name": "query",
                            "mutable": False,
                            "input_type": "select",
                            "values": ["True", "False"],
                        },
                        {
                            "name": "camera_id",
                            "mutable": False,
                            "input_type": "number",
                            "values": ["0", "1", "2", "3", "4", "5"],
                        },
                        {
                            "name": "person_id",
                            "mutable": False,
                            "input_type": "number",
                            "values": ["1", "2", "3"],
                        },
                    ],
                }
            ]
        elif annotation_format in ["ICDAR Recognition 1.0", "ICDAR Localization 1.0"]:
            data["labels"] = [
                {
                    "name": "icdar",
                    "attributes": [
                        {
                            "name": "text",
                            "mutable": False,
                            "input_type": "text",
                            "values": ["word_1", "word_2", "word_3"],
                        },
                    ],
                }
            ]
        elif annotation_format in [
            "Datumaro 3D 1.0",
            "Kitti Raw Format 1.0",
            "Sly Point Cloud Format 1.0",
        ]:
            data["labels"] = [{"name": "car"}, {"name": "bus"}]
        elif annotation_format in ["ICDAR Recognition 1.0", "ICDAR Localization 1.0"]:
            data["labels"] = [
                {
                    "name": "icdar",
                    "attributes": [
                        {
                            "name": "text",
                            "mutable": False,
                            "input_type": "text",
                            "values": ["word_1", "word_2", "word_3"],
                        },
                    ],
                }
            ]
        elif annotation_format in ["Kitti Raw Format 1.0", "Sly Point Cloud Format 1.0"]:
            data["labels"] = [{"name": "car"}, {"name": "bus"}]
            dimension = DimensionType.DIM_3D
        elif annotation_format == "ICDAR Segmentation 1.0":
            data["labels"] = [
                {
                    "name": "icdar",
                    "attributes": [
                        {
                            "name": "text",
                            "mutable": False,
                            "input_type": "text",
                            "values": ["word_1", "word_2", "word_3"],
                        },
                        {
                            "name": "index",
                            "mutable": False,
                            "input_type": "number",
                            "values": ["0", "1", "2"],
                        },
                        {
                            "name": "color",
                            "mutable": False,
                            "input_type": "text",
                            "values": ["100 110 240", "10 15 20", "120 128 64"],
                        },
                        {
                            "name": "center",
                            "mutable": False,
                            "input_type": "text",
                            "values": ["1 2", "2 4", "10 45"],
                        },
                    ],
                }
            ]
        elif annotation_format in ["COCO Keypoints 1.0", "Ultralytics YOLO Pose 1.0"]:
            data["labels"] = [
                {
                    "name": "skel",
                    "color": "#5c5eba",
                    "attributes": [],
                    "type": "skeleton",
                    "sublabels": [
                        {"name": "1", "color": "#d12345", "attributes": [], "type": "points"},
                        {"name": "2", "color": "#350dea", "attributes": [], "type": "points"},
                    ],
                    "svg": '<line x1="36.329429626464844" y1="45.98662185668945" x2="59.07190704345703" y2="23.076923370361328" '
                    'stroke="black" data-type="edge" data-node-from="2" stroke-width="0.5" data-node-to="3"></line>'
                    '<line x1="22.61705780029297" y1="25.75250816345215" x2="36.329429626464844" y2="45.98662185668945" '
                    'stroke="black" data-type="edge" data-node-from="1" stroke-width="0.5" data-node-to="2"></line>'
                    '<circle r="1.5" stroke="black" fill="#b3b3b3" cx="22.61705780029297" cy="25.75250816345215" '
                    'stroke-width="0.1" data-type="element node" data-element-id="1" data-node-id="1" data-label-name="1">'
                    '</circle><circle r="1.5" stroke="black" fill="#b3b3b3" cx="36.329429626464844" cy="45.98662185668945" '
                    'stroke-width="0.1" data-type="element node" data-element-id="2" data-node-id="2" data-label-name="2"></circle>',
                }
            ]
        elif annotation_format == "Cityscapes 1.0":
            data["labels"] = [
                {
                    "name": "car",
                    "color": "#00AFF0",
                    "attributes": [],
                },
                {"name": "background", "color": "#000000", "attributes": []},
            ]

        with ForceLogin(owner, self.client):
            response = self.client.post("/api/tasks", data=data, format="json")
            self.assertEqual(
                response.status_code, status.HTTP_201_CREATED, f"Reason:\n{pformat(response.data)}"
            )
            tid = response.data["id"]

            images = {
                "client_files[0]": generate_random_image_file("test_1.jpg")[1],
                "client_files[1]": generate_random_image_file("test_2.jpg")[1],
                "client_files[2]": generate_random_image_file("test_3.jpg")[1],
                "client_files[4]": generate_random_image_file("test_4.jpg")[1],
                "client_files[5]": generate_random_image_file("test_5.jpg")[1],
                "client_files[6]": generate_random_image_file("test_6.jpg")[1],
                "client_files[7]": generate_random_image_file("test_7.jpg")[1],
                "client_files[8]": generate_random_image_file("test_8.jpg")[1],
                "client_files[9]": generate_random_image_file("test_9.jpg")[1],
                "image_quality": 75,
                "frame_filter": "step=3",
            }
            if dimension == DimensionType.DIM_3D:
                images = {
                    "client_files[0]": open(
                        ASSETS_DIR
                        / (
                            "test_pointcloud_pcd.zip"
                            if annotation_format == "Sly Point Cloud Format 1.0"
                            else "test_velodyne_points.zip"
                        ),
                        "rb",
                    ),
                    "image_quality": 100,
                }

            response = self.client.post(f"/api/tasks/{tid}/data", data=images)
            self.assertEqual(response.status_code, status.HTTP_202_ACCEPTED)

            rq_id = response.data["rq_id"]
            response = self.client.get(f"/api/requests/{rq_id}")
            rqjob_status, msg = response.data["status"], response.data["message"]
            self.assertEqual(rqjob_status, "finished", f"Message: {msg}")

            response = self.client.get(f"/api/tasks/{tid}")
            task = response.data

            if 200 <= response.status_code < 400:
                labels_response = list(
                    get_paginated_collection(
                        lambda page: self.client.get(
                            "/api/labels",
                            query_params={"task_id": response.data["id"], "page": page},
                        )
                    )
                )
                response.data["labels"] = labels_response

            jobs = get_paginated_collection(
                lambda page: self.client.get(
                    "/api/jobs", query_params={"task_id": tid, "page": page}
                )
            )

        return (task, jobs)

    @staticmethod
    def _get_default_attr_values(task):
        default_attr_values = {}
        for label in task["labels"]:
            default_attr_values[label["id"]] = {
                "mutable": [],
                "immutable": [],
                "all": [],
            }
            for attr in label["attributes"]:
                default_value = {
                    "spec_id": attr["id"],
                    "value": attr["default_value"],
                }
                if attr["mutable"]:
                    default_attr_values[label["id"]]["mutable"].append(default_value)
                else:
                    default_attr_values[label["id"]]["immutable"].append(default_value)
                default_attr_values[label["id"]]["all"].append(default_value)
        return default_attr_values

    def _put_api_v2_jobs_id_data(self, jid, user, data):
        with ForceLogin(user, self.client):
            response = self.client.put(f"/api/jobs/{jid}/annotations", data=data, format="json")

        return response

    def _get_api_v2_jobs_id_data(self, jid, user):
        with ForceLogin(user, self.client):
            response = self.client.get(f"/api/jobs/{jid}/annotations")

        return response

    def _delete_api_v2_jobs_id_data(self, jid, user):
        with ForceLogin(user, self.client):
            response = self.client.delete(f"/api/jobs/{jid}/annotations", format="json")

        return response

    def _patch_api_v2_jobs_id_data(self, jid, user, action, data):
        with ForceLogin(user, self.client):
            response = self.client.patch(
                f"/api/jobs/{jid}/annotations",
                query_params={"action": action},
                data=data,
                format="json",
            )

        return response

    def _check_response(self, response, data):
        if not response.status_code in [status.HTTP_403_FORBIDDEN, status.HTTP_401_UNAUTHORIZED]:
            check_annotation_response(self, response, data)

    def _run_api_v2_jobs_id_annotations(self, owner, assignee, annotator):
        task, jobs = self._create_task(owner, assignee)
        if annotator:
            HTTP_200_OK = status.HTTP_200_OK
            HTTP_204_NO_CONTENT = status.HTTP_204_NO_CONTENT
            HTTP_400_BAD_REQUEST = status.HTTP_400_BAD_REQUEST
        else:
            HTTP_200_OK = status.HTTP_401_UNAUTHORIZED
            HTTP_204_NO_CONTENT = status.HTTP_401_UNAUTHORIZED
            HTTP_400_BAD_REQUEST = status.HTTP_401_UNAUTHORIZED

        job = jobs[0]
        data = {"version": 0, "tags": [], "shapes": [], "tracks": []}
        response = self._put_api_v2_jobs_id_data(job["id"], annotator, data)
        self.assertEqual(response.status_code, HTTP_200_OK)

        data = {
            "version": 1,
            "tags": [
                {
                    "frame": 0,
                    "label_id": task["labels"][0]["id"],
                    "group": 0,
                    "source": "manual",
                    "attributes": [],
                }
            ],
            "shapes": [
                {
                    "frame": 0,
                    "label_id": task["labels"][0]["id"],
                    "group": 0,
                    "source": "manual",
                    "score": 1.0,
                    "attributes": [
                        {
                            "spec_id": task["labels"][0]["attributes"][0]["id"],
                            "value": task["labels"][0]["attributes"][0]["values"][0],
                        },
                        {
                            "spec_id": task["labels"][0]["attributes"][1]["id"],
                            "value": task["labels"][0]["attributes"][1]["default_value"],
                        },
                    ],
                    "points": [1.0, 2.1, 100, 300.222],
                    "type": "rectangle",
                    "occluded": False,
                },
                {
                    "frame": 2,
                    "label_id": task["labels"][1]["id"],
                    "group": 0,
                    "source": "manual",
                    "score": 1.0,
                    "attributes": [],
                    "points": [2.0, 2.1, 100, 300.222, 400, 500, 1, 3],
                    "type": "polygon",
                    "occluded": False,
                },
            ],
            "tracks": [
                {
                    "frame": 0,
                    "label_id": task["labels"][0]["id"],
                    "group": 0,
                    "source": "manual",
                    "attributes": [
                        {
                            "spec_id": task["labels"][0]["attributes"][0]["id"],
                            "value": task["labels"][0]["attributes"][0]["values"][0],
                        },
                    ],
                    "shapes": [
                        {
                            "frame": 0,
                            "points": [1.0, 2.1, 100, 300.222],
                            "type": "rectangle",
                            "occluded": False,
                            "outside": False,
                            "attributes": [
                                {
                                    "spec_id": task["labels"][0]["attributes"][1]["id"],
                                    "value": task["labels"][0]["attributes"][1]["default_value"],
                                },
                            ],
                        },
                        {
                            "frame": 2,
                            "attributes": [],
                            "points": [2.0, 2.1, 100, 300.222],
                            "type": "rectangle",
                            "occluded": True,
                            "outside": True,
                        },
                    ],
                },
                {
                    "frame": 2,
                    "label_id": task["labels"][1]["id"],
                    "group": 0,
                    "source": "manual",
                    "attributes": [],
                    "shapes": [
                        {
                            "frame": 2,
                            "attributes": [],
                            "points": [1.0, 2.1, 100, 300.222],
                            "type": "rectangle",
                            "occluded": False,
                            "outside": False,
                        }
                    ],
                },
            ],
        }

        default_attr_values = self._get_default_attr_values(task)
        response = self._put_api_v2_jobs_id_data(job["id"], annotator, data)
        data["version"] += 1  # need to update the version
        self.assertEqual(response.status_code, HTTP_200_OK)
        self._check_response(response, data)

        response = self._get_api_v2_jobs_id_data(job["id"], annotator)
        self.assertEqual(response.status_code, HTTP_200_OK)
        # server should add default attribute values if input data doesn't contain it
        data["tags"][0]["attributes"] = default_attr_values[data["tags"][0]["label_id"]]["all"]
        data["tracks"][0]["shapes"][1]["attributes"] = default_attr_values[
            data["tracks"][0]["label_id"]
        ]["mutable"]
        self._check_response(response, data)

        response = self._delete_api_v2_jobs_id_data(job["id"], annotator)
        data["version"] += 1  # need to update the version
        self.assertEqual(response.status_code, HTTP_204_NO_CONTENT)

        data = {"version": data["version"], "tags": [], "shapes": [], "tracks": []}
        response = self._get_api_v2_jobs_id_data(job["id"], annotator)
        self.assertEqual(response.status_code, HTTP_200_OK)
        self._check_response(response, data)

        data = {
            "version": data["version"],
            "tags": [
                {
                    "frame": 0,
                    "label_id": task["labels"][0]["id"],
                    "group": 0,
                    "source": "manual",
                    "attributes": [],
                }
            ],
            "shapes": [
                {
                    "frame": 0,
                    "label_id": task["labels"][0]["id"],
                    "group": 0,
                    "source": "manual",
                    "score": 1.0,
                    "attributes": [
                        {
                            "spec_id": task["labels"][0]["attributes"][0]["id"],
                            "value": task["labels"][0]["attributes"][0]["values"][0],
                        },
                        {
                            "spec_id": task["labels"][0]["attributes"][1]["id"],
                            "value": task["labels"][0]["attributes"][1]["default_value"],
                        },
                    ],
                    "points": [1.0, 2.1, 100, 300.222],
                    "type": "rectangle",
                    "occluded": False,
                },
                {
                    "frame": 1,
                    "label_id": task["labels"][1]["id"],
                    "group": 0,
                    "source": "manual",
                    "score": 1.0,
                    "attributes": [],
                    "points": [2.0, 2.1, 100, 300.222, 400, 500, 1, 3],
                    "type": "polygon",
                    "occluded": False,
                },
            ],
            "tracks": [
                {
                    "frame": 0,
                    "label_id": task["labels"][0]["id"],
                    "group": 0,
                    "source": "manual",
                    "attributes": [
                        {
                            "spec_id": task["labels"][0]["attributes"][0]["id"],
                            "value": task["labels"][0]["attributes"][0]["values"][0],
                        },
                    ],
                    "shapes": [
                        {
                            "frame": 0,
                            "points": [1.0, 2.1, 100, 300.222],
                            "type": "rectangle",
                            "occluded": False,
                            "outside": False,
                            "attributes": [
                                {
                                    "spec_id": task["labels"][0]["attributes"][1]["id"],
                                    "value": task["labels"][0]["attributes"][1]["default_value"],
                                },
                            ],
                        },
                        {
                            "frame": 1,
                            "attributes": [],
                            "points": [2.0, 2.1, 100, 300.222],
                            "type": "rectangle",
                            "occluded": True,
                            "outside": True,
                        },
                    ],
                },
                {
                    "frame": 1,
                    "label_id": task["labels"][1]["id"],
                    "group": 0,
                    "source": "manual",
                    "attributes": [],
                    "shapes": [
                        {
                            "frame": 1,
                            "attributes": [],
                            "points": [1.0, 2.1, 100, 300.222],
                            "type": "rectangle",
                            "occluded": False,
                            "outside": False,
                        }
                    ],
                },
            ],
        }
        response = self._patch_api_v2_jobs_id_data(job["id"], annotator, "create", data)
        data["version"] += 1
        self.assertEqual(response.status_code, HTTP_200_OK)
        self._check_response(response, data)

        response = self._get_api_v2_jobs_id_data(job["id"], annotator)
        self.assertEqual(response.status_code, HTTP_200_OK)
        # server should add default attribute values if input data doesn't contain it
        data["tags"][0]["attributes"] = default_attr_values[data["tags"][0]["label_id"]]["all"]
        data["tracks"][0]["shapes"][1]["attributes"] = default_attr_values[
            data["tracks"][0]["label_id"]
        ]["mutable"]
        self._check_response(response, data)

        data = response.data
        if not response.status_code in [status.HTTP_403_FORBIDDEN, status.HTTP_401_UNAUTHORIZED]:
            data["tags"][0]["label_id"] = task["labels"][0]["id"]
            data["shapes"][0]["points"] = [1, 2, 3.0, 100, 120, 1, 2, 4.0]
            data["shapes"][0]["type"] = "polygon"
            data["tracks"][0]["group"] = 10
            data["tracks"][0]["shapes"][0]["outside"] = False
            data["tracks"][0]["shapes"][0]["occluded"] = False

        response = self._patch_api_v2_jobs_id_data(job["id"], annotator, "update", data)
        data["version"] = data.get("version", 0) + 1  # need to update the version
        self.assertEqual(response.status_code, HTTP_200_OK)
        self._check_response(response, data)

        response = self._get_api_v2_jobs_id_data(job["id"], annotator)
        self.assertEqual(response.status_code, HTTP_200_OK)
        self._check_response(response, data)

        response = self._patch_api_v2_jobs_id_data(job["id"], annotator, "delete", data)
        data["version"] += 1  # need to update the version
        self.assertEqual(response.status_code, HTTP_200_OK)
        self._check_response(response, data)

        data = {"version": data["version"], "tags": [], "shapes": [], "tracks": []}
        response = self._get_api_v2_jobs_id_data(job["id"], annotator)
        self.assertEqual(response.status_code, HTTP_200_OK)
        self._check_response(response, data)

        data = {
            "version": data["version"],
            "tags": [
                {
                    "frame": 0,
                    "label_id": 11010101,
                    "group": 0,
                    "source": "manual",
                    "attributes": [],
                }
            ],
            "shapes": [
                {
                    "frame": 0,
                    "label_id": task["labels"][0]["id"],
                    "group": 0,
                    "source": "manual",
                    "score": 1.0,
                    "attributes": [
                        {
                            "spec_id": 32234234,
                            "value": task["labels"][0]["attributes"][0]["values"][0],
                        },
                        {
                            "spec_id": task["labels"][0]["attributes"][1]["id"],
                            "value": task["labels"][0]["attributes"][0]["default_value"],
                        },
                    ],
                    "points": [1.0, 2.1, 100, 300.222],
                    "type": "rectangle",
                    "occluded": False,
                },
                {
                    "frame": 1,
                    "label_id": 1212121,
                    "group": 0,
                    "source": "manual",
                    "score": 1.0,
                    "attributes": [],
                    "points": [2.0, 2.1, 100, 300.222, 400, 500, 1, 3],
                    "type": "polygon",
                    "occluded": False,
                },
            ],
            "tracks": [
                {
                    "frame": 0,
                    "label_id": 0,
                    "group": 0,
                    "source": "manual",
                    "attributes": [],
                    "shapes": [
                        {
                            "frame": 0,
                            "points": [1.0, 2.1, 100, 300.222],
                            "type": "rectangle",
                            "occluded": False,
                            "outside": False,
                            "attributes": [
                                {
                                    "spec_id": 10000,
                                    "value": task["labels"][0]["attributes"][0]["values"][0],
                                },
                                {
                                    "spec_id": task["labels"][0]["attributes"][1]["id"],
                                    "value": task["labels"][0]["attributes"][1]["default_value"],
                                },
                            ],
                        },
                        {
                            "frame": 1,
                            "attributes": [],
                            "points": [2.0, 2.1, 100, 300.222],
                            "type": "rectangle",
                            "occluded": True,
                            "outside": True,
                        },
                    ],
                },
                {
                    "frame": 1,
                    "label_id": task["labels"][1]["id"],
                    "group": 0,
                    "source": "manual",
                    "attributes": [],
                    "shapes": [
                        {
                            "frame": 1,
                            "attributes": [],
                            "points": [1.0, 2.1, 100, 300.222],
                            "type": "rectangle",
                            "occluded": False,
                            "outside": False,
                        }
                    ],
                },
            ],
        }
        response = self._patch_api_v2_jobs_id_data(job["id"], annotator, "create", data)
        self.assertEqual(response.status_code, HTTP_400_BAD_REQUEST)

    def test_api_v2_jobs_id_annotations_admin(self):
        self._run_api_v2_jobs_id_annotations(self.admin, self.assignee, self.assignee)

    def test_api_v2_jobs_id_annotations_user(self):
        self._run_api_v2_jobs_id_annotations(self.user, self.user, self.user)

    def test_api_v2_jobs_id_annotations_somebody(self):
        _, jobs = self._create_task(self.user, self.user)
        job = jobs[0]
        data = {"version": 0, "tags": [], "shapes": [], "tracks": []}

        response = self._get_api_v2_jobs_id_data(job["id"], self.somebody)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

        response = self._put_api_v2_jobs_id_data(job["id"], self.somebody, data)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

        response = self._patch_api_v2_jobs_id_data(job["id"], self.somebody, "create", data)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

        response = self._delete_api_v2_jobs_id_data(job["id"], self.somebody)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_api_v2_jobs_id_annotations_no_auth(self):
        self._run_api_v2_jobs_id_annotations(self.user, self.user, None)


class TaskAnnotationAPITestCase(ExportApiTestBase, ImportApiTestBase, JobAnnotationAPITestCase):
    def _put_api_v2_tasks_id_annotations(self, pk, user, data):
        with ForceLogin(user, self.client):
            response = self.client.put(f"/api/tasks/{pk}/annotations", data=data, format="json")

        return response

    def _get_api_v2_tasks_id_annotations(self, pk, user):
        with ForceLogin(user, self.client):
            response = self.client.get(f"/api/tasks/{pk}/annotations")

        return response

    def _delete_api_v2_tasks_id_annotations(self, pk, user):
        with ForceLogin(user, self.client):
            response = self.client.delete(f"/api/tasks/{pk}/annotations", format="json")

        return response

    def _patch_api_v2_tasks_id_annotations(self, pk, user, action, data):
        with ForceLogin(user, self.client):
            response = self.client.patch(
                f"/api/tasks/{pk}/annotations",
                query_params={"action": action},
                data=data,
                format="json",
            )

        return response

    def _get_formats(self, user):
        with ForceLogin(user, self.client):
            response = self.client.get(path="/api/server/annotation/formats")
        return response

    def _run_api_v2_tasks_id_annotations(self, owner, assignee):
        task, _ = self._create_task(owner, assignee)
        HTTP_200_OK = status.HTTP_200_OK
        HTTP_204_NO_CONTENT = status.HTTP_204_NO_CONTENT
        HTTP_400_BAD_REQUEST = status.HTTP_400_BAD_REQUEST

        data = {"version": 0, "tags": [], "shapes": [], "tracks": []}
        response = self._put_api_v2_tasks_id_annotations(task["id"], owner, data)
        data["version"] += 1
        self.assertEqual(response.status_code, HTTP_200_OK)

        data = {
            "version": data["version"],
            "tags": [
                {
                    "frame": 0,
                    "label_id": task["labels"][0]["id"],
                    "group": 0,
                    "source": "manual",
                    "attributes": [],
                }
            ],
            "shapes": [
                {
                    "frame": 0,
                    "label_id": task["labels"][0]["id"],
                    "group": 0,
                    "source": "manual",
                    "score": 1.0,
                    "attributes": [
                        {
                            "spec_id": task["labels"][0]["attributes"][0]["id"],
                            "value": task["labels"][0]["attributes"][0]["values"][0],
                        },
                        {
                            "spec_id": task["labels"][0]["attributes"][1]["id"],
                            "value": task["labels"][0]["attributes"][0]["default_value"],
                        },
                    ],
                    "points": [1.0, 2.1, 100, 300.222],
                    "type": "rectangle",
                    "occluded": False,
                },
                {
                    "frame": 1,
                    "label_id": task["labels"][1]["id"],
                    "group": 0,
                    "source": "manual",
                    "score": 1.0,
                    "attributes": [],
                    "points": [2.0, 2.1, 100, 300.222, 400, 500, 1, 3],
                    "type": "polygon",
                    "occluded": False,
                },
            ],
            "tracks": [
                {
                    "frame": 0,
                    "label_id": task["labels"][0]["id"],
                    "group": 0,
                    "source": "manual",
                    "attributes": [
                        {
                            "spec_id": task["labels"][0]["attributes"][0]["id"],
                            "value": task["labels"][0]["attributes"][0]["values"][0],
                        },
                    ],
                    "shapes": [
                        {
                            "frame": 0,
                            "points": [1.0, 2.1, 100, 300.222],
                            "type": "rectangle",
                            "occluded": False,
                            "outside": False,
                            "attributes": [
                                {
                                    "spec_id": task["labels"][0]["attributes"][1]["id"],
                                    "value": task["labels"][0]["attributes"][1]["default_value"],
                                }
                            ],
                        },
                        {
                            "frame": 1,
                            "attributes": [],
                            "points": [2.0, 2.1, 100, 300.222],
                            "type": "rectangle",
                            "occluded": True,
                            "outside": True,
                        },
                    ],
                },
                {
                    "frame": 1,
                    "label_id": task["labels"][1]["id"],
                    "group": 0,
                    "source": "manual",
                    "attributes": [],
                    "shapes": [
                        {
                            "frame": 1,
                            "attributes": [],
                            "points": [1.0, 2.1, 100, 300.222],
                            "type": "rectangle",
                            "occluded": False,
                            "outside": False,
                        }
                    ],
                },
            ],
        }
        response = self._put_api_v2_tasks_id_annotations(task["id"], owner, data)
        data["version"] += 1

        self.assertEqual(response.status_code, HTTP_200_OK)
        self._check_response(response, data)

        default_attr_values = self._get_default_attr_values(task)
        response = self._get_api_v2_tasks_id_annotations(task["id"], owner)
        # server should add default attribute values if input data doesn't contain it
        data["tags"][0]["attributes"] = default_attr_values[data["tags"][0]["label_id"]]["all"]
        data["tracks"][0]["shapes"][1]["attributes"] = default_attr_values[
            data["tracks"][0]["label_id"]
        ]["mutable"]
        self.assertEqual(response.status_code, HTTP_200_OK)
        self._check_response(response, data)

        response = self._delete_api_v2_tasks_id_annotations(task["id"], owner)
        data["version"] += 1
        self.assertEqual(response.status_code, HTTP_204_NO_CONTENT)

        data = {"version": data["version"], "tags": [], "shapes": [], "tracks": []}
        response = self._get_api_v2_tasks_id_annotations(task["id"], owner)
        self.assertEqual(response.status_code, HTTP_200_OK)
        self._check_response(response, data)

        data = {
            "version": data["version"],
            "tags": [
                {
                    "frame": 0,
                    "label_id": task["labels"][0]["id"],
                    "group": 0,
                    "source": "manual",
                    "attributes": [],
                }
            ],
            "shapes": [
                {
                    "frame": 0,
                    "label_id": task["labels"][0]["id"],
                    "group": 0,
                    "source": "manual",
                    "score": 1.0,
                    "attributes": [
                        {
                            "spec_id": task["labels"][0]["attributes"][0]["id"],
                            "value": task["labels"][0]["attributes"][0]["values"][0],
                        },
                        {
                            "spec_id": task["labels"][0]["attributes"][1]["id"],
                            "value": task["labels"][0]["attributes"][0]["default_value"],
                        },
                    ],
                    "points": [1.0, 2.1, 100, 300.222],
                    "type": "rectangle",
                    "occluded": False,
                },
                {
                    "frame": 1,
                    "label_id": task["labels"][1]["id"],
                    "group": 0,
                    "source": "manual",
                    "score": 1.0,
                    "attributes": [],
                    "points": [2.0, 2.1, 100, 300.222, 400, 500, 1, 3],
                    "type": "polygon",
                    "occluded": False,
                },
            ],
            "tracks": [
                {
                    "frame": 0,
                    "label_id": task["labels"][0]["id"],
                    "group": 0,
                    "source": "manual",
                    "attributes": [
                        {
                            "spec_id": task["labels"][0]["attributes"][0]["id"],
                            "value": task["labels"][0]["attributes"][0]["values"][0],
                        },
                    ],
                    "shapes": [
                        {
                            "frame": 0,
                            "points": [1.0, 2.1, 100, 300.222],
                            "type": "rectangle",
                            "occluded": False,
                            "outside": False,
                            "attributes": [
                                {
                                    "spec_id": task["labels"][0]["attributes"][1]["id"],
                                    "value": task["labels"][0]["attributes"][1]["default_value"],
                                }
                            ],
                        },
                        {
                            "frame": 1,
                            "attributes": [],
                            "points": [2.0, 2.1, 100, 300.222],
                            "type": "rectangle",
                            "occluded": True,
                            "outside": True,
                        },
                    ],
                },
                {
                    "frame": 1,
                    "label_id": task["labels"][1]["id"],
                    "group": 0,
                    "source": "manual",
                    "attributes": [],
                    "shapes": [
                        {
                            "frame": 1,
                            "attributes": [],
                            "points": [1.0, 2.1, 100, 300.222],
                            "type": "rectangle",
                            "occluded": False,
                            "outside": False,
                        }
                    ],
                },
            ],
        }
        response = self._patch_api_v2_tasks_id_annotations(task["id"], owner, "create", data)
        data["version"] += 1
        self.assertEqual(response.status_code, HTTP_200_OK)
        self._check_response(response, data)

        response = self._get_api_v2_tasks_id_annotations(task["id"], owner)
        # server should add default attribute values if input data doesn't contain it
        data["tags"][0]["attributes"] = default_attr_values[data["tags"][0]["label_id"]]["all"]
        data["tracks"][0]["shapes"][1]["attributes"] = default_attr_values[
            data["tracks"][0]["label_id"]
        ]["mutable"]
        self.assertEqual(response.status_code, HTTP_200_OK)
        self._check_response(response, data)

        data = response.data
        if not response.status_code in [status.HTTP_403_FORBIDDEN, status.HTTP_401_UNAUTHORIZED]:
            data["tags"][0]["label_id"] = task["labels"][0]["id"]
            data["shapes"][0]["points"] = [1, 2, 3.0, 100, 120, 1, 2, 4.0]
            data["shapes"][0]["type"] = "polygon"
            data["tracks"][0]["group"] = 10
            data["tracks"][0]["shapes"][0]["outside"] = False
            data["tracks"][0]["shapes"][0]["occluded"] = False

        response = self._patch_api_v2_tasks_id_annotations(task["id"], owner, "update", data)
        data["version"] = data.get("version", 0) + 1
        self.assertEqual(response.status_code, HTTP_200_OK)
        self._check_response(response, data)

        response = self._get_api_v2_tasks_id_annotations(task["id"], owner)
        self.assertEqual(response.status_code, HTTP_200_OK)
        self._check_response(response, data)

        response = self._patch_api_v2_tasks_id_annotations(task["id"], owner, "delete", data)
        data["version"] += 1
        self.assertEqual(response.status_code, HTTP_200_OK)
        self._check_response(response, data)

        data = {"version": data["version"], "tags": [], "shapes": [], "tracks": []}
        response = self._get_api_v2_tasks_id_annotations(task["id"], owner)
        self.assertEqual(response.status_code, HTTP_200_OK)
        self._check_response(response, data)

        data = {
            "version": data["version"],
            "tags": [
                {
                    "frame": 0,
                    "label_id": 11010101,
                    "group": 0,
                    "source": "manual",
                    "attributes": [],
                }
            ],
            "shapes": [
                {
                    "frame": 0,
                    "label_id": task["labels"][0]["id"],
                    "group": 0,
                    "source": "manual",
                    "score": 1.0,
                    "attributes": [
                        {
                            "spec_id": 32234234,
                            "value": task["labels"][0]["attributes"][0]["values"][0],
                        },
                        {
                            "spec_id": task["labels"][0]["attributes"][1]["id"],
                            "value": task["labels"][0]["attributes"][0]["default_value"],
                        },
                    ],
                    "points": [1.0, 2.1, 100, 300.222],
                    "type": "rectangle",
                    "occluded": False,
                },
                {
                    "frame": 1,
                    "label_id": 1212121,
                    "group": 0,
                    "source": "manual",
                    "score": 1.0,
                    "attributes": [],
                    "points": [2.0, 2.1, 100, 300.222, 400, 500, 1, 3],
                    "type": "polygon",
                    "occluded": False,
                },
            ],
            "tracks": [
                {
                    "frame": 0,
                    "label_id": 0,
                    "group": 0,
                    "source": "manual",
                    "attributes": [],
                    "shapes": [
                        {
                            "frame": 0,
                            "points": [1.0, 2.1, 100, 300.222],
                            "type": "rectangle",
                            "occluded": False,
                            "outside": False,
                            "attributes": [
                                {
                                    "spec_id": 10000,
                                    "value": task["labels"][0]["attributes"][0]["values"][0],
                                },
                                {
                                    "spec_id": task["labels"][0]["attributes"][1]["id"],
                                    "value": task["labels"][0]["attributes"][0]["default_value"],
                                },
                            ],
                        },
                        {
                            "frame": 1,
                            "attributes": [],
                            "points": [2.0, 2.1, 100, 300.222],
                            "type": "rectangle",
                            "occluded": True,
                            "outside": True,
                        },
                    ],
                },
                {
                    "frame": 1,
                    "label_id": task["labels"][1]["id"],
                    "group": 0,
                    "source": "manual",
                    "attributes": [],
                    "shapes": [
                        {
                            "frame": 1,
                            "attributes": [],
                            "points": [1.0, 2.1, 100, 300.222],
                            "type": "rectangle",
                            "occluded": False,
                            "outside": False,
                        }
                    ],
                },
            ],
        }
        response = self._patch_api_v2_tasks_id_annotations(task["id"], owner, "create", data)
        self.assertEqual(response.status_code, HTTP_400_BAD_REQUEST)

    def _run_api_v2_tasks_id_annotations_dump_load(self, owner):
        if owner:
            HTTP_200_OK = status.HTTP_200_OK
            HTTP_204_NO_CONTENT = status.HTTP_204_NO_CONTENT
        else:
            HTTP_200_OK = status.HTTP_401_UNAUTHORIZED
            HTTP_204_NO_CONTENT = status.HTTP_401_UNAUTHORIZED

        def _get_initial_annotation(annotation_format):
            if annotation_format not in [
                "Market-1501 1.0",
                "ICDAR Recognition 1.0",
                "ICDAR Localization 1.0",
                "ICDAR Segmentation 1.0",
                "Kitti Raw Format 1.0",
                "Sly Point Cloud Format 1.0",
                "Datumaro 3D 1.0",
                "COCO Keypoints 1.0",
                "Ultralytics YOLO Pose 1.0",
                "Cityscapes 1.0",
            ]:
                rectangle_tracks_with_attrs = [
                    {
                        "frame": 0,
                        "label_id": task["labels"][0]["id"],
                        "group": 0,
                        "source": "manual",
                        "attributes": [
                            {
                                "spec_id": task["labels"][0]["attributes"][0]["id"],
                                "value": task["labels"][0]["attributes"][0]["values"][0],
                            },
                        ],
                        "shapes": [
                            {
                                "frame": 0,
                                "points": [1.0, 2.1, 50.1, 30.22],
                                "type": "rectangle",
                                "occluded": False,
                                "outside": False,
                                "attributes": [
                                    {
                                        "spec_id": task["labels"][0]["attributes"][1]["id"],
                                        "value": task["labels"][0]["attributes"][1][
                                            "default_value"
                                        ],
                                    }
                                ],
                            },
                            {
                                "frame": 1,
                                "points": [2.0, 2.1, 77.2, 36.22],
                                "type": "rectangle",
                                "occluded": True,
                                "outside": False,
                                "attributes": [
                                    {
                                        "spec_id": task["labels"][0]["attributes"][1]["id"],
                                        "value": task["labels"][0]["attributes"][1][
                                            "default_value"
                                        ],
                                    }
                                ],
                            },
                            {
                                "frame": 2,
                                "points": [2.0, 2.1, 77.2, 36.22],
                                "type": "rectangle",
                                "occluded": True,
                                "outside": True,
                                "attributes": [
                                    {
                                        "spec_id": task["labels"][0]["attributes"][1]["id"],
                                        "value": task["labels"][0]["attributes"][1][
                                            "default_value"
                                        ],
                                    }
                                ],
                            },
                        ],
                    }
                ]
                rectangle_tracks_wo_attrs = [
                    {
                        "frame": 0,
                        "label_id": task["labels"][1]["id"],
                        "group": 0,
                        "source": "manual",
                        "attributes": [],
                        "shapes": [
                            {
                                "frame": 0,
                                "attributes": [],
                                "points": [1.0, 2.1, 50.2, 36.6],
                                "type": "rectangle",
                                "occluded": False,
                                "outside": False,
                            },
                            {
                                "frame": 1,
                                "attributes": [],
                                "points": [1.0, 2.1, 51, 36.6],
                                "type": "rectangle",
                                "occluded": False,
                                "outside": False,
                            },
                            {
                                "frame": 2,
                                "attributes": [],
                                "points": [1.0, 2.1, 51, 36.6],
                                "type": "rectangle",
                                "occluded": False,
                                "outside": True,
                            },
                        ],
                    }
                ]
                polygon_tracks_wo_attrs = [
                    {
                        "frame": 0,
                        "label_id": task["labels"][1]["id"],
                        "group": 0,
                        "source": "manual",
                        "attributes": [],
                        "shapes": [
                            {
                                "frame": 0,
                                "attributes": [],
                                "points": [1.0, 2.1, 50.2, 36.6, 7.0, 10.0],
                                "type": "polygon",
                                "occluded": False,
                                "outside": False,
                            },
                            {
                                "frame": 1,
                                "attributes": [],
                                "points": [1.0, 2.1, 51, 36.6, 8.0, 11.0],
                                "type": "polygon",
                                "occluded": False,
                                "outside": True,
                            },
                            {
                                "frame": 2,
                                "attributes": [],
                                "points": [1.0, 2.1, 51, 36.6, 14.0, 15.0],
                                "type": "polygon",
                                "occluded": False,
                                "outside": False,
                            },
                        ],
                    }
                ]

                rectangle_shapes_with_attrs = [
                    {
                        "frame": 0,
                        "label_id": task["labels"][0]["id"],
                        "group": 0,
                        "source": "manual",
                        "score": 1.0,
                        "attributes": [
                            {
                                "spec_id": task["labels"][0]["attributes"][0]["id"],
                                "value": task["labels"][0]["attributes"][0]["values"][0],
                            },
                            {
                                "spec_id": task["labels"][0]["attributes"][1]["id"],
                                "value": task["labels"][0]["attributes"][1]["default_value"],
                            },
                        ],
                        "points": [1.0, 2.1, 10.6, 53.22],
                        "type": "rectangle",
                        "occluded": False,
                        "outside": False,
                        "z_order": 0.0,
                        "rotation": 0.0,
                        "elements": [],
                    }
                ]

                rectangle_shapes_with_wider_attrs = [
                    {
                        "frame": 0,
                        "label_id": task["labels"][2]["id"],
                        "group": 0,
                        "source": "manual",
                        "score": 1.0,
                        "attributes": [
                            {
                                "spec_id": task["labels"][2]["attributes"][0]["id"],
                                "value": task["labels"][2]["attributes"][0]["default_value"],
                            },
                            {
                                "spec_id": task["labels"][2]["attributes"][1]["id"],
                                "value": task["labels"][2]["attributes"][1]["values"][1],
                            },
                            {
                                "spec_id": task["labels"][2]["attributes"][2]["id"],
                                "value": task["labels"][2]["attributes"][2]["default_value"],
                            },
                        ],
                        "points": [1.0, 2.1, 10.6, 53.22],
                        "type": "rectangle",
                        "occluded": False,
                        "outside": False,
                        "z_order": 0.0,
                        "rotation": 0,
                        "elements": [],
                    }
                ]

                rectangle_shapes_wo_attrs = [
                    {
                        "frame": 1,
                        "label_id": task["labels"][1]["id"],
                        "group": 0,
                        "source": "manual",
                        "score": 1.0,
                        "attributes": [],
                        "points": [2.0, 2.1, 40, 50.7],
                        "type": "rectangle",
                        "occluded": False,
                        "outside": False,
                        "z_order": 0.0,
                        "rotation": 0.0,
                        "elements": [],
                    }
                ]

                polygon_shapes_wo_attrs = [
                    {
                        "frame": 1,
                        "label_id": task["labels"][1]["id"],
                        "group": 0,
                        "source": "manual",
                        "score": 1.0,
                        "attributes": [],
                        "points": [2.0, 2.1, 100, 30.22, 40, 77, 1, 3],
                        "type": "polygon",
                        "occluded": False,
                        "outside": False,
                        "z_order": 0.0,
                        "rotation": 0.0,
                        "elements": [],
                    }
                ]

                polygon_shapes_with_attrs = [
                    {
                        "frame": 2,
                        "label_id": task["labels"][0]["id"],
                        "group": 1,
                        "source": "manual",
                        "score": 1.0,
                        "attributes": [
                            {
                                "spec_id": task["labels"][0]["attributes"][0]["id"],
                                "value": task["labels"][0]["attributes"][0]["values"][1],
                            },
                            {
                                "spec_id": task["labels"][0]["attributes"][1]["id"],
                                "value": task["labels"][0]["attributes"][1]["default_value"],
                            },
                        ],
                        "points": [20.0, 0.1, 10, 3.22, 4, 7, 10, 30, 1, 2, 4.44, 5.55],
                        "type": "polygon",
                        "occluded": True,
                        "outside": False,
                        "z_order": 0.0,
                        "rotation": 0.0,
                        "elements": [],
                    },
                    {
                        "frame": 2,
                        "label_id": task["labels"][1]["id"],
                        "group": 1,
                        "source": "manual",
                        "attributes": [],
                        "points": [4, 7, 10, 30, 4, 5.55],
                        "type": "polygon",
                        "occluded": False,
                        "outside": False,
                        "z_order": 0.0,
                        "rotation": 0.0,
                        "elements": [],
                    },
                ]

                points_wo_attrs = [
                    {
                        "frame": 1,
                        "label_id": task["labels"][1]["id"],
                        "group": 0,
                        "source": "manual",
                        "score": 1.0,
                        "attributes": [],
                        "points": [20.0, 0.1, 10, 3.22, 4, 7, 10, 30, 1, 2],
                        "type": "points",
                        "occluded": False,
                        "z_order": 0,
                        "rotation": 0.0,
                        "outside": False,
                    }
                ]

                tags_wo_attrs = [
                    {
                        "frame": 2,
                        "label_id": task["labels"][1]["id"],
                        "group": 0,
                        "source": "manual",
                        "attributes": [],
                    }
                ]
                tags_with_attrs = [
                    {
                        "frame": 1,
                        "label_id": task["labels"][0]["id"],
                        "group": 0,
                        "source": "manual",
                        "attributes": [
                            {
                                "spec_id": task["labels"][0]["attributes"][0]["id"],
                                "value": task["labels"][0]["attributes"][0]["values"][1],
                            },
                            {
                                "spec_id": task["labels"][0]["attributes"][1]["id"],
                                "value": task["labels"][0]["attributes"][1]["default_value"],
                            },
                        ],
                    }
                ]

            annotations = {
                "version": 0,
                "tags": [],
                "shapes": [],
                "tracks": [],
            }
            if annotation_format == "CVAT for video 1.1":
                annotations["tracks"] = (
                    rectangle_tracks_with_attrs
                    + rectangle_tracks_wo_attrs
                    + polygon_tracks_wo_attrs
                )

            elif annotation_format == "CVAT for images 1.1":
                # https://github.com/pylint-dev/pylint/issues/10195
                # pylint: disable=used-before-assignment
                annotations["shapes"] = (
                    rectangle_shapes_with_attrs
                    + rectangle_shapes_wo_attrs
                    + polygon_shapes_wo_attrs
                    + polygon_shapes_with_attrs
                )
                annotations["tags"] = tags_with_attrs + tags_wo_attrs
                # pylint: enable=used-before-assignment

            elif annotation_format == "PASCAL VOC 1.1":
                annotations["shapes"] = rectangle_shapes_wo_attrs
                annotations["tags"] = tags_wo_attrs

            elif annotation_format in [
                "YOLO 1.1",
                "Ultralytics YOLO Detection 1.0",
                "Ultralytics YOLO Oriented Bounding Boxes 1.0",
            ]:
                annotations["shapes"] += rectangle_shapes_wo_attrs

            elif annotation_format == "Ultralytics YOLO Segmentation 1.0":
                annotations["shapes"] = polygon_shapes_wo_attrs

            elif annotation_format == "COCO 1.0":
                annotations["shapes"] = polygon_shapes_wo_attrs

            elif annotation_format == "Segmentation mask 1.1":
                annotations["shapes"] = rectangle_shapes_wo_attrs + polygon_shapes_wo_attrs
                annotations["tracks"] = rectangle_tracks_wo_attrs

            elif annotation_format in ["MOT 1.1", "Ultralytics YOLO Detection Track 1.0"]:
                annotations["shapes"] = rectangle_shapes_wo_attrs
                annotations["tracks"] = rectangle_tracks_wo_attrs

            elif annotation_format == "MOTS PNG 1.0":
                annotations["tracks"] = polygon_tracks_wo_attrs

            elif annotation_format == "LabelMe 3.0":
                annotations["shapes"] = (
                    rectangle_shapes_with_attrs
                    + rectangle_shapes_wo_attrs
                    + polygon_shapes_wo_attrs
                    + polygon_shapes_with_attrs
                )

            elif annotation_format == "Datumaro 1.0":
                annotations["shapes"] += (
                    rectangle_shapes_with_attrs
                    + rectangle_shapes_wo_attrs
                    + polygon_shapes_wo_attrs
                    + polygon_shapes_with_attrs
                )
                annotations["tags"] = tags_with_attrs + tags_wo_attrs

            elif annotation_format in ["ImageNet 1.0", "Ultralytics YOLO Classification 1.0"]:
                annotations["tags"] = tags_wo_attrs

            elif annotation_format == "CamVid 1.0":
                annotations["shapes"] = rectangle_shapes_wo_attrs + polygon_shapes_wo_attrs

            elif annotation_format == "WiderFace 1.0":
                annotations["tags"] = tags_wo_attrs
                annotations["shapes"] = rectangle_shapes_with_wider_attrs

            elif annotation_format == "VGGFace2 1.0":
                annotations["tags"] = tags_wo_attrs
                annotations["shapes"] = points_wo_attrs + rectangle_shapes_wo_attrs
            elif annotation_format == "Cityscapes 1.0":
                background_polygon_wo_attrs = [
                    {
                        "frame": 1,
                        "label_id": task["labels"][0]["id"],
                        "group": 0,
                        "source": "manual",
                        "score": 1.0,
                        "attributes": [],
                        "points": [4, 4, 5, 91, 96, 93, 97, 4],
                        "type": "polygon",
                        "occluded": False,
                    }
                ]
                object_polygon_wo_attrs = [
                    {
                        "frame": 1,
                        "label_id": task["labels"][1]["id"],
                        "group": 0,
                        "source": "manual",
                        "score": 1.0,
                        "attributes": [],
                        "points": [14, 14, 15, 85, 88, 87, 90, 13],
                        "type": "polygon",
                        "occluded": False,
                    }
                ]
                annotations["shapes"] = background_polygon_wo_attrs + object_polygon_wo_attrs
            elif annotation_format == "Open Images V6 1.0":
                annotations["tags"] = tags_wo_attrs
                annotations["shapes"] = rectangle_shapes_wo_attrs  #   + polygon_shapes_wo_attrs
                # polygons get converted to masks, hard to check

            elif annotation_format == "LFW 1.0":
                annotations["shapes"] = points_wo_attrs
                annotations["tags"] = tags_wo_attrs

            elif annotation_format == "KITTI 1.0":
                annotations["shapes"] = rectangle_shapes_wo_attrs
                # + polygon_shapes_wo_attrs
                # polygons get converted to masks, hard to check
                # KITTI supports only one annotation type at a time
                # Issue: https://github.com/cvat-ai/datumaro/issues/103

            elif annotation_format == "Market-1501 1.0":
                tags_with_attrs = [
                    {
                        "frame": 1,
                        "label_id": task["labels"][0]["id"],
                        "group": 0,
                        "source": "manual",
                        "attributes": [
                            {
                                "spec_id": task["labels"][0]["attributes"][0]["id"],
                                "value": task["labels"][0]["attributes"][0]["values"][1],
                            },
                            {
                                "spec_id": task["labels"][0]["attributes"][1]["id"],
                                "value": task["labels"][0]["attributes"][1]["values"][2],
                            },
                            {
                                "spec_id": task["labels"][0]["attributes"][2]["id"],
                                "value": task["labels"][0]["attributes"][2]["values"][0],
                            },
                        ],
                    }
                ]
                annotations["tags"] = tags_with_attrs
            elif annotation_format in [
                "Kitti Raw Format 1.0",
                "Sly Point Cloud Format 1.0",
                "Datumaro 3D 1.0",
            ]:
                velodyne_wo_attrs = [
                    {
                        "frame": 0,
                        "label_id": task["labels"][0]["id"],
                        "group": 0,
                        "source": "manual",
                        "score": 1.0,
                        "attributes": [],
                        "points": [
                            -3.62,
                            7.95,
                            -1.03,
                            0.0,
                            0.0,
                            0.0,
                            1.0,
                            1.0,
                            1.0,
                            0.0,
                            0.0,
                            0.0,
                            0.0,
                            0.0,
                            0.0,
                            0.0,
                        ],
                        "type": "cuboid",
                        "occluded": False,
                        "elements": [],
                        "rotation": 0.0,
                        "z_order": 0,
                        "outside": False,
                    },
                    {
                        "frame": 0,
                        "label_id": task["labels"][0]["id"],
                        "group": 0,
                        "source": "manual",
                        "score": 1.0,
                        "attributes": [],
                        "points": [
                            23.01,
                            8.34,
                            -0.76,
                            0.0,
                            0.0,
                            0.0,
                            1.0,
                            1.0,
                            1.0,
                            0.0,
                            0.0,
                            0.0,
                            0.0,
                            0.0,
                            0.0,
                            0.0,
                        ],
                        "type": "cuboid",
                        "occluded": False,
                        "elements": [],
                        "rotation": 0.0,
                        "z_order": 0,
                        "outside": False,
                    },
                ]
                annotations["shapes"] = velodyne_wo_attrs
            elif annotation_format == "ICDAR Recognition 1.0":
                tags_with_attrs = [
                    {
                        "frame": 1,
                        "label_id": task["labels"][0]["id"],
                        "group": 0,
                        "source": "manual",
                        "attributes": [
                            {
                                "spec_id": task["labels"][0]["attributes"][0]["id"],
                                "value": task["labels"][0]["attributes"][0]["values"][1],
                            }
                        ],
                    }
                ]

                annotations["tags"] = tags_with_attrs

            elif annotation_format == "ICDAR Localization 1.0":
                rectangle_shapes_with_attrs = [
                    {
                        "frame": 0,
                        "label_id": task["labels"][0]["id"],
                        "group": 0,
                        "source": "manual",
                        "score": 1.0,
                        "attributes": [
                            {
                                "spec_id": task["labels"][0]["attributes"][0]["id"],
                                "value": task["labels"][0]["attributes"][0]["values"][0],
                            },
                        ],
                        "points": [1.0, 2.1, 10.6, 53.22],
                        "type": "rectangle",
                        "occluded": False,
                    }
                ]
                polygon_shapes_with_attrs = [
                    {
                        "frame": 0,
                        "label_id": task["labels"][0]["id"],
                        "group": 0,
                        "source": "manual",
                        "score": 1.0,
                        "attributes": [
                            {
                                "spec_id": task["labels"][0]["attributes"][0]["id"],
                                "value": task["labels"][0]["attributes"][0]["values"][1],
                            },
                        ],
                        "points": [20.0, 0.1, 10, 3.22, 4, 7, 10, 30],
                        "type": "polygon",
                        "occluded": False,
                    }
                ]

                annotations["shapes"] = rectangle_shapes_with_attrs + polygon_shapes_with_attrs

            elif annotation_format == "ICDAR Segmentation 1.0":
                rectangle_shapes_with_attrs = [
                    {
                        "frame": 0,
                        "label_id": task["labels"][0]["id"],
                        "group": 0,
                        "source": "manual",
                        "score": 1.0,
                        "attributes": [
                            {
                                "spec_id": task["labels"][0]["attributes"][0]["id"],
                                "value": task["labels"][0]["attributes"][0]["values"][0],
                            },
                            {
                                "spec_id": task["labels"][0]["attributes"][1]["id"],
                                "value": task["labels"][0]["attributes"][1]["values"][0],
                            },
                            {
                                "spec_id": task["labels"][0]["attributes"][2]["id"],
                                "value": task["labels"][0]["attributes"][2]["values"][1],
                            },
                            {
                                "spec_id": task["labels"][0]["attributes"][3]["id"],
                                "value": task["labels"][0]["attributes"][3]["values"][2],
                            },
                        ],
                        "points": [1.0, 2.1, 10.6, 53.22],
                        "type": "rectangle",
                        "occluded": False,
                    }
                ]
                polygon_shapes_with_attrs = [
                    {
                        "frame": 0,
                        "label_id": task["labels"][0]["id"],
                        "group": 0,
                        "source": "manual",
                        "score": 1.0,
                        "attributes": [
                            {
                                "spec_id": task["labels"][0]["attributes"][0]["id"],
                                "value": task["labels"][0]["attributes"][0]["values"][1],
                            },
                            {
                                "spec_id": task["labels"][0]["attributes"][1]["id"],
                                "value": task["labels"][0]["attributes"][1]["values"][1],
                            },
                            {
                                "spec_id": task["labels"][0]["attributes"][2]["id"],
                                "value": task["labels"][0]["attributes"][2]["values"][0],
                            },
                            {
                                "spec_id": task["labels"][0]["attributes"][3]["id"],
                                "value": task["labels"][0]["attributes"][3]["values"][1],
                            },
                        ],
                        "points": [20.0, 0.1, 10, 3.22, 4, 7, 10, 30],
                        "type": "polygon",
                        "occluded": False,
                    }
                ]

                annotations["shapes"] = rectangle_shapes_with_attrs + polygon_shapes_with_attrs

            elif annotation_format in [
                "COCO Keypoints 1.0",
                "Ultralytics YOLO Pose 1.0",
                "CVAT for video 1.1",
                "CVAT for images 1.1",
                "Datumaro 1.0",
            ]:
                skeleton_wo_attrs = [
                    {
                        "type": "skeleton",
                        "label_id": task["labels"][0]["id"],
                        "points": [],
                        "rotation": 0.0,
                        "outside": False,
                        "z_order": 0,
                        "occluded": False,
                        "group": 0,
                        "frame": 0,
                        "source": "manual",
                        "score": 1.0,
                        "attributes": [],
                        "elements": [
                            {
                                "type": "points",
                                "occluded": False,
                                "outside": False,
                                "z_order": 0,
                                "rotation": 0,
                                "points": [20.0, 0.1],
                                # "id": 10,
                                "frame": 0,
                                "label_id": task["labels"][0]["sublabels"][0]["id"],
                                "group": 0,
                                "source": "manual",
                                "score": 1.0,
                                "attributes": [],
                            },
                            {
                                "type": "points",
                                "occluded": False,
                                "outside": False,
                                "z_order": 0,
                                "rotation": 0,
                                "points": [10, 3.22],
                                # "id": 11,
                                "frame": 0,
                                "label_id": task["labels"][0]["sublabels"][1]["id"],
                                "group": 0,
                                "source": "manual",
                                "score": 1.0,
                                "attributes": [],
                            },
                        ],
                    }
                ]
                annotations["shapes"] += skeleton_wo_attrs
            else:
                raise Exception(f"Unknown format {annotation_format}")

            return annotations

        response = self._get_formats(owner)
        self.assertEqual(response.status_code, HTTP_200_OK)
        if owner is not None:
            data = response.data
        else:
            data = self._get_formats(owner).data
        import_formats = data["importers"]
        export_formats = data["exporters"]
        self.assertTrue(isinstance(import_formats, list) and import_formats)
        self.assertTrue(isinstance(export_formats, list) and export_formats)
        import_formats = {v["name"]: v for v in import_formats}
        export_formats = {v["name"]: v for v in export_formats}

        formats = {exp: exp if exp in import_formats else None for exp in export_formats}
        if "CVAT 1.1" in import_formats:
            if "CVAT for video 1.1" in export_formats:
                formats["CVAT for video 1.1"] = "CVAT 1.1"
            if "CVAT for images 1.1" in export_formats:
                formats["CVAT for images 1.1"] = "CVAT 1.1"
        if "Ultralytics YOLO Detection 1.0" in import_formats:
            if "Ultralytics YOLO Detection Track 1.0" in export_formats:
                formats["Ultralytics YOLO Detection Track 1.0"] = "Ultralytics YOLO Detection 1.0"
        if set(import_formats) ^ set(export_formats):
            # NOTE: this may not be an error, so we should not fail
            print(
                "The following import formats have no pair:",
                set(import_formats) - set(export_formats),
            )
            print(
                "The following export formats have no pair:",
                set(export_formats) - set(import_formats),
            )

        # Rare and buggy formats that are not crucial for testing
        formats.pop("Market-1501 1.0")  # Issue: https://github.com/cvat-ai/datumaro/issues/99
        formats.pop("Generic TSV 1.0")  # Requires an audio task, checked in other test suite

        for export_format, import_format in formats.items():
            with self.subTest(export_format=export_format, import_format=import_format):
                # 1. create task
                task, jobs = self._create_task(owner, owner, import_format)

                # 2. add annotation
                data = _get_initial_annotation(export_format)
                response = self._put_api_v2_tasks_id_annotations(task["id"], owner, data)
                data["version"] += 1

                self.assertEqual(response.status_code, HTTP_200_OK, pformat(response.data))
                check_annotation_response(self, response, data)

                # 3. download annotation
                if not export_formats[export_format]["enabled"]:
                    self._export_task_annotations(
                        owner,
                        task["id"],
                        query_params={"format": export_format},
                        download_locally=False,
                        expected_4xx_status_code=status.HTTP_405_METHOD_NOT_ALLOWED,
                    )
                    continue

                response: FileResponse = self._export_task_annotations(
                    owner,
                    task["id"],
                    query_params={"format": export_format},
                )

                # 4. check downloaded data
                self.assertTrue(response.streaming)
                content = io.BytesIO(b"".join(response.streaming_content))
                self._check_dump_content(content, task, jobs, data, export_format)
                content.seek(0)

                # 5. remove annotation form the task
                response = self._delete_api_v2_tasks_id_annotations(task["id"], owner)
                data["version"] += 1
                self.assertEqual(response.status_code, HTTP_204_NO_CONTENT)

                # 6. upload annotation
                if not import_format:
                    continue

                self._import_task_annotations(
                    owner, task["id"], content, query_params={"format": import_format}
                )

                # 7. check annotation
                if export_format in {
                    "Segmentation mask 1.1",
                    "MOTS PNG 1.0",
                    "CamVid 1.0",
                    "ICDAR Segmentation 1.0",
                    "Cityscapes 1.0",
                }:
                    continue  # can't really predict the result to check
                response = self._get_api_v2_tasks_id_annotations(task["id"], owner)
                self.assertEqual(response.status_code, HTTP_200_OK)

                data["version"] += 2  # upload is delete + put
                check_annotation_response(self, response, data, expected_values={"source": "file"})

    def _check_dump_content(self, content, task, jobs, data, format_name):
        def etree_to_dict(t):
            d = {t.tag: {} if t.attrib else None}
            children = list(t)
            if children:
                dd = defaultdict(list)
                for dc in map(etree_to_dict, children):
                    for k, v in dc.items():
                        dd[k].append(v)
                d = {t.tag: {k: v[0] if len(v) == 1 else v for k, v in dd.items()}}
            if t.attrib:
                d[t.tag].update(("@" + k, v) for k, v in t.attrib.items())
            if t.text:
                text = t.text.strip()
                if not (children or t.attrib):
                    d[t.tag] = text
            return d

        if format_name in {"CVAT for video 1.1", "CVAT for images 1.1"}:
            with tempfile.TemporaryDirectory() as tmp_dir:
                zipfile.ZipFile(content).extractall(tmp_dir)
                xmls = glob(os.path.join(tmp_dir, "**", "*.xml"), recursive=True)
                self.assertTrue(xmls)
                for xml in xmls:
                    xmlroot = ET.parse(xml).getroot()
                    self.assertEqual(xmlroot.tag, "annotations")
                    tags = xmlroot.findall("./meta")
                    self.assertEqual(len(tags), 1)
                    meta = etree_to_dict(tags[0])["meta"]
                    self.assertEqual(meta["task"]["name"], task["name"])
        elif format_name == "PASCAL VOC 1.1":
            self.assertTrue(zipfile.is_zipfile(content))
        elif format_name in [
            "YOLO 1.1",
            "Ultralytics YOLO Detection 1.0",
            "Ultralytics YOLO Segmentation 1.0",
            "Ultralytics YOLO Oriented Bounding Boxes 1.0",
            "Ultralytics YOLO Pose 1.0",
        ]:
            self.assertTrue(zipfile.is_zipfile(content))
        elif format_name in ["Kitti Raw Format 1.0", "Sly Point Cloud Format 1.0"]:
            self.assertTrue(zipfile.is_zipfile(content))
        elif format_name in ["COCO 1.0", "COCO Keypoints 1.0"]:
            with tempfile.TemporaryDirectory() as tmp_dir:
                zipfile.ZipFile(content).extractall(tmp_dir)
                jsons = glob(os.path.join(tmp_dir, "**", "*.json"), recursive=True)
                self.assertTrue(jsons)
                for json in jsons:
                    coco = coco_loader.COCO(json)
                    self.assertTrue(coco.getAnnIds())
        elif format_name == "Segmentation mask 1.1":
            self.assertTrue(zipfile.is_zipfile(content))

    def _run_coco_annotation_upload_test(self, user):
        def generate_coco_anno():
            return b"""{
            "categories": [
                {
                "id": 1,
                "name": "car",
                "supercategory": ""
                },
                {
                "id": 2,
                "name": "person",
                "supercategory": ""
                }
            ],
            "images": [
                {
                "coco_url": "",
                "date_captured": "",
                "flickr_url": "",
                "license": 0,
                "id": 0,
                "file_name": "test_1.jpg",
                "height": 720,
                "width": 1280
                }
            ],
            "annotations": [
                {
                "category_id": 1,
                "id": 1,
                "image_id": 0,
                "iscrowd": 0,
                "segmentation": [
                    []
                ],
                "area": 17702.0,
                "bbox": [
                    574.0,
                    407.0,
                    167.0,
                    106.0
                ]
                }
            ]
            }"""

        task, _ = self._create_task(user, user)

        content = io.BytesIO(generate_coco_anno())
        content.seek(0)

        self._import_task_annotations(
            user, task["id"], content, query_params={"format": "COCO 1.0"}
        )

        response = self._get_api_v2_tasks_id_annotations(task["id"], user)
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_api_v2_tasks_id_annotations_admin(self):
        self._run_api_v2_tasks_id_annotations(self.admin, self.assignee)

    def test_api_v2_tasks_id_annotations_user(self):
        self._run_api_v2_tasks_id_annotations(self.user, self.user)

    def test_api_v2_tasks_id_annotations_dump_load_admin(self):
        self._run_api_v2_tasks_id_annotations_dump_load(self.admin)

    def test_api_v2_tasks_id_annotations_dump_load_user(self):
        self._run_api_v2_tasks_id_annotations_dump_load(self.user)

    def test_api_v2_tasks_id_annotations_dump_load_no_auth(self):
        self._run_api_v2_tasks_id_annotations_dump_load(self.user)

    def test_api_v2_tasks_id_annotations_upload_coco_user(self):
        self._run_coco_annotation_upload_test(self.user)


class ServerShareAPITestCase(ApiTestBase):
    @classmethod
    def setUpTestData(cls):
        create_db_users(cls)

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        path = os.path.join(settings.SHARE_ROOT, "file0.txt")
        open(path, "w").write("test string")
        path = os.path.join(settings.SHARE_ROOT, "test1")
        os.makedirs(path)
        path = os.path.join(path, "file1.txt")
        open(path, "w").write("test string")
        directory = os.path.join(settings.SHARE_ROOT, "test1", "test3")
        os.makedirs(directory)
        path = os.path.join(settings.SHARE_ROOT, "test2")
        os.makedirs(path)
        path = os.path.join(path, "file2.txt")
        open(path, "w").write("test string")

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        path = os.path.join(settings.SHARE_ROOT, "file0.txt")
        os.remove(path)
        path = os.path.join(settings.SHARE_ROOT, "test1")
        shutil.rmtree(path)
        path = os.path.join(settings.SHARE_ROOT, "test2")
        shutil.rmtree(path)

    def _run_api_v2_server_share(self, user, directory):
        with ForceLogin(user, self.client):
            response = self.client.get("/api/server/share", query_params={"directory": directory})

        return response

    def _test_api_v2_server_share(self, user):
        data = [
            {"name": "test1", "type": "DIR"},
            {"name": "test2", "type": "DIR"},
            {"name": "file0.txt", "type": "REG"},
        ]

        response = self._run_api_v2_server_share(user, "/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        compare_objects(
            self=self,
            obj1=sorted(data, key=lambda d: d["name"]),
            obj2=sorted(response.data, key=lambda d: d["name"]),
            ignore_keys=["mime_type"],
        )

        data = [
            {"name": "file1.txt", "type": "REG"},
            {"name": "test3", "type": "DIR"},
        ]
        response = self._run_api_v2_server_share(user, "/test1")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        compare_objects(
            self=self,
            obj1=sorted(data, key=lambda d: d["name"]),
            obj2=sorted(response.data, key=lambda d: d["name"]),
            ignore_keys=["mime_type"],
        )

        data = []
        response = self._run_api_v2_server_share(user, "/test1/test3")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        compare_objects(
            self=self,
            obj1=sorted(data, key=lambda d: d["name"]),
            obj2=sorted(response.data, key=lambda d: d["name"]),
            ignore_keys=["mime_type"],
        )

        data = [
            {"name": "file2.txt", "type": "REG"},
        ]
        response = self._run_api_v2_server_share(user, "/test2")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        compare_objects(
            self=self,
            obj1=sorted(data, key=lambda d: d["name"]),
            obj2=sorted(response.data, key=lambda d: d["name"]),
            ignore_keys=["mime_type"],
        )

        response = self._run_api_v2_server_share(user, "/test4")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_api_v2_server_share_admin(self):
        self._test_api_v2_server_share(self.admin)

    def test_api_v2_server_share_owner(self):
        self._test_api_v2_server_share(self.owner)

    def test_api_v2_server_share_assignee(self):
        response = self._run_api_v2_server_share(self.assignee, "/")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_api_v2_server_share_user(self):
        self._test_api_v2_server_share(self.user)

    def test_api_v2_server_share_annotator(self):
        response = self._run_api_v2_server_share(self.annotator, "/")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_api_v2_server_share_somebody(self):
        self._test_api_v2_server_share(self.somebody)

    def test_api_v2_server_share_no_auth(self):
        response = self._run_api_v2_server_share(None, "/")
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_api_v2_server_share_directory_traversal(self):
        response = self._run_api_v2_server_share(self.admin, "../")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("is an invalid directory", response.content.decode("utf-8"))


class ServerShareDifferentTypesAPITestCase(ApiTestBase):
    @classmethod
    def setUpTestData(cls):
        create_db_users(cls)

    @staticmethod
    def _create_shared_files(shared_images):
        image = Image.new("RGB", size=(100, 50))
        for img in shared_images:
            img_path = os.path.join(settings.SHARE_ROOT, img)
            if not os.path.exists(os.path.dirname(img_path)):
                os.makedirs(os.path.dirname(img_path))
            image.save(img_path)

    def _run_api_v2_server_share(self, directory):
        with ForceLogin(self.user, self.client):
            response = self.client.get("/api/server/share", query_params={"directory": directory})

        return response

    def _create_task(self, data, image_data):
        with ForceLogin(self.user, self.client):
            response = self.client.post("/api/tasks", data=data, format="json")
            self.assertEqual(response.status_code, status.HTTP_201_CREATED)
            tid = response.data["id"]

            response = self.client.post(f"/api/tasks/{tid}/data", data=image_data)
            self.assertEqual(response.status_code, status.HTTP_202_ACCEPTED)
            response = self.client.get(f"/api/tasks/{tid}")
            task = response.data

        return task

    def test_api_v2_combined_image_and_directory_extractors(self):
        shared_images = [
            "data1/street.png",
            "data1/people.jpeg",
            "data1/street_1.jpeg",
            "data1/street_2.jpeg",
            "data1/street_3.jpeg",
            "data1/subdir/image_4.jpeg",
            "data1/subdir/image_5.jpeg",
            "data1/subdir/image_6.jpeg",
        ]
        images_count = len(shared_images)
        self._create_shared_files(shared_images)
        response = self._run_api_v2_server_share("/data1")
        self.assertEqual(response.status_code, status.HTTP_200_OK)

        shared_images = [img for img in shared_images if os.path.dirname(img) != "data1/subdir"]
        shared_images.append("data1/subdir/")
        shared_images.append("data1/")
        remote_files = {f"server_files[{i}]": shared_images[i] for i in range(len(shared_images))}

        task = {
            "name": "task combined image and directory extractors",
            "overlap": 0,
            "segment_size": 0,
            "labels": [
                {"name": "car"},
                {"name": "person"},
            ],
        }
        image_data = {
            "size": 0,
            "image_quality": 70,
            "compressed_chunk_type": "imageset",
            "original_chunk_type": "imageset",
            "client_files": [],
            "remote_files": [],
            "use_zip_chunks": False,
            "use_cache": False,
            "copy_data": False,
        }
        image_data.update(remote_files)
        # create task with server
        task = self._create_task(task, image_data)
        response = self._get_request(f"/api/tasks/{task['id']}/data/meta", self.user)
        self.assertEqual(len(response.data["frames"]), images_count)


class TaskAnnotation2DContext(ApiTestBase):
    def setUp(self):
        super().setUp()
        self.task = {
            "name": "my archive task without copying #11",
            "overlap": 0,
            "segment_size": 0,
            "labels": [
                {"name": "car"},
                {"name": "person"},
            ],
        }

    @classmethod
    def setUpTestData(cls):
        create_db_users(cls)

    def _create_task(self, data, image_data):
        with ForceLogin(self.user, self.client):
            response = self.client.post("/api/tasks", data=data, format="json")
            self.assertEqual(response.status_code, status.HTTP_201_CREATED)
            tid = response.data["id"]

            response = self.client.post(f"/api/tasks/{tid}/data", data=image_data)
            self.assertEqual(response.status_code, status.HTTP_202_ACCEPTED)

            response = self.client.get(f"/api/tasks/{tid}")
            task = response.data

        return task

    def create_zip_archive_with_related_images(self, file_name, test_dir, context_images_info):
        with tempfile.TemporaryDirectory() as tmp_dir:
            for img in context_images_info:
                image = Image.new("RGB", size=(100, 50))
                image.save(os.path.join(tmp_dir, img), "png")
                if context_images_info[img]:
                    related_path = os.path.join(tmp_dir, "related_images", img.replace(".", "_"))
                    os.makedirs(related_path)
                    image.save(os.path.join(related_path, f"related_{img}"), "png")

            zip_file_path = os.path.join(test_dir, file_name)
            shutil.make_archive(zip_file_path, "zip", tmp_dir)
        return f"{zip_file_path}.zip"

    def test_check_flag_has_related_context(self):
        with TestDir() as test_dir:
            test_cases = {
                "All images with context": {"image_1.png": True, "image_2.png": True},
                "One image with context": {"image_1.png": True, "image_2.png": False},
            }
            for test_case, context_img_data in test_cases.items():
                filename = self.create_zip_archive_with_related_images(
                    test_case, test_dir, context_img_data
                )
                with open(filename, "rb") as f:
                    img_data = {
                        "client_files[0]": f,
                        "image_quality": 75,
                    }
                    task = self._create_task(self.task, img_data)

                task_id = task["id"]

                response = self._get_request(f"/api/tasks/{task_id}/data/meta", self.admin)
                for frame in response.data["frames"]:
                    self.assertEqual(context_img_data[frame["name"]], frame["has_related_context"])

    def test_fetch_related_image_from_server(self):
        test_name = self._testMethodName
        context_img_data = {"image_1.png": True}
        with TestDir() as test_dir:
            filename = self.create_zip_archive_with_related_images(
                test_name, test_dir, context_img_data
            )

            with open(filename, "rb") as f:
                img_data = {
                    "client_files[0]": f,
                    "image_quality": 75,
                }
                task = self._create_task(self.task, img_data)

            task_id = task["id"]
            query_params = {"quality": "original", "type": "context_image", "number": 0}
            response = self._get_request(
                f"/api/tasks/{task_id}/data", self.admin, query_params=query_params
            )
            self.assertEqual(response.status_code, status.HTTP_200_OK)


class TaskChangeCloudStorageTestCase(_CloudStorageTestBase):
    @classmethod
    def setUpTestData(cls):
        create_db_users(cls)
        cls.client = APIClient()
        cls.cloud_storage_id_1 = cls._create_cloud_storage()
        cls.cloud_storage_id_2 = cls._create_cloud_storage()

    def _create_cloud_task(self):
        data = {
            "name": "my cloud task #1",
            "owner_id": self.owner.id,
            "overlap": 0,
            "segment_size": 100,
            "labels": [{"name": "person"}],
        }

        for file in [
            generate_random_image_file("test_1.jpg")[1],
            generate_random_image_file("test_2.jpg")[1],
        ]:
            self.mock_aws.create_file(file.name, file.getvalue())

        image_data = {
            "server_files[0]": "test_1.jpg",
            "server_files[1]": "test_2.jpg",
            "image_quality": 75,
            "cloud_storage_id": self.cloud_storage_id_1,
            "storage": StorageChoice.CLOUD_STORAGE,
        }
        return self._create_task(data, image_data)

    def test_can_change_cloud_storage(self):
        def get_cache_keys():
            return MediaCache._cache()._cache.get_client().keys("*")

        assert len(get_cache_keys()) == 0
        task = self._create_cloud_task()
        task_id = task["id"]

        with ForceLogin(self.owner, self.client):
            response = self.client.get(f"/api/tasks/{task_id}/data/meta")
            self.assertEqual(response.status_code, status.HTTP_200_OK)
            self.assertEqual(response.json()["storage"], "cloud_storage")
            self.assertEqual(response.json()["cloud_storage_id"], self.cloud_storage_id_1)

            self.client.get(f"/api/tasks/{task_id}/preview")
            for quality in ["compressed", "original"]:
                for frame in range(task["size"]):
                    self.client.get(
                        f"/api/tasks/{task_id}/data",
                        query_params={"type": "frame", "quality": quality, "number": frame},
                    )

            self.assertGreater(len(get_cache_keys()), 0)

            response = self.client.patch(
                f"/api/tasks/{task_id}/data/meta",
                data=dict(cloud_storage_id=self.cloud_storage_id_2),
                format="json",
            )
            assert response.status_code == status.HTTP_200_OK, (
                response.status_code,
                response.content,
            )
            assert response.json()["storage"] == "cloud_storage"
            assert response.json()["cloud_storage_id"] == self.cloud_storage_id_2

            assert len(get_cache_keys()) == 0

            response = self.client.get(f"/api/tasks/{task_id}/data/meta")
            assert response.status_code == status.HTTP_200_OK
            assert response.json()["storage"] == "cloud_storage"
            assert response.json()["cloud_storage_id"] == self.cloud_storage_id_2

    def test_can_not_change_to_not_existing_cloud_storage(self):
        task = self._create_cloud_task()
        task_id = task["id"]

        with ForceLogin(self.owner, self.client):
            response = self.client.patch(
                f"/api/tasks/{task_id}/data/meta", data=dict(cloud_storage_id=9999), format="json"
            )
            assert response.status_code == status.HTTP_400_BAD_REQUEST, (
                response.status_code,
                response.content,
            )

    def test_can_not_change_to_not_available_cloud_storage(self):
        task = self._create_cloud_task()
        task_id = task["id"]

        self.mock_aws.get_status = lambda _: Status.FORBIDDEN

        with ForceLogin(self.owner, self.client):
            response = self.client.patch(
                f"/api/tasks/{task_id}/data/meta",
                data=dict(cloud_storage_id=self.cloud_storage_id_2),
                format="json",
            )
            assert response.status_code == status.HTTP_400_BAD_REQUEST, (
                response.status_code,
                response.content,
            )


class TaskBackingCloudStorageTestCase(_CloudStorageTestBase, ExportApiTestBase):
    _IMAGE_PATHS = ["test_1.jpg", "test_2.jpg", "related_images/test_1_jpg/context_1.jpg"]
    _VIDEO_PATH = "test.mp4"

    @classmethod
    def setUpTestData(cls):
        create_db_users(cls)
        cls.client = APIClient()
        cls.cloud_storage_id = cls._create_cloud_storage()

    def _create_local_task(self, *, mode=TaskMode.ANNOTATION):
        data = {
            "name": "my local task #1",
            "owner_id": self.owner.id,
            "overlap": 0,
            "segment_size": 100,
            "labels": [{"name": "person"}],
        }

        if mode == TaskMode.ANNOTATION:
            media_file = io.BytesIO()
            with zipfile.ZipFile(media_file, "w") as zip_file:
                for p in self._IMAGE_PATHS:
                    zip_file.writestr(p, generate_random_image_file(p)[1].getbuffer())

            media_file.seek(0)
            media_file.name = "test.zip"
        else:
            self.assertEqual(mode, TaskMode.INTERPOLATION)
            media_file = generate_video_file(self._VIDEO_PATH)[1]

        image_data = {"client_files[0]": media_file, "image_quality": 75}
        return self._create_task(data, image_data)

    def test_can_move_to_backing_cs(self):
        for mode in (TaskMode.ANNOTATION, TaskMode.INTERPOLATION):
            with self.subTest(mode=mode):
                # Set up task.
                task = self._create_local_task(mode=mode)
                task_id = task["id"]

                data = Data.objects.get(task__id=task_id)
                upload_dir = data.get_upload_dirname()

                def local_path(rel_path):
                    return upload_dir / rel_path

                def cloud_key(rel_path):
                    return PurePath(f"data/{data.id}/raw", rel_path).as_posix()

                if mode == TaskMode.ANNOTATION:
                    self.assertTrue(data.images.exists())
                    self.assertTrue(data.related_files.exists())
                    media = [(p, local_path(p).read_bytes()) for p in self._IMAGE_PATHS]
                else:
                    self.assertTrue(hasattr(data, "video"))
                    media = [(self._VIDEO_PATH, local_path(self._VIDEO_PATH).read_bytes())]

                self.assertTrue(local_path(Data.MANIFEST_FILENAME).exists())

                # Move the task to backing cloud storage.
                with self.captureOnCommitCallbacks(execute=True):
                    data.move_to_backing_cs(CloudStorage.objects.get(id=self.cloud_storage_id))

                self.assertEqual(data.local_storage_backing_cs_id, self.cloud_storage_id)

                for media_rel_path, media_bytes in media:
                    self.assertFalse(local_path(media_rel_path).exists())
                    self.assertEqual(
                        self.mock_aws.retrieve_file(cloud_key(media_rel_path)), media_bytes
                    )

                self.assertFalse(local_path("related_images").exists())

                # The manifest should still be in the local FS.
                self.assertTrue(local_path(Data.MANIFEST_FILENAME).exists())
                self.assertFalse(self.mock_aws.file_exists(cloud_key(Data.MANIFEST_FILENAME)))

                # Move the task back.
                with self.captureOnCommitCallbacks(execute=True):
                    data.move_from_backing_cs()

                self.assertEqual(data.local_storage_backing_cs_id, None)

                for media_rel_path, media_bytes in media:
                    self.assertEqual(local_path(media_rel_path).read_bytes(), media_bytes)
                    self.assertFalse(self.mock_aws.file_exists(cloud_key(media_rel_path)))

    def test_creation_with_default_backing_cs(self):
        with (
            self.captureOnCommitCallbacks(execute=True),
            self.settings(DEFAULT_BACKING_CS_ID=self.cloud_storage_id),
        ):
            task = self._create_local_task()

        task_id = task["id"]

        data = Data.objects.get(task__id=task_id)

        self.assertEqual(data.local_storage_backing_cs_id, self.cloud_storage_id)

        image_path = self._IMAGE_PATHS[0]
        self.assertFalse((data.get_upload_dirname() / image_path).exists())
        self.assertTrue(self.mock_aws.file_exists(f"data/{data.id}/raw/{image_path}"))

    def test_deletion_with_backing_cs(self):
        task = self._create_local_task()
        task_id = task["id"]

        data = Data.objects.get(task__id=task_id)
        upload_dir = data.get_upload_dirname()

        def cloud_key(rel_path):
            return PurePath(f"data/{data.id}/raw", rel_path).as_posix()

        with self.captureOnCommitCallbacks(execute=True):
            data.move_to_backing_cs(CloudStorage.objects.get(id=self.cloud_storage_id))

        for p in self._IMAGE_PATHS:
            self.assertTrue(self.mock_aws.file_exists(cloud_key(p)))

        with self.captureOnCommitCallbacks(execute=True):
            self._delete_request(f"/api/tasks/{task['id']}", self.owner)

        self.assertFalse(upload_dir.exists())

        for p in self._IMAGE_PATHS:
            self.assertFalse(self.mock_aws.file_exists(cloud_key(p)))

    def test_backup_task_without_manifest(self):
        task = self._create_local_task()
        task_id = task["id"]

        data = Data.objects.get(task__id=task_id)
        manifest_path = data.get_manifest_path()

        # Simulate a task that was created before we started generating manifests in every task.
        self.assertTrue(manifest_path.exists())
        manifest_path.unlink()

        with self.captureOnCommitCallbacks(execute=True):
            data.move_to_backing_cs(CloudStorage.objects.get(id=self.cloud_storage_id))

        response = self._export_task_backup(self.owner, task_id)
        self.assertEqual(response.status_code, status.HTTP_200_OK)

        backup_file = io.BytesIO(response.getvalue())
        with zipfile.ZipFile(backup_file) as backup_zip:
            backup_members = frozenset(backup_zip.namelist())
            self.assertNotIn("data/manifest.jsonl", backup_members)
            for image_path in self._IMAGE_PATHS:
                self.assertIn(f"data/{image_path}", backup_members)

            task_info = json.loads(backup_zip.read("task.json"))

        self.assertNotIn("start_frame", task_info["data"])
        self.assertNotIn("stop_frame", task_info["data"])
        self.assertNotIn("frame_filter", task_info["data"])

    def test_move_to_backing_cs_with_cli(self):
        task = self._create_local_task()
        task_id = task["id"]

        call_command("movetasktobackingcs", str(task_id), str(self.cloud_storage_id))

        data = Data.objects.get(task__id=task_id)
        assert data.local_storage_backing_cs_id == self.cloud_storage_id

    def test_move_to_backing_cs_with_cli_redundant(self):
        task = self._create_local_task()
        task_id = task["id"]

        data = Data.objects.get(task__id=task_id)
        data.move_to_backing_cs(CloudStorage.objects.get(id=self.cloud_storage_id))
        call_command("movetasktobackingcs", str(task_id), str(self.cloud_storage_id))

    def test_move_to_backing_cs_with_cli_multiple(self):
        task = self._create_local_task()
        task_id = task["id"]

        with tempfile.TemporaryDirectory() as tmp_dir:
            task_ids_path = Path(tmp_dir, "task_ids.txt")
            task_ids_path.write_text(f"-1\n{task_id}\n")

            with self.assertRaises(CommandError):
                call_command("movetasktobackingcs", f"@{task_ids_path}", str(self.cloud_storage_id))

        # The command fails due to an invalid task ID, but the valid task should still be moved.
        data = Data.objects.get(task__id=task_id)
        assert data.local_storage_backing_cs_id == self.cloud_storage_id

    def test_move_to_backing_cs_with_cli_default(self):
        task = self._create_local_task()
        task_id = task["id"]

        with self.settings(DEFAULT_BACKING_CS_ID=None):
            with self.assertRaises(CommandError):
                call_command("movetasktobackingcs", str(task_id))

        with self.settings(DEFAULT_BACKING_CS_ID=self.cloud_storage_id):
            call_command("movetasktobackingcs", str(task_id))

        data = Data.objects.get(task__id=task_id)
        assert data.local_storage_backing_cs_id == self.cloud_storage_id

    def test_move_from_backing_cs_with_cli(self):
        task = self._create_local_task()
        task_id = task["id"]

        data = Data.objects.get(task__id=task_id)
        data.move_to_backing_cs(CloudStorage.objects.get(id=self.cloud_storage_id))

        call_command("movetaskfrombackingcs", str(task_id))

        data.refresh_from_db()
        assert data.local_storage_backing_cs_id is None

    def test_move_from_backing_cs_with_cli_redundant(self):
        task = self._create_local_task()
        task_id = task["id"]

        call_command("movetaskfrombackingcs", str(task_id))

    def test_move_from_backing_cs_with_cli_multiple(self):
        task = self._create_local_task()
        task_id = task["id"]

        data = Data.objects.get(task__id=task_id)
        data.move_to_backing_cs(CloudStorage.objects.get(id=self.cloud_storage_id))

        with tempfile.TemporaryDirectory() as tmp_dir:
            task_ids_path = Path(tmp_dir, "task_ids.txt")
            task_ids_path.write_text(f"-1\n{task_id}\n")

            with self.assertRaises(CommandError):
                call_command("movetaskfrombackingcs", f"@{task_ids_path}")

        data.refresh_from_db()
        assert data.local_storage_backing_cs_id is None


class TaskJobLimitAPITestCase(ApiTestBase):
    """
    Tests for MAX_JOBS_PER_TASK validation at the REST API level
    """

    def setUp(self):
        super().setUp()
        self.error_message = "Too many jobs would be created for the task"

    @classmethod
    def setUpTestData(cls):
        create_db_users(cls)

    def _create_task(self, segment_size: int, img_size: int, initial_replicas: int | None = None):
        data = {
            "name": "test_for_job_limit",
            "labels": [{"name": "car"}],
            "segment_size": segment_size,
        }

        if initial_replicas:
            data["initial_replicas"] = initial_replicas

        image_files = {}
        for i in range(img_size):
            image_files[f"client_files[{i}]"] = generate_image_file(f"test_{i}.jpg")

        image_data = {
            **image_files,
            "image_quality": 75,
        }

        with ForceLogin(self.admin, self.client):
            response = self.client.post("/api/tasks", data=data, format="json")
            if response.status_code != status.HTTP_201_CREATED:
                return response

            tid = response.data["id"]
            response = self.client.post(f"/api/tasks/{tid}/data", data=image_data)

            rq_id = response.data["rq_id"]
            response = self.client.get(f"/api/requests/{rq_id}")
            return response

    def _create_gt_job(self, task_id: int):
        data = {
            "type": "ground_truth",
            "task_id": task_id,
            "frame_selection_method": "random_uniform",
            "frame_count": 10,
        }

        with ForceLogin(self.admin, self.client):
            response = self.client.post("/api/jobs", data=data, format="json")
            return response

    @override_settings(MAX_JOBS_PER_TASK=5)
    def test_create_task_within_job_limit(self):
        response = self._create_task(
            segment_size=10,
            img_size=50,
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["status"], RequestStatus.FINISHED)

        task_id = Task.objects.latest("id").id
        job_count = Job.objects.filter(segment__task_id=task_id).count()
        self.assertEqual(job_count, 5)

    @override_settings(MAX_JOBS_PER_TASK=10)
    def test_create_task_exceeds_job_limit(self):
        response = self._create_task(
            segment_size=10,
            img_size=101,
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["status"], RequestStatus.FAILED)
        self.assertIn(self.error_message, response.data["message"])

        task_id = Task.objects.latest("id").id
        job_count = Job.objects.filter(segment__task_id=task_id).count()
        self.assertEqual(job_count, 0)

    @override_settings(MAX_JOBS_PER_TASK=10)
    def test_gt_jobs_are_not_affected_by_job_limit(self):
        response = self._create_task(
            segment_size=10,
            img_size=100,
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["status"], RequestStatus.FINISHED)

        task_id = Task.objects.latest("id").id
        response = self._create_gt_job(task_id)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

        job_count = Job.objects.filter(segment__task_id=task_id).count()
        self.assertEqual(job_count, 11)

    @override_settings(MAX_JOBS_PER_TASK=30)
    def test_create_task_with_consensus_exactly_at_job_limit(self):
        response = self._create_task(
            segment_size=10,
            img_size=100,
            initial_replicas=2,
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["status"], RequestStatus.FINISHED)

        task_id = Task.objects.latest("id").id
        job_count = Job.objects.filter(segment__task_id=task_id).count()
        self.assertEqual(job_count, 30)

    @override_settings(MAX_JOBS_PER_TASK=10)
    def test_create_task_with_consensus_exceeds_job_limit(self):
        response = self._create_task(
            segment_size=10,
            img_size=100,
            initial_replicas=2,
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["status"], RequestStatus.FAILED)
        self.assertIn(self.error_message, response.data["message"])

        task_id = Task.objects.latest("id").id
        job_count = Job.objects.filter(segment__task_id=task_id).count()
        self.assertEqual(job_count, 0)


class TestCloudStorageS3Status(SimpleTestCase):
    def setUp(self):
        self.storage = S3CloudStorageClient(
            bucket="test-bucket",
            access_key_id="test-key",
            secret_key="test-secret",
        )

    def test_get_status_available(self):
        def fake_head():
            return None

        self.storage._head = fake_head
        self.assertEqual(self.storage.get_status(), Status.AVAILABLE)

    def test_get_status_forbidden(self):
        def fake_head():
            error_response = {"Error": {"Code": "403"}}
            raise ClientError(error_response, "head_bucket")

        self.storage._head = fake_head
        self.assertEqual(self.storage.get_status(), Status.FORBIDDEN)

    def test_get_status_not_found(self):
        def fake_head():
            error_response = {"Error": {"Code": "404"}}
            raise ClientError(error_response, "head_bucket")

        self.storage._head = fake_head
        self.assertEqual(self.storage.get_status(), Status.NOT_FOUND)

    def test_get_status_endpoint_error(self):
        def fake_head():
            raise EndpointConnectionError(endpoint_url="https://fake-url")

        self.storage._head = fake_head
        self.assertEqual(self.storage.get_status(), Status.NOT_FOUND)


class TestCloudStorageAzureStatus(SimpleTestCase):
    def setUp(self):
        self.storage = AzureBlobCloudStorageClient(
            container="test-container",
            account_name="test-account",
            sas_token="test-sas-token",
        )

    def test_get_status_available(self):
        def fake_head():
            return None

        self.storage._head = fake_head
        self.assertEqual(self.storage.get_status(), Status.AVAILABLE)

    def test_get_status_forbidden(self):
        def fake_head():
            err = HttpResponseError(message="Forbidden", response=None)
            err.status_code = 403
            raise err

        self.storage._head = fake_head
        self.assertEqual(self.storage.get_status(), Status.FORBIDDEN)

    def test_get_status_not_found(self):
        def fake_head():
            err = HttpResponseError(message="Not Found", response=None)
            err.status_code = 404
            raise err

        self.storage._head = fake_head
        self.assertEqual(self.storage.get_status(), Status.NOT_FOUND)

    def test_get_status_endpoint_error(self):
        def fake_head():
            raise ServiceRequestError(message="Endpoint error")

        self.storage._head = fake_head
        self.assertEqual(self.storage.get_status(), Status.NOT_FOUND)
