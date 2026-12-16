import copy
import json
import unittest
from xml.etree import ElementTree

from scripts import discovery as d, update
from test_contract import EXPECTED


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.data, _ = update.split_artifact(copy.deepcopy(EXPECTED))

    def test_scores_and_validation(self):
        sig = {"hf": dict(gain=5, scale=5, hours=24, window=24)}
        self.assertEqual(d.score(sig, 1)["score"], .831145)
        sig["hf"]["hours"] = 6
        self.assertEqual(d.score(sig, 1)["attention"], .5)
        result = d.build(self.data)
        self.assertEqual(result, d.build(self.data))
        d.validate(self.data, result)
        self.assertTrue(result["rows"])
        result["rows"][0]["score"] = float("nan")
        with self.assertRaises(ValueError):
            d.validate(self.data, result)
        with self.assertRaises(ValueError):
            d.build(self.data, {"generation":"stale"})

    def test_diversity_and_feed(self):
        rows = [dict(id=str(i), field=str(i//10), low=i>20, reason="test") for i in range(40)]
        papers = {r["id"]: {} for r in rows}
        out = d.diversify(rows, papers, "day")
        self.assertTrue(out[4]["low"])
        self.assertEqual(len({r["id"] for r in out}), 40)
        self.assertLessEqual(sum(r["field"]=="0" for r in out[:20]), 6)
        key = d.build(self.data)["rows"][0]["id"]
        self.data["papers"][key]["retracted"] = True
        result = d.build(self.data)
        self.assertNotIn(key, [r["id"] for r in result["rows"]])
        root = ElementTree.fromstring(d.rss(result["rows"], self.data["papers"], "quant"))
        self.assertEqual(root.tag, "rss")
        self.assertIn("quant", d.tracks({"subjects":["q-fin.ST"], "title":"Markets", "fields":[]}))
        self.assertNotIn("quant", d.tracks({"subjects":[], "title":"Quantum computing", "fields":[]}))

    def test_signed_override_and_budget(self):
        result = d.build(self.data)
        view = self.data["views"][result["window"]]
        key = view["rows"][0]["id"]
        view["rows"][0]["story_metrics"] = {"hn":{"gain":0,"hours":1}}
        view["rows"][0]["gains"]["hn"] = 9
        row = next(r for r in d.build(self.data)["rows"] if r["id"] == key)
        self.assertNotIn("hn", row["signals"])
        result["papers"][key] = self.data["papers"][key]
        reduced = json.loads(d.bounded(result, 1))
        self.assertNotIn(key, reduced["papers"])
        self.assertEqual(len(reduced["rows"]), reduced["total"] - 1)
