# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import gzip
import hashlib
import http.server
import io
import zlib
from collections.abc import Callable, Generator
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from typing import Any

import pytest
from cvat_sdk import Client
from cvat_sdk.core.downloading import Downloader
from urllib3.exceptions import DecodeError

from .util import make_pbar, run_http_server


@contextmanager
def _download_source(
    body: bytes, *, encoding: str | None = None, chunked: bool = False
) -> Generator[tuple[Downloader, str], None, None]:
    handler = partial(_DownloadHttpRequestHandler, body=body, encoding=encoding, chunked=chunked)
    with http.server.HTTPServer(("localhost", 0), handler) as server, run_http_server(server):
        url = f"http://localhost:{server.server_port}"
        with Client(url, check_server_version=False) as client:
            if encoding is not None:
                client.api_client.set_default_header("Accept-Encoding", encoding)
            yield Downloader(client), f"{url}/dataset"


class _DownloadHttpRequestHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def __init__(self, *args: Any, body: bytes, encoding: str | None, chunked: bool) -> None:
        self._body = body
        self._encoding = encoding
        self._chunked = chunked
        super().__init__(*args)

    def do_GET(self) -> None:
        self.send_response(http.HTTPStatus.OK)
        self.send_header("Connection", "close")
        self.send_header("Content-Disposition", 'attachment; filename="dataset.zip"')
        if self._encoding is not None:
            self.send_header("Content-Encoding", self._encoding)

        body = self._body
        if self._chunked:
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            midpoint = len(body) // 2
            for chunk in (body[:midpoint], body[midpoint:]):
                self.wfile.write(f"{len(chunk):x}\r\n".encode() + chunk + b"\r\n")
            self.wfile.write(b"0\r\n\r\n")
        else:
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)


# Regression test for https://github.com/cvat-ai/cvat/issues/11482
@pytest.mark.parametrize(
    ("encoding", "compress"),
    [
        pytest.param("gzip", gzip.compress, id="gzip"),
        pytest.param("deflate", zlib.compress, id="deflate"),
    ],
)
@pytest.mark.parametrize("chunked", [False, True], ids=["content-length", "chunked"])
def test_can_download_http_encoded_dataset(
    fxt_coco_dataset: Path,
    tmp_path: Path,
    encoding: str,
    compress: Callable[[bytes], bytes],
    chunked: bool,
) -> None:
    dataset = fxt_coco_dataset.read_bytes()
    body = compress(dataset)
    assert len(body) != len(dataset)
    output = io.StringIO()
    pbar = make_pbar(output, bar_format="{n}/{total}")

    with _download_source(body, encoding=encoding, chunked=chunked) as (downloader, url):
        result = downloader.download_file(url, tmp_path, pbar=pbar)

    assert result.parent == tmp_path
    assert result.read_bytes() == dataset
    progress = output.getvalue().strip().splitlines()
    assert progress[0] == "0/None"
    assert progress[-1] == f"{len(dataset)}/None"


@pytest.mark.parametrize("encoding", [None, "identity"])
def test_can_download_gzip_file_without_http_compression(
    tmp_path: Path, encoding: str | None
) -> None:
    data = gzip.compress(b"annotations")
    destination = tmp_path / "annotations.gz"
    output = io.StringIO()
    pbar = make_pbar(output, bar_format="{n}/{total}")

    with _download_source(data, encoding=encoding) as (downloader, url):
        result = downloader.download_file(url, destination, pbar=pbar)

    assert result == destination
    assert result.read_bytes() == data
    assert output.getvalue().strip().splitlines()[-1] == f"{len(data)}/{len(data)}"


def test_can_download_large_gzip_response(tmp_path: Path) -> None:
    # The suffix must survive the downloader's 10 MiB read boundary.
    data = b"a" * (10 * 2**20) + b"last chunk"
    body = gzip.compress(data)

    with _download_source(body, encoding="gzip") as (downloader, url):
        result = downloader.download_file(url, tmp_path / "large.txt")

    assert result.stat().st_size == len(data)
    with result.open("rb") as file:
        assert hashlib.file_digest(file, "sha256").digest() == hashlib.sha256(data).digest()


def test_invalid_gzip_header_leaves_no_download_files(tmp_path: Path) -> None:
    with _download_source(b"not a gzip stream", encoding="gzip") as (downloader, url):
        with pytest.raises(DecodeError):
            downloader.download_file(url, tmp_path / "broken.zip")

    assert not list(tmp_path.iterdir())
