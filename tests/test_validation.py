"""Focused schema, invariant, and non-mutation checks for the public artifact."""
import copy
import json
import unittest
from pathlib import Path

from scripts.validation import validate


FIXTURE = json.loads(Path(__file__).with_name("expected.json").read_text(encoding="utf-8"))


class ValidationTests(unittest.TestCase):
    def test_fixture_and_input_are_unchanged(self):
        doc = copy.deepcopy(FIXTURE)
        before = copy.deepcopy(doc)
        self.assertIsNone(validate(doc))
        self.assertEqual(doc, before)

    def test_u08_rejections(self):
        mutations = []

        doc = copy.deepcopy(FIXTURE)
        doc["schema"] = 1
        mutations.append(("unknown schema", doc))

        doc = copy.deepcopy(FIXTURE)
        doc["papers"]["2612.00007"] = copy.deepcopy(doc["papers"]["2612.00001"])
        mutations.append(("orphan record", doc))

        doc = copy.deepcopy(FIXTURE)
        doc["views"]["hot"]["rows"][0], doc["views"]["hot"]["rows"][1] = (
            doc["views"]["hot"]["rows"][1], doc["views"]["hot"]["rows"][0])
        mutations.append(("unsorted view", doc))

        doc = copy.deepcopy(FIXTURE)
        doc["generated_at"] = "2026-12-11T16:00:00Z"
        mutations.append(("future timestamp", doc))

        doc = copy.deepcopy(FIXTURE)
        doc["papers"]["2612.00001"]["code"] = "https://github.com.evil/example/index"
        mutations.append(("malicious code URL", doc))

        for label, mutated in mutations:
            with self.subTest(label=label), self.assertRaises(ValueError):
                validate(mutated)

    def test_rejects_bad_status_gain_subject_and_references(self):
        mutations = []
        doc = copy.deepcopy(FIXTURE)
        doc["views"]["hot"]["status"] = "ok"
        doc["views"]["hot"]["missing"] = 1
        mutations.append(doc)

        doc = copy.deepcopy(FIXTURE)
        doc["views"]["hot"]["rows"][0]["hf"]["total"] = doc["views"]["hot"]["rows"][0]["hf"]["before"]
        mutations.append(doc)

        doc = copy.deepcopy(FIXTURE)
        doc["views"]["hot"]["rows"][0]["score"] += 0.5  # score must be recomputable
        mutations.append(doc)

        doc = copy.deepcopy(FIXTURE)
        doc["views"]["hot"]["rows"].reverse()  # order must follow score
        mutations.append(doc)

        doc = copy.deepcopy(FIXTURE)
        doc["weights"]["hn"] = 5.0  # published weights must be the real ones
        mutations.append(doc)

        doc = copy.deepcopy(FIXTURE)
        doc["papers"]["2612.00001"]["subjects"] = ["I.2.6"]  # ACM class, not an arXiv category
        mutations.append(doc)

        doc = copy.deepcopy(FIXTURE)
        doc["views"]["new"]["feeds"]["cs"]["items"]["2612.00001"] = "replace"
        mutations.append(doc)

        for bad in ({"id": "javascript:1", "points": 1, "comments": 0},
                    {"id": "9001", "points": -1, "comments": 0},
                    {"id": "9001", "points": 1}):
            doc = copy.deepcopy(FIXTURE)
            doc["papers"]["2612.00001"]["hn"] = bad
            mutations.append(doc)

        for field, bad in (("bsky", {"post": "javascript:alert(1)/3aaaaaaaaaac2", "engagement": 1}),
                           ("bsky", {"post": "did:plc:" + "a" * 24 + "/3aaaaaaaaaac2", "engagement": -1}),
                           ("openreview", {"checked": "2026-12-11", "forum": "x/../y", "venue": "ICLR"}),
                           ("openreview", {"checked": "2026-12-11", "forum": "abc", "venue": None})):
            doc = copy.deepcopy(FIXTURE)
            doc["papers"]["2612.00001"][field] = bad
            mutations.append(doc)

        for mutated in mutations:
            with self.assertRaises(ValueError):
                validate(mutated)

    def test_rejects_duplicate_ids_and_noncanonical_timestamps(self):
        doc = copy.deepcopy(FIXTURE)
        doc["views"]["hot"]["rows"][1]["id"] = doc["views"]["hot"]["rows"][0]["id"]
        with self.assertRaises(ValueError):
            validate(doc)

        doc = copy.deepcopy(FIXTURE)
        doc["generated_at"] = "2026-12-11T16:17:00+00:00"
        with self.assertRaises(ValueError):
            validate(doc)


if __name__ == "__main__":
    unittest.main()
