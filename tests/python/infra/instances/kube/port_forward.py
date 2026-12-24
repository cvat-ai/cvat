# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import re
import subprocess
from time import monotonic, sleep

import pytest
from infra.config import RuntimeContext

from .kubectl import Kubectl


class Forwards:
    """Let kubectl bind ephemeral loopback ports and own each tunnel independently."""

    def __init__(self, kube: Kubectl) -> None:
        self.kube = kube
        self.endpoints: set[tuple[str, int]] = set()
        self.active: dict[tuple[str, int], tuple[subprocess.Popen, int]] = {}

    @staticmethod
    def stop(process: subprocess.Popen) -> None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()

    def close(self) -> None:
        for process, _ in self.active.values():
            self.stop(process)
        self.active.clear()
        self.endpoints.clear()

    def endpoint(self, service: str, remote: int) -> int:
        self.endpoints.add((service, remote))
        return self.port(service, remote)

    @pytest.hookimpl(tryfirst=True)
    def pytest_runtest_setup(self) -> None:
        # Existing clients retain their URLs. Recover between tests without
        # replaying any request that was interrupted by a lost tunnel.
        for service, remote in self.endpoints:
            self.port(service, remote)

    def port(self, service: str, remote: int) -> int:
        key = (service, remote)
        active = self.active.get(key)
        if active and active[0].poll() is None:
            return active[1]

        local = active[1] if active and key in self.endpoints else ""
        path = RuntimeContext.get_run_dir() / f"{service}-{remote}.forward.log"
        for _ in range(3):
            with path.open("ab") as log:
                offset = log.tell()
                process = subprocess.Popen(
                    [
                        *self.kube.command,
                        "port-forward",
                        "--address=127.0.0.1",
                        f"service/{service}",
                        f"{local}:{remote}",
                    ],
                    stdout=log,
                    stderr=subprocess.STDOUT,
                )
            try:
                deadline = monotonic() + 15
                with path.open("rb") as reader:
                    reader.seek(offset)
                    while process.poll() is None and monotonic() < deadline:
                        match = re.search(rb"Forwarding from 127\.0\.0\.1:(\d+)", reader.readline())
                        if match:
                            port = int(match[1])
                            self.active[key] = (process, port)
                            return port
                        sleep(0.05)
            finally:
                if key not in self.active or self.active[key][0] is not process:
                    self.stop(process)
        raise RuntimeError(f"Could not forward {service}:{remote}. See {path}")
