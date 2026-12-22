# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from infra.config import InfraProfile

from ..profiles import DATA_QUEUES, FULL_QUEUES

_CORE = frozenset(
    {"cvat_server", "cvat_db", "cvat_redis_inmem", "cvat_redis_ondisk", "traefik", "cvat_opa"}
)
_STANDARD = _CORE | {"moto"} | {f"cvat_worker_{queue}" for queue in DATA_QUEUES}
_FULL = (
    _STANDARD
    | {f"cvat_worker_{queue}" for queue in FULL_QUEUES}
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
