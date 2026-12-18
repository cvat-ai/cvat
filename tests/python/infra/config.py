# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import argparse
import json
import logging
import os
import re
import socket
import tempfile
from dataclasses import dataclass, replace
from datetime import datetime
from enum import Enum
from pathlib import Path
from urllib.parse import urlencode

import pytest

_LOGGER = logging.getLogger(__name__)

_CVAT_ROOT_DIR = next(dir.parent for dir in Path(__file__).parents if dir.name == "tests")
_DEFAULT_RUN_PREFIX = "test"
_RUNTIME_ROOT_DIR = Path(tempfile.gettempdir()) / "cvat_pytest_infra"
_DEFAULT_LOCAL_PORT_CONFIG = {
    "http_port": 8080,
    "logs_port": 8090,
    "db_port": 15432,
    "redis_inmem_port": 16379,
    "redis_ondisk_port": 16666,
    "moto_port": 9000,
}


class InfraProfile(str, Enum):
    SIMPLE = "simple"
    STANDARD = "standard"
    FULL = "full"

    @property
    def rank(self) -> int:
        return tuple(InfraProfile).index(self)

    @classmethod
    def required_for(cls, item: pytest.Item) -> "InfraProfile":
        required = cls.SIMPLE
        for marker in item.iter_markers("infra_profile"):
            if len(marker.args) != 1 or marker.kwargs or marker.args[0] not in tuple(cls):
                raise pytest.UsageError(
                    f"{item.nodeid}: infra_profile requires one of "
                    + ", ".join(profile.value for profile in cls)
                )
            profile = cls(marker.args[0])
            if profile.rank > required.rank:
                required = profile
        return required


class RuntimeMode(str, Enum):
    AUTO = "auto"
    UP = "up"
    DOWN = "down"
    BUILD = "build"
    DUMPDB = "dumpdb"

    def __str__(self) -> str:
        return self.value


def _validate_run_prefix(name: str) -> str:
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", name):
        raise pytest.UsageError(
            "Invalid run prefix. Use lowercase letters, digits, '_' or '-', and start with a letter or digit."
        )

    return name


@dataclass(frozen=True)
class RuntimeStateStore:
    name: str
    runtime_root_dir: Path = _RUNTIME_ROOT_DIR

    @property
    def runtime_dir(self) -> Path:
        return self.runtime_root_dir / self.name

    @property
    def state_file(self) -> Path:
        return self.runtime_dir / "state.json"

    @property
    def context_file(self) -> Path:
        return self.runtime_dir / "run-context.json"

    def load_state(self) -> dict | None:
        if not self.state_file.exists():
            return None
        try:
            with open(self.state_file) as f:
                return json.load(f)
        except (ValueError, OSError):
            _LOGGER.warning("Ignoring unreadable runtime state file: %s", self.state_file)
            return None

    def save_state(self, state: dict) -> None:
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        tmp_state_file = self.state_file.with_suffix(".state.tmp")
        with open(tmp_state_file, "w") as f:
            json.dump(state, f, indent=2, sort_keys=True)
        os.replace(tmp_state_file, self.state_file)

    def delete_state(self) -> None:
        self.state_file.unlink(missing_ok=True)


@dataclass(frozen=True)
class LocalRuntimeConfig:
    run_prefix: str
    cvat_root_dir: Path = _CVAT_ROOT_DIR
    runtime_root_dir: Path = _RUNTIME_ROOT_DIR

    @property
    def project_name(self) -> str:
        if self.run_prefix == _DEFAULT_RUN_PREFIX:
            return self.run_prefix
        return f"cvat-pytest-{self.run_prefix}"

    @property
    def state_store(self) -> RuntimeStateStore:
        return RuntimeStateStore(name=self.run_prefix, runtime_root_dir=self.runtime_root_dir)

    @property
    def runtime_dir(self) -> Path:
        return self.state_store.runtime_dir

    @property
    def ownership_file(self) -> Path:
        return self.runtime_dir / "docker-compose.ownership.yml"

    @property
    def generated_compose_files(self) -> list[Path]:
        return [
            self.runtime_dir / "docker-compose.tests.yml",
            self.runtime_dir / "docker-compose.dev.yml",
        ]

    @property
    def host_http_port(self) -> int:
        state = self.load_state() or {}
        return int(state.get("http_port", _DEFAULT_LOCAL_PORT_CONFIG["http_port"]))

    @property
    def host_logs_port(self) -> int:
        state = self.load_state() or {}
        return int(state.get("logs_port", _DEFAULT_LOCAL_PORT_CONFIG["logs_port"]))

    @property
    def host_db_port(self) -> int:
        state = self.load_state() or {}
        return int(state.get("db_port", _DEFAULT_LOCAL_PORT_CONFIG["db_port"]))

    @property
    def host_redis_inmem_port(self) -> int:
        state = self.load_state() or {}
        return int(state.get("redis_inmem_port", _DEFAULT_LOCAL_PORT_CONFIG["redis_inmem_port"]))

    @property
    def host_redis_ondisk_port(self) -> int:
        state = self.load_state() or {}
        return int(state.get("redis_ondisk_port", _DEFAULT_LOCAL_PORT_CONFIG["redis_ondisk_port"]))

    @property
    def host_moto_port(self) -> int:
        state = self.load_state() or {}
        return int(state.get("moto_port", _DEFAULT_LOCAL_PORT_CONFIG["moto_port"]))

    def prefixed_container_name(self, container: str) -> str:
        return f"{self.project_name}_{container}_1"

    def resolve_port_config(
        self,
        *,
        profile: InfraProfile,
        used_ports: set[int],
        running_port_config: dict | None = None,
    ) -> dict:
        defaults = _DEFAULT_LOCAL_PORT_CONFIG.copy()
        if profile == InfraProfile.SIMPLE:
            del defaults["moto_port"]
        if self.run_prefix == _DEFAULT_RUN_PREFIX:
            return defaults

        # Named stacks must leave the default ports free even when started first.
        used_ports = used_ports.union(_DEFAULT_LOCAL_PORT_CONFIG.values())
        state = self.load_state() or {}
        for candidate in (running_port_config, state):
            if not isinstance(candidate, dict):
                continue
            ports = {name: candidate.get(name) for name in defaults}
            if not all(isinstance(p, int) and 0 < p <= 65535 for p in ports.values()):
                continue
            if len(set(ports.values())) != len(ports) or used_ports.intersection(ports.values()):
                continue
            if candidate is running_port_config or all(_can_bind_port(p) for p in ports.values()):
                return ports

        return _allocate_local_port_config(used_ports=used_ports, defaults=defaults)

    def load_state(self) -> dict | None:
        return self.state_store.load_state()

    def save_state(self, state: dict) -> None:
        self.state_store.save_state(state)

    def delete_state(self) -> None:
        self.state_store.delete_state()


def _can_bind_port(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def _local_port_is_available(port: int, *, used_ports: set[int]) -> bool:
    return port not in used_ports and _can_bind_port(port)


def _next_available_local_port(
    start_port: int, *, used_ports: set[int], reserved_ports: set[int]
) -> int:
    port = start_port
    while port in reserved_ports or not _local_port_is_available(port, used_ports=used_ports):
        port += 1
    reserved_ports.add(port)
    return port


def _allocate_local_port_config(*, used_ports: set[int], defaults: dict[str, int]) -> dict:
    NON_DEFAULT_LOCAL_PORT_STARTS = {
        "http_port": 18080,
        "logs_port": 18090,
        "db_port": 15432,
        "redis_inmem_port": 16379,
        "redis_ondisk_port": 16666,
        "moto_port": 19000,
    }
    reserved_ports: set[int] = set()
    return {
        name: _next_available_local_port(
            start_port,
            used_ports=used_ports,
            reserved_ports=reserved_ports,
        )
        for name, start_port in NON_DEFAULT_LOCAL_PORT_STARTS.items()
        if name in defaults
    }


@dataclass(frozen=True)
class RuntimeRequest:
    platform: str
    profile: InfraProfile
    automatic_profile: bool
    runtime_mode: RuntimeMode
    run_prefix: str
    collect_only: bool
    cleanup: bool
    no_services: bool
    rebuild: bool
    keep_data: bool
    no_coverage_collection: bool
    deprecation_warnings: tuple[str, ...]
    should_run_runtime_sanity_checks: bool


class RuntimeConfig:
    @classmethod
    def parse_request(cls, config) -> RuntimeRequest:
        request = getattr(config, "_cvat_runtime_request", None)
        if request is not None:
            return request

        runtime_mode = cls.parse_runtime_mode(config.getoption("--infra"))
        explicit_runtime_mode = runtime_mode != RuntimeMode.AUTO
        args = list(getattr(config, "args", ()) or ())
        lifecycle_commands = tuple(str(mode) for mode in RuntimeMode if mode != RuntimeMode.AUTO)
        requested_lifecycle_commands = [arg for arg in args if arg in lifecycle_commands]

        if len(requested_lifecycle_commands) > 1:
            raise pytest.UsageError(
                "Only one lifecycle command can be used at a time: "
                f"{', '.join(requested_lifecycle_commands)}"
            )
        if explicit_runtime_mode and requested_lifecycle_commands:
            raise pytest.UsageError(
                f"--infra={runtime_mode} cannot be combined with lifecycle command "
                f"{requested_lifecycle_commands[0]}"
            )
        if requested_lifecycle_commands:
            args.remove(requested_lifecycle_commands[0])
            if hasattr(config, "args"):
                config.args[:] = args
            runtime_mode = cls.parse_runtime_mode(requested_lifecycle_commands[0])

        no_services = bool(config.getoption("--no-services"))
        start_services = bool(config.getoption("--start-services"))
        stop_services = bool(config.getoption("--stop-services"))
        rebuild = bool(config.getoption("--rebuild"))
        cleanup = bool(config.getoption("--cleanup"))
        dumpdb = bool(config.getoption("--dumpdb"))
        collect_only = bool(config.getoption("--collect-only"))
        platform = str(config.getoption("--platform"))
        requested_profile = config.getoption("--infra-profile")
        profile = InfraProfile(requested_profile or InfraProfile.FULL)
        if platform == "kube" and profile != InfraProfile.FULL:
            raise pytest.UsageError("Reduced infrastructure profiles require --platform=local")
        skip_runtime_sanity_checks = bool(config.getoption("--skip-version-check"))
        run_prefix = _validate_run_prefix(config.getoption("--run-prefix"))

        deprecation_warnings = []
        if start_services:
            deprecation_warnings.append(
                "--start-services is deprecated; use pytest tests/python up"
            )
        if stop_services:
            deprecation_warnings.append(
                "--stop-services is deprecated; use pytest tests/python down"
            )
        if rebuild:
            deprecation_warnings.append("--rebuild is deprecated; use pytest tests/python build")
        if dumpdb:
            deprecation_warnings.append("--dumpdb is deprecated; use pytest tests/python dumpdb")

        if start_services and stop_services:
            raise pytest.UsageError("--start-services and --stop-services are incompatible")
        if runtime_mode != RuntimeMode.AUTO and any(
            (start_services, stop_services, rebuild, dumpdb)
        ):
            raise pytest.UsageError(
                "--start-services/--stop-services/--rebuild/--dumpdb cannot be combined "
                "with --infra modes or lifecycle commands"
            )
        if start_services:
            runtime_mode = RuntimeMode.UP
        elif stop_services:
            runtime_mode = RuntimeMode.DOWN
        elif dumpdb:
            runtime_mode = RuntimeMode.DUMPDB

        if rebuild and (
            cleanup or collect_only or no_services or platform == "kube" or stop_services or dumpdb
        ):
            raise pytest.UsageError("--rebuild requires a local test run or --start-services")
        if cleanup and runtime_mode != RuntimeMode.AUTO:
            raise pytest.UsageError("--cleanup cannot be combined with lifecycle commands")
        if platform == "kube" and (runtime_mode != RuntimeMode.AUTO or cleanup):
            raise pytest.UsageError("Lifecycle commands and --cleanup require --platform=local")
        if collect_only and (cleanup or runtime_mode != RuntimeMode.AUTO):
            raise pytest.UsageError(
                "--collect-only cannot be combined with lifecycle commands or --cleanup"
            )

        keep_data = config.getoption("--keep-data")
        if no_services and (runtime_mode != RuntimeMode.AUTO or cleanup or keep_data):
            raise pytest.UsageError(
                "--no-services cannot be combined with lifecycle commands or --keep-data"
            )
        if keep_data and (runtime_mode not in (RuntimeMode.AUTO, RuntimeMode.UP) or cleanup):
            raise pytest.UsageError("--keep-data requires auto or up")

        should_run_runtime_sanity_checks = (
            not no_services
            and not collect_only
            and runtime_mode == RuntimeMode.AUTO
            and not cleanup
            and not skip_runtime_sanity_checks
        )

        request = RuntimeRequest(
            platform=platform,
            profile=profile,
            automatic_profile=requested_profile is None
            and runtime_mode == RuntimeMode.AUTO
            and platform == "local",
            runtime_mode=runtime_mode,
            run_prefix=run_prefix,
            collect_only=collect_only,
            cleanup=cleanup,
            no_services=no_services,
            rebuild=rebuild,
            keep_data=keep_data,
            no_coverage_collection=config.getoption("--no-coverage-collection"),
            deprecation_warnings=tuple(deprecation_warnings),
            should_run_runtime_sanity_checks=should_run_runtime_sanity_checks,
        )
        setattr(config, "_cvat_runtime_request", request)
        setattr(config, "_cvat_runtime_mode", request.runtime_mode)
        return request

    @classmethod
    def set_profile(cls, config: pytest.Config, profile: InfraProfile) -> None:
        request = cls.parse_request(config)
        setattr(config, "_cvat_runtime_request", replace(request, profile=profile))

    @classmethod
    def add_options(cls, parser):
        group = parser.getgroup("CVAT REST API testing options")
        group._addoption(
            "--cleanup",
            action="store_true",
            help=("Delete generated test Compose files and exit. " "(default: %(default)s)"),
        )

        group._addoption(
            "--dumpdb",
            action="store_true",
            help=argparse.SUPPRESS,
        )

        group._addoption(
            "--platform",
            action="store",
            default="local",
            choices=("kube", "local"),
            help="Platform identifier - 'kube' or 'local'. (default: %(default)s)",
        )
        group._addoption(
            "--infra-profile",
            choices=tuple(profile.value for profile in InfraProfile),
            help="Use a specific local stack. By default tests select their minimum profile and up starts full.",
        )
        group._addoption(
            "--no-services",
            action="store_true",
            help="Use externally managed services without starting, seeding or stopping them.",
        )
        group._addoption(
            "--keep-data",
            action="store_true",
            help="Skip session-level data restoration.",
        )
        group._addoption(
            "--no-coverage-collection",
            action="store_true",
            help="Skip collecting coverage from containers at session end.",
        )
        group._addoption(
            "--run-prefix",
            action="store",
            default=cls.get_default_run_prefix(),
            help=(
                "Prefix used for a test run identity. "
                "Named stacks use the Compose project cvat-pytest-<prefix> "
                "(default: 'test')."
            ),
        )
        group._addoption(
            "--infra",
            action="store",
            default=str(RuntimeMode.AUTO),
            choices=tuple(str(mode) for mode in RuntimeMode),
            help=(
                "Infrastructure mode: auto (default behavior), up (start services and exit), "
                "down (stop services and exit), build (rebuild cvat/server:dev and cvat/ui:dev "
                "and exit), dumpdb (update data.json from a running stack and exit)."
            ),
        )
        group._addoption(
            "--skip-version-check",
            action="store_true",
            default=False,
            help=(
                "Skip startup sanity check for sdk/cli/server image versions. "
                "(default: %(default)s)"
            ),
        )
        group._addoption("--start-services", action="store_true", help=argparse.SUPPRESS)
        group._addoption("--stop-services", action="store_true", help=argparse.SUPPRESS)
        group._addoption("--rebuild", action="store_true", help=argparse.SUPPRESS)
        return group

    @classmethod
    def get_cvat_root_dir(cls) -> Path:
        return _CVAT_ROOT_DIR

    @classmethod
    def get_cvat_db_dir(cls) -> Path:
        return _CVAT_ROOT_DIR / "tests/python/shared/assets/cvat_db"

    @classmethod
    def get_default_run_prefix(cls) -> str:
        return _DEFAULT_RUN_PREFIX

    @classmethod
    def get_clickhouse_init_script(cls) -> str:
        return "/opt/cvat/components/analytics/clickhouse/init.py"

    @classmethod
    def parse_runtime_mode(cls, value: str) -> RuntimeMode:
        try:
            return RuntimeMode(value)
        except ValueError as ex:
            allowed_modes = ", ".join(str(mode) for mode in RuntimeMode)
            raise pytest.UsageError(
                f"Unknown runtime mode {value!r}. Allowed: {allowed_modes}"
            ) from ex

    @classmethod
    def get_state_store(cls, name_arg: str | None = None) -> RuntimeStateStore:
        return RuntimeStateStore(
            name=_validate_run_prefix(
                name_arg or os.environ.get("CVAT_TEST_RUN_PREFIX", _DEFAULT_RUN_PREFIX)
            ),
        )

    @classmethod
    def get_local_runtime_config(
        cls, run_prefix: str | None = None, *, cvat_root_dir: Path = _CVAT_ROOT_DIR
    ) -> LocalRuntimeConfig:
        return LocalRuntimeConfig(
            run_prefix=_validate_run_prefix(
                run_prefix or os.environ.get("CVAT_TEST_RUN_PREFIX", _DEFAULT_RUN_PREFIX)
            ),
            cvat_root_dir=cvat_root_dir,
        )


class RuntimeContext:
    _run_id: str | None = None
    _run_dir: Path | None = None

    @classmethod
    def initialize(cls, config) -> None:
        if cls._run_id and cls._run_dir:
            return

        request = RuntimeConfig.parse_request(config)
        runs_root_dir = _RUNTIME_ROOT_DIR / "runs"
        runs_root_dir.mkdir(parents=True, exist_ok=True)

        base_run_id = f"{request.run_prefix}-{datetime.now().strftime('%Y%m%d%H%M%S')}"
        run_id = base_run_id
        suffix = 2
        while (runs_root_dir / run_id).exists():
            run_id = f"{base_run_id}-{suffix}"
            suffix += 1

        run_dir = runs_root_dir / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        cls._run_id = run_id
        cls._run_dir = run_dir

    @classmethod
    def get_run_id(cls) -> str:
        if not cls._run_id:
            raise RuntimeError("RuntimeContext is not initialized")
        return cls._run_id

    @classmethod
    def get_run_dir(cls) -> Path:
        if cls._run_dir is None:
            raise RuntimeError("RuntimeContext is not initialized")
        return cls._run_dir

    @classmethod
    def get_runtime_root_dir(cls) -> Path:
        return _RUNTIME_ROOT_DIR

    @classmethod
    def get_server_url(cls, endpoint: str, **kwargs) -> str:
        query = urlencode(kwargs)
        return f"{cls.get_base_url().rstrip('/')}/{endpoint}" + (f"?{query}" if query else "")

    @classmethod
    def get_base_url(cls) -> str:
        if base_url := os.environ.get("CVAT_BASE_URL"):
            return base_url

        # Helm CI rewrites the shared test config to cvat.local instead of localhost.
        from shared.utils import config as shared_config

        return getattr(shared_config, "BASE_URL", "http://localhost:8080")

    @classmethod
    def write_runtime_context(cls, runtime_name: str) -> None:
        context_file = RuntimeConfig.get_state_store(runtime_name).context_file
        context_file.parent.mkdir(parents=True, exist_ok=True)

        payload = {
            "run_id": cls.get_run_id(),
            "run_dir": str(cls.get_run_dir()),
        }
        tmp_file = context_file.with_suffix(context_file.suffix + ".tmp")
        with open(tmp_file, "w") as f:
            json.dump(payload, f, indent=2, sort_keys=True)
        tmp_file.replace(context_file)
