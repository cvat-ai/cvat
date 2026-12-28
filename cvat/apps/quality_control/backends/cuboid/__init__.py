# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .backend import Cuboid3DBackend

__all__ = ["Cuboid3DBackend"]


def __getattr__(name: str) -> type[Cuboid3DBackend]:
    # Capability definitions can be loaded independently of the implementation.
    if name == "Cuboid3DBackend":
        from .backend import Cuboid3DBackend

        return Cuboid3DBackend
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
