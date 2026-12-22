# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

"""Scheduling and CLI contracts for parallel local runs."""

import pytest
from infra.config import InfraProfile
from infra.parallel import plan

from .test_profile_selection import collect


@pytest.mark.parametrize("workers", [1, 2, 3, 4, 6, 20])
def test_parallel_plan_preserves_selection(workers: int) -> None:
    profiles = [InfraProfile.SIMPLE, InfraProfile.FULL, InfraProfile.STANDARD] * 4
    lanes = plan(profiles, [0.1, 2, 1] * 4, workers)
    assert len(lanes) == min(workers, len(profiles))
    assert sorted(i for lane in lanes for i in lane.indices) == list(range(len(profiles)))
    for lane in lanes:
        assert lane.indices == sorted(lane.indices)
        assert lane.profile == max((profiles[i] for i in lane.indices), key=lambda p: p.rank)


def test_parallel_balances_by_duration() -> None:
    lanes = plan([InfraProfile.STANDARD] * 5, [1, 1, 4, 1, 1], 2)
    assert [lane.seconds for lane in lanes] == [4, 4]
    assert [lane.indices for lane in lanes] == [[2], [0, 1, 3, 4]]


def test_parallel_uses_spare_capacity() -> None:
    profiles = [InfraProfile.FULL, InfraProfile.STANDARD, InfraProfile.SIMPLE]
    lanes = plan(profiles, [1, 2, 1], 2)
    assert [lane.profile for lane in lanes] == [InfraProfile.FULL, InfraProfile.STANDARD]
    assert lanes[0].indices == [0, 2]


@pytest.mark.parametrize("platform", ["local", "kube"])
def test_parallel_preview_after_filtering(platform: str) -> None:
    result = collect("--parallel=2", f"--platform={platform}", "-m", "integrity_check")
    assert result.returncode == pytest.ExitCode.OK, result.stderr
    assert "gw0: simple" in result.stdout
    assert "gw1: simple" in result.stdout


@pytest.mark.parametrize("option", ["--no-services", "--keep-data"])
def test_parallel_rejects_shared_runtime(option: str) -> None:
    result = collect("--parallel=2", option)
    assert result.returncode == pytest.ExitCode.USAGE_ERROR
    assert "fresh managed test run" in result.stderr


def test_parallel_rejects_insufficient_profile() -> None:
    result = collect("--parallel=2", "--infra-profile=standard")
    assert result.returncode == pytest.ExitCode.USAGE_ERROR
    assert "requires at least --infra-profile=full" in result.stderr


def test_parallel_requires_positive_count() -> None:
    result = collect("--parallel=0")
    assert result.returncode == pytest.ExitCode.USAGE_ERROR
    assert "--parallel must be positive" in result.stderr
