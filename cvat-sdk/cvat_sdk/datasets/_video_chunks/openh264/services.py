# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

"""Load OpenH264 and decode H.264 access units with it."""

from __future__ import annotations

import ctypes
import functools
import os
import re
import sys
from pathlib import Path

from cvat_sdk.datasets._video_chunks.exceptions import UnsupportedVideoError
from cvat_sdk.datasets._video_chunks.openh264.bindings import (
    ISVCDecoder,
    SBufferInfo,
    SDecodingParam,
    SVideoProperty,
)
from cvat_sdk.datasets._video_chunks.openh264.consts import (
    DECODING_STATE,
    ERROR_CON_DISABLE,
    LIBRARY_NOT_FOUND_MESSAGE,
    SUPPORTED_MAJOR_VERSION,
    VIDEO_BITSTREAM_AVC,
)
from cvat_sdk.datasets._video_chunks.openh264.exceptions import (
    UnsupportedPlatformError,
    VideoDecoderUnavailableError,
)
from cvat_sdk.datasets._video_chunks.openh264.schemas import (
    LibrarySource,
    VideoFrame,
)
from cvat_sdk.datasets._video_chunks.openh264.utils import (
    copy_i420_frame,
    get_install_root,
    load_library_from_path,
    probe_version,
)
from cvat_sdk.settings import OPENH264_LIBRARY_ENV_VAR


def find_library() -> tuple[LibrarySource | None, Path | None]:
    """
    Return the source and the absolute path of the OpenH264 library to use: the one
    CVAT_OPENH264_LIBRARY points to, else the installed copy of the supported major version,
    else (None, None).
    """

    library_path = os.getenv(OPENH264_LIBRARY_ENV_VAR)
    if library_path:
        return LibrarySource.ENV_VAR, Path(library_path).absolute()

    try:
        install_path = get_expected_install_path()
    except UnsupportedPlatformError:
        return None, None

    if install_path.is_file():
        return LibrarySource.USER_DATA_DIR, install_path

    return None, None


@functools.cache
def load_library() -> ctypes.CDLL:
    """Find, load and version-validate the OpenH264 library."""

    _, library_path = find_library()
    if library_path is None:
        raise VideoDecoderUnavailableError(LIBRARY_NOT_FOUND_MESSAGE)

    return load_library_from_path(library_path=library_path)


class OpenH264Decoder:
    """One native OpenH264 decoder, alive only inside a ``with`` block. Not thread-safe."""

    def __init__(self, library: ctypes.CDLL) -> None:
        self._library = library
        self._decoder = ctypes.POINTER(ISVCDecoder)()

    def __enter__(self) -> OpenH264Decoder:
        try:
            result = self._library.WelsCreateDecoder(ctypes.byref(self._decoder))
            if result or not self._decoder:
                raise VideoDecoderUnavailableError(
                    f"OpenH264 decoder creation failed with code {result}"
                )

            self._vtable = self._decoder.contents.contents
            parameters = SDecodingParam()
            parameters.eEcActiveIdc = ERROR_CON_DISABLE
            parameters.sVideoProperty.size = ctypes.sizeof(SVideoProperty)
            parameters.sVideoProperty.eVideoBsType = VIDEO_BITSTREAM_AVC

            result = self._vtable.Initialize(self._decoder, ctypes.byref(parameters))
            if result:
                raise VideoDecoderUnavailableError(
                    f"OpenH264 decoder initialization failed with code {result}"
                )
        except BaseException:
            self.__exit__()
            raise

        return self

    def __exit__(self, *_exception_info: object) -> None:
        if self._decoder:
            self._library.WelsDestroyDecoder(self._decoder)
            self._decoder = ctypes.POINTER(ISVCDecoder)()

    def decode(self, access_unit: bytes) -> VideoFrame:
        """Decode one Annex-B access unit into exactly one frame."""

        if not self._decoder:
            raise ValueError("The decoder can only be used inside its with block")

        planes = (ctypes.c_void_p * 3)()
        buffer_info = SBufferInfo()
        state = DECODING_STATE(
            self._vtable.DecodeFrameNoDelay(
                self._decoder,
                access_unit,
                len(access_unit),
                planes,
                ctypes.byref(buffer_info),
            )
        )
        if state != DECODING_STATE.dsErrorFree:
            raise UnsupportedVideoError(
                f"OpenH264 failed to decode an access unit: {state.name} ({hex(state)})"
            )
        # Every access unit of a CVAT chunk is one whole frame, so an error-free state
        # without a picture means the chunk is not one this decoder supports.
        if not buffer_info.iBufferStatus:
            raise UnsupportedVideoError("OpenH264 produced no picture for an access unit")

        return copy_i420_frame(planes, buffer_info)


def get_expected_install_path(major_version: int = SUPPORTED_MAJOR_VERSION) -> Path:
    """
    Return where the installed copy of an OpenH264 major version is looked up.
    `cvat-cli openh264 install` writes it there; the file may not exist.
    Raises UnsupportedPlatformError on a platform that has no installed copy.
    """

    file_names = {
        "linux": "libopenh264.so",
        "darwin": "libopenh264.dylib",
        "win32": "openh264.dll",
    }
    file_name = file_names.get(sys.platform)
    if file_name is None:
        raise UnsupportedPlatformError(
            f"Installing the OpenH264 library is not supported on {sys.platform}"
        )

    return get_install_root() / f"openh264-{major_version}" / file_name


def find_installed_libraries() -> dict[int, Path]:
    """Return the installed copies of OpenH264 by major version, in ascending order."""

    install_root = get_install_root()
    if not install_root.is_dir():
        return {}

    libraries = {}
    for entry in install_root.iterdir():
        match = re.fullmatch(r"openh264-([1-9][0-9]*)", entry.name)
        if not match:
            continue

        major_version = int(match[1])
        library_path = get_expected_install_path(major_version=major_version)
        if library_path.is_file():
            libraries[major_version] = library_path

    return dict(sorted(libraries.items()))


def probe_library(library_path: Path) -> tuple[int, int, int]:
    """
    Load the OpenH264 library at the given path the way the video chunk reader does
    and return its version. Raises VideoDecoderUnavailableError if the reader can't use it.
    """

    library = load_library_from_path(library_path=library_path)
    return probe_version(library=library)
