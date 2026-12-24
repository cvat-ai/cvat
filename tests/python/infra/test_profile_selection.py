# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

"""Check the runtime profile chosen by pytest after deselection (PR #10500)."""

import os
import subprocess
import sys

import pytest
from infra.config import RuntimeConfig


def collect(*args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.pop("PYTEST_ADDOPTS", None)
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "--collect-only",
            "-q",
            "tests/python/rest_api/test_requests.py",
            "tests/python/rest_api/test_check_objects_integrity.py",
            *args,
        ],
        cwd=RuntimeConfig.get_cvat_root_dir(),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize(
    "args, expected, minimum",
    [
        (["-m", "integrity_check"], "simple", "simple"),
        (["-k", "not quality"], "standard", "standard"),
        (["-k", "quality_calculation"], "full", "full"),
        (["-m", "integrity_check", "--infra-profile=standard"], "standard", "simple"),
    ],
)
@pytest.mark.parametrize("platform", ["local", "kube"])
def test_profile_follows_selected_items(
    platform: str, args: list[str], expected: str, minimum: str
) -> None:
    result = collect(f"--platform={platform}", *args)
    assert result.returncode == pytest.ExitCode.OK, result.stderr
    assert f"CVAT {platform} profile: {expected} (minimum: {minimum})" in result.stdout


def test_insufficient_profile_identifies_test(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PYTEST_ADDOPTS", "-k 'not quality'")
    result = collect("--infra-profile=standard")
    assert result.returncode == pytest.ExitCode.USAGE_ERROR
    assert "test_can_retrieve_quality_calculation_requests" in result.stderr
    assert "requires at least --infra-profile=full" in result.stderr


def test_sdk_uploads_select_standard_profile() -> None:
    result = collect("tests/python/sdk/test_uploading.py", "-k", "test_uploading")
    assert result.returncode == pytest.ExitCode.OK, result.stderr
    assert "CVAT local profile: standard (minimum: standard)" in result.stdout
