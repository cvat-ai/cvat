# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

"""
Download Cisco's OpenH264 binary into the user data directory, remove it, or show its status.

Used by ``cvat-cli openh264 install|remove|status``. Nothing here runs on import or on
decoding: the library is downloaded only when the user asks for it.
"""

from __future__ import annotations

import bz2
import hashlib
import http.client
import platform
import re
import shutil
import sys
import urllib.request
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Literal

import attrs

from cvat_sdk.core.utils import atomic_writer
from cvat_sdk.datasets._video_chunks.openh264.consts import (
    INSTALL_VERSION,
    SUPPORTED_MAJOR_VERSION,
)
from cvat_sdk.datasets._video_chunks.openh264.exceptions import (
    OpenH264CommandError,
    UnsupportedPlatformError,
    VideoDecoderUnavailableError,
)
from cvat_sdk.datasets._video_chunks.openh264.schemas import LibrarySource
from cvat_sdk.datasets._video_chunks.openh264.services import find_library
from cvat_sdk.datasets._video_chunks.openh264.utils import (
    get_install_root,
    get_library_install_path,
    load_library_from_path,
    probe_version,
)
from cvat_sdk.settings import OPENH264_LIBRARY_ENV_VAR

OPENH264_NOTICE = "OpenH264 Video Codec provided by Cisco Systems, Inc."

OPENH264_LICENSE_PATH = Path(__file__).with_name("OPENH264_BINARY_LICENSE.txt")

OPENH264_BASE_URL = "https://ciscobinary.openh264.org/"

_DOWNLOAD_TIMEOUT = 60  # seconds

_INSTALL_DIR_NAME_PATTERN = re.compile(r"openh264-([1-9])")


@attrs.frozen
class OpenH264Binary:
    url: str
    sha256: str


@attrs.frozen
class InstallResult:
    library_path: Path
    version: tuple[int, int, int]
    downloaded: bool


@attrs.frozen
class LibraryStatus:
    source: LibrarySource
    major: int | None
    """For an installed copy, the number in its folder name. Else the loaded library's major."""
    version: tuple[int, int, int] | None
    path: str
    used: bool
    """Whether the video chunk reader uses this library."""
    loaded: bool | None
    """None if the library was not checked: it belongs to another major version."""
    load_error: str | None = None


@attrs.frozen
class OpenH264Status:
    libraries: Sequence[LibraryStatus]
    update_available: bool
    """Whether ``install()`` would replace the installed copy of the supported major version."""


_BINARIES: Mapping[tuple[str, str], OpenH264Binary] = {
    ("linux", "x86_64"): OpenH264Binary(
        url=f"{OPENH264_BASE_URL}libopenh264-{INSTALL_VERSION}-linux64.8.so.bz2",
        sha256="1522f873a482923c5ec018a4415e1866898197528828c50f90fd300c94620df3",
    ),
    ("linux", "arm64"): OpenH264Binary(
        url=f"{OPENH264_BASE_URL}libopenh264-{INSTALL_VERSION}-linux-arm64.8.so.bz2",
        sha256="9ac664b0154fd0868491c2a904397b8a05779874c0603b8b1f16ad15de1ffd82",
    ),
    ("darwin", "arm64"): OpenH264Binary(
        url=f"{OPENH264_BASE_URL}libopenh264-{INSTALL_VERSION}-mac-arm64.dylib.bz2",
        sha256="2e1ae3cd10c08328ca03a1f304fd2a1a2a7e5658c6d5a8582101a963f7995ef0",
    ),
    ("darwin", "x86_64"): OpenH264Binary(
        url=f"{OPENH264_BASE_URL}libopenh264-{INSTALL_VERSION}-mac-x64.dylib.bz2",
        sha256="31d38bcbe9348e9b44ca38dd08fa1e2af79ffce6521276449ef05e3cd39136f4",
    ),
    ("win32", "x86_64"): OpenH264Binary(
        url=f"{OPENH264_BASE_URL}openh264-{INSTALL_VERSION}-win64.dll.bz2",
        sha256="0ef5e7f3b38753b15c13afa0418d4d7805fa228e6adfd3e425bbf758cff1c288",
    ),
}

_ARCHITECTURE_ALIASES: Mapping[str, str] = {
    "x86_64": "x86_64",
    "amd64": "x86_64",
    "aarch64": "arm64",
    "arm64": "arm64",
}


def _get_platform() -> tuple[str, str]:
    machine = platform.machine().lower()
    return sys.platform, _ARCHITECTURE_ALIASES.get(machine, machine)


def _find_binary_to_download() -> OpenH264Binary:
    """Return the Cisco binary for the running interpreter, or raise UnsupportedPlatformError."""

    os_name, architecture = _get_platform()
    binary = _BINARIES.get((os_name, architecture))
    if binary is None:
        raise UnsupportedPlatformError(
            f"There is no OpenH264 binary to download for {os_name} {architecture}. "
            f"Set {OPENH264_LIBRARY_ENV_VAR} to the path of an OpenH264 2.x library you supply."
        )

    return binary


def _is_binary_installed(path: Path, binary: OpenH264Binary) -> bool:
    """Whether the file at ``path`` is ``binary``. Raises OSError if it cannot be read."""

    if not path.is_file():
        return False

    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest() == binary.sha256


def _find_install_dirs() -> dict[int, Path]:
    """Return the ``openh264-<major>`` folders in the user data directory, by major version."""

    install_root = get_install_root()
    if not install_root.is_dir():
        return {}

    install_dirs = {}
    for entry in install_root.iterdir():
        match = _INSTALL_DIR_NAME_PATTERN.fullmatch(entry.name)
        if match and entry.is_dir():
            install_dirs[int(match[1])] = entry

    return dict(sorted(install_dirs.items()))


def _download(binary: OpenH264Binary) -> bytes:
    try:
        with urllib.request.urlopen(  # nosec B310 - a fixed https URL from _BINARIES
            binary.url, timeout=_DOWNLOAD_TIMEOUT
        ) as response:
            library = bz2.decompress(response.read())
    except (OSError, ValueError, http.client.HTTPException) as e:
        raise OpenH264CommandError(f"Could not download {binary.url}: {e}") from e

    actual_sha256 = hashlib.sha256(library).hexdigest()
    if actual_sha256 != binary.sha256:
        raise OpenH264CommandError(
            f"The checksum of {binary.url} does not match: "
            f"expected SHA-256 {binary.sha256}, got {actual_sha256}"
        )

    return library


def install() -> InstallResult:
    """
    Download Cisco's OpenH264 binary for this system and check that it loads.

    Downloads nothing if the pinned version is already installed. Replaces any other file.
    """

    binary = _find_binary_to_download()
    path = get_library_install_path(major_version=SUPPORTED_MAJOR_VERSION)

    try:
        installed = _is_binary_installed(path=path, binary=binary)
        if not installed:
            library_data = _download(binary=binary)
            path.parent.mkdir(parents=True, exist_ok=True)
            with atomic_writer(path=path, mode="wb") as file:
                file.write(library_data)
    except OSError as e:
        raise OpenH264CommandError(f"Could not write {path}: {e}") from e

    try:
        library = load_library_from_path(library_path=str(path))
    except VideoDecoderUnavailableError as e:
        raise OpenH264CommandError(f"The OpenH264 library at {path} cannot be loaded: {e}") from e

    return InstallResult(
        library_path=path,
        version=probe_version(library=library),
        downloaded=not installed,
    )


def remove(major_version: int | Literal["all"] = SUPPORTED_MAJOR_VERSION) -> list[Path]:
    """
    Delete the ``openh264-<major>`` folder made by ``install()``, or every such folder for "all".

    Returns the deleted folders.
    """

    if major_version == "all":
        install_dirs = list(_find_install_dirs().values())
    else:
        install_dir = get_library_install_path(major_version=major_version).parent
        install_dirs = [install_dir] if install_dir.is_dir() else []

    for install_dir in install_dirs:
        try:
            shutil.rmtree(install_dir)
        except OSError as e:
            raise OpenH264CommandError(f"Could not remove {install_dir}: {e}") from e

    return install_dirs


def _check_library(
    source: LibrarySource,
    path: str,
    major: int | None,
    used: bool,
) -> LibraryStatus:
    try:
        library = load_library_from_path(library_path=path)
    except VideoDecoderUnavailableError as e:
        return LibraryStatus(
            source=source,
            major=major,
            version=None,
            path=path,
            used=used,
            loaded=False,
            load_error=" ".join(str(e).splitlines()),
        )

    version = probe_version(library=library)
    return LibraryStatus(
        source=source,
        major=version[0],
        version=version,
        path=path,
        used=used,
        loaded=True,
    )


def status() -> OpenH264Status:
    """
    List the OpenH264 libraries the SDK can find and say which one the video chunk reader uses.

    Loads the CVAT_OPENH264_LIBRARY file and the installed copy of the supported major version.
    """

    used_source, used_path = find_library()
    libraries: list[LibraryStatus] = []

    if used_source == LibrarySource.ENV_VAR:
        libraries.append(_check_library(source=used_source, path=used_path, major=None, used=True))

    for major in _find_install_dirs():
        path = str(get_library_install_path(major_version=major))
        if not Path(path).is_file():
            continue

        if major == SUPPORTED_MAJOR_VERSION:
            libraries.append(
                _check_library(
                    source=LibrarySource.CLI_INSTALL,
                    path=path,
                    major=major,
                    used=used_source == LibrarySource.CLI_INSTALL,
                )
            )
        else:
            libraries.append(
                LibraryStatus(
                    source=LibrarySource.CLI_INSTALL,
                    major=major,
                    version=None,
                    path=path,
                    used=False,
                    loaded=None,
                )
            )

    binary = _BINARIES.get(_get_platform())
    install_path = get_library_install_path(major_version=SUPPORTED_MAJOR_VERSION)
    try:
        update_available = (
            binary is not None
            and install_path.is_file()
            and not _is_binary_installed(path=install_path, binary=binary)
        )
    except OSError:
        update_available = False

    return OpenH264Status(libraries=libraries, update_available=update_available)
