# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

# Register fixture modules explicitly.
pytest_plugins = [
    "infra.plugin",
    "infra.fixtures",
    "shared.fixtures.data",
    "shared.fixtures.s3",
    "shared.fixtures.util",
]
