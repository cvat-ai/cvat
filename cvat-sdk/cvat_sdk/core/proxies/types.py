# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import enum

from cvat_sdk.models import LocationEnum as RawLocationEnum


class Location(str, enum.Enum):
    LOCAL = "local"
    CLOUD_STORAGE = "cloud_storage"

    def __str__(self) -> str:
        return self.value


assert set(Location) == set(RawLocationEnum), 'SDK "Location" enum should be updated'
