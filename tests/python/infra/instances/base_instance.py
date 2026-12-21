# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from infra import health as infra_health
from infra.config import InfraProfile, RuntimeConfig
from infra.instances.restore import Restorer


@dataclass(frozen=True)
class InstanceConfig:
    cvat_root_dir: Path  # Repo test root used for compose/asset path resolution.
    cvat_db_dir: Path  # Directory with DB/data restore artifacts.
    waiting_time: int  # Max service readiness wait in seconds.
    extra_dc_files: Any  # Optional extra docker-compose override files.


def redis_cleanup_command() -> str:
    keep_keys = (
        "rq:worker:",
        "rq:workers",
        "rq:scheduler_instance:",
        "rq:scheduler-lock:",
        "rq:queues:",
        "cvat:applied_migrations",
        "cvat:applied_migration:",
    )
    patterns = " ".join(f"-e {key}" for key in keep_keys)
    return f'redis-cli -e --scan --pattern "*" | grep -v {patterns} | xargs -r redis-cli -e del'


class InfraPytestPlugin(ABC):
    @classmethod
    def register_options(cls, group) -> None:
        return None

    @classmethod
    def configure(cls, config) -> None:
        return None

    @classmethod
    def collection_modifyitems(cls, config, items) -> None:
        return None

    @classmethod
    def runtestloop(cls, session):
        return None


class InfraInstance(ABC):
    plugin_class: type[InfraPytestPlugin]
    _CVAT_DATA_ARCHIVE_PATH = "/tmp/cvat_data.tar.bz2"
    _CVAT_DATA_TEMPLATE_DIR = "/tmp/cvat_data_template"
    _CVAT_DATA_DIR = "/home/django/data"
    _CVAT_RUNTIME_DIRS = (
        "/home/django/data/cache",
        "/home/django/data/cache/export",
        "/home/django/data/jobs",
        "/home/django/data/tasks",
        "/home/django/data/projects",
        "/home/django/data/assets",
        "/home/django/data/storages",
        "/home/django/data/tmp",
    )

    def __init__(self, session, deps: InstanceConfig):
        self.session = session
        self.config = session.config
        self.deps = deps
        self._cvat_data_archive_host: str | None = None
        self._cvat_data_template_host: str | None = None

    @classmethod
    @abstractmethod
    def can_handle_config(cls, config) -> bool:
        raise NotImplementedError

    @abstractmethod
    def start(self) -> None:
        raise NotImplementedError

    def finish(self) -> None:
        return None

    def collect_failure_logs(self) -> None:
        return None

    def should_collect_failure_logs(self) -> bool:
        if RuntimeConfig.parse_request(self.config).collect_only:
            return False

        exitstatus = getattr(self.config, "_cvat_exitstatus", 0)
        return int(exitstatus) != 0

    def prepare_runtime_db_fixture(self) -> Path:
        return self.deps.cvat_db_dir / "data.json"

    @property
    @abstractmethod
    def restorer(self) -> Restorer:
        raise NotImplementedError

    def restore_runtime_state_from_assets(self) -> None:
        infra_health.wait_for_services(self.deps.waiting_time)
        self.restorer.drain_jobs()
        self.restore_cvat_data()
        self.exec_cvat_cp(
            self.prepare_runtime_db_fixture(),
            "/tmp/data.json",
            cvat_host=self._get_cvat_host(),
        )
        self.exec_cvat(
            [
                "sh",
                "-c",
                "./manage.py flush --no-input && ./manage.py loaddata_sorted /tmp/data.json",
            ]
        )
        self.restorer.create_baseline()
        if RuntimeConfig.parse_request(self.config).profile == InfraProfile.FULL:
            self.restore_clickhouse_db()
        self.restore_redis_inmem()
        self.restore_redis_ondisk()
        infra_health.wait_for_auth_login_ready()

    def restore_db(self) -> None:
        self.restorer.restore_db()

    def restore_clickhouse_db(self) -> None:
        if RuntimeConfig.parse_request(self.config).profile != InfraProfile.FULL:
            raise RuntimeError("ClickHouse requires --infra-profile=full")
        self.exec_cvat(
            [
                "/bin/sh",
                "-c",
                f'python "{RuntimeConfig.get_clickhouse_init_script()}" --clear',
            ]
        )

    def restore_redis_inmem(self) -> None:
        self.restorer.restore_redis_inmem()

    def restore_redis_ondisk(self) -> None:
        self.restorer.restore_redis_ondisk()

    def restore_cvat_data(self) -> None:
        cvat_host = self._get_cvat_host()
        if self._cvat_data_template_host != cvat_host:
            if self._cvat_data_archive_host != cvat_host:
                self.exec_cvat_cp(
                    self.deps.cvat_db_dir / "cvat_data.tar.bz2",
                    self._CVAT_DATA_ARCHIVE_PATH,
                    cvat_host=cvat_host,
                )
                self._cvat_data_archive_host = cvat_host

            self.exec_cvat(
                [
                    "sh",
                    "-c",
                    f"rm -rf {self._CVAT_DATA_TEMPLATE_DIR} && mkdir -p {self._CVAT_DATA_TEMPLATE_DIR} "
                    f"&& tar --strip 3 -xjf {self._CVAT_DATA_ARCHIVE_PATH} -C {self._CVAT_DATA_TEMPLATE_DIR}",
                ]
            )
            self._cvat_data_template_host = cvat_host

        self.exec_cvat(
            [
                "sh",
                "-c",
                f"find {self._CVAT_DATA_DIR} -mindepth 1 -delete "
                f"&& cp -r {self._CVAT_DATA_TEMPLATE_DIR}/. {self._CVAT_DATA_DIR}/ "
                f"&& mkdir -p {' '.join(self._CVAT_RUNTIME_DIRS)}",
            ]
        )

    def exec_cvat(self, command: list[str]):
        raise NotImplementedError

    def exec_redis_inmem(self, command: list[str]):
        raise NotImplementedError

    @abstractmethod
    def exec_cvat_cp(self, source: Path, target: str, *, cvat_host: str) -> None:
        raise NotImplementedError

    @abstractmethod
    def _get_cvat_host(self) -> str:
        raise NotImplementedError

    @classmethod
    def runtime_candidates(cls):
        from infra.instances.local import LocalInstance

        return (LocalInstance,)

    @classmethod
    def plugin_candidates(cls):
        from infra.instances.local import LocalPytestPlugin

        return (LocalPytestPlugin,)

    @classmethod
    def register_all_options(cls, group) -> None:
        for candidate in cls.plugin_candidates():
            candidate.register_options(group)

    @classmethod
    def select_runtime_class_for_config(cls, config):
        for candidate in cls.runtime_candidates():
            if candidate.can_handle_config(config):
                return candidate
        raise RuntimeError("Failed to choose infra instance implementation for config")

    @classmethod
    def create(cls, session, deps: InstanceConfig) -> "InfraInstance":
        selected_class = getattr(session.config, "_cvat_runtime_class", None)
        if selected_class is None:
            selected_class = cls.select_runtime_class_for_config(session.config)
            setattr(session.config, "_cvat_runtime_class", selected_class)

        return selected_class(session, deps)
