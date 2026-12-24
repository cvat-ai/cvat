# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

"""Plan local Compose projects and dispatch test indices through pytest-xdist."""

import json
import logging
import sys
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path

import pytest
from coverage import Coverage
from infra.config import InfraProfile, RuntimeConfig, RuntimeContext
from infra.instances.local import LocalInstance
from infra.instances.local.compose import build_local_dc_files
from infra.instances.local.lock import lock_project
from infra.instances.local.stack import stop_project_services_best_effort
from xdist.scheduler.load import LoadScheduling
from xdist.workermanage import WorkerController

logger = logging.getLogger(__name__)

_TIMINGS = "cvat/durations"


@dataclass
class Lane:
    profile: InfraProfile
    indices: list[int] = field(default_factory=list)
    seconds: float = 0


def plan(profiles: Sequence[InfraProfile], weights: Sequence[float], workers: int) -> list[Lane]:
    """Fill the most capable workers first. Keep collection order inside each lane."""
    if not profiles:
        return []
    workers = min(workers, len(profiles))
    target = sum(weights) / workers
    remaining = len(profiles)
    lanes = []
    for profile in reversed(InfraProfile):
        indices = [i for i, required in enumerate(profiles) if required == profile]
        if not indices:
            continue
        # Lower profiles may use spare capacity on workers already allocated.
        work = sum(weights[i] for i in indices) + sum(lane.seconds for lane in lanes)
        remaining -= len(indices)
        count = min(workers, max(1, workers - remaining, round(work / target)))
        lanes.extend(Lane(profile) for _ in range(min(len(indices), count - len(lanes))))
        for index in sorted(indices, key=weights.__getitem__, reverse=True):
            lane = min(lanes, key=lambda lane: lane.seconds)
            lane.indices.append(index)
            lane.seconds += weights[index]
    for lane in lanes:
        lane.indices.sort()
    return lanes


class Durations:
    """Persist end-to-end item costs from serial and distributed reports."""

    def __init__(self) -> None:
        self.seconds: dict[str, float] = defaultdict(float)

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        self.seconds[report.nodeid] += report.duration

    def pytest_sessionfinish(self, session: pytest.Session, exitstatus: int) -> None:
        if self.seconds and exitstatus == 0 and getattr(session.config, "cache", None):
            history = session.config.cache.get(_TIMINGS, {})
            history.update(self.seconds)
            session.config.cache.set(_TIMINGS, history)


def make_plan(
    config: pytest.Config, ids: Sequence[str], profiles: list[InfraProfile]
) -> list[Lane]:
    request = RuntimeConfig.parse_request(config)
    history = config.cache.get(_TIMINGS, {}) if getattr(config, "cache", None) else {}
    weights = []
    for nodeid, profile in zip(ids, profiles, strict=True):
        if profile.rank > request.profile.rank:
            raise pytest.UsageError(
                f"{nodeid} requires at least --infra-profile={profile.value}, "
                f"but --infra-profile={request.profile.value} was selected."
            )
        weights.append(
            max(0.01, history.get(nodeid, 0.1 if profile == InfraProfile.SIMPLE else 1.0))
        )
    lanes = plan(profiles, weights, request.parallel)
    reporter = config.pluginmanager.get_plugin("terminalreporter")
    for i, lane in enumerate(lanes):
        if not request.automatic_profile:
            lane.profile = request.profile
        if reporter:
            reporter.write_line(
                f"gw{i}: {lane.profile.value}, {len(lane.indices)} tests "
                f"({sum(ids[j] in history for j in lane.indices)} timed)"
            )
    return lanes


class ComposeScheduling(LoadScheduling):
    """Each worker gets one ordered batch and a single compatible project."""

    def schedule(self) -> None:
        if not self._check_nodes_have_same_collection():
            return
        self.collection = next(iter(self.node2collection.values()))
        root = RuntimeContext.get_run_dir()
        profiles = json.loads((root / "profiles.json").read_text())
        if isinstance(profiles, str):
            raise pytest.UsageError(profiles)
        if not self.collection or profiles is None:
            return
        lanes = make_plan(self.config, self.collection, [InfraProfile(p) for p in profiles])
        nodes = sorted(self.nodes, key=lambda node: int(node.gateway.id[2:]))
        for i, node in enumerate(nodes):
            if i < len(lanes):
                lane = lanes[i]
                directory = root / node.gateway.id
                (directory / "plan.json").write_text(
                    json.dumps(
                        {
                            "prefix": node.workerinput["cvat_prefix"],
                            "profile": lane.profile.value,
                            "tests": [self.collection[j] for j in lane.indices],
                        },
                        indent=2,
                    )
                )
                self.config.add_cleanup(
                    partial(
                        cleanup_worker, node.workerinput["cvat_prefix"], lane.profile, directory
                    )
                )
                self.node2pending[node] = lane.indices
                node.send_runtest_some(lane.indices)
            node.shutdown()


def cleanup_worker(prefix: str, profile: InfraProfile, directory: Path) -> None:
    """Recover stacks if a worker exited before running its pytest cleanups."""
    runtime = RuntimeConfig.get_local_runtime_config(prefix)
    try:
        lock = lock_project(runtime.project_name)
    except pytest.UsageError:
        logger.warning("Cannot clean up active Compose project %s", runtime.project_name)
        return
    with lock:
        state = runtime.load_state()
        if state and state.get("worker") == str(directory):
            LocalInstance.collect_project_logs(runtime.project_name, directory)
            files = build_local_dc_files(runtime, profile)
            stop_project_services_best_effort(runtime, [*files, runtime.ownership_file])


class Controller:
    def pytest_sessionfinish(self) -> None:
        root = RuntimeContext.get_run_dir()
        files = list(root.glob("gw*/.coverage.*"))
        if files:
            repo = RuntimeConfig.get_cvat_root_dir()
            coverage = Coverage(data_file=str(root / ".coverage"), config_file=False)
            coverage.set_option("paths", {"source": [str(repo), "/opt/cvat"]})
            coverage.combine(data_paths=[str(path) for path in files], strict=True, keep=True)
            coverage.save()
            coverage.json_report(outfile="coverage_containers.json")

    def pytest_configure_node(self, node: WorkerController) -> None:
        node.workerinput["cvat_run"] = str(RuntimeContext.get_run_dir())
        prefix = RuntimeConfig.parse_request(node.config).run_prefix
        node.workerinput["cvat_prefix"] = (
            f"{prefix}-{node.workerinput['testrunuid'][:10]}-{node.gateway.id}"
        )

    def pytest_xdist_make_scheduler(self, config: pytest.Config) -> ComposeScheduling:
        return ComposeScheduling(config)


@pytest.hookimpl(tryfirst=True)
def pytest_collection_finish(session: pytest.Session) -> None:
    # xdist sends IDs only. Publish the matching requirements before it notifies
    # the controller. The scheduler verifies all collections are identical.
    config = session.config
    if config.workerinput["workerid"] == "gw0":
        root = Path(config.workerinput["cvat_run"])
        # Pytest also calls this hook in a finally block on selection errors.
        error = sys.exc_info()[1]
        if error is not None:
            profiles = str(error)
        elif session.testsfailed and not config.option.continue_on_collection_errors:
            profiles = None
        else:
            try:
                profiles = [InfraProfile.required_for(item).value for item in session.items]
            except pytest.UsageError as exc:
                # Let the controller report the error before dispatching any tests.
                profiles = str(exc)
        (root / "profiles.json").write_text(json.dumps(profiles))
