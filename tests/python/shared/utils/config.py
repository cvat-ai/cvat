# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

# Generic test request helpers intentionally rely on the timeout configured in pytest.ini.
# pylint: disable=missing-timeout

from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

import requests
from cvat_sdk.api_client import ApiClient, Configuration
from cvat_sdk.core.client import Client, Config

ROOT_DIR = next(dir.parent for dir in Path(__file__).parents if dir.name == "utils")
ASSETS_DIR = (ROOT_DIR / "assets").resolve()
SHARE_DIR = (ROOT_DIR.parents[1] / "mounted_file_share").resolve()
# Suppress the warning from Bandit about hardcoded passwords
USER_PASS = "!Q@W#E$R"  # nosec
ADMIN_USER = "admin1"
ADMIN_PASS = USER_PASS
BASE_URL = "http://localhost:8080"
API_URL = BASE_URL + "/api/"
_DEFAULT_BASE_URL = BASE_URL

# Moto settings
MOTO_KEY = "moto_access_key"
MOTO_SECRET_KEY = "moto_secret_key"  # nosec
MOTO_ENDPOINT_URL = "http://localhost:9000"
IMPORT_EXPORT_BUCKET_ID = 3


def _to_query_params(**kwargs):
    return "&".join([f"{k}={v}" for k, v in kwargs.items()])


def get_server_url(endpoint, **kwargs):
    return BASE_URL + "/" + endpoint + "?" + _to_query_params(**kwargs)


def get_api_url(endpoint, **kwargs):
    return API_URL + endpoint + "?" + _to_query_params(**kwargs)


def normalize_asset_urls(data):
    if BASE_URL == _DEFAULT_BASE_URL:
        return data

    return _replace_base_url(data)


def _replace_base_url(value):
    if isinstance(value, dict):
        return {key: _replace_base_url(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_replace_base_url(item) for item in value]
    if isinstance(value, str):
        return value.replace(_DEFAULT_BASE_URL, BASE_URL)
    return value


def get_method(username, endpoint, **kwargs):
    return requests.get(get_api_url(endpoint, **kwargs), auth=(username, USER_PASS))


def get_paginated_collection(username, endpoint, **kwargs) -> list[dict]:
    """Follows the `next` link and returns the merged `results` of every page."""
    kwargs.setdefault("page_size", 500)
    response = get_method(username, endpoint, **kwargs)
    response.raise_for_status()
    data = response.json()
    results = list(data["results"])

    while data["next"]:
        response = requests.get(data["next"], auth=(username, USER_PASS))
        response.raise_for_status()
        data = response.json()
        results.extend(data["results"])

    return results


def options_method(username, endpoint, **kwargs):
    return requests.options(get_api_url(endpoint, **kwargs), auth=(username, USER_PASS))


def delete_method(username, endpoint, **kwargs):
    return requests.delete(get_api_url(endpoint, **kwargs), auth=(username, USER_PASS))


def patch_method(username, endpoint, data, **kwargs):
    return requests.patch(get_api_url(endpoint, **kwargs), json=data, auth=(username, USER_PASS))


def post_method(username, endpoint, data, **kwargs):
    return requests.post(get_api_url(endpoint, **kwargs), json=data, auth=(username, USER_PASS))


def post_files_method(username, endpoint, data, files, **kwargs):
    return requests.post(
        get_api_url(endpoint, **kwargs), data=data, files=files, auth=(username, USER_PASS)
    )


def put_method(username, endpoint, data, **kwargs):
    return requests.put(get_api_url(endpoint, **kwargs), json=data, auth=(username, USER_PASS))


def server_get(username, endpoint, **kwargs):
    return requests.get(get_server_url(endpoint, **kwargs), auth=(username, USER_PASS))


def make_api_client(
    user: str | None = None,
    *,
    password: str | None = None,
    access_token: str | None = None,
) -> ApiClient:
    assert (
        sum([bool(access_token), bool(user)]) <= 1
    ), "Expected only one of the 'access_token' and 'user' args"

    configuration = Configuration(host=BASE_URL)
    if access_token:
        configuration.access_token = access_token
    else:
        configuration.username = user
        configuration.password = password or USER_PASS

    return ApiClient(configuration=configuration)


@contextmanager
def make_sdk_client(user: str, *, password: str = None) -> Generator[Client, None, None]:
    with Client(BASE_URL, config=Config(status_check_period=0.01)) as client:
        client.login((user, password or USER_PASS))
        yield client
