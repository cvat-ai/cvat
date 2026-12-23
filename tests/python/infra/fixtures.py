# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import shlex

import pytest
from infra.instances import InfraInstance


def _command_args(command: list[str] | str) -> list[str]:
    return shlex.split(command) if isinstance(command, str) else command


def _instance(config: pytest.Config) -> InfraInstance:
    instance = getattr(config, "_cvat_infra_instance", None)
    if instance is None:
        raise RuntimeError("CVAT infra instance is not initialized")
    return instance


@pytest.fixture(scope="session")
def infra_instance(pytestconfig: pytest.Config) -> InfraInstance:
    """Return the active runtime for fixtures that need backend-specific services."""
    return _instance(pytestconfig)


def container_exec_cvat(request: pytest.FixtureRequest, command: list[str] | str) -> str:
    return _instance(request.config).exec_cvat(_command_args(command))


def exec_redis_inmem(config, command: list[str] | str) -> str:
    return _instance(config).exec_redis_inmem(_command_args(command))


@pytest.fixture(scope="function")
def restore_db_per_function(request):
    # Note that autouse fixtures are executed first within their scope, so be aware of the order
    # Pre-test DB setups (eg. with class-declared autouse setup() method) may be cleaned.
    # https://docs.pytest.org/en/stable/reference/fixtures.html#autouse-fixtures-are-executed-first-within-their-scope
    _instance(request.config).restore_db()


@pytest.fixture(scope="class")
def restore_db_per_class(request):
    _instance(request.config).restore_db()


@pytest.fixture(scope="function")
def restore_cvat_data_per_function(request):
    _instance(request.config).restore_cvat_data()


@pytest.fixture(scope="class")
def restore_cvat_data_per_class(request):
    _instance(request.config).restore_cvat_data()


@pytest.fixture(scope="function")
def restore_clickhouse_db_per_function(request):
    # Note that autouse fixtures are executed first within their scope, so be aware of the order
    # Pre-test DB setups (eg. with class-declared autouse setup() method) may be cleaned.
    # https://docs.pytest.org/en/stable/reference/fixtures.html#autouse-fixtures-are-executed-first-within-their-scope
    _instance(request.config).restore_clickhouse_db()


@pytest.fixture(scope="class")
def restore_clickhouse_db_per_class(request):
    _instance(request.config).restore_clickhouse_db()


@pytest.fixture(scope="function")
def restore_redis_inmem_per_function(request):
    # Note that autouse fixtures are executed first within their scope, so be aware of the order
    # Pre-test DB setups (eg. with class-declared autouse setup() method) may be cleaned.
    # https://docs.pytest.org/en/stable/reference/fixtures.html#autouse-fixtures-are-executed-first-within-their-scope
    _instance(request.config).restore_redis_inmem()


@pytest.fixture(scope="class")
def restore_redis_inmem_per_class(request):
    _instance(request.config).restore_redis_inmem()


@pytest.fixture(scope="function")
def restore_redis_ondisk_per_function(request):
    _instance(request.config).restore_redis_ondisk()


@pytest.fixture(scope="class")
def restore_redis_ondisk_per_class(request):
    _instance(request.config).restore_redis_ondisk()


@pytest.fixture(scope="class")
def restore_redis_ondisk_after_class(request):
    yield

    _instance(request.config).restore_redis_ondisk()
