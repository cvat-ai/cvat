# Copyright (C) CVAT.ai Corporation
#
# SPDX-License-Identifier: MIT

import unittest

from cvat.apps.engine.media_extractors import CachingMediaIterator


class _CountingIterable:
    def __init__(self, num_items: int):
        self.num_items = num_items
        self.num_iterations = 0

    def __iter__(self):
        self.num_iterations += 1
        return iter(range(self.num_items))


class TestCachingMediaIterator(unittest.TestCase):
    def _make_iterator(self, source, *, max_cache_memory: int, max_cache_entries: int):
        return CachingMediaIterator(
            source,
            max_cache_memory=max_cache_memory,
            max_cache_entries=max_cache_entries,
            object_size_callback=lambda _: 10,
        )

    def test_can_return_cached_item_without_reading_source_again(self):
        source = _CountingIterable(5)
        media_iterator = self._make_iterator(source, max_cache_memory=100, max_cache_entries=5)

        self.assertEqual([media_iterator[i] for i in range(3)], [0, 1, 2])
        self.assertEqual(media_iterator[0], 0)

        self.assertEqual(source.num_iterations, 1)

    def test_evicts_items_when_cache_memory_is_exceeded(self):
        source = _CountingIterable(5)
        # Each item takes 10 bytes, so only 2 items fit in the cache
        media_iterator = self._make_iterator(source, max_cache_memory=25, max_cache_entries=5)

        self.assertEqual([media_iterator[i] for i in range(3)], [0, 1, 2])

        # Item 0 was evicted to free memory for item 2, so the source must be read again
        self.assertEqual(media_iterator[0], 0)
        self.assertEqual(source.num_iterations, 2)

        # Item 2 is still in the cache
        self.assertEqual(media_iterator[2], 2)
        self.assertEqual(source.num_iterations, 2)
