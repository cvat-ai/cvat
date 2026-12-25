# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from collections.abc import Generator
from http import HTTPStatus
from pathlib import Path
from unittest import mock

import pytest
import urllib3
from cvat_sdk import Client, Config
from cvat_sdk.core.downloading import Downloader

CLIENT_TIMEOUT = (3, 4)


@pytest.fixture
def fxt_offline_client() -> Generator[Client, None, None]:
    """A client for tests that use fxt_urllib3_request instead of a server"""
    config = Config(request_timeout=CLIENT_TIMEOUT)
    with Client("http://localhost", config=config, check_server_version=False) as client:
        yield client


@pytest.fixture
def fxt_urllib3_request(monkeypatch: pytest.MonkeyPatch, fxt_offline_client: Client) -> mock.Mock:
    """Receives the requests of fxt_offline_client instead of urllib3"""
    urllib3_request = mock.Mock(return_value=urllib3.HTTPResponse(status=HTTPStatus.OK))
    rest_client = fxt_offline_client.api_client.rest_client
    monkeypatch.setattr(rest_client.pool_manager, "request", urllib3_request)

    return urllib3_request


def _get_passed_timeout(urllib3_request: mock.Mock) -> tuple[float | None, float | None]:
    urllib3_request.assert_called_once()
    timeout = urllib3_request.call_args.kwargs["timeout"]
    return timeout.connect_timeout, timeout.read_timeout


@pytest.mark.parametrize("method", ["GET", "POST"])
@pytest.mark.parametrize(
    "request_timeout, passed_timeout",
    [
        (None, CLIENT_TIMEOUT),
        ((5, 6), (5, 6)),
        ((None, None), (None, None)),
    ],
)
def test_request_timeout_is_passed_to_urllib3(
    fxt_offline_client: Client,
    fxt_urllib3_request: mock.Mock,
    method: str,
    request_timeout: tuple[float | None, float | None] | None,
    passed_timeout: tuple[float | None, float | None],
):
    fxt_offline_client.api_client.rest_client.request(
        method, "http://localhost", _request_timeout=request_timeout
    )

    assert _get_passed_timeout(fxt_urllib3_request) == passed_timeout


@pytest.mark.parametrize("request_timeout", [[5, 6], [0.5, 6], [5, None]])
def test_request_timeout_can_be_list(
    fxt_offline_client: Client,
    fxt_urllib3_request: mock.Mock,
    request_timeout: list[float | None],
):
    fxt_offline_client.api_client.server_api.retrieve_about(
        _request_timeout=request_timeout, _parse_response=False
    )

    assert _get_passed_timeout(fxt_urllib3_request) == tuple(request_timeout)


def test_download_uses_client_timeout(
    fxt_offline_client: Client, fxt_urllib3_request: mock.Mock, tmp_path: Path
):
    Downloader(fxt_offline_client).download_file("http://localhost", tmp_path / "file.zip")

    assert _get_passed_timeout(fxt_urllib3_request) == CLIENT_TIMEOUT
