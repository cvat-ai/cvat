# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import gzip
import http.server
import io
from pathlib import Path

import pytest
from cvat_sdk import Client
from cvat_sdk.core.downloading import Downloader

from .util import make_pbar, run_http_server


# Regression test for https://github.com/cvat-ai/cvat/issues/11482
@pytest.mark.parametrize("header", [None, "Accept-Encoding", "accept-encoding"])
def test_download_requests_identity_without_changing_defaults(
    tmp_path: Path, header: str | None
) -> None:
    archive = gzip.compress(b"annotations")
    received = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            received.append(self.headers.get_all("Accept-Encoding"))
            self.send_response(http.HTTPStatus.OK)
            payload = archive
            if "gzip" in self.headers.get("Accept-Encoding", ""):
                payload = gzip.compress(archive)
                self.send_header("Content-Encoding", "gzip")

            self.send_header("Content-Type", "application/gzip")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    output = io.StringIO()
    pbar = make_pbar(output, bar_format="{n}/{total}")
    with http.server.HTTPServer(("localhost", 0), Handler) as server, run_http_server(server):
        url = f"http://localhost:{server.server_port}"
        with Client(url, check_server_version=False) as client:
            if header is not None:
                client.api_client.set_default_header(header, "gzip, deflate")
            defaults = client.api_client.get_common_headers()
            result = Downloader(client).download_file(
                f"{url}/dataset", tmp_path / "annotations.gz", pbar=pbar
            )
            assert client.api_client.get_common_headers() == defaults

    assert result.read_bytes() == archive
    assert received == [["identity"]]
    assert output.getvalue().strip().splitlines()[-1] == f"{len(archive)}/{len(archive)}"


# Regression test for https://github.com/cvat-ai/cvat/issues/11482
def test_download_decodes_content_encoding(tmp_path: Path) -> None:
    archive = gzip.compress(b"annotations")
    payload = gzip.compress(archive)
    assert len(payload) != len(archive)

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            # Encode the response regardless of the requested encoding
            self.send_response(http.HTTPStatus.OK)
            self.send_header("Content-Type", "application/gzip")
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    output = io.StringIO()
    pbar = make_pbar(output, bar_format="{n}/{total}")
    with http.server.HTTPServer(("localhost", 0), Handler) as server, run_http_server(server):
        url = f"http://localhost:{server.server_port}"
        with Client(url, check_server_version=False) as client:
            result = Downloader(client).download_file(
                f"{url}/dataset", tmp_path / "annotations.gz", pbar=pbar
            )

    assert result.read_bytes() == archive
    assert output.getvalue().strip().splitlines()[-1] == f"{len(archive)}/None"
