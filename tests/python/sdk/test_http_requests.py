# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import io
import threading
from collections.abc import Callable, Generator
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import pytest
import urllib3
from cvat_sdk import Client, Config
from cvat_sdk.core.downloading import Downloader
from cvat_sdk.core.uploading import DataUploader

CLIENT_TIMEOUT = (3, 4)


class _LocalServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("localhost", 0), _RequestHandler)
        self.handle: Callable[[_RequestHandler], None] = _RequestHandler.reply

    @property
    def url(self) -> str:
        return f"http://localhost:{self.server_port}"


class _RequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"  # enables keep-alive connections
    server: _LocalServer

    def _handle(self) -> None:
        self.server.handle(self)

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _handle

    def read_body(self) -> bytes:
        return self.rfile.read(int(self.headers.get("Content-Length", 0)))

    def reply(
        self,
        status: HTTPStatus = HTTPStatus.OK,
        *,
        headers: dict[str, str] | None = None,
        body: bytes = b"",
    ) -> None:
        self.send_response(status)
        for key, value in {"Content-Length": str(len(body)), **(headers or {})}.items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def fxt_server() -> Generator[_LocalServer, None, None]:
    """A local server. Set its "handle" attribute to change how it processes requests"""
    with _LocalServer() as server:
        server_thread = threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.01}
        )
        server_thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            server_thread.join()


@pytest.fixture
def fxt_local_client(fxt_server: _LocalServer) -> Generator[Client, None, None]:
    """A client of the local server"""
    with Client(fxt_server.url, check_server_version=False) as client:
        yield client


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
        (5, (5, 5)),
        ((5, 6), (5, 6)),
        ((None, None), (None, None)),
    ],
)
def test_request_timeout_is_passed_to_urllib3(
    fxt_offline_client: Client,
    fxt_urllib3_request: mock.Mock,
    method: str,
    request_timeout: float | tuple[float | None, float | None] | None,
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


def test_request_body_is_passed_to_urllib3_as_file(
    fxt_offline_client: Client, fxt_urllib3_request: mock.Mock
):
    fxt_offline_client.api_client.rest_client.POST("http://localhost", body={"key": "value"})

    # urllib3 sends files in blocks, but `bytes` with a single write, which is limited by
    # the connection timeout, so sending a large body over a slow connection would fail.
    body = fxt_urllib3_request.call_args.kwargs["body"]
    assert isinstance(body, io.BytesIO)
    assert body.read() == b'{"key": "value"}'


@pytest.mark.parametrize(
    "max_request_size, response_statuses",
    [
        pytest.param(2**20, [202, 200, 202], id="multipart"),
        pytest.param(1, [202, 201, 204, 202], id="tus"),
    ],
)
def test_uploaded_data_is_passed_to_urllib3_as_file(
    fxt_offline_client: Client,
    fxt_urllib3_request: mock.Mock,
    tmp_path: Path,
    max_request_size: int,
    response_statuses: list[int],
):
    data = b"image data"
    file_path = tmp_path / "image.jpg"
    file_path.write_bytes(data)
    tus_headers = {
        "Location": "http://localhost/file",
        "Upload-Filename": file_path.name,
        "Upload-Offset": str(len(data)),
    }
    fxt_urllib3_request.side_effect = [
        urllib3.HTTPResponse(status=status, headers=tus_headers) for status in response_statuses
    ]

    uploader = DataUploader(fxt_offline_client, max_request_size=max_request_size)
    uploader.upload_files("http://localhost", [file_path], image_quality=70)

    # The last request only finishes the upload
    data_request = fxt_urllib3_request.call_args_list[-2]
    body = data_request.kwargs["body"]
    assert isinstance(body, io.BytesIO)
    assert data in body.read()


@pytest.mark.parametrize(
    "status, redirected_request",
    [
        (HTTPStatus.TEMPORARY_REDIRECT, ("POST", "/new", b'{"key": "value"}')),
        (HTTPStatus.SEE_OTHER, ("GET", "/new", b"")),
    ],
)
def test_can_redirect_request_with_body(
    fxt_server: _LocalServer,
    fxt_local_client: Client,
    status: HTTPStatus,
    redirected_request: tuple[str, str, bytes],
):
    received_requests = []

    def handle(request: _RequestHandler) -> None:
        received_requests.append((request.command, request.path, request.read_body()))
        if request.path == "/new":
            request.reply()
        else:
            request.reply(status, headers={"Location": "/new"})

    fxt_server.handle = handle

    response = fxt_local_client.api_client.rest_client.POST(
        fxt_server.url + "/old", body={"key": "value"}
    )

    assert response.status == HTTPStatus.OK
    assert received_requests == [("POST", "/old", b'{"key": "value"}'), redirected_request]
