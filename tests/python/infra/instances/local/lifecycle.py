# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import logging
import sys
from functools import partial
from pathlib import Path
from subprocess import CalledProcessError

import pytest
from infra import health as infra_health
from infra.config import RuntimeConfig, RuntimeMode
from infra.system_utils import docker_cp, run_command

from .compose import (
    build_local_dc_files,
    create_compose_files,
    delete_compose_files,
    start_services,
    stop_services,
)
from .docker import project_containers_running, project_exists, running_containers
from .stack import (
    StackCompatibilityError,
    ensure_project_stack_compatible,
    stop_project_services_best_effort,
)

logger = logging.getLogger(__name__)


def run_local_runtime_lifecycle(instance) -> None:
    local_runtime = RuntimeConfig.get_local_runtime_config(
        cvat_root_dir=instance.deps.cvat_root_dir
    )
    request = RuntimeConfig.parse_request(instance.config)
    runtime_mode = request.runtime_mode
    project_name = local_runtime.project_name
    compose_files = build_local_dc_files(local_runtime, extra_dc_files=instance.deps.extra_dc_files)
    generated_compose_files = local_runtime.generated_compose_files

    if runtime_mode == RuntimeMode.DUMPDB:
        dump_db(
            prefixed_container_name=local_runtime.prefixed_container_name,
            cvat_root_dir=instance.deps.cvat_root_dir,
            cvat_db_dir=instance.deps.cvat_db_dir,
        )
        pytest.exit("data.json has been updated", returncode=0)

    if request.cleanup:
        delete_compose_files(generated_compose_files)
        pytest.exit("All generated test files have been deleted", returncode=0)

    create_compose_files(
        generated_compose_files,
        instance.deps.cvat_root_dir,
        local_runtime,
    )

    if runtime_mode == RuntimeMode.DOWN:
        stop_services(
            project_name=project_name,
            dc_files=compose_files,
            project_directory=instance.deps.cvat_root_dir,
        )
        local_runtime.delete_state()
        pytest.exit("All testing containers are stopped", returncode=0)

    project_running = project_containers_running(project_name)
    if project_running and runtime_mode == RuntimeMode.AUTO:
        try:
            ensure_project_stack_compatible(local_runtime)
        except StackCompatibilityError as exc:
            logger.warning("Reconfiguring project %s with Docker Compose: %s", project_name, exc)
            project_running = False

    if (
        runtime_mode == RuntimeMode.AUTO
        and not project_running
        and not project_exists(project_name)
    ):
        # Session finish is skipped if startup fails. Register cleanup before compose up.
        instance.config.add_cleanup(
            partial(stop_project_services_best_effort, project_name=project_name)
        )

    if runtime_mode == RuntimeMode.UP or not project_running or request.rebuild:
        start_services(
            project_name=project_name,
            default_project_name=RuntimeConfig.get_default_run_prefix(),
            rebuild=request.rebuild,
            dc_files=compose_files,
            project_directory=instance.deps.cvat_root_dir,
        )
    if request.keep_data:
        infra_health.wait_for_services(instance.deps.waiting_time)
    else:
        restore_runtime_state_from_assets(instance, local_runtime)

    if runtime_mode == RuntimeMode.UP:
        pytest.exit("All necessary containers have been created and started.", returncode=0)


def restore_runtime_state_from_assets(instance, local_runtime) -> None:
    prefixed_name = local_runtime.prefixed_container_name
    instance.restore_cvat_data()
    docker_cp(
        instance.deps.cvat_db_dir / "restore.sql",
        f"{prefixed_name('cvat_db')}:/tmp/restore.sql",
    )
    docker_cp(
        instance.prepare_runtime_db_fixture(),
        f"{prefixed_name('cvat_server')}:/tmp/data.json",
    )
    infra_health.wait_for_services(instance.deps.waiting_time)
    instance.exec_cvat(
        [
            "sh",
            "-c",
            "./manage.py flush --no-input && ./manage.py loaddata_sorted /tmp/data.json",
        ]
    )
    run_command(
        [
            "docker",
            "exec",
            prefixed_name("cvat_db"),
            "psql",
            "-U",
            "root",
            "-d",
            "postgres",
            "-v",
            "from=cvat",
            "-v",
            "to=test_db",
            "-f",
            "/tmp/restore.sql",
        ],
        logger=logger,
    )
    instance.restore_clickhouse_db()
    instance.restore_redis_inmem()
    instance.restore_redis_ondisk()
    infra_health.wait_for_auth_login_ready()


def dump_db(*, prefixed_container_name, cvat_root_dir: Path, cvat_db_dir: Path) -> None:
    if prefixed_container_name("cvat_server") not in running_containers():
        pytest.exit("CVAT is not running")
    try:
        run_command(
            [
                sys.executable,
                str(cvat_root_dir / "tests/python/shared/utils/dump_test_db.py"),
                "--container",
                prefixed_container_name("cvat_server"),
                "--output",
                str(cvat_db_dir / "data.json"),
            ],
            capture_output=False,
            logger=logger,
        )
    except CalledProcessError:
        pytest.exit("Database dump failed.\n")
