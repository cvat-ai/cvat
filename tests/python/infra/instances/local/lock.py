# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import errno
import os
from pathlib import Path
from typing import BinaryIO

import pytest


def lock_project(project_name: str) -> BinaryIO:
    """Acquire the project's exclusive lease until the returned file is closed."""
    # A Compose project can be reached from different checkouts and TMPDIRs.
    directory = Path.home() / ".local/state/cvat-pytest/compose"
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock = (directory / f"{project_name}.lock").open("a+b")
    try:
        if os.name == "nt":
            import msvcrt

            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        lock.close()
        if exc.errno in (errno.EACCES, errno.EAGAIN):
            raise pytest.UsageError(
                f"Compose project {project_name} is in use. Use another --run-prefix."
            ) from exc
        raise
    return lock
