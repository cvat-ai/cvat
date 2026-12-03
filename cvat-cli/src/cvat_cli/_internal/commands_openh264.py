# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

from __future__ import annotations

import argparse
import re
from typing import Literal

from cvat_sdk.datasets._video_chunks.openh264.consts import SUPPORTED_MAJOR_VERSION

from . import openh264
from .command_base import CommandGroup

COMMANDS = CommandGroup(
    description=(
        "Manage the OpenH264 library that is used to read video tasks. " + openh264.OPENH264_NOTICE
    )
)


@COMMANDS.command_class("install")
class OpenH264Install:
    needs_client = False
    description = (
        "Download Cisco's OpenH264 library for this system into the user data directory "
        "and check that it loads. " + openh264.OPENH264_NOTICE
    )

    def configure_parser(self, parser: argparse.ArgumentParser) -> None:
        pass

    def execute(self, args: argparse.Namespace) -> None:
        openh264.install()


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
        "Delete OpenH264 libraries downloaded by the install command. " + openh264.OPENH264_NOTICE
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
        openh264.remove(major_version=args.major)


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
        openh264.status()
