import json
import unittest
from datetime import datetime, timedelta, timezone

from scripts.probe import CODE, COUNTERS, DAILY, HISTORY, RSS, run


UTC = timezone.utc
NOW = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)
IDS = ("2612.00001", "2612.00002")
RSS_BODY = b"""<rss version="2.0"><channel><title>test</title>
<pubDate>Sat, 12 Dec 2026 08:00:00 -0500</pubDate></channel></rss>"""
ATOM_BODY = b"""<feed xmlns="http://www.w3.org/2005/Atom">
<entry><id>http://arxiv.org/abs/2612.00001v1</id><title>Probe paper one</title>
<category term="cs.AI"/></entry>
<entry><id>http://arxiv.org/abs/2612.00002v1</id><title>Probe paper two</title>
<category term="cs.LG"/></entry></feed>"""


class ProbeTests(unittest.TestCase):
    def probe(self, *, stale=False, missing=None, code_failure=False):
        latest = NOW - timedelta(hours=4) if stale else NOW
        times = {
            "T": latest,
            "P": latest - timedelta(hours=1),
            "Bhot": latest - timedelta(hours=6),
            "Bday": latest - timedelta(hours=24),
        }
        shas = {time: f"{index:040x}" for index, time in enumerate(times.values(), 1)}
        by_sha = {sha: time for time, sha in shas.items()}
        snapshots = {
            times["T"]: {IDS[0]: 20, IDS[1]: 5},
            times["P"]: {IDS[0]: 19, IDS[1]: 4},
            times["Bhot"]: {IDS[0]: 10, IDS[1]: 3},
            times["Bday"]: {IDS[0]: 2, IDS[1]: 1},
        }
        commits = [
            {"id": sha, "date": time.isoformat().replace("+00:00", "Z"), "title": "Update data.json"}
            for time, sha in shas.items()
        ]

        def get(url):
            if url == HISTORY:
                return 200, {}, json.dumps(commits).encode()
            if url.startswith(COUNTERS.split("{sha}")[0]):
                sha = url.split("/resolve/")[1].split("/")[0]
                time = by_sha[sha]
                if missing == "T" and time == times["T"]:
                    return 404, {}, b"missing"
                rows = [{"arxiv_id": paper_id, "upvotes": count} for paper_id, count in snapshots[time].items()]
                return 200, {}, json.dumps(rows).encode()
            if url == RSS.format(source="cs") or url == RSS.format(source="stat.ML"):
                return 200, {}, RSS_BODY
            if url.startswith("https://export.arxiv.org/api/query?"):
                return 200, {}, ATOM_BODY
            if url == DAILY:
                return 200, {}, json.dumps([
                    {"paper": {"id": IDS[0], "upvotes": 22}},
                    {"id": IDS[1], "upvotes": 6},
                ]).encode()
            if url == CODE:
                if code_failure:
                    return 503, {}, b"unavailable"
                return 200, {}, json.dumps([{
                    "arxiv_id": IDS[0], "github": "https://github.com/example/project", "date": "2026-10-01"
                }]).encode()
            raise AssertionError(f"unexpected request: {url}")

        return run(now=NOW, get=get), times

    def test_lag_and_missing_snapshot_fail_probe(self):
        stale, stale_times = self.probe(stale=True)
        self.assertFalse(stale["ok"])
        self.assertTrue(any("selection missing T" in failure for failure in stale["failures"]))
        self.assertIsNone(stale["archive"]["selected"]["T"])

        missing, current_times = self.probe(missing="T")
        self.assertFalse(missing["ok"])
        self.assertIn("malformed", missing["archive"]["comparisons"]["P"]["reason"])
        self.assertFalse(missing["archive"]["observations"]["T"]["ok"])

        selected = missing["archive"]["selected"]
        self.assertEqual(selected["Bhot"], (current_times["T"] - timedelta(hours=6)).strftime("%Y-%m-%dT%H:%M:%SZ"))

    def test_optional_code_failure_is_warning(self):
        result, times = self.probe(code_failure=True)
        self.assertTrue(result["ok"])
        self.assertIn("optional code table unavailable", result["code"]["warning"])
        self.assertEqual(result["daily"]["comparisons"][0]["difference"], 2)
        self.assertEqual(result["archive"]["selected"]["Bhot"], (times["T"] - timedelta(hours=6)).strftime("%Y-%m-%dT%H:%M:%SZ"))
        self.assertEqual(result["archive"]["selected"]["Bday"], (times["T"] - timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%SZ"))
        self.assertTrue(result["arxiv"]["atom"]["verified_ids"])


if __name__ == "__main__":
    unittest.main()
