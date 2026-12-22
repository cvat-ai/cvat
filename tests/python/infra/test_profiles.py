# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

"""Live service profiles (PR #10500)."""

import pytest
from infra.config import InfraProfile, RuntimeConfig
from infra.instances.local.docker import project_service_port_map

from shared.utils import config, s3


@pytest.fixture(scope="module")
def profile(pytestconfig: pytest.Config) -> InfraProfile:
    return RuntimeConfig.parse_request(pytestconfig).profile


def test_profile_workers(profile: InfraProfile, pytestconfig: pytest.Config) -> None:
    if RuntimeConfig.parse_request(pytestconfig).platform != "local":
        pytest.skip("Checks Compose service names")
    services = project_service_port_map(RuntimeConfig.get_local_runtime_config().project_name)
    workers = {
        name.removeprefix("cvat_worker_") for name in services if name.startswith("cvat_worker_")
    }
    expected = set()
    if profile != InfraProfile.SIMPLE:
        expected.update({"import", "export", "chunks"})
    if profile == InfraProfile.FULL:
        expected.update({"annotation", "webhooks", "consensus", "quality_reports", "utils"})
    assert workers == expected


def test_profile_analytics(profile: InfraProfile, admin_user: str) -> None:
    response = config.get_method(admin_user, "server/plugins")
    response.raise_for_status()
    assert response.json()["ANALYTICS"] is (profile == InfraProfile.FULL)


def test_profile_storage(profile: InfraProfile) -> None:
    if profile == InfraProfile.SIMPLE:
        with pytest.raises(RuntimeError, match="Moto"):
            s3.make_client()
    else:
        assert s3.make_client().client.list_buckets()["Buckets"]
