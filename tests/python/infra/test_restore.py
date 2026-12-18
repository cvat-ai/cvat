# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

"""State isolation for the local test stack (PR #10499)."""

from collections.abc import Iterator
from contextlib import closing

import psycopg
import pytest
from infra.config import RuntimeConfig
from infra.instances.local.docker import project_service_port_map
from infra.instances.local.restore import LocalRestorer
from redis import Redis


@pytest.fixture(scope="module")
def services(pytestconfig: pytest.Config) -> dict[str, dict[int, int]]:
    if RuntimeConfig.parse_request(pytestconfig).platform != "local":
        pytest.skip("Requires a local Compose test stack")
    return project_service_port_map(RuntimeConfig.get_local_runtime_config().project_name)


@pytest.fixture(scope="module")
def restorer(services: dict[str, dict[int, int]]) -> Iterator[LocalRestorer]:
    with closing(LocalRestorer()) as client:
        yield client


@pytest.fixture
def queue_db(services: dict[str, dict[int, int]]) -> Iterator[Redis]:
    with Redis(host="127.0.0.1", port=services["cvat_redis_inmem"][6379]) as client:
        yield client


@pytest.mark.usefixtures("services")
def test_restore_ignores_pg_hostaddr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PGHOSTADDR", "invalid-address")
    with closing(LocalRestorer()) as client:
        client.restore_db()


def test_restore_with_active_template_session(
    services: dict[str, dict[int, int]], restorer: LocalRestorer
) -> None:
    def connect(database: str) -> psycopg.Connection:
        return psycopg.connect(
            host="127.0.0.1",
            hostaddr="127.0.0.1",
            port=services["cvat_db"][5432],
            user="root",
            dbname=database,
            autocommit=True,
        )

    with connect("postgres") as admin:
        admin.execute("ALTER DATABASE test_db ALLOW_CONNECTIONS true")
        try:
            with closing(connect("test_db")), closing(connect("cvat")) as working:
                working.execute("CREATE TABLE pytest_restore_marker (id integer)")
                restorer.restore_db()
        finally:
            admin.execute("ALTER DATABASE test_db ALLOW_CONNECTIONS false")

    with connect("cvat") as restored:
        assert restored.execute("SELECT to_regclass('pytest_restore_marker')").fetchone() == (None,)


def test_restore_preserves_periodic_jobs(queue_db: Redis, restorer: LocalRestorer) -> None:
    registry = "cvat:utils:periodic-jobs:pytest"
    scheduler = "rq:scheduler:scheduled_jobs"
    periodic = "pytest-periodic"
    temporary = "pytest-retry"
    future = 4102444800  # 2100-01-01 UTC
    try:
        queue_db.sadd(registry, periodic)
        queue_db.zadd(scheduler, {periodic: future, temporary: future})
        queue_db.hset(f"rq:job:{periodic}", "data", b"\xff")
        queue_db.hset(f"rq:job:{temporary}", "data", b"\xff")
        queue_db.zadd("rq:deferred:pytest", {temporary: future})

        restorer.restore_redis_inmem()

        assert queue_db.sismember(registry, periodic)
        assert queue_db.zscore(scheduler, periodic) == future
        assert queue_db.hget(f"rq:job:{periodic}", "data") == b"\xff"
        assert queue_db.zscore(scheduler, temporary) is None
        assert not queue_db.exists(f"rq:job:{temporary}", "rq:deferred:pytest")
    finally:
        queue_db.zrem(scheduler, periodic, temporary)
        queue_db.delete(registry, f"rq:job:{periodic}", f"rq:job:{temporary}", "rq:deferred:pytest")


def test_restore_large_binary_keyspace(queue_db: Redis, restorer: LocalRestorer) -> None:
    with queue_db.pipeline() as pipeline:
        for i in range(5000):
            pipeline.set(b"pytest:\xff:" + str(i).encode(), b"value")
        pipeline.execute()
    assert queue_db.exists(b"pytest:\xff:4999")

    restorer.restore_redis_inmem()

    assert not list(queue_db.scan_iter(match=b"pytest:\xff:*"))


def test_cache_databases_are_isolated(
    services: dict[str, dict[int, int]], restorer: LocalRestorer
) -> None:
    with (
        Redis(host="127.0.0.1", port=services["cvat_redis_inmem"][6379], db=1) as cache,
        Redis(host="127.0.0.1", port=services["cvat_redis_ondisk"][6666], protocol=2) as disk,
    ):
        cache.set("pytest-marker", "memory")
        disk.set("pytest-marker", "disk")

        restorer.restore_redis_inmem()
        assert cache.get("pytest-marker") is None
        assert disk.get("pytest-marker") == b"disk"

        restorer.restore_redis_ondisk()
        assert disk.get("pytest-marker") is None


@pytest.mark.parametrize(
    "active_key", ["rq:queue:pytest", "rq:queue:pytest:intermediate", "rq:wip:pytest"]
)
def test_busy_queue_blocks_reset(queue_db: Redis, restorer: LocalRestorer, active_key: str) -> None:
    try:
        if active_key.startswith("rq:wip:"):
            queue_db.zadd(active_key, {"running": 4102444800})
        else:
            queue_db.rpush(active_key, "queued")
        queue_db.set("pytest-marker", "pending")

        with pytest.raises(RuntimeError, match=active_key):
            restorer.drain_jobs(reset=True, timeout=0)

        assert queue_db.get("pytest-marker") == b"pending"
    finally:
        queue_db.delete(active_key, "pytest-marker")


def test_drain_discards_delayed_test_jobs(queue_db: Redis, restorer: LocalRestorer) -> None:
    try:
        queue_db.zadd("rq:deferred:pytest", {"pytest-child": 4102444800})
        queue_db.zadd("rq:scheduled:pytest", {"pytest-retry": 4102444800})
        queue_db.hset("rq:job:pytest-child", "status", "deferred")
        queue_db.hset("rq:job:pytest-retry", "status", "scheduled")

        restorer.drain_jobs()

        assert not queue_db.exists(
            "rq:deferred:pytest",
            "rq:scheduled:pytest",
            "rq:job:pytest-child",
            "rq:job:pytest-retry",
        )
    finally:
        queue_db.delete(
            "rq:deferred:pytest",
            "rq:scheduled:pytest",
            "rq:job:pytest-child",
            "rq:job:pytest-retry",
        )


def test_busy_worker_blocks_reset(queue_db: Redis, restorer: LocalRestorer) -> None:
    worker = "rq:worker:pytest"
    try:
        queue_db.sadd("rq:workers", worker)
        queue_db.hset(worker, "state", "busy")
        with pytest.raises(RuntimeError, match=worker):
            restorer.drain_jobs(timeout=0)

        queue_db.hset(worker, "state", "idle")
        restorer.restore_redis_inmem()
        assert queue_db.sismember("rq:workers", worker)
        assert queue_db.hget(worker, "state") == b"idle"
    finally:
        queue_db.srem("rq:workers", worker)
        queue_db.delete(worker)
