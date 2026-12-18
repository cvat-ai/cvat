# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import json
import logging
import os
from pathlib import Path
from typing import Any

import pytest
import yaml
from infra.config import InfraProfile, LocalRuntimeConfig
from infra.system_utils import run_command

from .docker import COVERED_CONTAINERS, check_project_ownership, running_containers
from .profiles import REQUIRED_SERVICES

logger = logging.getLogger(__name__)


def build_local_dc_files(
    local_runtime: LocalRuntimeConfig, profile: InfraProfile, extra_dc_files: Any = None
) -> list[Path]:
    overlays = [
        "tests/docker-compose.static_cache.yml",
        "tests/docker-compose.file_share.yml",
        "tests/docker-compose.pat_settings.yml",
    ]
    if profile != InfraProfile.SIMPLE:
        overlays.append("tests/docker-compose.moto.yml")
    if profile == InfraProfile.FULL:
        overlays.append("tests/docker-compose.webhook_receiver.yml")

    dc_files = local_runtime.generated_compose_files + [
        local_runtime.cvat_root_dir / f for f in overlays
    ]
    if extra_dc_files is not None:
        dc_files += extra_dc_files
    return dc_files


def docker_compose_command(
    project_name: str, dc_files: list[Path], project_directory: Path
) -> list[str]:
    return [
        "docker",
        "compose",
        f"--project-name={project_name}",
        f"--project-directory={project_directory}",
        "--compatibility",
        f"--env-file={project_directory / 'tests/python/webhook_receiver/.env'}",
        *(f"--file={f}" for f in dc_files),
    ]


def start_services(
    *,
    project_name: str,
    default_project_name: str,
    rebuild: bool,
    dc_files: list[Path],
    project_directory: Path,
) -> None:
    running = running_containers()
    if project_name == default_project_name and {"cvat_server", "cvat_db"}.intersection(running):
        pytest.exit(
            "CVAT containers are already running. Stop them or use a separate --run-prefix."
        )

    command = docker_compose_command(project_name, dc_files, project_directory) + ["up", "-d"]
    if rebuild:
        command.append("--build")
    run_command(
        command,
        capture_output=False,
        logger=logger,
    )


def stop_services(
    *,
    project_name: str,
    dc_files: list[Path],
    project_directory: Path,
) -> None:
    command = docker_compose_command(project_name, dc_files, project_directory)
    model = json.loads(run_command([*command, "config", "--format", "json"])[0])
    check_project_ownership(project_name, model)
    run_command(
        command + ["down", "-v", "--remove-orphans"],
        capture_output=False,
        logger=logger,
    )


def namespace_traefik_labels(service_config: dict, *, project_name: str) -> None:
    labels = service_config.get("labels")
    if not isinstance(labels, dict):
        return

    router_service_names = {"cvat", "cvat-ui"}
    replacement = {name: f"{name}-{project_name}" for name in router_service_names}

    updated_labels: dict[str, str] = {}
    for key, value in labels.items():
        new_key = key
        for kind in ("routers", "services"):
            prefix = f"traefik.http.{kind}."
            if new_key.startswith(prefix):
                parts = new_key.split(".")
                name_idx = 3
                if len(parts) > name_idx and parts[name_idx] in replacement:
                    parts[name_idx] = replacement[parts[name_idx]]
                    new_key = ".".join(parts)
                break

        if (
            new_key.startswith("traefik.http.routers.")
            and new_key.endswith(".service")
            and isinstance(value, str)
            and value in replacement
        ):
            value = replacement[value]

        updated_labels[new_key] = value

    for new_name in replacement.values():
        rule_key = f"traefik.http.routers.{new_name}.rule"
        service_key = f"traefik.http.routers.{new_name}.service"
        if rule_key in updated_labels and service_key not in updated_labels:
            updated_labels[service_key] = new_name

    service_config["labels"] = updated_labels


def create_compose_files(
    generated_compose_files: list[Path],
    cvat_root_dir: Path,
    local_runtime: LocalRuntimeConfig,
    profile: InfraProfile,
) -> None:
    ports = local_runtime.compose_ports()
    os.environ["CVAT_TEST_MOTO_PORT"] = str(ports["moto_port"])
    for filename in generated_compose_files:
        source_name = "docker-compose.yml"
        if ".dev." in filename.name:
            source_name = "docker-compose.dev.yml"

        filename.parent.mkdir(parents=True, exist_ok=True)
        with (
            open(cvat_root_dir / source_name, "r") as dcf,
            open(filename, "w") as ndcf,
        ):
            dc_config = yaml.safe_load(dcf)
            is_dev_compose = ".dev." in filename.name

            for service_name, service_config in dc_config["services"].items():
                service_config.pop("container_name", None)
                debug_service = service_name == "cvat_server" or service_name.startswith(
                    "cvat_worker_"
                )
                if not is_dev_compose and profile != InfraProfile.FULL:
                    # Disable services in the base model so later test overlays cannot
                    # reintroduce workers by adding mounts or environment variables.
                    if service_name not in REQUIRED_SERVICES[profile]:
                        service_config["profiles"] = [InfraProfile.FULL.value]
                        continue
                    if debug_service:
                        service_config["depends_on"].pop("cvat_clickhouse", None)
                        service_config["environment"].update(
                            CVAT_ANALYTICS=0, DJANGO_LOG_SERVER_HOST="", NUMPROCS=1
                        )
                if is_dev_compose and not (
                    debug_service and os.getenv("CVAT_DEBUG_ENABLED") == "yes"
                ):
                    service_config.pop("ports", None)

                if not is_dev_compose and service_name in ("cvat_server", "cvat_worker_utils"):
                    service_env = service_config["environment"]
                    service_env["DJANGO_SETTINGS_MODULE"] = "cvat.settings.testing_rest"

                if not is_dev_compose and service_name in COVERED_CONTAINERS:
                    service_env = service_config["environment"]
                    service_env["COVERAGE_PROCESS_START"] = ".coveragerc"
                    service_config["volumes"].append(
                        "./tests/python/.coveragerc:/home/django/.coveragerc"
                    )
                if service_name == "traefik":
                    service_config["ports"] = [
                        f"127.0.0.1:{ports['http_port']}:8080",
                        f"127.0.0.1:{ports['logs_port']}:8090",
                    ]
                    service_env = service_config["environment"]
                    service_env["TRAEFIK_PROVIDERS_DOCKER_NETWORK"] = (
                        f"{local_runtime.project_name}_cvat"
                    )
                    service_env["TRAEFIK_PROVIDERS_DOCKER_CONSTRAINTS"] = (
                        f"Label(`com.docker.compose.project`,`{local_runtime.project_name}`)"
                    )
                if not is_dev_compose and service_name == "cvat_db":
                    service_config["ports"] = [
                        f"127.0.0.1:{ports['db_port']}:5432",
                    ]
                if not is_dev_compose and service_name == "cvat_redis_inmem":
                    service_config["ports"] = [
                        f"127.0.0.1:{ports['redis_inmem_port']}:6379",
                    ]
                if not is_dev_compose and service_name == "cvat_redis_ondisk":
                    service_config["ports"] = [
                        f"127.0.0.1:{ports['redis_ondisk_port']}:6666",
                    ]

                namespace_traefik_labels(
                    service_config,
                    project_name=local_runtime.project_name,
                )

            yaml.dump(dc_config, ndcf)


def delete_compose_files(generated_compose_files: list[Path]):
    for filename in generated_compose_files:
        filename.unlink(missing_ok=True)
