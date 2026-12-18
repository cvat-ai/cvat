# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from infra.config import InfraProfile

_CORE = frozenset(
    {"cvat_server", "cvat_db", "cvat_redis_inmem", "cvat_redis_ondisk", "traefik", "cvat_opa"}
)
_DATA_QUEUES = ("import", "export", "chunks")
_STANDARD = _CORE | {"moto"} | {f"cvat_worker_{queue}" for queue in _DATA_QUEUES}
_FULL_QUEUES = ("annotation", "webhooks", "quality_reports", "consensus")
_FULL = (
    _STANDARD
    | {f"cvat_worker_{queue}" for queue in _FULL_QUEUES}
    | {
        "cvat_worker_utils",
        "cvat_ui",
        "cvat_clickhouse",
        "cvat_vector",
        "cvat_grafana",
        "webhook_receiver",
    }
)

# Only long-running services belong here. s3-init exits after seeding Moto.
REQUIRED_SERVICES = {
    InfraProfile.SIMPLE: _CORE,
    InfraProfile.STANDARD: _STANDARD,
    InfraProfile.FULL: _FULL,
}

# cvat_worker_utils consumes two queues unlike the other worker services.
_DISABLED = _FULL_QUEUES + ("notifications", "cleaning")
DISABLED_QUEUES = {
    InfraProfile.SIMPLE: _DISABLED + _DATA_QUEUES,
    InfraProfile.STANDARD: _DISABLED,
    InfraProfile.FULL: (),
}
