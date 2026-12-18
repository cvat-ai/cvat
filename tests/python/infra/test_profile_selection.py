# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

"""Check the local profile chosen by pytest after deselection (PR #10500)."""

import subprocess
import sys

import pytest
from infra.config import RuntimeConfig


def collect(*args: str) -> subprocess.CompletedProcess[str]:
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
def test_profile_follows_selected_items(args: list[str], expected: str, minimum: str) -> None:
    result = collect(*args)
    assert result.returncode == pytest.ExitCode.OK, result.stderr
    assert f"CVAT local profile: {expected} (minimum: {minimum})" in result.stdout


def test_insufficient_profile_identifies_test() -> None:
    result = collect("--infra-profile=standard")
    assert result.returncode == pytest.ExitCode.USAGE_ERROR
    assert "test_can_retrieve_quality_calculation_requests" in result.stderr
    assert "requires at least --infra-profile=full" in result.stderr
