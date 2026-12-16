import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from scripts import cache, sources


class RefreshCacheTests(unittest.TestCase):
    def test_snapshot_reuse_and_repair(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, PN_CACHE_DIR=root):
            get = Mock(return_value=(200, {}, b'[{"arxiv_id":"2612.12345","upvotes":5}]'))
            for _ in range(2):
                self.assertEqual(sources.fetch_counts(get, "a"*40), {"2612.12345": 5})
            get.assert_called_once()
            next(Path(root).glob("*.gz")).write_bytes(b"broken")
            sources.fetch_counts(get, "a"*40)
            sources.fetch_counts(get, "b"*40)
            self.assertEqual(get.call_count, 3)
            with patch.object(cache, "LIMIT", 0):
                cache.prune(root)
            self.assertFalse(list(Path(root).iterdir()))

    def test_expired_or_invalid_entries(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, PN_CACHE_DIR=root):
            load = Mock(side_effect=[b"bad", b"1", b"2"])
            with self.assertRaises(ValueError):
                cache.read("test", 60, 20, load, json.loads)
            self.assertFalse(list(Path(root).iterdir()))
            self.assertEqual(cache.read("test", 60, 20, load, json.loads), 1)
            self.assertEqual(cache.read("test", 0, 20, load, json.loads), 2)
