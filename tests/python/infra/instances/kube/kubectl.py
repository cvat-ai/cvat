# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import base64
import json
import logging
import subprocess
from time import monotonic, sleep

from infra.config import RuntimeContext

from .minikube import Cluster


class Kubectl:
    def __init__(self, cluster: Cluster, namespace: str = "internal") -> None:
        # The fixture URL webhooks.internal resolves to service webhooks in namespace internal.
        self.scope = ["--kubeconfig", str(cluster.kubeconfig), "--namespace", namespace]
        self.command = ["kubectl", *self.scope, "--context", cluster.name]

    def run(self, *args: str) -> str:
        return subprocess.check_output([*self.command, *args], text=True).strip()

    def ready_pod(self, selector: str, timeout: float = 60) -> str:
        deadline = monotonic() + timeout
        while True:
            pods = json.loads(
                self.run("get", "pods", "-l", selector, "-o", "json", "--request-timeout=5s")
            )
            for pod in pods["items"]:
                if pod["metadata"].get("deletionTimestamp"):
                    continue
                if any(
                    c["type"] == "Ready" and c["status"] == "True"
                    for c in pod["status"].get("conditions", [])
                ):
                    return pod["metadata"]["name"]
            if monotonic() >= deadline:
                raise TimeoutError(f"No ready pod for {selector} within {timeout}s")
            sleep(0.5)

    def password(self, name: str, key: str = "password") -> str:
        encoded = self.run("get", "secret", name, "-o", f"jsonpath={{.data.{key}}}")
        return base64.b64decode(encoded).decode()

    def diagnostics(self) -> None:
        output = RuntimeContext.get_run_dir() / "kube-logs"
        output.mkdir(exist_ok=True)
        commands = {"pods": ["get", "pods", "-o", "wide"], "events": ["get", "events"]}
        try:
            pods = self.run("get", "pods", "-o", "name", "--request-timeout=10s").splitlines()
            for pod in pods:
                commands[pod.split("/")[-1]] = ["logs", pod, "--all-containers", "--tail=2000"]
        except subprocess.SubprocessError:
            logging.warning("Could not list pods for diagnostics", exc_info=True)
        for name, args in commands.items():
            with (output / f"{name}.log").open("w") as log:
                subprocess.run(
                    [*self.command, "--request-timeout=10s", *args],
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    check=False,
                )
