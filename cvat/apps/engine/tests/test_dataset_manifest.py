# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import av
import numpy as np

import utils.dataset_manifest


class TestCreateManifestScript(unittest.TestCase):
    _SCRIPT_PATH = Path(utils.dataset_manifest.__file__).parent / "create.py"

    def setUp(self) -> None:
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self._temp_dir = Path(temp_dir.name)

    def _create_video_with_single_keyframe(self) -> Path:
        path = self._temp_dir / "video.mp4"
        frame_count = 200

        with av.open(path, mode="w") as container:
            stream = container.add_stream("mpeg4", rate=25)
            stream.width = 64
            stream.height = 64
            stream.pix_fmt = "yuv420p"
            stream.gop_size = frame_count

            image = np.zeros((64, 64, 3), dtype=np.uint8)
            for _ in range(frame_count):
                container.mux(stream.encode(av.VideoFrame.from_ndarray(image, format="rgb24")))
            container.mux(stream.encode())

        return path

    def _run_script(self, *args: str | Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, self._SCRIPT_PATH, "--output-dir", self._temp_dir, *args],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

    def test_suggests_force_flag_for_video_with_too_few_keyframes(self) -> None:
        result = self._run_script(self._create_video_with_single_keyframe())

        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("--force", result.stdout)
        self.assertFalse((self._temp_dir / "manifest.jsonl").exists())

    def test_can_force_manifest_creation_for_video_with_too_few_keyframes(self) -> None:
        result = self._run_script("--force", self._create_video_with_single_keyframe())

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self._temp_dir / "manifest.jsonl").exists())
