# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import tempfile
import unittest
from pathlib import Path, PurePosixPath

from cvat.apps.engine.media_extractors import ImageListReader
from utils.dataset_manifest import ImageManifestManager


class CountingPath(PurePosixPath):
    """Counts comparisons, to tell a hash lookup from a scan over all the paths"""

    comparisons = 0

    def __eq__(self, other: object) -> bool:
        CountingPath.comparisons += 1
        return super().__eq__(other)

    __hash__ = PurePosixPath.__hash__


class TestImageListReader(unittest.TestCase):
    def test_contains_follows_filter(self):
        reader = ImageListReader([Path("1.jpg"), Path("2.jpg")])
        self.assertIn(Path("1.jpg"), reader)

        reader.filter(lambda path: path != Path("1.jpg"))

        self.assertNotIn(Path("1.jpg"), reader)
        self.assertIn(Path("2.jpg"), reader)

    def test_contains_follows_reconcile(self):
        reader = ImageListReader([Path("1.bin")])
        self.assertNotIn(Path("1.pcd"), reader)

        reader.reconcile([Path("1.pcd")])

        self.assertNotIn(Path("1.bin"), reader)
        self.assertIn(Path("1.pcd"), reader)

    def test_contains_does_not_scan_all_images(self):
        # https://github.com/cvat-ai/cvat/issues/8602
        names = [f"{i}.jpg" for i in range(100)]
        reader = ImageListReader([CountingPath(name) for name in names])

        CountingPath.comparisons = 0
        for name in names:
            self.assertIn(PurePosixPath(name), reader)

        self.assertLess(CountingPath.comparisons, 10 * len(names))


class TestImageManifestManager(unittest.TestCase):
    def _create_manifest(self, names: list[str]) -> ImageManifestManager:
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)

        manifest = ImageManifestManager(Path(temp_dir.name) / "manifest.jsonl")
        manifest.create(
            [{"name": name, "extension": ".jpg", "width": 1, "height": 1} for name in names]
        )
        return manifest

    def test_get_subset_uses_first_position_of_repeated_name(self):
        manifest = self._create_manifest(["1", "2", "3"])

        positions, images = manifest.get_subset(
            [PurePosixPath("3.jpg"), PurePosixPath("1.jpg"), PurePosixPath("3.jpg")]
        )

        self.assertEqual(positions, [1, 0])
        self.assertEqual([image["name"] for image in images], ["1", "3"])

    def test_get_subset_does_not_scan_all_names_for_each_image(self):
        # https://github.com/cvat-ai/cvat/issues/8602
        names = [str(i) for i in range(100)]
        manifest = self._create_manifest(names)
        requested_names = [CountingPath(f"{name}.jpg") for name in names]

        CountingPath.comparisons = 0
        positions, _ = manifest.get_subset(requested_names)

        self.assertEqual(positions, list(range(100)))
        self.assertLess(CountingPath.comparisons, 10 * len(names))
