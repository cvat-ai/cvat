# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

"""
Download Cisco's OpenH264 binary into the user data directory, remove it, or show its status.

Used by ``cvat-cli openh264 install|remove|status``. Nothing here runs on import or on
decoding: the library is downloaded only when the user asks for it. Where the library goes
and how it is loaded is decided by the SDK's video chunk reader.
"""

from __future__ import annotations

import bz2
import hashlib
import platform
import shutil
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Literal

import attrs
import urllib3
import urllib3.exceptions
from cvat_sdk.core.utils import atomic_writer
from cvat_sdk.datasets._video_chunks.openh264.consts import (
    LIBRARY_NOT_FOUND_MESSAGE,
    SUPPORTED_MAJOR_VERSION,
)
from cvat_sdk.datasets._video_chunks.openh264.exceptions import (
    UnsupportedPlatformError,
    VideoDecoderUnavailableError,
)
from cvat_sdk.datasets._video_chunks.openh264.schemas import LibrarySource
from cvat_sdk.datasets._video_chunks.openh264.services import (
    find_installed_libraries,
    find_library,
    get_expected_install_path,
    probe_library,
)
from cvat_sdk.settings import OPENH264_LIBRARY_ENV_VAR

from .common import CriticalError

OPENH264_NOTICE = "OpenH264 Video Codec provided by Cisco Systems, Inc."

OPENH264_LICENSE_PATH = Path(__file__).with_name("OPENH264_BINARY_LICENSE.txt")

OPENH264_BASE_URL = "https://ciscobinary.openh264.org/"

# The version `cvat-cli openh264 install` downloads.
INSTALL_VERSION = "2.7.0"

_DOWNLOAD_TIMEOUT = 60  # seconds


@attrs.frozen
class OpenH264Binary:
    url: str
    sha256: str


@attrs.frozen
class LibraryStatus:
    source: LibrarySource
    major: int | None
    """For an installed copy, the number in its folder name. Else the loaded library's major."""
    version: tuple[int, int, int] | None
    path: Path
    used: bool
    """Whether the video chunk reader uses this library."""
    loaded: bool | None
    """None if the library was not checked: it belongs to another major version."""
    load_error: str | None = None


_BINARIES: Mapping[tuple[str, str], OpenH264Binary] = {
    ("linux", "x86_64"): OpenH264Binary(
        url=f"{OPENH264_BASE_URL}libopenh264-{INSTALL_VERSION}-linux64.8.so.bz2",
        sha256="1522f873a482923c5ec018a4415e1866898197528828c50f90fd300c94620df3",
    ),
    ("linux", "aarch64"): OpenH264Binary(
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
    ("win32", "AMD64"): OpenH264Binary(
        url=f"{OPENH264_BASE_URL}openh264-{INSTALL_VERSION}-win64.dll.bz2",
        sha256="0ef5e7f3b38753b15c13afa0418d4d7805fa228e6adfd3e425bbf758cff1c288",
    ),
}

_SOURCE_LABELS: Mapping[LibrarySource, str] = {
    LibrarySource.ENV_VAR: OPENH264_LIBRARY_ENV_VAR,
    LibrarySource.USER_DATA_DIR: "User data directory",
}


def _format_version(version: tuple[int, int, int]) -> str:
    return ".".join(map(str, version))


def _print_notice() -> None:
    print(OPENH264_NOTICE)
    print(f"License: {OPENH264_LICENSE_PATH}", flush=True)


def _print_table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> None:
    widths = [max(map(len, column)) for column in zip(header, *rows)]
    for line in [header, ["-" * width for width in widths], *rows]:
        print("  ".join(cell.ljust(width) for cell, width in zip(line, widths)).rstrip())


def _get_platform() -> tuple[str, str]:
    return sys.platform, platform.machine()


def _find_binary_to_download() -> OpenH264Binary:
    """Return the Cisco binary for the running interpreter."""

    os_name, architecture = _get_platform()
    binary = _BINARIES.get((os_name, architecture))
    if binary is None:
        raise CriticalError(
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


def _download(binary: OpenH264Binary) -> bytes:
    try:
        response = urllib3.request("GET", binary.url, timeout=_DOWNLOAD_TIMEOUT)
    except urllib3.exceptions.HTTPError as e:
        raise CriticalError(f"Could not download {binary.url}: {e}") from e

    if response.status != 200:
        raise CriticalError(f"Could not download {binary.url}: HTTP {response.status}")

    try:
        library = bz2.decompress(response.data)
    except (OSError, ValueError) as e:
        raise CriticalError(f"Could not decompress {binary.url}: {e}") from e

    actual_sha256 = hashlib.sha256(library).hexdigest()
    if actual_sha256 != binary.sha256:
        raise CriticalError(
            f"The checksum of {binary.url} does not match: "
            f"expected SHA-256 {binary.sha256}, got {actual_sha256}"
        )

    return library


def install() -> None:
    """
    Download Cisco's OpenH264 binary for this system and check that it loads.

    Downloads nothing if the pinned version is already installed. Replaces any other file.
    """

    _print_notice()

    binary = _find_binary_to_download()
    path = get_expected_install_path()

    try:
        installed = _is_binary_installed(path=path, binary=binary)
        if not installed:
            library_data = _download(binary=binary)
            path.parent.mkdir(parents=True, exist_ok=True)
            with atomic_writer(path=path, mode="wb") as file:
                file.write(library_data)
    except OSError as e:
        raise CriticalError(f"Could not write {path}: {e}") from e

    try:
        version = probe_library(library_path=path)
    except VideoDecoderUnavailableError as e:
        raise CriticalError(f"The OpenH264 library at {path} cannot be loaded: {e}") from e

    if installed:
        print(f"OpenH264 {_format_version(version)} is already installed at {path}")
    else:
        print(f"Downloaded OpenH264 {_format_version(version)} to {path}")


def remove(major_version: int | Literal["all"] = SUPPORTED_MAJOR_VERSION) -> None:
    """
    Delete the ``openh264-<major>`` folder made by ``install()``, or every such folder for "all".
    """

    try:
        if major_version == "all":
            install_dirs = [path.parent for path in find_installed_libraries().values()]
        else:
            install_dir = get_expected_install_path(major_version=major_version).parent
            install_dirs = [install_dir] if install_dir.is_dir() else []
    except UnsupportedPlatformError:
        install_dirs = []

    for install_dir in install_dirs:
        try:
            shutil.rmtree(install_dir)
        except OSError as e:
            raise CriticalError(f"Could not remove {install_dir}: {e}") from e

        print(f"Removed {install_dir}")

    if not install_dirs:
        if major_version == "all":
            print("OpenH264 is not installed, nothing to remove")
        else:
            print(f"OpenH264 {major_version}.x is not installed, nothing to remove")


def _check_library(
    source: LibrarySource,
    path: Path,
    major: int | None,
    used: bool,
) -> LibraryStatus:
    try:
        version = probe_library(library_path=path)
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

    return LibraryStatus(
        source=source,
        major=version[0],
        version=version,
        path=path,
        used=used,
        loaded=True,
    )


def _find_libraries() -> list[LibraryStatus]:
    """
    Return the OpenH264 libraries the SDK can find, marking the one the video chunk reader uses.

    Loads the CVAT_OPENH264_LIBRARY file and the installed copy of the supported major version.
    """

    used_source, used_path = find_library()
    libraries: list[LibraryStatus] = []

    if used_source == LibrarySource.ENV_VAR:
        libraries.append(_check_library(source=used_source, path=used_path, major=None, used=True))

    try:
        installed_libraries = find_installed_libraries()
    except UnsupportedPlatformError:
        installed_libraries = {}

    for major, path in installed_libraries.items():
        if major == SUPPORTED_MAJOR_VERSION:
            libraries.append(
                _check_library(
                    source=LibrarySource.USER_DATA_DIR,
                    path=path,
                    major=major,
                    used=used_source == LibrarySource.USER_DATA_DIR,
                )
            )
        else:
            libraries.append(
                LibraryStatus(
                    source=LibrarySource.USER_DATA_DIR,
                    major=major,
                    version=None,
                    path=path,
                    used=False,
                    loaded=None,
                )
            )

    return libraries


def _is_update_available() -> bool:
    """Whether ``install()`` would replace the installed copy of the supported major version."""

    binary = _BINARIES.get(_get_platform())
    if binary is None:
        return False

    install_path = get_expected_install_path()
    try:
        return install_path.is_file() and not _is_binary_installed(path=install_path, binary=binary)
    except OSError:
        return False


def status() -> None:
    """
    Print the OpenH264 libraries the SDK can find and say which one the video chunk reader uses.
    """

    rows = []
    load_errors = []
    used_library = None
    used_note = None
    for library in _find_libraries():
        if library.loaded is None:
            can_be_loaded = f"Not checked: this SDK uses {SUPPORTED_MAJOR_VERSION}.x"
        elif library.loaded:
            can_be_loaded = "True"
        else:
            load_errors.append(library.load_error)
            can_be_loaded = f"False [{len(load_errors)}]"
            if library.used:
                used_note = len(load_errors)

        if library.used:
            used_library = library

        rows.append(
            [
                _SOURCE_LABELS[library.source],
                "-" if library.major is None else str(library.major),
                "-" if library.version is None else _format_version(library.version),
                str(library.path),
                str(library.used),
                can_be_loaded,
            ]
        )

    if rows:
        _print_table(
            header=["Source", "Major", "Version", "Path", "Used", "Can be loaded"], rows=rows
        )
        print()

    for number, load_error in enumerate(load_errors, start=1):
        print(f"[{number}] {load_error}")

    if load_errors:
        print()

    if used_library is None:
        print(f"Video tasks cannot be read: {LIBRARY_NOT_FOUND_MESSAGE}")
    elif used_library.loaded:
        print(
            f"Video tasks can be read with OpenH264 {_format_version(used_library.version)} "
            f"from {used_library.path}"
        )
    else:
        print(
            f"Video tasks cannot be read: the library at {used_library.path} "
            f"cannot be loaded (see [{used_note}])"
        )

    if _is_update_available():
        print(f"This SDK installs {INSTALL_VERSION}, run `cvat-cli openh264 install` to update.")
