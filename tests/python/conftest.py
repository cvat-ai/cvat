# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import json
import signal
import warnings
from collections.abc import Generator

import pytest
from infra import parallel
from infra.config import InfraProfile, RuntimeConfig, RuntimeContext, RuntimeMode
from infra.health import run_runtime_sanity_checks
from infra.instances import InfraInstance, InstanceConfig, kube_legacy
from pytest_cases import NOT_USED

# Register fixture modules explicitly.
pytest_plugins = [
    "shared.fixtures.init",
    "shared.fixtures.data",
    "shared.fixtures.s3",
    "shared.fixtures.util",
]


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config: pytest.Config) -> None:
    request = RuntimeConfig.parse_request(config)
    RuntimeContext.initialize(config)
    if hasattr(config, "workerinput"):
        config.pluginmanager.register(parallel)
    elif request.platform == "local" and not request.collect_only:
        config.pluginmanager.register(parallel.Durations())
        if request.parallel:
            if config.option.usepdb:
                raise pytest.UsageError("--pdb requires serial execution")
            if config.getoption("--parallel") and config.pluginmanager.hasplugin("_cov"):
                raise pytest.UsageError(
                    "pytest-cov needs the worker count before conftest loads. "
                    f"Use -n {request.parallel} instead of --parallel with --cov."
                )
            previous = signal.signal(signal.SIGTERM, signal.default_int_handler)
            config.add_cleanup(lambda: signal.signal(signal.SIGTERM, previous))
            config.option.tx = ["popen"] * request.parallel
            config.option.dist = "load"
            config.option.maxworkerrestart = 0
            config.pluginmanager.register(parallel.Controller())


def pytest_addoption(parser):
    group = RuntimeConfig.add_options(parser)
    InfraInstance.register_all_options(group)


def pytest_report_header(config):
    return (
        f"CVAT pytest runtime directory: {RuntimeContext.get_runtime_root_dir()}\n"
        f"CVAT pytest run id: {RuntimeContext.get_run_id()}\n"
        f"CVAT pytest run artifacts: {RuntimeContext.get_run_dir()}"
    )


@pytest.hookimpl(tryfirst=True)
def pytest_runtestloop(session: pytest.Session) -> bool | None:
    # pytest_collection_finish also runs when selection raises a usage error.
    # Wait for collection to return successfully before touching Docker.
    request = RuntimeConfig.parse_request(session.config)
    if request.parallel:
        if request.collect_only and session.items:
            parallel.make_plan(
                session.config,
                [item.nodeid for item in session.items],
                [InfraProfile.required_for(item) for item in session.items],
            )
        return None
    if (
        request.platform == "local"
        and session.items
        and (not session.testsfailed or session.config.option.continue_on_collection_errors)
    ):
        _prepare_local_run(session)

    result = None
    for plugin_class in _selected_plugin_classes(session.config):
        hook_result = plugin_class.runtestloop(session)
        if hook_result is not None:
            result = hook_result
    return result


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_protocol(item: pytest.Item) -> Generator[None, bool, bool]:
    # The scheduler writes the assignment before dispatching the first test.
    # Start outside the per-test timeout and skip idle workers entirely.
    config = item.config
    if hasattr(config, "workerinput") and not hasattr(config, "_cvat_infra_instance"):
        assignment = json.loads((RuntimeContext.get_run_dir() / "plan.json").read_text())
        RuntimeConfig.set_profile(config, InfraProfile(assignment["profile"]))
        _start_local(item.session)
    return (yield)


def pytest_sessionstart(session) -> None:
    config = session.config
    request = RuntimeConfig.parse_request(config)

    for warning in request.deprecation_warnings:
        warnings.warn(warning, DeprecationWarning, stacklevel=2)

    if request.runtime_mode == RuntimeMode.BUILD:
        cvat_root_dir = RuntimeConfig.get_cvat_root_dir()
        from infra.system_utils import run_command

        run_command(
            [
                "docker",
                "compose",
                "-f",
                str(cvat_root_dir / "docker-compose.yml"),
                "-f",
                str(cvat_root_dir / "docker-compose.dev.yml"),
                "build",
                "cvat_server",
                "cvat_ui",
            ],
            capture_output=False,
        )
        pytest.exit("CVAT images have been rebuilt (cvat/server:dev, cvat/ui:dev)", returncode=0)

    if request.collect_only:
        return

    if request.platform == "kube":
        kube_legacy.session_start(session)
        if request.should_run_runtime_sanity_checks:
            run_runtime_sanity_checks(
                cvat_root_dir=RuntimeConfig.get_cvat_root_dir(), platform=request.platform
            )
        return

    if request.runtime_mode != RuntimeMode.AUTO or request.cleanup:
        _start_local(session)


def _prepare_local_run(session: pytest.Session) -> None:
    """Choose a stack after all plugins have deselected tests, including -k and -m."""
    config = session.config
    request = RuntimeConfig.parse_request(config)

    required = InfraProfile.SIMPLE
    for item in session.items:
        profile = InfraProfile.required_for(item)
        if profile.rank > required.rank:
            required = profile
        if profile.rank > request.profile.rank:
            raise pytest.UsageError(
                f"{item.nodeid} requires at least --infra-profile={profile.value}, "
                f"but --infra-profile={request.profile.value} was selected."
            )

    if request.automatic_profile:
        RuntimeConfig.set_profile(config, required)
    if not request.collect_only:
        _start_local(session)

    reporter = config.pluginmanager.get_plugin("terminalreporter")
    if reporter:
        selected = RuntimeConfig.parse_request(config).profile
        reporter.write_line(f"CVAT local profile: {selected.value} (minimum: {required.value})")


def _start_local(session: pytest.Session) -> None:
    config = session.config
    for plugin_class in _selected_plugin_classes(config):
        plugin_class.configure(config)
    request = RuntimeConfig.parse_request(config)
    instance_config = InstanceConfig(
        cvat_root_dir=RuntimeConfig.get_cvat_root_dir(),
        cvat_db_dir=RuntimeConfig.get_cvat_db_dir(),
        waiting_time=300,
        extra_dc_files=None,
    )
    instance = InfraInstance.create(session, instance_config)
    try:
        instance.start()
        if request.should_run_runtime_sanity_checks:
            run_runtime_sanity_checks(
                cvat_root_dir=RuntimeConfig.get_cvat_root_dir(), platform=request.platform
            )
    except Exception as exc:
        # Register the instance for teardown and coverage only after successful startup.
        if getattr(exc, "returncode", None) != 0:
            instance.collect_failure_logs()
        raise
    setattr(config, "_cvat_infra_instance", instance)


def pytest_sessionfinish(session, exitstatus: int) -> None:
    request = RuntimeConfig.parse_request(session.config)
    if request.collect_only:
        return

    setattr(session.config, "_cvat_exitstatus", int(exitstatus))

    instance = getattr(session.config, "_cvat_infra_instance", None)
    if instance is not None:
        instance.finish()


# Any value that cannot collide with a real parameter index, which pytest numbers from 0.
_NOT_USED_PARAM_INDEX = -1


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config, items) -> None:
    """
    Workaround the conflict between pytest_cases.fixture(), pytest_cases.parametrize(),
    and fixture scope > "function": using them together results in the fixture scope being
    ignored, so that, e.g., a class-scoped fixture is launched repeatedly for each depending
    test case.

    The workaround gives deactivated fixture union alternatives a parameter index of their own,
    so that pytest can group test nodes by the fixtures they actually use, as intended.

    `@parametrize("...", [fixture_ref(...), ...])` builds a fixture union, which puts
    every alternative into the fixture closure of every test of the class.
    https://smarie.github.io/python-pytest-cases/unions_theory
    https://smarie.github.io/python-pytest-cases/pytest_goodies/#parametrize

    For the test nodes where an alternative is not the selected one, pytest-cases
    deactivates it by parametrizing it with a single dummy `NOT_USED` value:
    https://github.com/smarie/python-pytest-cases/blob/3.10.1/src/pytest_cases/plugin.py#L1149-L1153

    That dummy is injected as a new single-value parametrization, and `Metafunc.parametrize()`
    numbers the values it is given from 0, so `callspec.indices` ends up holding 0 both for
    the real parameter and for the deactivated one. pytest groups test nodes by that index,
    so it cannot distinguish between these two, and leaves the alternatives interleaved:
    https://github.com/pytest-dev/pytest/blob/9.0.3/src/_pytest/fixtures.py#L187

    Interleaving is not just a missed optimization. A *parametrized* fixture is cached by
    pytest under its parameter value, so alternating between the real value and `NOT_USED`
    invalidates the cache and tears the fixture down between two consecutive uses. A
    class-scoped parametrized fixture is then re-created for every test in the class - in
    this suite, one full task creation per test.
    https://github.com/pytest-dev/pytest/blob/9.0.3/src/_pytest/fixtures.py#L1119-L1120

    Correcting the index is enough: pytest's own `reorder_items()` then groups the nodes and
    each fixture is set up once per parameter combination. `callspec` is a frozen dataclass,
    but `indices` is a plain dict, and pytest-cases already writes to it the same way for the
    function-scoped fixtures it deactivates:
    https://github.com/smarie/python-pytest-cases/blob/3.10.1/src/pytest_cases/plugin.py#L1167
    https://github.com/pytest-dev/pytest/blob/9.0.3/src/_pytest/fixtures.py#L217

    The index is also reported as `request.param_index` to the fixture, which is harmless
    here. A deactivated fixture returns (or yields) `NOT_USED` before its body runs, and the
    check it does that on reads `request.param`, never the index; pytest likewise keys the
    fixture cache on `request.param`:
    https://github.com/smarie/python-pytest-cases/blob/3.10.1/src/pytest_cases/fixture_core2.py#L567-L569
    https://github.com/smarie/python-pytest-cases/blob/3.10.1/src/pytest_cases/fixture_core1_unions.py#L203-L213

    Unparametrized fixtures are unaffected by the issue. They have no parameter, so their cache key
    is constant and their scope is already honoured.

    The same defect was reported and fixed for *unparametrized* session- and module-scoped
    fixtures in pytest-cases 2.1.0, by restricting the dummy-parameter hack to function-scoped
    fixtures. The neighbouring branch that handles parametrized fixtures never got that scope
    guard, and cannot trivially get it: a parametrized fixture must carry some parameter
    value, and any value other than the real one busts the cache key.
    https://github.com/smarie/python-pytest-cases/issues/120
    https://github.com/smarie/python-pytest-cases/blob/3.10.1/src/pytest_cases/plugin.py#L1128

    Regrouping these nodes is also what pytest-cases has open as a TODO of its own:
    https://github.com/smarie/python-pytest-cases/blob/3.10.1/src/pytest_cases/plugin.py#L1523

    `pytest_collection_modifyitems` receives every collected item once the
    conftest is loaded. It must run before pytest reorders, hence `tryfirst`.
    https://docs.pytest.org/en/stable/reference/reference.html#pytest.hookspec.pytest_collection_modifyitems
    """
    for item in items:
        callspec = getattr(item, "callspec", None)
        if callspec is None:
            continue

        for argname, value in callspec.params.items():
            if value is NOT_USED:
                callspec.indices[argname] = _NOT_USED_PARAM_INDEX

    for plugin_class in _selected_plugin_classes(config):
        plugin_class.collection_modifyitems(config, items)


def _selected_runtime_class(config):
    if RuntimeConfig.parse_request(config).platform != "local":
        return None

    selected = getattr(config, "_cvat_runtime_class", None)
    if selected is None:
        selected = InfraInstance.select_runtime_class_for_config(config)
        setattr(config, "_cvat_runtime_class", selected)
    return selected


def _selected_plugin_classes(config):
    if RuntimeConfig.parse_request(config).platform != "local":
        return []

    classes = getattr(config, "_cvat_plugin_classes", None)
    if classes is None:
        runtime_class = _selected_runtime_class(config)
        classes = [runtime_class.plugin_class] if runtime_class is not None else []
        setattr(config, "_cvat_plugin_classes", classes)
    return classes
