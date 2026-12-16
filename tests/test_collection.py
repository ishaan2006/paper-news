import copy
import json
import unittest
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from scripts import arxiv, sources, update
from scripts.paper_ids import paper_key
from scripts.validation import validate_state
from test_contract import A, B, CS, EXPECTED, F, NOW, fake_get, fake_post


class CollectionTests(unittest.TestCase):
    def test_direct_links_and_untrusted_hosts(self):
        for url in ("https://papers.ssrn.com/sol3/papers.cfm?abstract_id=1234&utm_source=x",
                    "https://ssrn.com/abstract=1234", "https://www.ssrn.com/abstract=1234#page=1"):
            self.assertEqual(paper_key(url), "doi:10.2139/ssrn.1234")
        for url in ("https://ssrn.com.evil.test/abstract=1234",
                    "https://papers.ssrn.com/sol3/papers.cfm?abstract_id=1&abstract_id=2",
                    "https://ssrn.com/abstract=12x", "https://ssrn.com/user/1234"):
            self.assertIsNone(paper_key(url))
        self.assertEqual(paper_key("https://nature.com/articles/s41586-024-12345-x.pdf"),
                         "doi:10.1038/s41586-024-12345-x")
        self.assertEqual(paper_key("https://journals.plos.org/plosone/article?id=10.1371/journal.pone.1"),
                         "doi:10.1371/journal.pone.1")

    def test_ssrn_paging_and_incomplete_page(self):
        def get(url):
            cursor = parse_qs(urlsplit(url).query)["cursor"][0]
            self.assertIn(cursor, ("*", "a+b"))
            row = {"DOI": "10.2139/ssrn." + ("1" if cursor == "*" else "2"),
                   "type": "posted-content", "subtype": "preprint", "title": ["Paper"],
                   "created": {"date-time": "2026-12-11T00:00:00Z"}}
            return 200, {}, json.dumps({"message": {"total-results": 2, "next-cursor": "a+b",
                                                    "items": [row]}}).encode()
        self.assertEqual(len(sources.fetch_ssrn_preprints(get, NOW)[1]), 2)
        with self.assertRaises(ValueError):
            sources.fetch_ssrn_preprints(lambda url: (200, {}, b'{"message":{"items":[],"total-results":2}}'), NOW)

    def test_bluesky_pages_and_card_text_deduplicate(self):
        def get(url):
            q = parse_qs(urlsplit(url).query)
            if q["q"] != ["domain:ssrn.com"]:
                return 200, {}, b'{"posts":[]}'
            link = "https://ssrn.com/abstract=1234"
            row = {"uri": "at://did:plc:abcdefghijklmnopqrstuvwx/app.bsky.feed.post/3aaaaaaaaaab2",
                   "indexedAt": NOW.isoformat(), "record": {"createdAt": NOW.isoformat(),
                   "text": link, "embed": {"external": {"uri": link}}},
                   "likeCount": 1, "repostCount": 2, "quoteCount": 3}
            if "cursor" in q:
                row["uri"] = row["uri"][:-1] + "3"
            return 200, {}, json.dumps({"posts": [row], "cursor": "same"}).encode()
        found = sources.fetch_bsky(get, NOW)
        self.assertEqual(len(found["doi:10.2139/ssrn.1234"]), 2)

        def denied(url):
            return (403, {}, b"") if "cursor=" in url else get(url)
        self.assertEqual(len(sources.fetch_bsky(denied, NOW)["doi:10.2139/ssrn.1234"]), 1)

    def test_expired_doi_retries_after_outage(self):
        key = "doi:10.2139/ssrn.1234"
        old = {"papers": {key: {"checked_at": update._stamp(NOW - timedelta(days=9))}}}
        with self.assertLogs(update.LOG, level="WARNING"):
            papers, missing, _ = update._resolve_dois(
                {key: 1}, {}, {}, old, NOW, lambda url: (503, {}, b""), {}, {})
        self.assertEqual(papers, old["papers"])
        self.assertFalse(missing)

    def test_rxiv_refresh_keeps_yesterday(self):
        yesterday = update._stamp(NOW - timedelta(days=1))[:10]
        prior = {"status": "ok", "checked_at": update._stamp(NOW), "dates": {A: yesterday}}
        old = {"views": {"new": {"feeds": {"biorxiv": prior}}}}
        today = {"items": {B: "new"}, "dates": {B: update._stamp(NOW)[:10]}}
        with patch.object(update.preprints, "fetch_rxiv", return_value=(today, {}, [])) as fetch:
            edition, *_ = update._rxiv_edition(old, "biorxiv", NOW, fake_get)
        fetch.assert_called_once_with(fake_get, "biorxiv", NOW, today_only=True)
        self.assertEqual(edition["items"], {A: "new", B: "new"})

    def test_missing_metadata_from_openalex(self):
        key = "doi:10.2139/ssrn.1234"
        papers = {key: {"subjects": [], "fields": []}}
        row = {"doi": key[4:], "primary_topic": {"field": {"display_name": "Econometrics"}},
               "abstract_inverted_index": {"test.": [1], "A": [0]}}
        def get(url):
            return 200, {}, json.dumps({"results": [row]}).encode()
        update._openalex_metrics(papers, get, None, set(), NOW)
        self.assertEqual(papers[key]["abstract"], "A test.")
        self.assertEqual(papers[key]["fields"], ["economics"])
        self.assertIsNone(sources._indexed_abstract({"bad": [1, 1]}))

    def test_legacy_arxiv_and_full_abstract_code_link(self):
        old = """<item><guid>oai:arXiv.org:dg-ga/9708009v2</guid>
        <arxiv:announce_type>replace</arxiv:announce_type></item>"""
        body = CS.replace("</channel>", old + "</channel>").replace(
            "</item>", "<description>One. Two. Code at https://github.com/lab/model.</description></item>")
        edition, papers = arxiv.parse_rss(body, "cs", NOW)
        self.assertIn(A, edition["items"])
        self.assertEqual(papers[A]["code"], "https://github.com/lab/model")
        self.assertIsNone(sources.abstract_code("https://github.com/a/b and https://github.com/c/d"))
        self.assertIsNone(sources.abstract_code("https://github.com.evil.test/a/b"))

    def test_retractions_and_citation_fallback(self):
        def get(url):
            if url.startswith(sources.OPENALEX_URL):
                return 200, {}, json.dumps({"results": [
                    {"doi": "10.48550/arXiv." + A, "cited_by_count": 0, "is_retracted": True},
                    {"doi": "10.48550/arXiv." + B, "cited_by_count": 10, "is_retracted": True}]}).encode()
            return fake_get(url)
        doc = update.build(now=NOW, previous=None, get=get, post=fake_post)
        self.assertEqual(doc["papers"][A]["openalex_citations"], 0)
        self.assertTrue(doc["papers"][A]["retracted"])
        self.assertNotIn(B, doc["papers"])
        for view in ("hot", "24h"):
            self.assertFalse({A, B} & {r["id"] for r in doc["views"][view]["rows"]})
        self.assertIn(A, {r["id"] for r in doc["views"]["new"]["rows"]})
        with patch.object(sources, "fetch_openalex_works", side_effect=OSError("offline")):
            papers = {A: {}, B: {}}
            update._openalex_metrics(papers, get, doc, {A}, NOW)
            self.assertEqual(papers[A], {"openalex_citations": 0, "retracted": True})
            self.assertTrue(papers[B]["retracted"])
        with patch.object(sources, "fetch_openalex_works", return_value={B: {"retracted": False}}):
            self.assertEqual(update._openalex_metrics(papers, get, doc, {B}, NOW), [A])
            self.assertFalse(papers[B]["retracted"])

    def test_malformed_social_ids_do_not_block_refresh(self):
        def contaminated(get, now):
            rows = original(get, now)
            rows["2613.12345"] = rows["doi:10.1234/test…"] = [None]
            return rows
        original = sources.fetch_hn
        with patch.object(sources, "fetch_hn", contaminated):
            doc = update.build(now=NOW, previous=None, get=fake_get, post=fake_post)
        self.assertEqual(doc["history"]["hn"], EXPECTED["history"]["hn"])

    def test_daily_history_survives_round_trip_and_provider_outage(self):
        old = copy.deepcopy(EXPECTED)
        later = NOW + timedelta(hours=1)
        stories = {"hn": {A: [{"id": "9001", "points": 47, "created": 0},
                              {"id": "9002", "points": 5, "created": 0}]},
                   "bsky": None, "lobsters": None}
        daily = update._daily_activity(old, stories, later)
        self.assertEqual(daily, {"2026-12-11": {"hn": {A: 5}}})
        old["history"]["daily"] = daily
        pub, state = update.split_artifact(old)
        self.assertEqual(update.rehydrate(pub, state)["history"]["daily"], daily)
        down = dict.fromkeys(stories)
        self.assertEqual(update._daily_activity(old, down, later + timedelta(days=360)), daily)
        self.assertEqual(update._daily_activity(old, down, later + timedelta(days=366)), {})
        state["history"]["daily"]["2026-12-11"]["hn"][A] = -1
        with self.assertRaises(ValueError):
            validate_state(state)

    def test_new_only_lookup_and_incomplete_s2_results(self):
        order = update._lookup_order([A, B, A, "3", "4", "5"], [{"id": A}, {"id": F}])
        self.assertEqual(order, [A, B, "3", "4", F, "5"])
        papers = {A: {}, B: {}}
        def post(url, payload):
            return 200, {}, json.dumps([None, {"externalIds": {"ArXiv": B}, "citationCount": 7}]).encode()
        update._semantic_scholar(papers, [A, B], EXPECTED, NOW + timedelta(days=1), post)
        self.assertEqual(papers[A]["s2"]["citations"], 12)
        self.assertEqual(papers[B]["s2"]["citations"], 7)
