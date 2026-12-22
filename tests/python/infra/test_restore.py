# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

"""State isolation for the local test stack (PR #10499)."""

from collections.abc import Iterator
from contextlib import closing

import psycopg
import pytest
from infra.config import InfraProfile, RuntimeConfig
from infra.instances.local.docker import project_service_port_map
from infra.instances.local.restore import LocalRestorer
from redis import Redis

from shared.fixtures.init import container_exec_cvat


@pytest.fixture(scope="module")
def services(pytestconfig: pytest.Config) -> dict[str, dict[int, int]]:
    if RuntimeConfig.parse_request(pytestconfig).platform != "local":
        pytest.skip("Requires a local Compose test stack")
    return project_service_port_map(RuntimeConfig.get_local_runtime_config().project_name)


@pytest.fixture(scope="module")
def restorer(
    services: dict[str, dict[int, int]], pytestconfig: pytest.Config
) -> Iterator[LocalRestorer]:
    with closing(LocalRestorer(RuntimeConfig.parse_request(pytestconfig).profile)) as client:
        yield client


@pytest.fixture
def queue_db(services: dict[str, dict[int, int]]) -> Iterator[Redis]:
    with Redis(host="127.0.0.1", port=services["cvat_redis_inmem"][6379]) as client:
        yield client


@pytest.mark.usefixtures("services")
def test_restore_ignores_pg_hostaddr(
    monkeypatch: pytest.MonkeyPatch, pytestconfig: pytest.Config
) -> None:
    monkeypatch.setenv("PGHOSTADDR", "invalid-address")
    with closing(LocalRestorer(RuntimeConfig.parse_request(pytestconfig).profile)) as client:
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


def test_multi_queue_dequeue_blocks_reset(
    request: pytest.FixtureRequest, queue_db: Redis, restorer: LocalRestorer
) -> None:
    # Stop at the handoff between RQ fetching the job and the worker marking itself busy.
    code = """
import os
from redis import Redis
from rq import Queue, Worker

client = Redis(host=os.environ["CVAT_REDIS_INMEM_HOST"])
queues = [Queue(name, connection=client) for name in ("pytest", "pytest-other")]
worker = Worker(queues, connection=client, name="pytest")
job = queues[0].enqueue(len, [], job_id="pytest-popped")
fetched, queue = worker.dequeue_job_and_maintain_ttl(timeout=1, max_idle_time=1)
assert fetched.id == job.id
"""
    try:
        container_exec_cvat(request, ["python", "-c", code])
        assert not queue_db.exists("rq:queue:pytest", "rq:queue:pytest:intermediate")
        with pytest.raises(RuntimeError, match="rq:job:pytest-popped"):
            restorer.drain_jobs(reset=True, timeout=0)
        assert queue_db.exists("rq:job:pytest-popped")
    finally:
        queue_db.delete("rq:job:pytest-popped", "rq:queue:pytest", "rq:worker:pytest")
        queue_db.srem("rq:queues", "rq:queue:pytest")


def test_due_retry_blocks_reset_until_enqueued(
    request: pytest.FixtureRequest, queue_db: Redis, restorer: LocalRestorer
) -> None:
    setup = """
import os
from datetime import datetime, timezone
from redis import Redis
from rq import Queue
from rq.scheduler import RQScheduler

client = Redis(host=os.environ["CVAT_REDIS_INMEM_HOST"])
queue = Queue("pytest", connection=client)
"""
    schedule = """
queue.enqueue_at(datetime.fromtimestamp(1, timezone.utc), len, [], job_id="pytest-due")
"""
    enqueue = """
scheduler = RQScheduler([queue], connection=client)
scheduler.prepare_registries([queue.name])
scheduler.enqueue_scheduled_jobs()
"""
    try:
        container_exec_cvat(request, ["python", "-c", setup + schedule])
        with pytest.raises(RuntimeError, match="rq:scheduled:pytest"):
            restorer.drain_jobs(timeout=0)
        container_exec_cvat(request, ["python", "-c", setup + enqueue])
        assert queue_db.lrange("rq:queue:pytest", 0, -1) == [b"pytest-due"]
        with pytest.raises(RuntimeError, match="rq:queue:pytest"):
            restorer.drain_jobs(timeout=0)
    finally:
        queue_db.delete("rq:job:pytest-due", "rq:scheduled:pytest", "rq:queue:pytest")
        queue_db.srem("rq:queues", "rq:queue:pytest")


def test_scheduler_locks_survive_reset(queue_db: Redis, restorer: LocalRestorer) -> None:
    lock = "rq:scheduler_lock"
    queue_lock = "rq:scheduler-lock:pytest"
    with queue_db.lock(queue_lock, timeout=30) as per_queue:
        with queue_db.lock(lock, timeout=30, blocking_timeout=2) as global_lock:
            with pytest.raises(RuntimeError, match=lock):
                restorer.drain_jobs(reset=True, timeout=0)
            assert global_lock.owned()
        restorer.restore_redis_inmem()
        assert per_queue.owned()


def test_expired_registration_waits_for_active_worker(
    queue_db: Redis, restorer: LocalRestorer
) -> None:
    worker = "rq:worker:pytest"
    registry = "rq:wip:pytest"
    try:
        queue_db.zadd(registry, {"pytest-expired": 1})
        queue_db.sadd("rq:workers", worker)
        queue_db.hset(worker, "current_job", "pytest-expired")
        with pytest.raises(RuntimeError, match=worker):
            restorer.drain_jobs(timeout=0)
        assert queue_db.exists(registry)

        queue_db.hdel(worker, "current_job")
        restorer.drain_jobs()
        assert not queue_db.exists(registry)
    finally:
        queue_db.srem("rq:workers", worker)
        queue_db.delete(worker, registry)


def test_restore_discards_unconsumed_webhooks(
    pytestconfig: pytest.Config, queue_db: Redis, restorer: LocalRestorer
) -> None:
    """A reduced stack can enqueue webhooks when an organization changes (PR #10500)."""
    if RuntimeConfig.parse_request(pytestconfig).profile == InfraProfile.FULL:
        pytest.skip("The full profile has a live webhook consumer")

    queue = "rq:queue:webhooks"
    job = "rq:job:pytest-webhook"
    try:
        queue_db.hset(job, "status", "queued")
        queue_db.rpush(queue, "pytest-webhook")

        restorer.drain_jobs()

        assert not queue_db.exists(queue, job)
    finally:
        queue_db.lrem(queue, 0, "pytest-webhook")
        queue_db.delete(job)
