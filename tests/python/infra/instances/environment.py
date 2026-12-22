# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import os


def configure_runtime_env(
    run_prefix: str,
    port_config: dict,
) -> None:
    os.environ["CVAT_TEST_RUN_PREFIX"] = run_prefix
    os.environ["CVAT_BASE_URL"] = f"http://localhost:{port_config['http_port']}"
    if "moto_port" in port_config:
        os.environ["CVAT_MOTO_ENDPOINT_URL"] = f"http://localhost:{port_config['moto_port']}"
        os.environ["CVAT_TEST_MOTO_PORT"] = str(port_config["moto_port"])
    else:
        os.environ.pop("CVAT_MOTO_ENDPOINT_URL", None)
        os.environ.pop("CVAT_TEST_MOTO_PORT", None)

    # config.py can be imported before session_start (e.g. by conftest),
    # so refresh module-level constants to the current runtime values.
    from shared.utils import config

    config.BASE_URL = os.environ["CVAT_BASE_URL"]
    config.API_URL = config.BASE_URL + "/api/"
    config.MOTO_ENDPOINT_URL = os.environ.get("CVAT_MOTO_ENDPOINT_URL")
