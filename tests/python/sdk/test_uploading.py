# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import json
from http import HTTPStatus
from math import ceil
from pathlib import Path
from unittest import mock

import pytest
import urllib3
from cvat_sdk import Client
from cvat_sdk.api_client.exceptions import ApiException
from cvat_sdk.core import uploading
from cvat_sdk.core.exceptions import CvatSdkException
from cvat_sdk.core.proxies.tasks import Task

pytestmark = pytest.mark.infra_profile("standard")


class TestTusUpload:
    # Regression tests for https://github.com/cvat-ai/cvat/issues/11445

    @pytest.fixture(autouse=True)
    def setup(self, fxt_login: tuple[Client, str], fxt_new_task: Task, fxt_coco_file: Path) -> None:
        client, _ = fxt_login
        self.transport = client.api_client.rest_client
        self.task = fxt_new_task
        self.annotations = fxt_coco_file

    @pytest.mark.parametrize(
        ("chunk_count", "failures"),
        [(2, ()), (6, (1, 3, 5)), (4, (1, 2, 3))],
    )
    def test_tus_completes_after_lost_responses(
        self, monkeypatch: pytest.MonkeyPatch, chunk_count: int, failures: tuple[int, ...]
    ) -> None:
        # CVAT removes upload metadata on completion, so keep the last response.
        assert all(1 <= i < chunk_count for i in failures)
        size = self.annotations.stat().st_size
        chunk_size = ceil(size / chunk_count)
        monkeypatch.setattr(uploading, "TUS_CHUNK_SIZE", chunk_size)
        send_chunk = self.transport.PATCH
        offsets = []

        def lose_responses(*args, **kwargs):
            response = send_chunk(*args, **kwargs)
            offsets.append(int(response.headers["Upload-Offset"]))
            if len(offsets) in failures:
                raise urllib3.exceptions.ProtocolError("response lost")
            return response

        monkeypatch.setattr(self.transport, "PATCH", lose_responses)
        self.task.import_annotations("COCO 1.0", self.annotations)

        assert offsets == [chunk_size * i for i in range(1, chunk_count)] + [size]
        assert len(self.task.get_annotations().shapes) == 1

    def test_tus_resumes_after_partial_write_on_last_attempt(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        send_chunk = self.transport.PATCH
        offsets = []

        def replay_chunk(*args, headers, body, **kwargs):
            offsets.append(int(headers["Upload-Offset"]))
            if len(offsets) < uploading.MAX_TUS_RETRIES:
                raise ApiException(status=HTTPStatus.INTERNAL_SERVER_ERROR)
            if len(offsets) == uploading.MAX_TUS_RETRIES:
                # A prefix was accepted, so replaying the full chunk triggers a real 409.
                send_chunk(*args, headers=headers, body=body[:1], **kwargs)
            return send_chunk(*args, headers=headers, body=body, **kwargs)

        monkeypatch.setattr(self.transport, "PATCH", replay_chunk)
        self.task.import_annotations("COCO 1.0", self.annotations)

        assert offsets == [0] * uploading.MAX_TUS_RETRIES + [1]
        assert len(self.task.get_annotations().shapes) == 1

    def test_tus_success_resets_retry_budget(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(uploading, "TUS_CHUNK_SIZE", self.annotations.stat().st_size - 1)
        error = ApiException(status=HTTPStatus.INTERNAL_SERVER_ERROR)
        responses = [error, error, mock.DEFAULT] * 2
        with mock.patch.object(
            self.transport, "PATCH", side_effect=responses, wraps=self.transport.PATCH
        ) as patch:
            self.task.import_annotations("COCO 1.0", self.annotations)

        assert patch.call_count == len(responses)
        assert len(self.task.get_annotations().shapes) == 1

    def test_tus_stops_after_repeated_errors_without_progress(self) -> None:
        with (
            mock.patch.object(
                self.transport, "PATCH", side_effect=urllib3.exceptions.ProtocolError("offline")
            ) as patch,
            pytest.raises(CvatSdkException, match="Too many upload errors"),
        ):
            self.task.import_annotations("COCO 1.0", self.annotations)

        assert patch.call_count == uploading.MAX_TUS_RETRIES

    def test_tus_does_not_retry_forbidden_response(self) -> None:
        with (
            mock.patch.object(
                self.transport, "PATCH", side_effect=ApiException(status=HTTPStatus.FORBIDDEN)
            ) as patch,
            pytest.raises(ApiException) as error,
        ):
            self.task.import_annotations("COCO 1.0", self.annotations)

        assert error.value.status == HTTPStatus.FORBIDDEN
        patch.assert_called_once()


class TestUploadQueryParameters:
    # Regression tests for https://github.com/cvat-ai/cvat/issues/11481

    def test_can_upload_backup_without_query_params(
        self, fxt_login: tuple[Client, str], fxt_new_task: Task, tmp_path: Path
    ) -> None:
        client, _ = fxt_login
        backup = tmp_path / "backup.zip"
        fxt_new_task.download_backup(backup)
        url = client.api_map.make_endpoint_url(client.tasks.api.create_backup_endpoint.path)

        response = uploading.Uploader(client).upload_file(
            url, backup, meta={"filename": backup.name}
        )
        request, _ = client.wait_for_completion(json.loads(response.data)["rq_id"])

        assert request.result_id != fxt_new_task.id
        assert client.tasks.retrieve(request.result_id).size == fxt_new_task.size

    def test_annotation_upload_preserves_query_params(
        self, fxt_login: tuple[Client, str], fxt_new_task: Task, fxt_coco_file: Path
    ) -> None:
        client, _ = fxt_login
        url = client.api_map.make_endpoint_url(
            fxt_new_task.api.create_annotations_endpoint.path, kwsub={"id": fxt_new_task.id}
        )
        query_params = {"format": "COCO 1.0", "filename": fxt_coco_file.name}
        original = query_params.copy()

        response = uploading.Uploader(client).upload_file(
            url, fxt_coco_file, meta={"filename": fxt_coco_file.name}, query_params=query_params
        )
        client.wait_for_completion(json.loads(response.data)["rq_id"])

        assert query_params == original
