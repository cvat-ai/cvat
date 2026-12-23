# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

"""Kubernetes lifecycle and recovery contracts (PR #10501)."""

import json
import os
import sys
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import Mock, call, patch

import pytest
import requests
from infra.config import InfraProfile, RuntimeMode
from infra.instances import InstanceConfig
from infra.instances.kube import KubeInstance
from infra.instances.kube.helm import KubeDeployment, seed_storage
from infra.instances.kube.kubectl import Kubectl
from infra.instances.kube.minikube import Cluster
from infra.instances.kube.port_forward import Forwards

from shared.fixtures.init import container_exec_cvat

from .test_profile_selection import collect


@pytest.fixture
def cluster(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Cluster]:
    pytest.importorskip("fcntl")
    monkeypatch.setenv("HOME", str(tmp_path))
    runtime = Cluster("recovery")
    try:
        yield runtime
    finally:
        runtime.lock.close()


def test_duplicate_prefix_rejected(cluster: Cluster) -> None:
    with pytest.raises(pytest.UsageError, match="is in use"):
        Cluster("recovery")


def test_reject_unowned_cluster(cluster: Cluster) -> None:
    cluster.store.save_state({"cluster": "minikube"})
    cluster.lock.close()
    with pytest.raises(pytest.UsageError, match="ownership file"):
        Cluster("recovery")
    assert cluster.store.load_state() == {"cluster": "minikube"}


def test_down_is_repeatable(cluster: Cluster, monkeypatch: pytest.MonkeyPatch) -> None:
    cluster.store.save_state({"cluster": cluster.name})
    cluster.kubeconfig.touch()
    calls = []
    monkeypatch.setattr(cluster, "run", lambda *args: calls.append(args))

    cluster.down()
    cluster.down()

    assert calls == [("delete",)]
    assert not cluster.kubeconfig.exists()
    assert cluster.store.load_state() is None


def test_explicit_resources_checked_against_cluster(
    cluster: Cluster, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cluster, "profile", lambda: {"Config": {"CPUs": 4, "Memory": 8192}})
    with pytest.raises(pytest.UsageError, match="cpus=4"):
        cluster.prepare(2, None)
    with pytest.raises(pytest.UsageError, match="memory=8192"):
        cluster.prepare(None, 4096)


def test_wait_for_ready_replacement(cluster: Cluster, monkeypatch: pytest.MonkeyPatch) -> None:
    kube = Kubectl(cluster)
    ready = {"conditions": [{"type": "Ready", "status": "True"}]}
    responses = iter(
        [
            [],
            [
                {"metadata": {"name": "old", "deletionTimestamp": "now"}, "status": ready},
                {"metadata": {"name": "starting"}, "status": {}},
                {"metadata": {"name": "new"}, "status": ready},
            ],
        ]
    )
    monkeypatch.setattr(kube, "run", lambda *args: json.dumps({"items": next(responses)}))
    assert kube.ready_pod("component=server") == "new"


def test_retry_preserves_other_redis_forward(cluster: Cluster, tmp_path: Path) -> None:
    kube = Kubectl(cluster)
    script = tmp_path / "forward.py"
    script.write_text("""
import sys
from pathlib import Path

port = sys.argv[-1][1:]
flag = Path(__file__).with_suffix(".retry")
if port == "6666" and not flag.exists():
    flag.touch()
    sys.exit(1)
print(f"Forwarding from 127.0.0.1:{port} -> {port}", flush=True)
import signal
signal.pause()
""")
    kube.command = [sys.executable, str(script)]
    forwards = Forwards(kube)
    try:
        assert forwards.port("redis", 6379) == 6379
        first = forwards.active["redis"][0]
        assert forwards.port("kvrocks", 6666) == 6666
        assert script.with_suffix(".retry").exists()
        assert first.poll() is None
        first.terminate()
        first.wait(timeout=5)
        assert forwards.port("redis", 6379) == 6379
        assert forwards.active["redis"][0] is not first
    finally:
        forwards.close()


def test_kube_insufficient_profile_rejected() -> None:
    result = collect("--platform=kube", "--infra-profile=standard")
    assert result.returncode == pytest.ExitCode.USAGE_ERROR
    assert "requires at least --infra-profile=full" in result.stderr


@pytest.mark.parametrize("history", [None, [["engine", "0001"]]])
def test_reuse_rejects_stale_template(cluster: Cluster, history: list[list[str]] | None) -> None:
    cluster.state["profile"] = "standard"
    if history is not None:
        cluster.state["migrations"] = history

    with pytest.raises(pytest.UsageError, match="incompatible migration history"):
        cluster.check_migrations([["engine", "0001"], ["engine", "0002"]])


def test_restore_rebuilds_missing_template(
    request: pytest.FixtureRequest, restore_cvat_data_per_class: None
) -> None:
    # Simulate losing the container filesystem without changing the pod name.
    container_exec_cvat(request, ["test", "-f", "/tmp/cvat_data_template/cvat_data.tar.bz2"])
    container_exec_cvat(request, ["rm", "-rf", "/tmp/cvat_data_template"])
    container_exec_cvat(request, ["rm", "-rf", "/home/django/data/12/artifacts"])
    request.getfixturevalue("restore_cvat_data_per_function")
    container_exec_cvat(request, ["test", "-d", "/home/django/data/12/artifacts"])


def test_storage_seed_stops_if_reset_fails(tmp_path: Path) -> None:
    kube = Mock(spec=Kubectl)
    kube.ready_pod.return_value = "moto-pod"
    with patch.object(requests.Session, "post", autospec=True) as post:
        post.return_value.status_code = 503
        with pytest.raises(requests.HTTPError, match="Moto reset failed with HTTP 503"):
            seed_storage(kube, tmp_path, 12345)

    assert post.call_args.args[1] == "http://127.0.0.1:12345/moto-api/reset"
    assert all("python" not in call.args for call in kube.run.call_args_list)


@pytest.mark.parametrize("remote", [80, 9000])
def test_endpoint_recovery_preserves_client_url(
    cluster: Cluster, tmp_path: Path, remote: int
) -> None:
    kube = Kubectl(cluster)
    script = tmp_path / "endpoint.py"
    script.write_text("""
import os
import signal
import sys

local, remote = sys.argv[-1].split(":")
print(f"Forwarding from 127.0.0.1:{local or os.getpid()} -> {remote}", flush=True)
signal.pause()
""")
    kube.command = [sys.executable, str(script)]
    forwards = Forwards(kube)
    try:
        port = forwards.endpoint("example", remote)
        process, _ = forwards.active["example"]
        process.terminate()
        process.wait(timeout=5)

        forwards.pytest_runtest_setup()

        replacement, new_port = forwards.active["example"]
        assert replacement.poll() is None
        assert new_port == port
    finally:
        forwards.close()


def test_worker_cleanup_checks_ownership(
    cluster: Cluster, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    worker = tmp_path / "gw0"
    cluster.store.save_state({"cluster": cluster.name, "worker": str(worker)})
    cluster.lock.close()
    commands = []
    monkeypatch.setattr(Cluster, "run", lambda self, *args: commands.append((self.name, args)))

    KubeInstance.cleanup_worker("recovery", tmp_path / "gw1")
    assert cluster.store.state_file.exists()
    assert not commands

    KubeInstance.cleanup_worker("recovery", worker)
    assert commands == [(cluster.name, ("delete",))]
    assert not cluster.store.state_file.exists()


def test_custom_deployment_uses_its_own_endpoints(
    cluster: Cluster, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cluster.lock.close()
    session = Mock()
    session.config.getoption.return_value = None
    request = session.config._cvat_runtime_request
    request.run_prefix = "recovery"
    request.runtime_mode = RuntimeMode.AUTO
    request.profile = InfraProfile.FULL
    request.parallel = 0
    request.no_services = request.keep_data = False
    install = Mock()
    deployment = KubeDeployment(
        install=install,
        namespace="example",
        release="custom",
        moto=False,
        endpoints=(("EXAMPLE_URL", "example", 8080),),
    )
    deps = InstanceConfig(tmp_path, tmp_path, 30, None, kube_deployment=deployment)
    runtime = KubeInstance(session, deps)
    monkeypatch.setenv("EXAMPLE_URL", "")
    with (
        runtime.cluster.lock,
        patch.object(runtime.cluster, "start"),
        patch.object(runtime.forwards, "endpoint", side_effect=[32000, 32001]) as forward,
        patch("infra.instances.kube.instance.configure_runtime_env") as configure,
        patch.object(runtime, "_seed") as seed,
        patch.object(KubeInstance, "restorer"),
    ):
        runtime.restorer.applied_migrations.return_value = []
        runtime.start()
        install.assert_called_once_with(runtime.cluster, runtime.kube, tmp_path, InfraProfile.FULL)
        assert runtime.kube.scope[-1] == "example"
        assert forward.call_args_list == [call("custom-traefik", 80), call("example", 8080)]
        configure.assert_called_once_with("recovery", {"http_port": 32000})
        seed.assert_called_once_with({"http_port": 32000})
        assert os.environ["EXAMPLE_URL"] == "http://localhost:32001"
