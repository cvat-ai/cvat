# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import os

import pytest
from infra.config import InfraProfile, RuntimeConfig, RuntimeContext, RuntimeMode, RuntimeRequest

from .docker import discover_project
from .profiles import REQUIRED_SERVICES


def running_project_port_config(service_ports: dict) -> dict | None:
    expected_ports = {
        "http_port": ("traefik", 8080),
        "logs_port": ("traefik", 8090),
        "db_port": ("cvat_db", 5432),
        "redis_inmem_port": ("cvat_redis_inmem", 6379),
        "redis_ondisk_port": ("cvat_redis_ondisk", 6666),
    }
    if "moto" in service_ports:
        expected_ports["moto_port"] = ("moto", 9000)

    port_config = {}
    for name, (service_name, container_port) in expected_ports.items():
        host_port = service_ports.get(service_name, {}).get(container_port)
        if host_port is None:
            return None
        port_config[name] = int(host_port)
    return port_config


def configure_runtime_env(
    run_prefix: str,
    port_config: dict,
) -> None:
    os.environ["CVAT_TEST_RUN_PREFIX"] = run_prefix
    os.environ["CVAT_BASE_URL"] = f"http://localhost:{port_config['http_port']}"
    if "moto_port" in port_config:
        os.environ["CVAT_MOTO_ENDPOINT_URL"] = f"http://localhost:{port_config['moto_port']}"
        os.environ["CVAT_TEST_MOTO_PORT"] = str(port_config["moto_port"])
    else:
        os.environ.pop("CVAT_MOTO_ENDPOINT_URL", None)
        os.environ.pop("CVAT_TEST_MOTO_PORT", None)

    # config.py can be imported before session_start (e.g. by conftest),
    # so refresh module-level constants to the current runtime values.
    from shared.utils import config

    config.BASE_URL = os.environ["CVAT_BASE_URL"]
    config.API_URL = config.BASE_URL + "/api/"
    config.MOTO_ENDPOINT_URL = os.environ.get("CVAT_MOTO_ENDPOINT_URL")


def configure_local_runtime_env(config: pytest.Config) -> None:
    """Resolve a compatible live stack before running any fixtures."""
    request = RuntimeConfig.parse_request(config)
    run_prefix = request.run_prefix
    os.environ["CVAT_TEST_RUN_PREFIX"] = run_prefix
    if (
        request.collect_only
        or request.cleanup
        or request.runtime_mode not in (RuntimeMode.AUTO, RuntimeMode.UP)
    ):
        return

    local_runtime = RuntimeConfig.get_local_runtime_config(run_prefix)
    allow_external = (
        request.no_services
        and run_prefix == RuntimeConfig.get_default_run_prefix()
        and (request.automatic_profile or request.profile == InfraProfile.FULL)
        and not local_runtime.load_state()
    )

    project_name = local_runtime.project_name
    existing, services = discover_project(
        project_name,
        profile=None if request.automatic_profile else request.profile,
        allow_unavailable=allow_external,
    )
    if existing is None and allow_external:
        # External CI can supply endpoints without a local Docker project.
        RuntimeConfig.set_profile(config, InfraProfile.FULL)
        return
    if request.automatic_profile and existing is not None:
        if existing.rank < request.profile.rank:
            raise pytest.UsageError(
                f"Project {project_name} uses {existing.value}, but the selection needs "
                f"{request.profile.value}. Use another --run-prefix or bring the project down first."
            )
        RuntimeConfig.set_profile(config, existing)
        request = RuntimeConfig.parse_request(config)
    if request.no_services:
        bind_endpoints(request, services)


def bind_endpoints(request: RuntimeRequest, services: dict[str, dict[int, int]]) -> None:
    local_runtime = RuntimeConfig.get_local_runtime_config(request.run_prefix)
    project_name = local_runtime.project_name
    ports = running_project_port_config(services)
    missing = REQUIRED_SERVICES[request.profile].difference(services)
    if not ports or missing:
        reason = (
            f"Missing services: {', '.join(sorted(missing))}"
            if missing
            else "Missing published ports"
        )
        raise pytest.UsageError(
            f"{reason} on {project_name}. Start it with pytest tests/python up "
            f"--run-prefix={request.run_prefix} --infra-profile={request.profile.value}."
        )
    configure_runtime_env(request.run_prefix, ports)
    if request.no_services:
        return
    local_runtime.save_state(
        {
            "project_name": project_name,
            **ports,
            "dynamic_ports": local_runtime.compose_ports()["http_port"] == 0,
            "worker": str(RuntimeContext.get_run_dir()) if request.parallel else None,
            "base_url": os.environ["CVAT_BASE_URL"],
            "profile": request.profile.value,
            "moto_endpoint_url": os.environ.get("CVAT_MOTO_ENDPOINT_URL"),
        }
    )
