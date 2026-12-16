import gzip
import hashlib
import json
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

from scripts import archive, update
from test_contract import A, NOW, fake_get, fake_post


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.capture = {"views": {}}
        doc = update.build(now=NOW, previous=None, get=fake_get, post=fake_post, candidates=self.capture)
        self.data, self.state = update.split_artifact(doc)
        self.index = archive.candidate_index(self.data, self.state, self.capture)
        for name, doc in (("data", self.data), ("state", self.state), ("candidates", self.index),
                          ("discover", {"generation": self.data["generation"]})):
            (self.root / (name + ".json")).write_text(json.dumps(doc))

    def test_verified_archive(self):
        manifest = archive.snapshot(self.root / "data.json", self.root)
        folder = next(self.root.rglob("manifest.json")).parent
        raw = (folder / "candidates.json.gz").read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), manifest["files"]["candidates.json.gz"]["sha256"])
        index = json.loads(gzip.decompress(raw))
        self.assertEqual(index["views"]["hot"]["as_of"], self.data["views"]["hot"]["as_of"])
        self.assertIn("cs", index["coverage"]["feeds"])
        (self.root / "graph.json").write_text('{"generation":"other"}')
        with self.assertRaisesRegex(ValueError, "mixed generation"):
            archive.snapshot(self.root / "data.json", self.root)

    def test_cache_retention(self):
        path = self.root / "candidates.json"
        self.data["papers"].pop(A)
        def restore():
            return archive.candidate_index(self.data, self.state, self.capture, path)["papers"]
        self.assertIn(A, restore())
        self.state["history"]["retracted"] = [A]
        self.assertNotIn(A, restore())
        self.state["history"]["retracted"] = []
        self.index["first_seen"][A] = update._stamp(NOW - timedelta(days=31))
        path.write_text(json.dumps(self.index))
        self.assertNotIn(A, restore())
        path.write_text("{")
        with self.assertLogs(level="WARNING"):
            self.assertNotIn(A, restore())

    def test_signed_observation(self):
        base = NOW - timedelta(hours=6)
        history = [{"at": update._stamp(base), "points": {"one": 10}}]
        posts = {A: [{"id": "one", "points": 8}, {"id": "two", "points": 5,
                      "created": NOW.timestamp() - 3600}]}
        metrics = {}
        self.assertEqual(update._story_gains(posts, history, base, "points", metrics=metrics, end=NOW), {A: 5})
        self.assertEqual(metrics[A], {"gain": 3, "hours": 1})
