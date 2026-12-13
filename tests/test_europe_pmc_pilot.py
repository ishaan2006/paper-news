import json
import unittest
from urllib.parse import parse_qs, urlsplit

from scripts.europe_pmc_pilot import PAGE_SIZE, coverage, fetch_day


def row(id, server="Research Square", doi=None, indexed="2026-12-13", posted="2026-12-12"):
    return {"id": id, "source": "PPR", "doi": doi,
            "firstPublicationDate": posted, "firstIndexDate": indexed,
            "bookOrReportDetails": {"publisher": server}}


def page(rows, total, next_cursor):
    return 200, {}, json.dumps({"hitCount": total, "nextCursorMark": next_cursor,
                                "resultList": {"result": rows}}).encode()


class EuropePmcPilotTests(unittest.TestCase):
    def test_small_cursor_pages_allowlist_and_metrics(self):
        calls = []

        def get(url):
            params = parse_qs(urlsplit(url).query)
            calls.append(params)
            self.assertEqual(params["pageSize"], [str(PAGE_SIZE)])
            self.assertIn("SRC:PPR AND FIRST_PDATE:2026-12-12", params["query"])
            if params["cursorMark"] == ["*"]:
                return page([row("1", doi="10.1000/X"), row("2", server="bioRxiv")], 3, "p2")
            return page([row("3", doi="10.1000/x", indexed="2026-12-14")], 3, "p2")

        # Final page returns the same opaque cursor, as Europe PMC does when traversal ends.
        result = fetch_day(get, "2026-12-12")
        self.assertTrue(result["complete"])
        self.assertEqual(result["hit_count"], 3)
        self.assertEqual([paper["id"] for paper in result["papers"]], ["1", "3"])
        self.assertEqual(len(calls), 2)
        metrics = coverage(result)
        self.assertEqual(metrics["allowlist_coverage"], 2 / 3)
        self.assertEqual(metrics["doi_coverage"], 1)
        self.assertEqual(metrics["duplicate_doi_rate"], 0.5)
        self.assertEqual(metrics["lag_days"], [1, 2])

    def test_incomplete_or_repeated_cursor_carries_only_complete_prior(self):
        previous = {"date": "2026-12-12", "complete": True, "hit_count": 1,
                    "papers": [row("old", doi="10.1000/old")]}
        calls = 0

        def repeated(url):
            nonlocal calls
            calls += 1
            return page([row("partial")], 2, "*")

        self.assertEqual(fetch_day(repeated, "2026-12-12", previous), previous)
        self.assertEqual(calls, 1)
        incomplete = fetch_day(repeated, "2026-12-12")
        self.assertFalse(incomplete["complete"])
        self.assertEqual(incomplete["papers"], [])

    def test_failed_request_does_not_mark_new_day_complete(self):
        result = fetch_day(lambda _url: (503, {}, b"untrusted"), "2026-12-12")
        self.assertFalse(result["complete"])
        with self.assertRaises(ValueError):
            fetch_day(lambda _url: None, "2026-02-30")

    def test_empty_terminal_page_without_cursor_completes_only_after_count(self):
        calls = 0

        def get(_url):
            nonlocal calls
            calls += 1
            if calls == 1:
                return page([row("1", doi="10.1000/one")], 1, "last")
            body = json.dumps({"hitCount": 1, "resultList": {"result": []}}).encode()
            return 200, {}, body

        result = fetch_day(get, "2026-12-12")
        self.assertTrue(result["complete"])
        self.assertEqual(result["hit_count"], 1)
        self.assertEqual(len(result["papers"]), 1)


if __name__ == "__main__":
    unittest.main()
