import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from scripts import sources


class Sources(unittest.TestCase):
    def setUp(self):
        sources.configure("live")

    def test_retries_timeouts_and_retry_after(self):
        seen, waits = [], []
        def request(url, limit, timeout):
            seen.append((url, timeout))
            return [(503, {"retry-after": "4"}, b""), (200, {}, b"ok")][len(seen)-1]
        with patch.object(sources, "_read_request", request), patch.object(sources.time, "sleep", waits.append):
            self.assertEqual(sources.get("https://huggingface.co/a"), (200, {}, b"ok"))
        self.assertEqual([n[1] for n in seen], [30, 30])
        self.assertEqual(waits, [4.0])

    def test_transport_exhaustion_and_arxiv_spacing(self):
        waits = []
        with patch.object(sources.time, "sleep", waits.append), \
             patch.object(sources, "_read_request", side_effect=TimeoutError):
            self.assertEqual(sources.get("https://huggingface.co/api"), (0, {}, b""))
        self.assertEqual(waits, [2, 8])

    def test_commits_pagination_cutoff_and_constraints(self):
        base = datetime(2026, 12, 10, tzinfo=timezone.utc)
        sha1, sha2 = "a" * 40, "b" * 40
        pages = [
            (200, {"link": '< ?cursor=next>; rel="next"'}, json.dumps([
                {"id": sha1, "date": "2026-12-11T00:00:00-07:00", "title": "data.json"},
                {"id": sha2, "date": "2026-12-13T00:00:00Z", "title": "data.json"},
            ]).encode()),
            (200, {}, json.dumps([{"id": sha2, "date": "2026-12-10T00:00:00Z", "title": "data.json"}]).encode()),
        ]
        urls = []
        def get(url): urls.append(url); return pages.pop(0)
        rows = sources.commits(get, base + timedelta(days=2), base)
        self.assertEqual(rows, [(datetime(2026, 12, 11, 7, tzinfo=timezone.utc), sha1), (base, sha2)])
        self.assertEqual(len(urls), 2)
        def bad(url): return 200, {"link": '<https://evil.test/commits?x>; rel="next"'}, b"[]"
        with self.assertRaises(ValueError): sources.commits(bad, base, base-timedelta(days=1))

    def test_counter_normalization_and_duplicates(self):
        body = json.dumps([
            {"arxiv_id": "arXiv:2612.00001v2", "upvotes": 3},
            {"arxiv_id": "https://arxiv.org/abs/2612.00001", "upvotes": 3},
        ]).encode()
        self.assertEqual(sources.counters(body), {"2612.00001": 3})
        with self.assertRaises(ValueError):
            sources.counters(json.dumps([{"arxiv_id": "2612.00001", "upvotes": 3}, {"arxiv_id": "2612.00001", "upvotes": 4}]).encode())

    def test_code_url_allowlist(self):
        for value in ("https://github.com/owner/repo", "https://github.com/owner/repo/"):
            self.assertEqual(sources.safe_code(value), value.rstrip("/"))
        for value in (
            "http://github.com/a/b", "https://github.com.evil/a/b", "https://user@github.com/a/b",
            "https://github.com:443/a/b", "https://github.com/a/b?q=x", "https://github.com/a/b#x",
            "https://github.com/a/%2e%2e", "https://github.com/a%2fb/c", "https://github.com/a/../b",
        ):
            self.assertIsNone(sources.safe_code(value), value)

    def test_code_and_daily_providers(self):
        def get(url):
            if "daily_papers" in url:
                return 200, {}, json.dumps([{"paper": {"id": "2612.00001v1", "upvotes": 0}}]).encode()
            return 200, {}, json.dumps([{"arxiv_id": "2612.00001", "github": "https://github.com/a/b/"}]).encode()
        self.assertEqual(sources.fetch_codes(get), {"2612.00001": "https://github.com/a/b"})
        self.assertEqual(sources.daily(get, "2026-12-11"), {"2612.00001": 0})

    def test_strict_json(self):
        for body in (b'{"x":1,"x":2}', b'{"n":NaN}', b'\xff'):
            with self.assertRaises(ValueError): sources._json(body)



class OptionalSourceTests(unittest.TestCase):
    def test_attention_sources_domain_queries_dedup_and_server_hint(self):
        now = datetime(2026, 12, 13, tzinfo=timezone.utc)
        hit = {"objectID": "123", "url": "https://www.biorxiv.org/content/10.1101/2026.01.01.123456v1.full",
               "points": 4, "num_comments": 2, "created_at_i": int(now.timestamp())}
        urls = []
        def get(url):
            urls.append(url)
            return 200, {}, json.dumps({"hits": [hit] if any("query=" + d in url for d in ("biorxiv.org", "doi.org")) else []}).encode()
        rows = sources.fetch_hn(get, now)
        self.assertEqual(len(urls), len(sources._ATTENTION_DOMAINS))
        self.assertEqual(rows["doi:10.1101/2026.01.01.123456"][0]["server"], "biorxiv")
        self.assertEqual(len(rows["doi:10.1101/2026.01.01.123456"]), 1)

    def test_attention_source_outages_and_all_failed(self):
        now = datetime.now(timezone.utc)
        calls = 0
        def get(url):
            nonlocal calls
            calls += 1
            if "query=arxiv.org" in url: return 200, {}, b'{"hits":[]}'
            return 503, {}, b""
        self.assertEqual(sources.fetch_hn(get, now), {})
        self.assertEqual(calls, len(sources._ATTENTION_DOMAINS))
        with self.assertRaises(OSError): sources.fetch_hn(lambda _url: (503, {}, b""), now)

    def test_bsky_uses_record_creation_time_and_deduplicates_searches(self):
        now = datetime(2026, 12, 13, tzinfo=timezone.utc)
        post = {"uri": "at://did:plc:abcdefghijklmnopqrstuvwx/app.bsky.feed.post/3aaaaaaaaaab2",
                "indexedAt": "2026-12-13T00:00:00Z", "record": {"createdAt": "2026-12-12T23:00:00Z",
                "facets": [{"features": [{"uri": "https://medrxiv.org/content/10.1101/2026.01.01.123456v1"}]}]},
                "likeCount": 1, "repostCount": 2, "quoteCount": 3}
        def get(url):
            if "q=domain%3Abiorxiv.org" in url and "sort=top" in url: return 503, {}, b""
            return 200, {}, json.dumps({"posts": [post]}).encode()
        rows = sources.fetch_bsky(get, now)
        found = rows["doi:10.1101/2026.01.01.123456"]
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["created"], int(datetime(2026, 12, 12, 23, tzinfo=timezone.utc).timestamp()))
        self.assertEqual(found[0]["server"], "medrxiv")

    def test_crossref_verifies_article_and_explicit_relation_only(self):
        now = datetime(2026, 12, 13, tzinfo=timezone.utc)
        record = {"DOI": "10.1234/JOURNAL", "type": "journal-article", "title": ["A study"],
                  "author": [{"given": "Ada", "family": "Lovelace"}], "subject": ["biology"],
                  "container-title": ["Journal"], "published-online": {"date-parts": [[2026, 12, 1]]},
                  "relation": {"has-preprint": [{"id-type": "doi", "id": "10.1101/2026.01.01.123456"}]}}
        def get(url):
            self.assertIn("10.1234%2Fjournal", url)
            return 200, {}, json.dumps({"message": record}).encode()
        metadata, evidence = sources.fetch_crossref(get, "doi:10.1234/journal", now)
        self.assertEqual(metadata["source"], "crossref")
        self.assertEqual(metadata["publication"], "2026-12-01")
        record["published-online"]["date-parts"] = [[2026]]
        self.assertNotIn("publication", sources.fetch_crossref(get, "doi:10.1234/journal", now)[0])
        self.assertEqual(metadata["page"], "https://doi.org/10.1234/journal")
        self.assertNotIn("abstract", metadata)
        self.assertEqual(evidence, [("doi:10.1101/2026.01.01.123456", "doi:10.1234/journal")])
        record["abstract"] = "<jats:title>Abstract</jats:title><jats:p>First sentence!  Second sentence? Third.</jats:p>"
        meta_abs, _ = sources.fetch_crossref(get, "doi:10.1234/journal", now)
        self.assertEqual(meta_abs["abstract"], "First sentence! Second sentence?")
        record["type"] = "news-article"
        self.assertEqual(sources.fetch_crossref(get, "doi:10.1234/journal", now), (None, []))

    def test_s2_mixed_ids_append_only_verified_pairs(self):
        payloads, evidence = [], []
        rows = [{"externalIds": {"ArXiv": "2401.12345", "DOI": "10.1234/journal"},
                 "url": None, "citationCount": 1},
                {"externalIds": {"DOI": "10.1234/journal"}, "url": None, "citationCount": 2}]
        def post(url, payload):
            payloads.append(payload)
            return 200, {}, json.dumps(rows).encode()
        result = sources.fetch_s2(post, ["2401.12345", "doi:10.1234/journal"], evidence=evidence)
        self.assertEqual(payloads[0]["ids"], ["ARXIV:2401.12345", "DOI:10.1234/journal"])
        self.assertEqual(result["2401.12345"]["citations"], 1)
        self.assertEqual(evidence, [("2401.12345", "doi:10.1234/journal")])

    def test_openreview_is_not_retried_but_other_hosts_are(self):
        from unittest.mock import patch
        from scripts import sources
        calls = []
        def fake(url, limit, timeout):
            calls.append(url)
            return 429, {"retry-after": "60"}, b""
        with patch.object(sources, "_read_request", fake), patch.object(sources.time, "sleep", lambda _s: None):
            sources.configure("live")
            self.assertEqual(sources.get("https://api2.openreview.net/notes/search?term=x")[0], 429)
            self.assertEqual(len(calls), 1)
            calls.clear()
            self.assertEqual(sources.get("https://api.biorxiv.org/details/biorxiv/10.1101/2026.01.01.123456/na")[0], 429)
            self.assertEqual(len(calls), 1)
            calls.clear()
            self.assertEqual(sources.get("https://api.biorxiv.org/details/biorxiv/2026-12-12/2026-12-13/0")[0], 429)
            self.assertEqual(len(calls), 3)
            calls.clear()
            sources.get("https://hn.algolia.com/api/v1/search_by_date?x=1")
            self.assertEqual(len(calls), 3)

    def test_s2_key_is_sent_only_when_set_and_keyless_retries_more(self):
        from unittest.mock import patch
        from scripts import sources
        seen = []
        def fake(url, limit, timeout, data=None, extra=None):
            seen.append(dict(extra or {}))
            return 429, {}, b""
        with patch.object(sources, "_read_request", fake), patch.object(sources.time, "sleep", lambda _s: None):
            with patch.dict("os.environ", {"S2_API_KEY": ""}):
                sources.post(sources.S2_BATCH_URL, {"ids": ["ARXIV:2612.00001"]})
            self.assertEqual(len(seen), 6)
            self.assertNotIn("x-api-key", seen[0])
            seen.clear()
            with patch.dict("os.environ", {"S2_API_KEY": "test-key"}):
                sources.post(sources.S2_BATCH_URL, {"ids": ["ARXIV:2612.00001"]})
            self.assertEqual(len(seen), 3)
            self.assertEqual(seen[0]["x-api-key"], "test-key")
        with self.assertRaises(OSError):
            sources.post("https://example.com/x", {})

    def test_arxiv_links_are_recognized_in_every_form(self):
        from scripts.sources import _arxiv_url_key
        for url in ("https://arxiv.org/abs/2612.00001v2", "http://www.arxiv.org/pdf/2612.00001.pdf",
                    "https://arxiv.org/html/2612.00001v1", "https://export.arxiv.org/abs/2612.00001"):
            self.assertEqual(_arxiv_url_key(url), "2612.00001", url)
        for url in ("https://example.com/abs/2612.00001", "https://arxiv.org/list/cs/new", None, "arxiv.org/abs/2612.00001"):
            self.assertIsNone(_arxiv_url_key(url), url)

    def test_openalex_subjects_batches_validates_and_maps_topics(self):
        from urllib.parse import parse_qs, urlsplit
        keys = [f"doi:10.5555/paper{i:02d}" for i in range(55)]
        seen_urls = []

        def get(url):
            seen_urls.append(url)
            parts = urlsplit(url)
            self.assertEqual(parts.scheme + "://" + parts.netloc + parts.path, sources.OPENALEX_URL)
            qs = parse_qs(parts.query)
            self.assertEqual(qs["per-page"], ["50"])
            self.assertEqual(qs["select"], ["doi,primary_topic"])
            batch_dois = qs["filter"][0].removeprefix("doi:").split("|")
            if len(seen_urls) == 1:
                self.assertEqual(len(batch_dois), 50)
                results = [
                    {
                        "doi": "https://doi.org/10.5555/PAPER00",
                        "primary_topic": {
                            "field": {"display_name": "Medicine"},
                            "subfield": {"display_name": "Public Health,  Environmental and Occupational Health"},
                        },
                    },
                    {
                        "doi": "https://doi.org/10.5555/paper01",
                        "primary_topic": {
                            "field": {"display_name": "Biology"},
                            "subfield": {"display_name": "Biology"},
                        },
                    },
                    {
                        "doi": "https://doi.org/10.5555/unrequested",
                        "primary_topic": {"field": {"display_name": "Physics"}},
                    },
                    {
                        "doi": "https://doi.org/10.5555/paper02",
                        "primary_topic": None,
                    },
                ]
            else:
                self.assertEqual(len(batch_dois), 5)
                results = [{
                    "doi": "https://doi.org/10.5555/paper54",
                    "primary_topic": {"field": {"display_name": "Computer Science"}},
                }]
            return 200, {}, json.dumps({"results": results}).encode()

        self.assertEqual(sources.fetch_openalex_subjects(get, []), {})
        self.assertEqual(seen_urls, [])

        found = sources.fetch_openalex_subjects(get, keys + [keys[0]])
        self.assertEqual(len(seen_urls), 2)
        self.assertEqual(found, {
            "doi:10.5555/paper00": [
                "crossref:Medicine",
                "crossref:Public Health, Environmental and Occupational Health",
            ],
            "doi:10.5555/paper01": ["crossref:Biology"],
            "doi:10.5555/paper02": [],
            "doi:10.5555/paper54": ["crossref:Computer Science"],
        })
        self.assertNotIn("doi:10.5555/unrequested", found)

        for bad in (["2612.00001"], ["doi:10.5555/UPPER"], ["doi:not-a-doi"]):
            with self.assertRaises(ValueError):
                sources.fetch_openalex_subjects(get, bad)

        with self.assertRaises(OSError):
            sources.fetch_openalex_subjects(lambda _url: (500, {}, b""), ["doi:10.5555/paper00"])
        with self.assertRaises(ValueError):
            sources.fetch_openalex_subjects(lambda _url: (200, {}, b"{}"), ["doi:10.5555/paper00"])


    def test_openalex_works_return_retraction_and_support_arxiv_keys(self):
        from urllib.parse import parse_qs, urlsplit
        seen = []

        def get(url):
            seen.append(url)
            qs = parse_qs(urlsplit(url).query)
            self.assertEqual(qs["select"], ["doi,primary_topic,is_retracted,cited_by_count,abstract_inverted_index,type,publication_date,primary_location"])
            filter_value = qs["filter"][0]
            self.assertIn("doi:https://doi.org/10.1038/s41586-026-00001-0", filter_value)
            self.assertIn("https://doi.org/10.48550/arXiv.2612.00001", filter_value)
            return 200, {}, json.dumps({"results": [
                {"doi": "https://doi.org/10.1038/S41586-026-00001-0", "is_retracted": True,
                 "primary_topic": {"field": {"display_name": "Medicine"}}},
                {"doi": "https://doi.org/10.48550/arXiv.2612.00001", "is_retracted": False,
                 "primary_topic": None},
            ]}).encode()

        works = sources.fetch_openalex_works(get, ["doi:10.1038/s41586-026-00001-0", "2612.00001"])
        self.assertEqual(len(seen), 1)
        self.assertEqual(works["doi:10.1038/s41586-026-00001-0"],
                         {"subjects": ["crossref:Medicine"], "retracted": True})
        self.assertEqual(works["2612.00001"], {"subjects": [], "retracted": False})

        def subjects_only(url):
            self.assertEqual(parse_qs(urlsplit(url).query)["select"], ["doi,primary_topic"])
            return 200, {}, b'{"results": []}'

        self.assertEqual(sources.fetch_openalex_works(subjects_only, ["doi:10.5555/x"],
                                                      include_retracted=False), {})
        with self.assertRaises(ValueError):
            sources.fetch_openalex_works(subjects_only, ["doi:10.5555/UPPER"])

    def test_lobsters_groups_deduplicates_and_tolerates_partial_outage(self):
        now = datetime(2026, 12, 13, 12, tzinfo=timezone.utc)
        stories = [
            {"short_id": "abc123", "score": 7, "comment_count": 2,
             "created_at": "2026-12-12T18:00:00Z", "url": "https://arxiv.org/abs/2612.00001"},
            {"short_id": "def456", "score": 4, "comment_count": 0,
             "created_at": "2026-12-12T19:00:00Z",
             "url": "https://www.biorxiv.org/content/10.1101/2026.12.10.100001v1"},
            {"short_id": "abc123", "score": 99, "comment_count": 9,
             "created_at": "2026-12-12T18:00:00Z", "url": "https://arxiv.org/abs/2612.00001"},
            {"short_id": "BAD", "score": True, "comment_count": 0,
             "created_at": "2026-12-12T18:00:00Z", "url": "https://arxiv.org/abs/2612.00002"},
            {"short_id": "ghi789", "score": 3, "comment_count": 0,
             "created_at": "2026-12-14T00:00:00Z", "url": "https://arxiv.org/abs/2612.00003"},
        ]

        def get(url):
            if "security.json" in url:
                return 503, {}, b""
            return 200, {}, json.dumps(stories).encode()

        papers = sources.fetch_lobsters(get, now)
        self.assertEqual(list(papers), ["2612.00001", "doi:10.1101/2026.12.10.100001"])
        self.assertEqual(len(papers["2612.00001"]), 1)
        self.assertEqual(papers["2612.00001"][0]["points"], 7)
        self.assertEqual(papers["2612.00001"][0]["created"],
                         int(datetime(2026, 12, 12, 18, tzinfo=timezone.utc).timestamp()))
        self.assertEqual(papers["doi:10.1101/2026.12.10.100001"][0]["server"], "biorxiv")
        with self.assertRaises(OSError):
            sources.fetch_lobsters(lambda _url: (503, {}, b""), now)

    def test_osf_preprints_map_contributors_subjects_and_skip_old_rows(self):
        now = datetime(2026, 12, 13, 12, tzinfo=timezone.utc)

        def item(doi, title, published):
            return {
                "attributes": {"doi": doi, "title": title, "date_published": published,
                               "subjects": [{"text": " Psychology "}]},
                "links": {"html": "https://osf.io/preprints/psyarxiv/abc12/",
                          "pdf": "https://osf.io/download/abc12/"},
                "embeds": {"contributors": {"data": [
                    {"attributes": {"bibliographic": True, "given_name": "Ada", "family_name": "Lovelace"},
                     "embeds": {}},
                    {"attributes": {"bibliographic": False, "full_name": "Hidden Person"}, "embeds": {}},
                    {"attributes": {"bibliographic": True, "full_name": "Sam  Xu"}, "embeds": {}},
                ]}},
            }

        def get(url):
            if "socarxiv" in url:
                return 503, {}, b""
            return 200, {}, json.dumps({"data": [
                item("10.31234/osf.io/ABC12", "A study", "2026-12-12T10:00:00Z"),
                item("10.31234/osf.io/old99", "Old study", "2026-12-01T00:00:00Z"),
            ]}).encode()

        latest, items, dates, metadata = sources.fetch_osf_preprints(get, now)
        key = "doi:10.31234/osf.io/abc12"
        self.assertEqual(latest, "2026-12-12")
        self.assertEqual(items, {key: "new"})
        self.assertEqual(dates, {key: "2026-12-12"})
        self.assertEqual(metadata[key]["authors"], "Ada Lovelace, Sam Xu")
        self.assertEqual(metadata[key]["subjects"], ["osf:Psychology"])
        self.assertEqual(metadata[key]["fields"], ["medicine"])
        self.assertEqual(metadata[key]["venue"], "PsyArXiv")
        self.assertEqual(metadata[key]["source"], "osf")
        self.assertEqual(metadata[key]["page"], "https://osf.io/preprints/psyarxiv/abc12/")
        self.assertEqual(metadata[key]["pdf"], "https://osf.io/download/abc12/")
        self.assertFalse(metadata[key]["retracted"])
        self.assertNotIn("abstract", metadata[key])

        def get_with_desc(url):
            row = item("10.31234/osf.io/desc1", "With Abstract", "2026-12-12T10:00:00Z")
            row["attributes"]["description"] = "<p>First sentence. Second sentence.</p> Third sentence."
            return 200, {}, json.dumps({"data": [row]}).encode()

        _, _, _, meta_with_desc = sources.fetch_osf_preprints(get_with_desc, now)
        self.assertEqual(meta_with_desc["doi:10.31234/osf.io/desc1"]["abstract"],
                         "First sentence. Second sentence.")
        with self.assertRaises(OSError):
            sources.fetch_osf_preprints(lambda _url: (503, {}, b""), now)

    def test_pubmed_esearch_and_esummary_use_doi_metadata(self):
        now = datetime(2026, 12, 13, 12, tzinfo=timezone.utc)
        urls = []

        def get(url):
            urls.append(url)
            if "esearch.fcgi" in url:
                return 200, {}, json.dumps({"esearchresult": {"idlist": ["111", "222", "333"]}}).encode()
            return 200, {}, json.dumps({"result": {
                "uids": ["111", "222", "333"],
                "111": {"title": "  Preprint   title ", "epubdate": "2026 Dec 12", "source": "medRxiv",
                        "articleids": [{"idtype": "doi", "value": "10.1101/2026.12.10.100001"}],
                        "authors": [{"name": "Ada Lovelace"}]},
                "222": {"title": "Journal title", "pubdate": "2026 Dec 11", "source": "Nature",
                        "articleids": [{"idtype": "doi", "value": "10.1038/S41586-026-00001-0"}],
                        "authors": [{"name": "Sam Xu"}, {"authtype": "CollectiveName", "name": "Group"}]},
                "333": {"title": "No DOI", "pubdate": "2026 Dec 11", "source": "Cell"},
            }}).encode()

        latest, items, dates, metadata = sources.fetch_pubmed_preprints(get, now)
        self.assertEqual(len(urls), 2)
        self.assertEqual(latest, "2026-12-12")
        self.assertEqual(set(items), {"doi:10.1101/2026.12.10.100001",
                                      "doi:10.1038/s41586-026-00001-0"})
        first = metadata["doi:10.1101/2026.12.10.100001"]
        self.assertEqual(first["title"], "Preprint title")
        self.assertEqual(first["authors"], "Ada Lovelace")
        self.assertEqual(first["subjects"], ["pubmed:medRxiv"])
        self.assertEqual(first["fields"], ["medicine"])
        self.assertEqual(first["submitted_at"], "2026-12-12T00:00:00Z")
        self.assertEqual(first["page"], "https://pubmed.ncbi.nlm.nih.gov/111/")
        self.assertEqual(metadata["doi:10.1038/s41586-026-00001-0"]["authors"], "Sam Xu, Group")
        self.assertEqual(dates["doi:10.1038/s41586-026-00001-0"], "2026-12-11")

        empty_urls = []
        def empty(url):
            empty_urls.append(url)
            return 200, {}, b'{"esearchresult":{"idlist":[]}}'

        self.assertEqual(sources.fetch_pubmed_preprints(empty, now), (None, {}, {}, {}))
        self.assertEqual(len(empty_urls), 1)
        with self.assertRaises(ValueError):
            sources.fetch_pubmed_preprints(lambda _url: (200, {}, b"{}"), now)

    def test_crossref_accepts_posted_content_preprint_and_rejects_dataset_or_news(self):
        now = datetime(2026, 12, 13, tzinfo=timezone.utc)
        base = {
            "DOI": "10.1101/preprint1",
            "type": "posted-content",
            "subtype": " Preprint ",
            "title": ["  Preprint   Title "],
            "author": [{"given": "Ada", "family": "Lovelace"}],
            "published-online": {"date-parts": [[2026, 12, 1]]},
        }
        get = lambda _url: (200, {}, json.dumps({"message": base}).encode())
        meta, evidence = sources.fetch_crossref(get, "doi:10.1101/preprint1", now)
        self.assertEqual(meta["title"], "Preprint Title")
        self.assertEqual(meta["source"], "crossref")
        self.assertEqual(meta["page"], "https://doi.org/10.1101/preprint1")
        self.assertEqual(evidence, [])

        for bad_type, bad_subtype in (
            ("posted-content", None),
            ("posted-content", "other"),
            ("dataset", None),
            ("news-article", None),
            ("journal-article", "News"),
        ):
            rec = dict(base, type=bad_type)
            if bad_subtype is None:
                rec.pop("subtype", None)
            else:
                rec["subtype"] = bad_subtype
            self.assertEqual(
                sources.fetch_crossref(lambda _url, r=rec: (200, {}, json.dumps({"message": r}).encode()),
                                       "doi:10.1101/preprint1", now),
                (None, []),
            )

    def test_openalex_fallback_batches_filters_and_normalizes_metadata(self):
        from urllib.parse import parse_qs, urlsplit
        now = datetime(2026, 12, 13, 12, 0, 0, tzinfo=timezone.utc)
        keys = [f"doi:10.5555/fb{i:02d}" for i in range(55)]
        seen_urls = []
        expected_select = "doi,title,type,publication_date,authorships,primary_topic,primary_location,best_oa_location,is_retracted"

        def get(url):
            seen_urls.append(url)
            qs = parse_qs(urlsplit(url).query)
            self.assertEqual(qs["per-page"], ["50"])
            self.assertEqual(qs["select"], [expected_select])
            if len(seen_urls) == 1:
                results = [
                    {
                        "doi": "https://doi.org/10.5555/FB00",
                        "title": "  Fallback   Article ",
                        "type": "article",
                        "publication_date": "2026-12-10",
                        "authorships": [
                            {"author": {"display_name": " Ada   Lovelace "}},
                            {"author": {"display_name": "Grace Hopper"}},
                        ],
                        "primary_topic": {
                            "field": {"display_name": "Computer Science"},
                            "subfield": {"display_name": "Artificial Intelligence"},
                        },
                        "primary_location": {
                            "source": {"display_name": "  Journal   of Tests "},
                            "pdf_url": "https://example.org/primary.pdf",
                        },
                        "best_oa_location": {"pdf_url": "http://insecure.example/a.pdf"},
                        "is_retracted": False,
                    },
                    {
                        "doi": "https://doi.org/10.5555/fb01",
                        "title": "Future Preprint",
                        "type": "preprint",
                        "publication_date": "2026-12-20",
                        "authorships": [],
                        "primary_topic": None,
                        "primary_location": None,
                        "best_oa_location": {"pdf_url": "https://example.org/best.pdf"},
                        "is_retracted": True,
                    },
                    {
                        "doi": "https://doi.org/10.5555/fb02",
                        "title": "Dataset Should Be Filtered",
                        "type": "dataset",
                    },
                    {
                        "doi": "https://doi.org/10.5555/fb03",
                        "title": "   ",
                        "type": "article",
                    },
                    {
                        "doi": "https://doi.org/10.5555/unrequested",
                        "title": "Unrequested",
                        "type": "article",
                    },
                ]
            else:
                results = [{
                    "doi": "https://doi.org/10.5555/fb54",
                    "title": "Second Batch",
                    "type": "preprint",
                    "publication_date": "bad-date",
                    "authorships": None,
                    "primary_topic": {"field": {"display_name": "Medicine"}},
                    "primary_location": {"source": {"display_name": "   "}},
                    "best_oa_location": None,
                    "is_retracted": None,
                }]
            return 200, {}, json.dumps({"results": results}).encode()

        self.assertEqual(sources.fetch_openalex_fallback(get, [], now), {})
        self.assertEqual(seen_urls, [])

        found = sources.fetch_openalex_fallback(get, keys + [keys[0]], now)
        self.assertEqual(len(seen_urls), 2)
        self.assertEqual(set(found), {"doi:10.5555/fb00", "doi:10.5555/fb01", "doi:10.5555/fb54"})
        fb00 = found["doi:10.5555/fb00"]
        self.assertEqual(fb00["title"], "Fallback Article")
        self.assertEqual(fb00["authors"], "Ada Lovelace, Grace Hopper")
        self.assertEqual(fb00["submitted_at"], "2026-12-10T00:00:00Z")
        self.assertEqual(fb00["checked_at"], "2026-12-13T12:00:00Z")
        self.assertEqual(fb00["subjects"], ["crossref:Artificial Intelligence", "crossref:Computer Science"])
        self.assertEqual(fb00["fields"], ["computing"])
        self.assertEqual(fb00["venue"], "Journal of Tests")
        self.assertEqual(fb00["pdf"], "https://example.org/primary.pdf")
        self.assertEqual(fb00["page"], "https://doi.org/10.5555/fb00")
        self.assertEqual(fb00["source"], "crossref")
        self.assertFalse(fb00["retracted"])

        fb01 = found["doi:10.5555/fb01"]
        self.assertIsNone(fb01["submitted_at"])
        self.assertEqual(fb01["pdf"], "https://example.org/best.pdf")
        self.assertTrue(fb01["retracted"])

        fb54 = found["doi:10.5555/fb54"]
        self.assertIsNone(fb54["submitted_at"])
        self.assertIsNone(fb54["venue"])
        self.assertFalse(fb54["retracted"])

        with self.assertRaises(ValueError):
            sources.fetch_openalex_fallback(get, ["2612.00001"], now)

    def test_match_people_aligns_names_ids_orcid_and_institutions(self):
        def author(name, oid, orcid=None, insts=()):
            node = {"id": "https://openalex.org/" + oid, "display_name": name}
            if orcid:
                node["orcid"] = "https://orcid.org/" + orcid
            return {"author": node, "institutions": [{"display_name": i} for i in insts]}

        rows = [
            author("Jane Doe", "A5000000001", "0000-0002-1825-0097", ["MIT", "Google DeepMind"]),
            author("Jose Nunez", "A5000000002", insts=["MIT"]),
            author("John Smith", "A5000000003", insts=["Stanford University"]),
            author("Team", "A5000000004", insts=["Zeta Lab", "Alpha Lab", "Beta Lab", "Gamma Lab", "Delta Lab", "Omega Lab"]),
            {"author": {"id": "https://openalex.org/W123", "display_name": "Bad Row"}, "institutions": []},
        ]
        authors = "Jane Doe, :, Jos\u00e9 N\u00fa\u00f1ez, J. Smith, GLM-4. 5 Team, Bob Ray"
        people = sources.match_people(authors, rows)
        self.assertEqual(people["ids"], ["A5000000001", None, "A5000000002", "A5000000003", None, None])
        self.assertEqual(people["orcid"], {"A5000000001": "0000-0002-1825-0097"})
        self.assertEqual(people["institutions"],
                         ["MIT", "Alpha Lab", "Beta Lab", "Delta Lab", "Gamma Lab"])
        self.assertEqual(sources.match_people("", []), {"ids": [], "orcid": {}, "institutions": []})
        many = sources.match_people(", ".join(f"Name {i}" for i in range(60)), [])
        self.assertEqual(len(many["ids"]), 50)

    def test_openalex_works_people_adds_authorships(self):
        from urllib.parse import parse_qs, urlsplit
        rows = [{"doi": "https://doi.org/10.48550/arXiv.2612.00001", "is_retracted": False, "primary_topic": None,
                 "authorships": [{"author": {"id": "https://openalex.org/A5000000001", "display_name": "Jane Doe"},
                                  "institutions": []}]},
                {"doi": "https://doi.org/10.48550/arXiv.2612.00002", "is_retracted": False, "primary_topic": None}]
        seen = []

        def get(url):
            seen.append(parse_qs(urlsplit(url).query)["select"][0])
            return 200, {}, json.dumps({"results": rows}).encode()

        plain = sources.fetch_openalex_works(get, ["2612.00001", "2612.00002"], include_retracted=False)
        people = sources.fetch_openalex_works(get, ["2612.00001", "2612.00002"], include_retracted=False, people=True)
        self.assertEqual(seen, ["doi,primary_topic", "doi,primary_topic,authorships"])
        self.assertEqual(plain["2612.00001"], {"subjects": [], "retracted": False})
        self.assertNotIn("authorships", plain["2612.00001"])
        self.assertEqual(people["2612.00001"]["authorships"], rows[0]["authorships"])
        self.assertEqual(people["2612.00002"]["authorships"], [])


if __name__ == "__main__":
    unittest.main()
