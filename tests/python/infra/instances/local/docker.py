# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import json
import logging

from infra.config import RuntimeConfig
from infra.system_utils import run_command

logger = logging.getLogger(__name__)

COVERED_CONTAINERS = (
    "cvat_server",
    "cvat_worker_annotation",
    "cvat_worker_import",
    "cvat_worker_export",
    "cvat_worker_quality_reports",
    "cvat_worker_webhooks",
    "cvat_worker_utils",
)


def exec_container_as_root(container: str, command: list[str], capture_output=True):
    prefixed_name = RuntimeConfig.get_local_runtime_config().prefixed_container_name(container)
    return run_command(
        [
            "docker",
            "exec",
            "-u",
            "root",
            prefixed_name,
            *command,
        ],
        capture_output=capture_output,
        logger=logger,
    )[0]


def _docker_list_containers() -> list[dict]:
    container_ids, _ = run_command(["docker", "ps", "-q"])
    if not container_ids:
        return []

    inspect_stdout, _ = run_command(["docker", "inspect", *container_ids.splitlines()])
    return [
        _normalize_docker_inspect_container(container) for container in json.loads(inspect_stdout)
    ]


def _normalize_docker_inspect_container(container: dict) -> dict:
    return {
        "Project": (container["Config"].get("Labels") or {}).get("com.docker.compose.project"),
        "Service": (container["Config"].get("Labels") or {}).get("com.docker.compose.service"),
        "Ports": _normalize_docker_inspect_ports(
            container.get("NetworkSettings", {}).get("Ports") or {}
        ),
    }


def _normalize_docker_inspect_ports(ports: dict) -> list[dict]:
    normalized_ports = []
    for private_port_spec, bindings in ports.items():
        private_port, _, port_type = private_port_spec.partition("/")
        if not bindings:
            continue
        for binding in bindings:
            host_port = binding.get("HostPort")
            if host_port:
                normalized_ports.append(
                    {
                        "PrivatePort": int(private_port),
                        "PublicPort": int(host_port),
                        "Type": port_type,
                    }
                )
    return normalized_ports


def running_containers() -> list[str]:
    return run_command(["docker", "ps", "--format", "{{.Names}}"])[0].splitlines()


def project_exists(project_name: str) -> bool:
    label = f"label=com.docker.compose.project={project_name}"
    # Stopped containers and volumes can belong to an explicitly started stack.
    return any(
        run_command(["docker", *args, "--filter", label])[0]
        for args in (["ps", "-aq"], ["volume", "ls", "-q"])
    )


def project_containers_running(project_name: str) -> bool:
    REQUIRED_RUNNING_CONTAINERS = COVERED_CONTAINERS + (
        "cvat_db",
        "cvat_clickhouse",
        "cvat_opa",
        "moto",
        "webhook_receiver",
        "cvat_redis_inmem",
        "cvat_redis_ondisk",
        "cvat_worker_chunks",
        "cvat_worker_consensus",
        "traefik",
    )

    containers = set(running_containers())
    expected = {f"{project_name}_{container}_1" for container in REQUIRED_RUNNING_CONTAINERS}
    return expected.issubset(containers)


def used_host_ports(*, exclude_project_name: str | None = None) -> set[int]:
    ports: set[int] = set()
    for container in _docker_list_containers():
        if exclude_project_name and container["Project"] == exclude_project_name:
            continue
        for port in container.get("Ports") or []:
            public_port = port.get("PublicPort")
            if public_port is not None:
                ports.add(int(public_port))
    return ports


def project_service_port_map(project_name: str) -> dict[str, dict[int, int]]:
    service_ports: dict[str, dict[int, int]] = {}
    for container in _docker_list_containers():
        if container["Project"] != project_name or not container["Service"]:
            continue
        port_map = service_ports.setdefault(container["Service"], {})
        for port in container["Ports"]:
            if port["Type"] == "tcp":
                port_map[port["PrivatePort"]] = port["PublicPort"]
    return service_ports
