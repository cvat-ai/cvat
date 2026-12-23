# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import logging
import os
import subprocess
from pathlib import Path

import pytest
import requests
from infra import health
from infra.config import InfraProfile, RuntimeConfig, RuntimeContext, RuntimeMode, RuntimeRequest
from infra.instances.base_instance import InfraInstance, InfraPytestPlugin, InstanceConfig
from infra.instances.environment import configure_runtime_env
from infra.instances.restore import Restorer

from .helm import KubeDeployment, deploy, seed_storage
from .kubectl import Kubectl
from .minikube import Cluster
from .port_forward import Forwards


class KubePlugin(InfraPytestPlugin):
    @classmethod
    def register_options(cls, group: pytest.OptionGroup) -> None:
        group.addoption("--kube-cpus", type=int, help="Minikube CPUs (default 4)")
        group.addoption("--kube-memory", type=int, help="Minikube memory in MiB (default 8192)")


class KubeInstance(InfraInstance):
    plugin_class = KubePlugin

    @classmethod
    def can_handle_config(cls, config: pytest.Config) -> bool:
        return RuntimeConfig.parse_request(config).platform == "kube"

    def __init__(self, session: pytest.Session, deps: InstanceConfig) -> None:
        super().__init__(session, deps)
        self.cluster = Cluster(RuntimeConfig.parse_request(self.config).run_prefix)
        self.config.add_cleanup(self.cluster.lock.close)
        self.deployment = deps.kube_deployment or KubeDeployment(install=deploy)
        self.kube = Kubectl(self.cluster, self.deployment.namespace)
        self.forwards = Forwards(self.kube)
        self._client: Restorer | None = None
        self._ports: dict[str, int] = {}

    def start(self) -> None:
        try:
            self._run_lifecycle(RuntimeConfig.parse_request(self.config))
        except (
            subprocess.CalledProcessError,
            FileNotFoundError,
            TimeoutError,
            requests.RequestException,
        ) as exc:
            pytest.exit(
                f"Kubernetes lifecycle failed: {exc} See {RuntimeContext.get_run_dir()}",
                returncode=pytest.ExitCode.TESTS_FAILED,
            )

    def _run_lifecycle(self, request: RuntimeRequest) -> None:
        deployment = self.deployment
        release = deployment.release
        state = self.cluster.state
        if state and state.get("release", "cvat") != release:
            raise pytest.UsageError(
                "Cluster belongs to another deployment. Use another --run-prefix."
            )
        if request.runtime_mode == RuntimeMode.DOWN:
            self.cluster.down()
            pytest.exit("Kubernetes test cluster removed.", returncode=0)

        if request.parallel and state:
            raise pytest.UsageError(f"Worker prefix {request.run_prefix} already exists")

        exists = self.cluster.prepare(
            self.config.getoption("--kube-cpus"), self.config.getoption("--kube-memory")
        )
        if request.parallel:
            state["worker"] = str(RuntimeContext.get_run_dir())
        if (request.keep_data or request.no_services) and not state.get("ready"):
            raise pytest.UsageError("Kubernetes reuse requires a seeded cluster. Run up first.")
        if state.get("profile"):
            current = InfraProfile(state["profile"])
            if request.automatic_profile and current.rank >= request.profile.rank:
                RuntimeConfig.set_profile(self.config, current)
                request = RuntimeConfig.parse_request(self.config)
            elif request.profile != current:
                raise pytest.UsageError(
                    f"Existing cluster uses {current.value}. Run down or use another --run-prefix."
                )

        if not exists:

            def cleanup_new_cluster() -> None:
                if request.runtime_mode == RuntimeMode.AUTO or not state.get("ready"):
                    self.cluster.down()

            self.config.add_cleanup(cleanup_new_cluster)
        self.config.add_cleanup(self.forwards.close)
        self.config.add_cleanup(self.close_client)
        if not request.no_services:
            state["release"] = release
            self.cluster.start(*deployment.start_args)
            state.update(profile=request.profile.value, ready=False)
            self.cluster.store.save_state(state)
            deployment.install(self.cluster, self.kube, self.deps.cvat_root_dir, request.profile)

        ports = {"http_port": self.forwards.endpoint(f"{release}-traefik", 80)}
        if deployment.moto and request.profile != InfraProfile.SIMPLE:
            ports["moto_port"] = self.forwards.endpoint("moto", 9000)
        for variable, service, port in deployment.endpoints:
            os.environ[variable] = f"http://localhost:{self.forwards.endpoint(service, port)}"
        configure_runtime_env(request.run_prefix, ports)
        self.config.pluginmanager.register(self.forwards)
        if request.keep_data or request.no_services:
            health.wait_for_services(self.deps.waiting_time)
            self.cluster.check_migrations(self.restorer.applied_migrations())
        else:
            self._seed(ports)
            state["migrations"] = self.restorer.applied_migrations()

        if not request.no_services:
            state["ready"] = True
            self.cluster.store.save_state(state)
        if request.runtime_mode == RuntimeMode.UP:
            pytest.exit(
                f"Started {self.cluster.name}. Attach with --platform=kube "
                f"--run-prefix={request.run_prefix} --no-services.",
                returncode=0,
            )

    def _seed(self, ports: dict[str, int]) -> None:
        tests = self.deps.cvat_root_dir / "tests"
        if "moto_port" in ports:
            seed_storage(self.kube, tests, ports["moto_port"])
        self.exec_cvat_cp(
            tests / "mounted_file_share",
            "/tmp/mounted_file_share",
            cvat_host=self._get_cvat_host(),
        )
        self.exec_cvat(
            [
                "sh",
                "-c",
                "cp -r /tmp/mounted_file_share/. /home/django/share/ && rm -rf /tmp/mounted_file_share",
            ]
        )
        self.restore_runtime_state_from_assets()

    def close_client(self) -> None:
        if self._client:
            self._client.close()
            self._client = None

    @property
    def restorer(self) -> Restorer:
        release = self.deployment.release
        ports = {
            "db_port": self.forwards.port(f"{release}-postgresql", 5432),
            "redis_inmem_port": self.forwards.port(f"{release}-redis-master", 6379),
            "redis_ondisk_port": self.forwards.port(f"{release}-kvrocks", 6666),
        }
        if self._client is None or self._ports != ports:
            self.close_client()
            self._client = Restorer(
                RuntimeConfig.parse_request(self.config).profile,
                ports,
                user="postgres",
                password=self.kube.password(f"{release}-postgres-secret", "postgres-password"),
                redis_password=self.kube.password(f"{release}-redis-secret"),
                ondisk_password=self.kube.password(f"{release}-kvrocks-secret"),
            )
            self._ports = ports
        return self._client

    def _get_cvat_host(self) -> str:
        return self.kube.ready_pod("component=server")

    def exec_cvat(self, command: list[str], *, cvat_host: str | None = None) -> str:
        return self.kube.run(
            "exec", cvat_host or self._get_cvat_host(), "-c", "cvat-backend", "--", *command
        )

    def exec_redis_inmem(self, command: list[str]) -> str:
        return self.kube.run(
            "exec",
            self.kube.ready_pod("app.kubernetes.io/name=redis"),
            "--",
            "sh",
            "-c",
            'export REDISCLI_AUTH="$REDIS_PASSWORD"; exec "$@"',
            "sh",
            *command,
        )

    def exec_cvat_cp(self, source: Path, target: str, *, cvat_host: str) -> None:
        self.kube.run("cp", "-c", "cvat-backend", str(source), f"{cvat_host}:{target}")

    @staticmethod
    def cleanup_worker(prefix: str, directory: Path) -> None:
        """Recover only a cluster started by this worker in this run."""
        cluster = Cluster(prefix)
        with cluster.lock:
            if cluster.state.get("worker") != str(directory):
                return
            try:
                if cluster.kubeconfig.exists():
                    Kubectl(cluster).diagnostics(directory)
            finally:
                cluster.down()

    def finish(self) -> None:
        if self.should_collect_failure_logs():
            self.collect_failure_logs()

    def collect_failure_logs(self) -> None:
        if self.cluster.kubeconfig.exists():
            try:
                self.kube.diagnostics(RuntimeContext.get_run_dir())
            except (OSError, subprocess.SubprocessError):
                logging.warning("Cannot collect Kubernetes logs", exc_info=True)
