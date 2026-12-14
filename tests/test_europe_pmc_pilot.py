import json
import unittest
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit

from scripts.europe_pmc_pilot import PAGE_SIZE, coverage, fetch_day, fetch_epmc_feed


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


    def test_feed_maps_research_square_and_preprints_org_allowlist(self):
        now = datetime(2026, 12, 13, 12, tzinfo=timezone.utc)

        def get(url):
            params = parse_qs(urlsplit(url).query)
            self.assertIn("SRC:PPR AND FIRST_PDATE:[2026-12-11 TO 2026-12-13]", params["query"][0])
            self.assertIn('PUBLISHER:"Research Square"', params["query"][0])
            return page([
                {"id": "PPR1", "source": "PPR", "doi": "10.21203/rs.3.rs-1/v1",
                 "title": "Research Square preprint", "firstPublicationDate": "2026-12-13",
                 "abstractText": "<title>Abstract</title> <p>We study e.g. cells. Second sentence. Third.</p>",
                 "bookOrReportDetails": {"publisher": "Research Square"},
                 "authorString": "Ada Lovelace, Sam Xu.",
                 "fullTextUrlList": {"fullTextUrl": [
                     {"documentStyle": "pdf", "url": "https://example.org/paper.pdf"},
                     {"documentStyle": "html", "url": "https://example.org/paper"},
                 ]},
                 "keywordList": {"keyword": [" psychology ", "cognitive"]},
                 "meshHeadingList": {"meshHeading": [{"descriptorName": "Neuroscience"}]}},
                {"id": "PPR2", "source": "PPR", "doi": "10.20944/preprints202612.0001.v1",
                 "title": "Preprints.org study", "firstPublicationDate": "2026-12-12",
                 "bookOrReportDetails": {"publisher": "Preprints.org"}},
                {"id": "PPR3", "source": "PPR", "doi": "10.1000/other",
                 "title": "Other server", "firstPublicationDate": "2026-12-13",
                 "bookOrReportDetails": {"publisher": "bioRxiv"}},
            ], 3, None)

        complete, items, dates, metadata = fetch_epmc_feed(get, "2026-12-13", now)
        self.assertTrue(complete)
        rs = "doi:10.21203/rs.3.rs-1/v1"
        ppr = "doi:10.20944/preprints202612.0001.v1"
        self.assertEqual(set(items), {rs, ppr})
        self.assertEqual(dates[rs], "2026-12-13")
        self.assertEqual(metadata[rs]["authors"], "Ada Lovelace, Sam Xu")
        self.assertEqual(metadata[rs]["subjects"],
                         ["europepmc:Neuroscience", "europepmc:cognitive", "europepmc:psychology"])
        self.assertEqual(metadata[rs]["fields"], ["biology", "medicine"])
        self.assertEqual(metadata[rs]["venue"], "Research Square")
        self.assertEqual(metadata[rs]["page"], "https://example.org/paper")
        self.assertEqual(metadata[rs]["pdf"], "https://example.org/paper.pdf")
        self.assertEqual(metadata[rs]["submitted_at"], "2026-12-13T00:00:00Z")
        self.assertEqual(metadata[rs]["abstract"], "We study e.g. cells. Second sentence.")
        self.assertEqual(metadata[ppr]["venue"], "Preprints.org")
        self.assertNotIn("abstract", metadata[ppr])

        self.assertEqual(fetch_epmc_feed(lambda _url: (503, {}, b""), "2026-12-13", now),
                         (False, {}, {}, {}))

        def capped(url):
            params = parse_qs(urlsplit(url).query)
            rows = [{"id": "PPR1", "source": "PPR", "doi": "10.1000/one",
                     "title": "One", "firstPublicationDate": "2026-12-13",
                     "bookOrReportDetails": {"publisher": "Research Square"}},
                    {"id": "PPR2", "source": "PPR", "doi": "10.1000/two",
                     "title": "Two", "firstPublicationDate": "2026-12-13",
                     "bookOrReportDetails": {"publisher": "Research Square"}}]
            return page(rows, 2, "next")

        complete, items, _dates, _metadata = fetch_epmc_feed(capped, "2026-12-13", now, max_items=1)
        self.assertTrue(complete)
        self.assertEqual(len(items), 1)

    def test_feed_lookback_days_and_five_page_default(self):
        now = datetime(2026, 12, 13, 12, tzinfo=timezone.utc)
        seen_queries = []

        def single_day_get(url):
            seen_queries.append(parse_qs(urlsplit(url).query)["query"][0])
            return page([], 0, None)

        complete, items, dates, metadata = fetch_epmc_feed(single_day_get, "2026-12-13", now, lookback_days=0)
        self.assertTrue(complete)
        self.assertEqual((items, dates, metadata), ({}, {}, {}))
        self.assertIn("SRC:PPR AND FIRST_PDATE:2026-12-13 ", seen_queries[0])

        seen_queries.clear()
        fetch_epmc_feed(single_day_get, "2026-12-13", now, lookback_days=3)
        self.assertIn("SRC:PPR AND FIRST_PDATE:[2026-12-10 TO 2026-12-13]", seen_queries[0])

        with self.assertRaises(ValueError):
            fetch_epmc_feed(single_day_get, "2026-12-13", now, lookback_days=-1)

        def five_pages(url):
            params = parse_qs(urlsplit(url).query)
            cursor = params["cursorMark"][0]
            page_idx = 0 if cursor == "*" else int(cursor.removeprefix("p"))
            rows = [{
                "id": f"PPR{page_idx}", "source": "PPR",
                "doi": f"10.21203/rs.3.rs-{page_idx}/v1",
                "title": f"Paper {page_idx}", "firstPublicationDate": "2026-12-12",
                "abstractText": "   " if page_idx == 0 else "Valid abstract.",
                "bookOrReportDetails": {"publisher": "Research Square"},
            }]
            next_cursor = None if page_idx == 4 else f"p{page_idx + 1}"
            return page(rows, 5, next_cursor)

        complete, items, _dates, metadata = fetch_epmc_feed(five_pages, "2026-12-13", now)
        self.assertTrue(complete)
        self.assertEqual(len(items), 5)
        self.assertNotIn("abstract", metadata["doi:10.21203/rs.3.rs-0/v1"])
        self.assertEqual(metadata["doi:10.21203/rs.3.rs-4/v1"]["abstract"], "Valid abstract.")


if __name__ == "__main__":
    unittest.main()
