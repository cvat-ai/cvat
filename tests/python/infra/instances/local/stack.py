# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import json
import logging
from pathlib import Path

import pytest
import yaml
from infra.config import InfraProfile, LocalRuntimeConfig
from infra.system_utils import run_command

from .compose import docker_compose_command, stop_services
from .docker import OWNER_LABEL, PROFILE_LABEL, check_project_ownership
from .profiles import REQUIRED_SERVICES

logger = logging.getLogger(__name__)


def prepare_project(
    runtime: LocalRuntimeConfig,
    compose_files: list[Path],
    profile: InfraProfile,
    *,
    keep_data: bool,
    require_new: bool = False,
) -> bool:
    # Resolve all overlays so services such as Moto and the webhook receiver
    # receive the same ownership marker as the base CVAT services.
    project = runtime.project_name
    command = docker_compose_command(project, compose_files, runtime.cvat_root_dir)
    model = json.loads(run_command([*command, "config", "--format", "json"])[0])
    if profile != InfraProfile.FULL:
        unexpected = model["services"].keys() - REQUIRED_SERVICES[profile] - {"s3-init"}
        if unexpected:
            raise pytest.UsageError(
                f"Unexpected services for {profile.value}: {', '.join(sorted(unexpected))}. "
                "Check COMPOSE_PROFILES and Compose overrides."
            )
    override = {}
    for section in ("services", "volumes", "networks"):
        override[section] = {}
        for key in model.get(section, {}):
            override[section][key] = {"labels": {OWNER_LABEL: project}}

    # Compose restarts completed one-shot services on every up. Preserve
    # existing Moto objects when the caller requested a previously seeded stack.
    if keep_data and "s3-init" in override["services"]:
        override["services"]["s3-init"]["entrypoint"] = ["true"]

    for service in override["services"].values():
        service["labels"][PROFILE_LABEL] = profile.value
    exists = check_project_ownership(project, model, profile=profile)
    if require_new and exists:
        raise pytest.UsageError(f"Parallel project already exists: {project}")
    runtime.ownership_file.write_text(yaml.safe_dump(override), encoding="utf-8")
    compose_files.append(runtime.ownership_file)
    return exists


def stop_project_services_best_effort(
    runtime: LocalRuntimeConfig, compose_files: list[Path]
) -> None:
    try:
        stop_services(
            project_name=runtime.project_name,
            dc_files=compose_files,
            project_directory=runtime.cvat_root_dir,
        )
    except Exception:
        logger.warning(
            "Failed to stop services for project '%s' during session cleanup",
            runtime.project_name,
            exc_info=True,
        )
    else:
        runtime.delete_state()
