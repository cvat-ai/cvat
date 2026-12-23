# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import os
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

import requests
from infra.config import InfraProfile

from .kubectl import Kubectl
from .minikube import Cluster


@dataclass(frozen=True)
class KubeDeployment:
    """Chart-specific installation and service names for a managed test cluster."""

    install: Callable[[Cluster, Kubectl, Path, InfraProfile], None]
    release: str = "cvat"
    namespace: str = "internal"
    moto: bool = True
    start_args: tuple[str, ...] = ()
    # Environment variable, service name and service port for additional HTTP clients.
    endpoints: tuple[tuple[str, str, int], ...] = ()


def deploy(cluster: Cluster, kube: Kubectl, root: Path, profile: InfraProfile) -> None:
    tag = os.environ.get("CVAT_VERSION", "dev")
    images = {"backend": f"cvat/server:{tag}"}
    if profile == InfraProfile.FULL:
        images["frontend"] = f"cvat/ui:{tag}"

    values = []
    for component, image in images.items():
        image_id = subprocess.check_output(
            ["docker", "image", "inspect", "--format={{.Id}}", image], text=True
        ).strip()
        # Roll pods when a local image is rebuilt under the same tag.
        values.extend(
            [
                "--set-string",
                f"cvat.{component}.tag={tag}",
                "--set-string",
                f"cvat.{component}.annotations.test-image={image_id}",
            ]
        )
    cluster.run("image", "load", "--daemon", *images.values())

    install = [
        "helm",
        "upgrade",
        "--install",
        *kube.scope,
        "--kube-context",
        cluster.name,
        "--create-namespace",
        "--wait",
        "--timeout=10m",
    ]
    tests = root / "tests"
    charts = tests / "k8s"
    if profile != InfraProfile.SIMPLE:
        subprocess.run(
            [
                *install,
                "test",
                str(charts / "test-chart"),
                "--set",
                f"webhooks={str(profile == InfraProfile.FULL).lower()}",
                "--set-file",
                f"receiver={tests / 'python/webhook_receiver/server.py'}",
            ],
            check=True,
        )
    if profile != InfraProfile.FULL:
        values.extend(["-f", str(charts / "reduced.values.yaml")])
    if profile == InfraProfile.STANDARD:
        values.extend(["-f", str(charts / "standard.values.yaml")])

    # Dependency resolution writes Chart.lock and charts/. Keep checkouts read-only.
    with TemporaryDirectory() as tmp:
        chart = Path(tmp) / "helm-chart"
        shutil.copytree(root / "helm-chart", chart)
        subprocess.run(
            ["helm", "dependency", "update", str(chart)],
            env={**os.environ, "HELM_REPOSITORY_CACHE": str(Path(tmp) / "cache")},
            check=True,
        )
        subprocess.run(
            [
                *install,
                "--wait-for-jobs",
                "cvat",
                str(chart),
                "-f",
                str(chart / "cvat.values.yaml"),
                "-f",
                str(chart / "test.values.yaml"),
                *values,
            ],
            check=True,
        )


def seed_storage(kube: Kubectl, tests: Path, moto_port: int) -> None:
    pod = kube.ready_pod("app=moto")
    for path, target in [
        ("init_s3.py", "init_s3.py"),
        ("mounted_file_share", "mounted_file_share"),
        ("cypress/e2e/actions_tasks/assets/case_65_manifest", "images_with_manifest"),
    ]:
        # kubectl cp nests directories when the destination already exists.
        kube.run("exec", pod, "--", "rm", "-rf", f"/mnt/{target}")
        kube.run("cp", str(tests / path), f"{pod}:/mnt/{target}")
    # Existing Moto pods retain objects even when the fixture files are copied again.
    with requests.Session() as client:
        client.trust_env = False
        response = client.post(
            f"http://127.0.0.1:{moto_port}/moto-api/reset", timeout=10, allow_redirects=False
        )
        if response.status_code != 200:
            raise requests.HTTPError(f"Moto reset failed with HTTP {response.status_code}")
    kube.run(
        "exec",
        pod,
        "--",
        "env",
        "AWS_ENDPOINT_URL=http://localhost:9000",
        "AWS_ACCESS_KEY_ID=moto_access_key",
        "AWS_SECRET_ACCESS_KEY=moto_secret_key",
        "AWS_DEFAULT_REGION=us-east-1",
        "python",
        "/mnt/init_s3.py",
    )
