# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import logging
import os
from functools import cached_property
from pathlib import Path
from time import sleep

import pytest
from infra.config import InfraProfile, RuntimeConfig, RuntimeContext, RuntimeMode
from infra.instances.base_instance import InfraInstance, InfraPytestPlugin
from infra.system_utils import docker_cp, run_command

from .docker import COVERED_CONTAINERS, exec_container_as_root, running_containers
from .environment import configure_local_runtime_env
from .lifecycle import run_local_runtime_lifecycle
from .lock import lock_project
from .restore import LocalRestorer

logger = logging.getLogger(__name__)


class LocalInstance(InfraInstance):
    plugin_class: type[InfraPytestPlugin]

    @classmethod
    def can_handle_config(cls, config) -> bool:
        return RuntimeConfig.parse_request(config).platform == "local"

    def exec_cvat(self, command: list[str]):
        prefixed_name = RuntimeConfig.get_local_runtime_config().prefixed_container_name(
            "cvat_server"
        )
        return run_command(
            ["docker", "exec", prefixed_name] + command,
            logger=logger,
        )[0]

    def exec_redis_inmem(self, command: list[str]):
        prefixed_name = RuntimeConfig.get_local_runtime_config().prefixed_container_name(
            "cvat_redis_inmem"
        )
        return run_command(
            ["docker", "exec", prefixed_name] + command,
            logger=logger,
        )[0]

    def exec_cvat_cp(self, source: Path, target: str, *, cvat_host: str) -> None:
        docker_cp(source, f"{cvat_host}:{target}")

    def _get_cvat_host(self) -> str:
        local_runtime = RuntimeConfig.get_local_runtime_config()
        return local_runtime.prefixed_container_name("cvat_server")

    def collect_code_coverage_from_containers(self) -> None:
        running = set(running_containers())
        local_runtime = RuntimeConfig.get_local_runtime_config()
        for container in COVERED_CONTAINERS:
            prefixed_name = local_runtime.prefixed_container_name(container)
            if prefixed_name not in running:
                logger.info("Skipping coverage collection for absent container '%s'", prefixed_name)
                continue

            # find processes with code coverage
            pids = exec_container_as_root(container, ["pidof", "python", "-o", "1"]).split()

            # stop processes with code coverage
            exec_container_as_root(container, ["kill", "-15", *pids])
            sleep(3)

            coverage_file = exec_container_as_root(
                container,
                [
                    "sh",
                    "-lc",
                    "find /home/django -maxdepth 1 -name '.coverage*' "
                    "! -name '.coveragerc' -print -quit",
                ],
            )
            if not coverage_file:
                logger.warning("Skipping coverage collection for '%s': no coverage data", container)
                continue

            # get code coverage report
            exec_container_as_root(container, ["coverage", "combine"], capture_output=False)
            if RuntimeConfig.parse_request(self.config).parallel:
                docker_cp(
                    f"{prefixed_name}:home/django/.coverage",
                    str(RuntimeContext.get_run_dir() / f".coverage.{container}"),
                )
                continue
            exec_container_as_root(container, ["coverage", "json"], capture_output=False)
            docker_cp(
                f"{prefixed_name}:home/django/coverage.json",
                f"coverage_{container}.json",
            )

    def start(self) -> None:
        request = RuntimeConfig.parse_request(self.config)
        if request.collect_only or request.no_services:
            return

        if request.runtime_mode in (RuntimeMode.AUTO, RuntimeMode.UP) and not request.cleanup:
            RuntimeContext.write_runtime_context(request.run_prefix)

        run_local_runtime_lifecycle(self)

    def finish(self) -> None:
        request = RuntimeConfig.parse_request(self.config)
        if request.platform != "local":
            return

        if request.collect_only:
            return

        if self.should_collect_failure_logs():
            self.collect_failure_logs()

        if os.environ.get("COVERAGE_PROCESS_START") and not request.no_coverage_collection:
            self.collect_code_coverage_from_containers()

    def collect_failure_logs(self) -> None:
        local_runtime = RuntimeConfig.get_local_runtime_config()
        self.collect_project_logs(local_runtime.project_name, RuntimeContext.get_run_dir())

    @staticmethod
    def collect_project_logs(project_name: str, run_dir: Path) -> None:
        try:
            logs_dir = run_dir / "container-logs"
            logs_dir.mkdir(parents=True, exist_ok=True)
            names, _ = run_command(
                [
                    "docker",
                    "ps",
                    "-a",
                    "--filter",
                    f"label=com.docker.compose.project={project_name}",
                    "--format",
                    "{{.Names}}",
                ]
            )
        except Exception:
            logger.warning("Failed to list containers for diagnostics", exc_info=True)
            return

        for name in names.splitlines():
            try:
                stdout, stderr = run_command(["docker", "logs", name])
                (logs_dir / f"{name}.log").write_text(f"{stdout}\n{stderr}", encoding="utf-8")
                # Restrict inspect output to runtime status. The full configuration includes credentials.
                status, _ = run_command(["docker", "inspect", "--format", "{{json .State}}", name])
                (logs_dir / f"{name}.state.json").write_text(status, encoding="utf-8")
            except Exception:
                logger.warning("Failed to collect diagnostics for %s", name, exc_info=True)

    @cached_property
    def restorer(self) -> LocalRestorer:
        restorer = LocalRestorer(RuntimeConfig.parse_request(self.config).profile)
        self.config.add_cleanup(restorer.close)
        return restorer

    def restore_db(self) -> None:
        self.restorer.restore_db()

    def restore_clickhouse_db(self) -> None:
        if RuntimeConfig.parse_request(self.config).profile != InfraProfile.FULL:
            raise RuntimeError("ClickHouse requires --infra-profile=full")
        self.exec_cvat(
            [
                "/bin/sh",
                "-c",
                f'python "{RuntimeConfig.get_clickhouse_init_script()}" --clear',
            ]
        )

    def restore_redis_inmem(self) -> None:
        self.restorer.restore_redis_inmem()

    def restore_redis_ondisk(self) -> None:
        self.restorer.restore_redis_ondisk()


class LocalPytestPlugin(InfraPytestPlugin):
    @classmethod
    def configure(cls, config: pytest.Config) -> None:
        request = RuntimeConfig.parse_request(config)
        if not request.collect_only and request.runtime_mode != RuntimeMode.BUILD:
            runtime = RuntimeConfig.get_local_runtime_config(request.run_prefix)
            lock = lock_project(runtime.project_name)
            config.add_cleanup(lock.close)
        configure_local_runtime_env(config)


LocalInstance.plugin_class = LocalPytestPlugin
