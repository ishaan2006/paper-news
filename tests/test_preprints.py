import datetime as dt
import json
import unittest
from urllib.parse import unquote

from scripts.preprints import fetch_rxiv, lookup_rxiv

NOW = dt.datetime(2026, 12, 14, 8, tzinfo=dt.timezone.utc)  # Sunday


def record(doi, date, version=1, *, server="biorxiv", kind=None, published=None):
    row = {"doi": doi, "title": f"  Paper\n  {doi} ", "authors": "Ada   Reed",
           "category": "Neuroscience", "date": date, "version": str(version),
           "type": kind or ("new" if version == 1 else "replace"), "server": server}
    if published:
        row["published"] = published
    return row


def response(rows, count=None, cursor=None):
    count = len(rows) if count is None else count
    message = {"status": "ok", "count": count}
    if cursor is not None:
        message["cursor"] = cursor
    return json.dumps({"messages": [message], "collection": rows}).encode()


class PreprintTests(unittest.TestCase):
    def test_two_pages_keep_late_date_and_highest_version_with_evidence(self):
        first_page = [record(f"10.1101/2026.12.13.{i:06d}", "2026-12-13") for i in range(30)]
        late = record("10.1101/2026.12.10.999999", "2026-12-13", published="10.5555/JOURNAL.1")
        revised = record("10.1101/2026.12.13.000000", "2026-12-14", version=2)
        calls = []

        def get(url):
            calls.append(url)
            cursor = int(url.rsplit("/", 1)[1])
            return 200, {}, response(first_page if cursor == 0 else [late, revised], 32, cursor)

        edition, papers, evidence = fetch_rxiv(get, "biorxiv", NOW)
        self.assertEqual(len(calls), 2)
        self.assertIn("/2026-12-13/2026-12-14/30", calls[1])
        key = "doi:10.1101/2026.12.13.000000"
        self.assertEqual(edition["status"], "ok")
        self.assertEqual(edition["date"], "2026-12-13")
        self.assertEqual(edition["dates"]["doi:10.1101/2026.12.10.999999"], "2026-12-13")
        self.assertEqual(edition["dates"][key], "2026-12-13")
        self.assertEqual(papers[key]["version"], 2)
        self.assertEqual(papers[key]["submitted_at"], "2026-12-13")
        self.assertEqual(papers[key]["title"], f"Paper 10.1101/2026.12.13.000000")
        self.assertEqual(papers[key]["fields"], ["biology"])
        self.assertEqual(papers[key]["source"], "biorxiv")
        self.assertEqual(evidence, [("doi:10.1101/2026.12.10.999999", "doi:10.5555/journal.1")])

    def test_revision_only_date_is_quiet_and_weekend_is_included(self):
        rows = [record("10.1101/2026.12.14.000001", "2026-12-14", version=2, server="medrxiv")]
        seen = []

        def get(url):
            seen.append(url)
            return 200, {}, response(rows)

        edition, papers, _evidence = fetch_rxiv(get, "medrxiv", NOW)
        self.assertIn("/details/medrxiv/2026-12-13/2026-12-14/0", seen[0])
        self.assertEqual(edition, {"status": "quiet", "date": None, "items": {}, "dates": {}})
        self.assertEqual(papers["doi:10.1101/2026.12.14.000001"]["version"], 2)

    def test_quiet_server(self):
        edition, papers, evidence = fetch_rxiv(lambda _url: (200, {}, response([])), "biorxiv", NOW)
        self.assertEqual(edition["status"], "quiet")
        self.assertEqual(papers, {})
        self.assertEqual(evidence, [])

    def test_rejects_malformed_wrong_server_and_incomplete_pages(self):
        bad_pages = [
            b"not json",
            response([record("10.1101/2026.12.13.1", "2026-12-13", server="medrxiv")]),
            response([record("10.1101/2026.12.13.1", "2026-12-12")]),
        ]
        for body in bad_pages:
            with self.subTest(body=body[:20]), self.assertRaises((ValueError, UnicodeError)):
                fetch_rxiv(lambda _url, body=body: (200, {}, body), "biorxiv", NOW)

        thirty = [record(f"10.1101/2026.12.13.{i:06d}", "2026-12-13") for i in range(30)]
        with self.assertRaisesRegex(ValueError, "total count changed"):
            fetch_rxiv(lambda url: (200, {}, response(thirty if url.endswith("/0") else [],
                                                     31 if url.endswith("/0") else 32,
                                                     0 if url.endswith("/0") else 30)), "biorxiv", NOW)

    def test_repeated_page_and_twenty_page_cap(self):
        rows = [record(f"10.1101/2026.12.13.{i:06d}", "2026-12-13") for i in range(30)]
        with self.assertRaisesRegex(ValueError, "repeated rxiv page"):
            fetch_rxiv(lambda _url: (200, {}, response(rows, 60)), "biorxiv", NOW)
        calls = []

        def unique_pages(url):
            calls.append(url)
            cursor = int(url.rsplit("/", 1)[1])
            page = [record(f"10.1101/2026.12.13.{cursor + i:06d}", "2026-12-13") for i in range(30)]
            return 200, {}, response(page, 601, cursor)

        calls.clear()
        with self.assertRaisesRegex(ValueError, "page limit"):
            fetch_rxiv(unique_pages, "biorxiv", NOW)
        self.assertEqual(len(calls), 20)

    def test_lookup_uses_known_server_and_validates_published_doi(self):
        row = record("10.1101/2026.12.13.000001", "2026-12-13", server="medrxiv", published="not a DOI")
        urls = []

        def get(url):
            urls.append(url)
            return 200, {}, response([row])

        metadata, evidence = lookup_rxiv(get, "medrxiv", "doi:10.1101/2026.12.13.000001", NOW)
        self.assertEqual(unquote(urls[0].split("/details/medrxiv/")[1]), "10.1101/2026.12.13.000001/na")
        self.assertEqual(metadata["source"], "medrxiv")
        self.assertEqual(metadata["pdf"], metadata["page"] + ".full.pdf")
        self.assertEqual(evidence, [])

    def test_real_category_slugs_map_to_broad_fields(self):
        from scripts.paper_ids import paper_fields
        self.assertEqual(paper_fields(["biorxiv:Neuroscience"]), ["biology"])
        self.assertEqual(paper_fields(["medrxiv:Infectious Diseases"]), ["medicine"])

    def test_live_style_rxiv_responses_and_no_posts_found(self):
        page1 = [record(f"10.1101/2026.12.13.{i:06d}", "2026-12-13", server="bioRxiv", kind="new results")
                 for i in range(30)]
        page2 = [
            record("10.1101/2026.12.13.000000", "2026-12-14", version=2, server="bioRxiv", kind="PUBLISHAHEADOFPRINT"),
            record("10.1101/2026.12.14.000031", "2026-12-14", server="bioRxiv", kind="new results"),
        ]
        calls = []

        def get(url):
            calls.append(url)
            cursor = int(url.rsplit("/", 1)[1])
            rows = page1 if cursor == 0 else page2
            message = {"status": "ok", "total": "32", "count": len(rows)}
            if cursor > 0:
                message["cursor"] = str(cursor)
            return 200, {}, json.dumps({"messages": [message], "collection": rows}).encode()

        edition, papers, evidence = fetch_rxiv(get, "biorxiv", NOW)
        self.assertEqual(len(calls), 2)
        self.assertEqual(edition["status"], "ok")
        self.assertEqual(len(papers), 31)
        self.assertEqual(papers["doi:10.1101/2026.12.13.000000"]["version"], 2)
        self.assertEqual(papers["doi:10.1101/2026.12.13.000000"]["submitted_at"], "2026-12-13")
        self.assertEqual(papers["doi:10.1101/2026.12.14.000031"]["source"], "biorxiv")
        self.assertEqual(evidence, [])

        empty_payload = json.dumps({"messages": [{"status": "no posts found"}], "collection": []}).encode()
        quiet_edition, quiet_papers, quiet_evidence = fetch_rxiv(lambda _url: (200, {}, empty_payload), "biorxiv", NOW)
        self.assertEqual(quiet_edition, {"status": "quiet", "date": None, "items": {}, "dates": {}})
        self.assertEqual(quiet_papers, {})
        self.assertEqual(quiet_evidence, [])

    def test_extracts_abstract_when_present_and_omits_when_empty(self):
        with_abs = record("10.1101/2026.12.13.000010", "2026-12-13")
        with_abs["abstract"] = "<jats:p>Dr. Smith studied Eq. 1. Second sentence. Third.</jats:p>"
        empty_abs = record("10.1101/2026.12.13.000011", "2026-12-13")
        empty_abs["abstract"] = "   "
        no_abs = record("10.1101/2026.12.13.000012", "2026-12-13")

        _ed, papers, _ev = fetch_rxiv(lambda _url: (200, {}, response([with_abs, empty_abs, no_abs])), "biorxiv", NOW)
        self.assertEqual(papers["doi:10.1101/2026.12.13.000010"]["abstract"],
                         "Dr. Smith studied Eq. 1. Second sentence.")
        self.assertNotIn("abstract", papers["doi:10.1101/2026.12.13.000011"])
        self.assertNotIn("abstract", papers["doi:10.1101/2026.12.13.000012"])

        meta, _ = lookup_rxiv(lambda _url: (200, {}, response([with_abs])),
                              "biorxiv", "doi:10.1101/2026.12.13.000010", NOW)
        self.assertEqual(meta["abstract"], "Dr. Smith studied Eq. 1. Second sentence.")


if __name__ == "__main__":
    unittest.main()
