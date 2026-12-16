# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import os

from infra.config import RuntimeConfig, RuntimeMode

from .docker import (
    project_service_port_map,
    used_host_ports,
)


def _running_project_port_config(service_ports: dict) -> dict | None:
    expected_ports = {
        "http_port": ("traefik", 8080),
        "logs_port": ("traefik", 8090),
        "db_port": ("cvat_db", 5432),
        "redis_inmem_port": ("cvat_redis_inmem", 6379),
        "redis_ondisk_port": ("cvat_redis_ondisk", 6666),
        "moto_port": ("moto", 9000),
    }

    port_config = {}
    for name, (service_name, container_port) in expected_ports.items():
        host_port = service_ports.get(service_name, {}).get(container_port)
        if host_port is None:
            return None
        port_config[name] = int(host_port)
    return port_config


def configure_runtime_env(
    project_name: str,
    port_config: dict,
) -> None:
    os.environ["CVAT_TEST_RUN_PREFIX"] = project_name
    os.environ["CVAT_BASE_URL"] = f"http://localhost:{port_config['http_port']}"
    os.environ["CVAT_MOTO_ENDPOINT_URL"] = f"http://localhost:{port_config['moto_port']}"
    # tests/docker-compose.moto.yml uses these compose envs for host bindings.
    os.environ["CVAT_TEST_MOTO_PORT"] = str(port_config["moto_port"])

    # config.py can be imported before session_start (e.g. by conftest),
    # so refresh module-level constants to the current runtime values.
    from shared.utils import config

    config.BASE_URL = os.environ["CVAT_BASE_URL"]
    config.API_URL = config.BASE_URL + "/api/"
    config.MOTO_ENDPOINT_URL = os.environ["CVAT_MOTO_ENDPOINT_URL"]


def configure_local_runtime_env(config) -> None:
    """Resolve endpoints before test modules import the shared URL constants."""
    request = RuntimeConfig.parse_request(config)
    project_name = request.run_prefix
    os.environ["CVAT_TEST_RUN_PREFIX"] = project_name
    if (
        request.collect_only
        or request.cleanup
        or request.runtime_mode not in (RuntimeMode.AUTO, RuntimeMode.UP)
    ):
        return

    local_runtime = RuntimeConfig.get_local_runtime_config(project_name)
    if request.no_services:
        # Externally managed sessions should work without Docker discovery.
        ports = local_runtime.load_state()
        if ports and "http_port" in ports and "moto_port" in ports:
            configure_runtime_env(project_name, ports)
        return

    service_ports = project_service_port_map(project_name)
    port_config = local_runtime.resolve_port_config(
        default_project_name=RuntimeConfig.get_default_run_prefix(),
        used_ports=used_host_ports(exclude_project_name=project_name),
        runtime_has_containers=bool(service_ports),
        running_port_config=_running_project_port_config(service_ports),
    )
    configure_runtime_env(project_name, port_config)
    local_runtime.save_state(
        {
            "project_name": project_name,
            **port_config,
            "base_url": os.environ["CVAT_BASE_URL"],
            "moto_endpoint_url": os.environ["CVAT_MOTO_ENDPOINT_URL"],
        }
    )
