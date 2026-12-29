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
from cvat_sdk.api_client import ApiException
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


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH"])
def test_modifying_request_is_not_repeated_on_gateway_timeout(
    fxt_server: _LocalServer, fxt_local_client: Client, method: str
):
    received_methods = []

    def handle(request: _RequestHandler) -> None:
        received_methods.append(request.command)
        request.reply(HTTPStatus.GATEWAY_TIMEOUT)

    fxt_server.handle = handle

    with pytest.raises(ApiException) as exc_info:
        fxt_local_client.api_client.rest_client.request(method, fxt_server.url)

    assert exc_info.value.status == HTTPStatus.GATEWAY_TIMEOUT
    assert received_methods == [method]


@pytest.mark.parametrize("method", ["GET", "DELETE"])
@pytest.mark.parametrize("is_connection_lost", [False, True])
def test_can_retry_request_when_server_is_unavailable(
    fxt_server: _LocalServer, fxt_local_client: Client, method: str, is_connection_lost: bool
):
    received_methods = []

    def handle(request: _RequestHandler) -> None:
        received_methods.append(request.command)
        if len(received_methods) > 1:
            request.reply()
        elif is_connection_lost:
            request.close_connection = True
        else:
            request.reply(HTTPStatus.SERVICE_UNAVAILABLE)

    fxt_server.handle = handle

    response = fxt_local_client.api_client.rest_client.request(method, fxt_server.url)

    assert response.status == HTTPStatus.OK
    assert received_methods == [method] * 2


@pytest.fixture
def fxt_used_connections(fxt_server: _LocalServer) -> list[tuple[str, int]]:
    """Client addresses of the received requests"""
    connections = []

    def handle(request: _RequestHandler) -> None:
        connections.append(request.client_address)
        request.reply()

    fxt_server.handle = handle
    return connections


@pytest.mark.parametrize("idle_time, is_connection_reused", [(10, True), (60, False)])
def test_idle_connection_is_replaced(
    monkeypatch: pytest.MonkeyPatch,
    fxt_server: _LocalServer,
    fxt_local_client: Client,
    fxt_used_connections: list[tuple[str, int]],
    idle_time: int,
    is_connection_reused: bool,
):
    clock = mock.Mock(return_value=0)
    monkeypatch.setattr("cvat_sdk.api_client.rest.monotonic", clock)
    rest_client = fxt_local_client.api_client.rest_client
    rest_client.GET(fxt_server.url)
    clock.return_value += idle_time

    rest_client.PUT(fxt_server.url)

    first, second = fxt_used_connections
    assert (first == second) == is_connection_reused


def test_idle_time_is_tracked_per_connection(
    monkeypatch: pytest.MonkeyPatch,
    fxt_server: _LocalServer,
    fxt_local_client: Client,
    fxt_used_connections: list[tuple[str, int]],
):
    clock = mock.Mock(return_value=0)
    monkeypatch.setattr("cvat_sdk.api_client.rest.monotonic", clock)
    rest_client = fxt_local_client.api_client.rest_client
    # The unread response occupies its connection, so the next request opens another one
    unread_response = rest_client.GET(fxt_server.url, _parse_response=False)
    rest_client.GET(fxt_server.url)
    unread_response.read()

    for _ in range(3):
        clock.return_value += 20
        rest_client.GET(fxt_server.url)

    unread_response = rest_client.GET(fxt_server.url, _parse_response=False)
    rest_client.PUT(fxt_server.url)
    unread_response.read()

    active, idle, *polling, last_get, last_put = fxt_used_connections
    assert active != idle
    assert {*polling, last_get} == {active}
    assert last_put not in (active, idle)
