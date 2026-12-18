# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import json
import logging
from subprocess import CalledProcessError

import pytest
from infra.config import InfraProfile, RuntimeConfig
from infra.system_utils import run_command

logger = logging.getLogger(__name__)

OWNER_LABEL = "ai.cvat.pytest.project"
PROFILE_LABEL = "ai.cvat.pytest.profile"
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


def _docker_list_containers(
    *, project_name: str | None = None, allow_unavailable: bool = False
) -> list[dict]:
    command = ["docker", "ps", "-q"]
    if project_name is not None:
        command.extend(["-a", "--filter", f"label=com.docker.compose.project={project_name}"])
    try:
        container_ids, _ = run_command(command)
    except (FileNotFoundError, CalledProcessError):
        if allow_unavailable:
            return []
        raise
    if not container_ids:
        return []

    inspect_stdout, _ = run_command(["docker", "inspect", *container_ids.splitlines()])
    return [
        _normalize_docker_inspect_container(container) for container in json.loads(inspect_stdout)
    ]


def _normalize_docker_inspect_container(container: dict) -> dict:
    return {
        "Running": container["State"]["Running"],
        "Profile": (container["Config"].get("Labels") or {}).get(PROFILE_LABEL),
        "Owner": (container["Config"].get("Labels") or {}).get(OWNER_LABEL),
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


def check_profile(project: str, actual: str | None, requested: InfraProfile) -> None:
    # Existing stacks from before profile selection run the full service set.
    current = actual or InfraProfile.FULL.value
    if current != requested.value:
        raise pytest.UsageError(
            f"Project {project} uses --infra-profile={current}, requested {requested.value}. "
            "Use a different --run-prefix or bring the existing project down first."
        )


def check_project_ownership(
    project_name: str, model: dict, *, profile: InfraProfile | None = None
) -> bool:
    """Reject unmanaged resources, including orphans and unlabelled volume collisions."""
    exists = False
    for section, command, name_field in (
        ("services", ["ps", "-a"], "Names"),
        ("volumes", ["volume", "ls"], "Name"),
        ("networks", ["network", "ls"], "Name"),
    ):
        resources = model.get(section, {})
        expected = set()
        for key, resource in resources.items():
            if resource.get("external") or resource.get("container_name"):
                raise pytest.UsageError(f"Expected a project-scoped test resource: {key}")
            name = f"{project_name}_{key}"
            if section == "services":
                name += "_1"
            elif resource.get("name", name) != name:
                raise pytest.UsageError(f"Expected a project-scoped name for {key}")
            expected.add(name)

        template = (
            "{{." + name_field + '}}|{{.Label "com.docker.compose.project"}}|'
            '{{.Label "' + OWNER_LABEL + '"}}'
        )
        if section == "services":
            template += '|{{.Label "' + PROFILE_LABEL + '"}}'
        output, _ = run_command(["docker", *command, "--format", template])
        for line in output.splitlines():
            name, project, owner, *labels = line.split("|")
            if project != project_name and name not in expected:
                continue
            if project != project_name or owner != project_name:
                raise pytest.UsageError(
                    f"Refusing to manage {project_name}: {name} is not owned by this "
                    "pytest runtime. Use a different --run-prefix."
                )
            if section == "services" and profile is not None:
                check_profile(project_name, labels[0], profile)
            exists = True
    return exists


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


def project_service_port_map(
    project_name: str, *, profile: InfraProfile | None = None
) -> dict[str, dict[int, int]]:
    return discover_project(project_name, profile=profile)[1]


def discover_project(
    project_name: str, *, profile: InfraProfile | None = None, allow_unavailable: bool = False
) -> tuple[InfraProfile | None, dict[str, dict[int, int]]]:
    """Check all project labels, but expose endpoints only for running services."""
    service_ports: dict[str, dict[int, int]] = {}
    actual = None
    for container in _docker_list_containers(
        project_name=project_name, allow_unavailable=allow_unavailable
    ):
        if container["Project"] != project_name or not container["Service"]:
            continue
        if container["Owner"] != project_name:
            raise pytest.UsageError(f"Project {project_name} contains unmanaged containers")
        if actual is None:
            try:
                actual = InfraProfile(container["Profile"] or InfraProfile.FULL)
            except ValueError as exc:
                raise pytest.UsageError(f"Invalid profile on project {project_name}") from exc
        check_profile(project_name, container["Profile"], profile or actual)
        if not container["Running"]:
            continue
        port_map = service_ports.setdefault(container["Service"], {})
        for port in container["Ports"]:
            if port["Type"] == "tcp":
                port_map[port["PrivatePort"]] = port["PublicPort"]
    return actual, service_ports
