# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from infra.config import InfraProfile, RuntimeConfig
from infra.instances.restore import Restorer

from .docker import project_service_port_map
from .environment import running_project_port_config


class LocalRestorer(Restorer):
    def __init__(self, profile: InfraProfile) -> None:
        # State files may be missing or stale during --no-services runs.
        project = RuntimeConfig.get_local_runtime_config().project_name
        ports = running_project_port_config(project_service_port_map(project, profile=profile))
        if ports is None:
            raise RuntimeError(
                f"Cannot discover test services on {project}. Start the stack with pytest tests/python up."
            )

        super().__init__(profile, ports, user="root")
