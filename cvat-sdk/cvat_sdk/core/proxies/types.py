# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import enum


class Location(str, enum.Enum):
    LOCAL = "local"
    CLOUD_STORAGE = "cloud_storage"

    def __str__(self) -> str:
        return self.value
