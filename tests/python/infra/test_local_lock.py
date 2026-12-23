# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import os
import subprocess
import sys
from pathlib import Path

import pytest
from infra.config import RuntimeConfig
from infra.instances.local.lock import lock_project


def test_compose_lifecycle_rejects_in_use_project(tmp_path: Path) -> None:
    env = dict(os.environ, HOME=str(tmp_path), USERPROFILE=str(tmp_path), TMPDIR=str(tmp_path))
    env.pop("PYTEST_ADDOPTS", None)
    command = [
        sys.executable,
        "-m",
        "pytest",
        "tests/python",
        "--cleanup",
        "--run-prefix=lock-test",
    ]

    def cleanup() -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            command,
            cwd=RuntimeConfig.get_cvat_root_dir(),
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )

    project = RuntimeConfig.get_local_runtime_config("lock-test").project_name
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.setenv("USERPROFILE", str(tmp_path))
        with lock_project(project):
            result = cleanup()
            assert result.returncode == pytest.ExitCode.USAGE_ERROR, result.stderr
            assert f"Compose project {project} is in use" in result.stderr

    result = cleanup()
    assert result.returncode == pytest.ExitCode.OK, result.stderr
