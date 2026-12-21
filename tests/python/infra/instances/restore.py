# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from pathlib import Path
from time import monotonic, sleep

import psycopg
from infra.config import InfraProfile
from redis import Redis

from .profiles import DISABLED_QUEUES

_RESET_RQ = Path(__file__).with_name("reset_rq.lua").read_text(encoding="utf-8")


class Restorer:
    """Session clients for the selected runtime's loopback endpoints."""

    def __init__(
        self,
        profile: InfraProfile,
        ports: dict[str, int],
        *,
        user: str,
        password: str | None = None,
        redis_password: str | None = None,
        ondisk_password: str | None = None,
    ) -> None:
        self._postgres: psycopg.Connection | None = None
        self._disabled_queues = DISABLED_QUEUES[profile]
        self._user = user
        self._password = password
        self._db_port = ports["db_port"]
        self._redis = Redis(
            host="127.0.0.1", port=ports["redis_inmem_port"], password=redis_password, protocol=2
        )
        self._cache = Redis(
            host="127.0.0.1",
            port=ports["redis_inmem_port"],
            password=redis_password,
            db=1,
            protocol=2,
        )
        self._ondisk = Redis(
            host="127.0.0.1", port=ports["redis_ondisk_port"], password=ondisk_password, protocol=2
        )

    def close(self) -> None:
        if self._postgres is not None:
            self._postgres.close()
        self._redis.close()
        self._cache.close()
        self._ondisk.close()

    def _connect(self, database: str) -> psycopg.Connection:
        # libpq can otherwise route an explicit host via an inherited PGHOSTADDR.
        return psycopg.connect(
            host="127.0.0.1",
            hostaddr="127.0.0.1",
            port=self._db_port,
            user=self._user,
            password=self._password,
            dbname=database,
            autocommit=True,
            connect_timeout=5,
        )

    def applied_migrations(self) -> list[list[str]]:
        with self._connect("cvat") as conn:
            rows = conn.execute("SELECT app, name FROM django_migrations ORDER BY app, name")
            return [list(row) for row in rows]

    def _connection(self) -> psycopg.Connection:
        if self._postgres is not None and not self._postgres.closed:
            try:
                self._postgres.execute("SELECT 1")
            except psycopg.OperationalError:
                self._postgres.close()
        if self._postgres is None or self._postgres.closed:
            self._postgres = self._connect("postgres")
        return self._postgres

    @staticmethod
    def _disconnect_source(conn: psycopg.Connection, database: str) -> None:
        sessions = conn.execute(
            "SELECT pg_terminate_backend(pid, 5000) FROM pg_stat_activity WHERE datname = %s",
            (database,),
        )
        if not all(stopped for (stopped,) in sessions):
            raise RuntimeError(f"Could not disconnect all sessions from {database}")

    def create_baseline(self) -> None:
        conn = self._connection()
        self._disconnect_source(conn, "cvat")
        conn.execute("DROP DATABASE IF EXISTS test_db WITH (FORCE)")
        conn.execute("CREATE DATABASE test_db TEMPLATE cvat ALLOW_CONNECTIONS false")

    def restore_db(self) -> None:
        self.drain_jobs()
        conn = self._connection()
        # Older stacks may have an accessible template. Fence it before dropping
        # the working database so a missing or busy source fails safely.
        conn.execute("ALTER DATABASE test_db ALLOW_CONNECTIONS false")
        self._disconnect_source(conn, "test_db")
        conn.execute("DROP DATABASE IF EXISTS cvat WITH (FORCE)")
        conn.execute("CREATE DATABASE cvat TEMPLATE test_db ALLOW_CONNECTIONS true")

    def drain_jobs(self, *, reset: bool = False, timeout: float = 10) -> None:
        """Wait for runnable work to finish, then discard pending test retries and dependencies."""
        deadline = monotonic() + timeout
        while True:
            busy = self._redis.eval(_RESET_RQ, 0, int(reset), *self._disabled_queues)
            if not busy:
                return
            if monotonic() >= deadline:
                raise RuntimeError(f"RQ did not become idle before restore: {busy!r}")
            sleep(0.05)

    def restore_redis_inmem(self) -> None:
        self.drain_jobs(reset=True)
        self._cache.flushdb()

    def restore_redis_ondisk(self) -> None:
        self._ondisk.flushall()
