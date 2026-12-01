# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

"""Load the OpenH264 library and copy its output."""

from __future__ import annotations

import ctypes
import sys
from pathlib import Path

import PIL.Image
import platformdirs

from cvat_sdk.datasets._video_chunks.exceptions import UnsupportedVideoError
from cvat_sdk.datasets._video_chunks.openh264.bindings import (
    OpenH264Version,
    SBufferInfo,
    declare_functions,
)
from cvat_sdk.datasets._video_chunks.openh264.consts import (
    SUPPORTED_MAJOR_VERSION,
    videoFormatI420,
)
from cvat_sdk.datasets._video_chunks.openh264.exceptions import (
    DecoderVersionMismatchError,
    VideoDecoderUnavailableError,
)
from cvat_sdk.datasets._video_chunks.openh264.schemas import VideoFrame


def get_install_root() -> Path:
    return platformdirs.user_data_path("cvat-sdk", "CVAT.ai")


def get_library_install_path(major_version: int) -> Path:
    """Return where `cvat-cli openh264 install` puts the library; the file may not exist."""

    file_names = {
        "linux": "libopenh264.so",
        "darwin": "libopenh264.dylib",
        "win32": "openh264.dll",
    }
    return get_install_root() / f"openh264-{major_version}" / file_names[sys.platform]


def format_version(version: tuple[int, int, int]) -> str:
    return ".".join(map(str, version))


def open_shared_library(library_path: str) -> ctypes.CDLL:
    try:
        library = ctypes.CDLL(library_path)
    except OSError as exc:
        raise VideoDecoderUnavailableError(str(exc)) from exc

    return library


def probe_version(library: ctypes.CDLL) -> tuple[int, int, int]:
    native_version = OpenH264Version()
    library.WelsGetCodecVersionEx(ctypes.byref(native_version))
    return (native_version.uMajor, native_version.uMinor, native_version.uRevision)


def ensure_supported_version(version: tuple[int, int, int]) -> None:
    if version[0] != SUPPORTED_MAJOR_VERSION:
        raise DecoderVersionMismatchError(
            f"OpenH264 {format_version(version=version)} is not supported, "
            f"this SDK needs {SUPPORTED_MAJOR_VERSION}.x"
        )


def load_library_from_path(library_path: str) -> ctypes.CDLL:
    """
    Load and version-validate the OpenH264 library at the given path.
    """

    library = open_shared_library(library_path=library_path)
    declare_functions(library=library)
    version = probe_version(library=library)
    ensure_supported_version(version=version)

    return library


def _copy_plane(pointer: int, width: int, height: int, stride: int) -> PIL.Image.Image:
    if not pointer or width <= 0 or height <= 0 or stride < width:
        raise UnsupportedVideoError("OpenH264 returned invalid I420 plane metadata")

    return PIL.Image.frombytes(
        "L",
        (width, height),
        ctypes.string_at(pointer, stride * height),
        "raw",
        "L",
        stride,
        1,
    )


def copy_i420_frame(planes: ctypes.Array[ctypes.c_void_p], info: SBufferInfo) -> VideoFrame:
    system_buffer = info.UsrData.sSystemBuffer
    if system_buffer.iFormat != videoFormatI420:
        raise UnsupportedVideoError(
            f"OpenH264 returned unsupported pixel format {system_buffer.iFormat}"
        )

    width = system_buffer.iWidth
    height = system_buffer.iHeight
    chroma_width = width // 2
    chroma_height = height // 2

    return VideoFrame(
        planes=(
            _copy_plane(
                pointer=planes[0], width=width, height=height, stride=system_buffer.iStride[0]
            ),
            _copy_plane(
                pointer=planes[1],
                width=chroma_width,
                height=chroma_height,
                stride=system_buffer.iStride[1],
            ),
            _copy_plane(
                pointer=planes[2],
                width=chroma_width,
                height=chroma_height,
                stride=system_buffer.iStride[1],
            ),
        ),
    )
