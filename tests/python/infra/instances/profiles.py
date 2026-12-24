# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from infra.config import InfraProfile

DATA_QUEUES = ("import", "export", "chunks")
FULL_QUEUES = ("annotation", "webhooks", "quality_reports", "consensus")

# cvat_worker_utils consumes two queues unlike the other worker services.
_DISABLED = FULL_QUEUES + ("notifications", "cleaning")
DISABLED_QUEUES = {
    InfraProfile.SIMPLE: _DISABLED + DATA_QUEUES,
    InfraProfile.STANDARD: _DISABLED,
    InfraProfile.FULL: (),
}
