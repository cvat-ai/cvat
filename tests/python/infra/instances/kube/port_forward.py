# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import re
import subprocess
from time import monotonic, sleep

from infra.config import RuntimeContext

from .kubectl import Kubectl


class Forwards:
    """Let kubectl bind ephemeral loopback ports and own each tunnel independently."""

    def __init__(self, kube: Kubectl) -> None:
        self.kube = kube
        self.active: dict[str, tuple[subprocess.Popen, int]] = {}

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

    def port(self, service: str, remote: int) -> int:
        active = self.active.get(service)
        if active and active[0].poll() is None:
            return active[1]

        path = RuntimeContext.get_run_dir() / f"{service}.forward.log"
        for _ in range(3):
            with path.open("ab") as log:
                offset = log.tell()
                process = subprocess.Popen(
                    [
                        *self.kube.command,
                        "port-forward",
                        "--address=127.0.0.1",
                        f"service/{service}",
                        f":{remote}",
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
                            self.active[service] = (process, port)
                            return port
                        sleep(0.05)
            finally:
                if service not in self.active or self.active[service][0] is not process:
                    self.stop(process)
        raise RuntimeError(f"Could not forward {service}. See {path}")
