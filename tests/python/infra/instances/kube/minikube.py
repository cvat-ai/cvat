# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import json
import os
import re
import subprocess
from pathlib import Path
from uuid import uuid4

import pytest
from infra.config import RuntimeStateStore


class Cluster:
    """One private Minikube profile per run prefix, independent of the current context."""

    def __init__(self, prefix: str) -> None:
        # Only the Minikube backend requires a POSIX file lock.
        import fcntl

        self.store = RuntimeStateStore(prefix, Path.home() / ".local/state/cvat-pytest/kube")
        self.store.runtime_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.lock = (self.store.runtime_dir / "lock").open("a")
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            self.lock.close()
            raise pytest.UsageError(f"Kubernetes runtime {prefix} is in use") from exc

        self.kubeconfig = self.store.runtime_dir / "config"
        state = self.store.load_state()
        if self.store.state_file.exists():
            name = state.get("cluster") if isinstance(state, dict) else None
            if not isinstance(name, str) or not re.fullmatch(r"cvat-test-[0-9a-f]{16}", name):
                self.lock.close()
                raise pytest.UsageError(
                    f"Invalid Kubernetes ownership file {self.store.state_file}"
                )
            self.name = name
            self.state = state
        else:
            self.name = f"cvat-test-{uuid4().hex[:16]}"
            self.state = {}

    def run(self, *args: str) -> None:
        subprocess.run(
            ["minikube", "-p", self.name, *args],
            env={**os.environ, "KUBECONFIG": str(self.kubeconfig)},
            check=True,
        )

    def profile(self) -> dict | None:
        if not self.state:
            return None
        result = subprocess.run(
            ["minikube", "profile", "list", "-o", "json"],
            env={**os.environ, "KUBECONFIG": str(self.kubeconfig)},
            capture_output=True,
            text=True,
            check=True,
        )
        profiles = json.loads(result.stdout)
        for profile in profiles["invalid"] or []:
            if profile["Name"] == self.name:
                raise pytest.UsageError(f"Invalid Minikube profile {self.name}. Run down first.")
        return next((p for p in profiles["valid"] or [] if p["Name"] == self.name), None)

    def prepare(self, cpus: int | None, memory: int | None) -> bool:
        profile = self.profile()
        if profile is None:
            self.state.clear()
        for key, field, value, default in (
            ("cpus", "CPUs", cpus, 4),
            ("memory", "Memory", memory, 8192),
        ):
            current = profile["Config"][field] if profile else None
            if current and value is not None and current != value:
                raise pytest.UsageError(
                    f"{self.name} has {key}={current}, requested {value}. Run down first."
                )
            self.state[key] = value or current or default
        return profile is not None

    def check_migrations(self, applied: list[list[str]]) -> None:
        # Helm migrates the working database, but restores clone the seeded template.
        if self.state.get("migrations") != applied:
            raise pytest.UsageError(
                "The database template has missing or incompatible migration history. "
                f"Reseed with pytest tests/python up --platform=kube --run-prefix={self.store.name} "
                f"--infra-profile={self.state['profile']} or use a fresh prefix."
            )

    def start(self, *args: str) -> None:
        self.state["cluster"] = self.name
        self.store.save_state(self.state)
        self.run(
            "start",
            "--driver=docker",
            "--keep-context",
            *args,
            f"--cpus={self.state['cpus']}",
            f"--memory={self.state['memory']}",
        )

    def down(self) -> None:
        if self.store.state_file.exists():
            self.run("delete")
        self.kubeconfig.unlink(missing_ok=True)
        self.store.delete_state()
        self.state.clear()
