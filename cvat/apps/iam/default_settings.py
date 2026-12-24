# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import os

ACCOUNT_DELETION_COOLDOWN_DAYS = int(os.getenv("CVAT_ACCOUNT_DELETION_COOLDOWN_DAYS", 14))
"""The number of days after which an account requested for deletion is permanently deleted."""

ACCOUNT_DELETION_REMINDER_DAYS_BEFORE = int(
    os.getenv("CVAT_ACCOUNT_DELETION_REMINDER_DAYS_BEFORE", 3)
)
"""The number of days before the deletion date when the reminder is sent."""
