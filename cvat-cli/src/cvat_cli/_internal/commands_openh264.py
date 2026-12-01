# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from __future__ import annotations

import argparse
import contextlib
import re
from collections.abc import Generator, Sequence
from typing import Literal

from cvat_sdk.datasets._video_chunks.openh264.commands import openh264 as openh264_commands
from cvat_sdk.datasets._video_chunks.openh264.consts import (
    INSTALL_VERSION,
    LIBRARY_NOT_FOUND_MESSAGE,
    SUPPORTED_MAJOR_VERSION,
)
from cvat_sdk.datasets._video_chunks.openh264.exceptions import OpenH264CommandError
from cvat_sdk.datasets._video_chunks.openh264.schemas import LibrarySource
from cvat_sdk.datasets._video_chunks.openh264.utils import format_version
from cvat_sdk.settings import OPENH264_LIBRARY_ENV_VAR

from .command_base import CommandGroup
from .common import CriticalError

COMMANDS = CommandGroup(
    description=(
        "Manage the OpenH264 library that is used to read video tasks. "
        + openh264_commands.OPENH264_NOTICE
    )
)


_SOURCE_LABELS = {
    LibrarySource.ENV_VAR: OPENH264_LIBRARY_ENV_VAR,
    LibrarySource.CLI_INSTALL: "cvat-cli openh264 install",
}


def _print_notice() -> None:
    print(openh264_commands.OPENH264_NOTICE)
    print(f"License: {openh264_commands.OPENH264_LICENSE_PATH}", flush=True)


def _print_table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> None:
    widths = [max(map(len, column)) for column in zip(header, *rows)]
    for line in [header, ["-" * width for width in widths], *rows]:
        print("  ".join(cell.ljust(width) for cell, width in zip(line, widths)).rstrip())


@contextlib.contextmanager
def _reporting_errors() -> Generator[None, None, None]:
    try:
        yield
    except OpenH264CommandError as e:
        raise CriticalError(str(e)) from e


@COMMANDS.command_class("install")
class OpenH264Install:
    needs_client = False
    description = (
        "Download Cisco's OpenH264 library for this system into the user data directory "
        "and check that it loads. " + openh264_commands.OPENH264_NOTICE
    )

    def configure_parser(self, parser: argparse.ArgumentParser) -> None:
        pass

    def execute(self, args: argparse.Namespace) -> None:
        _print_notice()

        with _reporting_errors():
            result = openh264_commands.install()

        version = format_version(version=result.version)
        if result.downloaded:
            print(f"Downloaded OpenH264 {version} to {result.library_path}")
        else:
            print(f"OpenH264 {version} is already installed at {result.library_path}")


def _parse_major_version(value: str) -> int | Literal["all"]:
    if value == "all":
        return value

    if re.fullmatch(r"[1-9]", value):
        return int(value)

    raise argparse.ArgumentTypeError(
        f"expected a major version such as {SUPPORTED_MAJOR_VERSION}, or 'all', got {value!r}"
    )


@COMMANDS.command_class("remove")
class OpenH264Remove:
    needs_client = False
    description = (
        "Delete OpenH264 libraries downloaded by the install command. "
        + openh264_commands.OPENH264_NOTICE
    )

    def configure_parser(self, parser: argparse.ArgumentParser) -> None:
        parser.add_argument(
            "major",
            nargs="?",
            type=_parse_major_version,
            default=SUPPORTED_MAJOR_VERSION,
            help=(
                "the major version to delete, as in the Major column of the status command, "
                "or 'all' (default: %(default)s, the version this SDK uses)"
            ),
        )

    def execute(self, args: argparse.Namespace) -> None:
        _print_notice()

        with _reporting_errors():
            removed_dirs = openh264_commands.remove(major_version=args.major)

        for removed_dir in removed_dirs:
            print(f"Removed {removed_dir}")

        if not removed_dirs:
            if args.major == "all":
                print("OpenH264 is not installed, nothing to remove")
            else:
                print(f"OpenH264 {args.major}.x is not installed, nothing to remove")


@COMMANDS.command_class("status")
class OpenH264Status:
    needs_client = False
    description = (
        "List the OpenH264 libraries found on this system and show which one is used "
        "to read video tasks."
    )

    def configure_parser(self, parser: argparse.ArgumentParser) -> None:
        pass

    def execute(self, args: argparse.Namespace) -> None:
        report = openh264_commands.status()

        rows = []
        load_errors = []
        used_library = None
        used_note = None
        for library in report.libraries:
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
                    "-" if library.version is None else format_version(version=library.version),
                    library.path,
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
                f"Video tasks can be read with OpenH264 {format_version(version=used_library.version)} "
                f"from {used_library.path}"
            )
        else:
            print(
                f"Video tasks cannot be read: the library at {used_library.path} "
                f"cannot be loaded (see [{used_note}])"
            )

        if report.update_available:
            print(
                f"This SDK installs {INSTALL_VERSION}, run `cvat-cli openh264 install` to update."
            )
