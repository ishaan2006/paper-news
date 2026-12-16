"""Offline integration regressions for scripts.update (worker I)."""
import copy
import datetime as dt
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_contract import (
    ATOM, BSKY, COMMITS, CS, EXPECTED, HF, HN, HN_HITS, META, ML, NOW, OPENREVIEW, RSS, SHA,
    fake_get, fake_post,
)


UPDATE_AVAILABLE = importlib.util.find_spec("scripts.update") is not None


def _build(previous=None, get=fake_get, now=NOW, hot_hours=6, post=fake_post):
    from scripts.update import build
    return build(now=now, previous=previous, get=get, hot_hours=hot_hours, post=post)


def _quiet_feeds_get(url):
    """Every arXiv feed quiet; Atom serves the fixture entries it knows (2612.00001 stays unresolved)."""
    from urllib.parse import parse_qs, urlsplit
    from test_contract import ATOM, ENTRIES, atom
    if url.startswith(RSS):
        return 200, {}, (b'<rss xmlns:arxiv="http://arxiv.org/schemas/atom"><channel>'
                         b'<pubDate>Fri, 11 Dec 2026 00:00:00 -0500</pubDate></channel></rss>')
    if url.startswith(ATOM + "?"):
        ids = parse_qs(urlsplit(url).query)["id_list"][0].split(",")
        return 200, {}, atom([i for i in ids if i in ENTRIES]).encode()
    return fake_get(url)


def _fail_prefixes(*prefixes):
    def get(url):
        if any(url.startswith(p) for p in prefixes):
            return 503, {}, b"offline failure"
        return fake_get(url)
    return get


def _status_view(view, status="carried"):
    return dict(view, status=status)


@unittest.skipUnless(UPDATE_AVAILABLE, "scripts.update is still being implemented by D")
class UpdateIntegrationTests(unittest.TestCase):
    maxDiff = None

    def test_ssrn_registration_in_new(self):
        prior = copy.deepcopy(EXPECTED)
        del prior["views"]["new"]["feeds"]["ssrn"]
        row = {"DOI": "10.2139/SSRN.12345", "title": ["Working paper"],
               "type": "posted-content", "subtype": "preprint",
               "published": {"date-parts": [[2026]]},
               "created": {"date-time": "2026-12-10T14:00:00Z"}}

        def get(url):
            if url.startswith("https://api.crossref.org/works?"):
                return 200, {}, json.dumps({"message": {"items": [row, row]}}).encode()
            return fake_get(url)

        doc = _build(previous=prior, get=get)
        key = "doi:10.2139/ssrn.12345"
        self.assertEqual(doc["papers"][key]["source"], "ssrn")
        self.assertIsNone(doc["papers"][key]["submitted_at"])
        self.assertEqual([r["date"] for r in doc["views"]["new"]["rows"] if r["id"] == key],
                         ["2026-12-10"])

    def test_supplied_cycle_and_commit_failure_carry_both_views(self):
        first = _build()
        self.assertEqual(first, EXPECTED)
        later = NOW + dt.timedelta(hours=4)
        second = _build(first, _fail_prefixes(COMMITS), later)
        for name in ("hot", "24h"):
            self.assertEqual(second["views"][name], _status_view(first["views"][name]))
        self.assertEqual(second["views"]["new"]["rows"], first["views"]["new"]["rows"])
        for source, feed in second["views"]["new"]["feeds"].items():
            self.assertEqual(dict(feed, checked_at=None), dict(first["views"]["new"]["feeds"][source], checked_at=None))
        self.assertEqual(first, EXPECTED, "build must not mutate the supplied previous document")

    def test_hot_baseline_failure_carries_only_hot(self):
        first = _build()
        hot_sha = SHA[6]
        failed = _fail_prefixes(f"{HF}/datasets/hysts-bot-data/daily-papers-stats/resolve/{hot_sha}/")
        second = _build(first, failed, NOW + dt.timedelta(hours=1))
        self.assertEqual(second["views"]["hot"], _status_view(first["views"]["hot"]))
        self.assertEqual(second["views"]["24h"]["status"], "ok")
        self.assertEqual(second["views"]["24h"]["as_of"], first["views"]["24h"]["as_of"])
        self.assertEqual(second["views"]["24h"]["rows"], first["views"]["24h"]["rows"])

    def test_u03_baseline_retention_boundary_is_independent_per_window(self):
        from test_contract import item, rss, stamp

        hot_ids = [f"2612.{100 + i:05d}" for i in range(10)]
        day_ids = [f"2612.{200 + i:05d}" for i in range(10)]
        all_ids = hot_ids + day_ids
        hours = (0, 1, 6, 24, 26)
        shas = {hour: f"{index + 401:040x}" for index, hour in enumerate(hours)}
        hot_feed = rss("".join(item(pid, f"Paper {pid}", "Author", "cs.AI") for pid in all_ids))
        quiet_feed = '<rss xmlns:arxiv="http://arxiv.org/schemas/atom"><channel><pubDate>Fri, 11 Dec 2026 00:00:00 -0500</pubDate></channel></rss>'

        def fake_get_with_retention(day_retained):
            def get(url):
                if url == COMMITS:
                    rows = [{"id": shas[hour], "date": stamp(hour),
                             "title": "Upload data.json with huggingface_hub"} for hour in hours]
                    return 200, {}, json.dumps(rows).encode()
                if "/resolve/" in url and url.endswith("/data.json"):
                    hour = next((h for h, sha in shas.items() if url.endswith(f"/{sha}/data.json")), None)
                    if hour is None:
                        if url == META:
                            return fake_get(url)
                        raise AssertionError(f"Unexpected GET {url}")
                    if hour == 6:
                        ids = hot_ids
                    elif hour == 24:
                        ids = day_ids
                    elif hour == 0:
                        ids = hot_ids[:9] + day_ids[:day_retained]
                    elif hour == 1:
                        ids = hot_ids[:9] + day_ids[:9]
                    else:
                        ids = day_ids
                    return 200, {}, json.dumps([
                        {"arxiv_id": pid, "upvotes": 110 if hour == 0 else 100,
                         "num_comments": 0} for pid in ids
                    ]).encode()
                if url == RSS + "cs":
                    return 200, {}, hot_feed.encode()
                if url.startswith(RSS):
                    return 200, {}, quiet_feed.encode()
                if url.startswith(HN + "?"):
                    return 200, {}, b'{"hits": []}'
                if url.startswith(BSKY + "?"):
                    return 200, {}, b'{"posts": []}'
                if url.startswith(OPENREVIEW + "?"):
                    return fake_get(url)
                if url.startswith("https://api.biorxiv.org/details/"):
                    return fake_get(url)
                if url == META:
                    return fake_get(url)
                if url.startswith(("https://api.crossref.org/works?", "https://lobste.rs/", "https://api.osf.io/", "https://eutils.ncbi.nlm.nih.gov/",
                                   "https://www.ebi.ac.uk/", "https://api.openalex.org/")):
                    return fake_get(url)
                raise AssertionError(f"Unexpected GET {url}")
            return get

        # Ten IDs in each baseline and nine present at T meet the inclusive 90% floor.
        first = _build(get=fake_get_with_retention(day_retained=9))
        self.assertEqual(first["views"]["hot"]["status"], "ok")
        first_hot = {row["id"] for row in first["views"]["hot"]["rows"]}
        self.assertTrue(set(hot_ids[:9]) <= first_hot)
        self.assertEqual(first["views"]["24h"]["status"], "ok")
        first_day = {row["id"] for row in first["views"]["24h"]["rows"]}
        self.assertTrue(set(day_ids[:9]) <= first_day)

        # Eight of ten daily baseline IDs fail only the 24h retention check.
        later = NOW + dt.timedelta(hours=1)
        second = _build(first, fake_get_with_retention(day_retained=8), later)
        self.assertEqual(second["views"]["hot"]["status"], "ok")
        second_hot = {row["id"] for row in second["views"]["hot"]["rows"]}
        self.assertTrue(set(hot_ids[:9]) <= second_hot)
        self.assertEqual(second["views"]["24h"], _status_view(first["views"]["24h"]))
        self.assertEqual(second["views"]["new"]["rows"], first["views"]["new"]["rows"])
        self.assertEqual(second["views"]["new"]["feeds"]["cs"], first["views"]["new"]["feeds"]["cs"])
        for source in ("cs", "stat"):
            for key in ("date", "items"):
                self.assertEqual(second["views"]["new"]["feeds"][source][key],
                                 first["views"]["new"]["feeds"][source][key])

    def test_rss_quiet_and_malformed_feeds_are_retained_independently(self):
        first = _build()

        def feeds(url):
            if url == RSS + "cs":
                return 200, {}, b'<rss xmlns:arxiv="http://arxiv.org/schemas/atom"><channel><pubDate>Fri, 11 Dec 2026 00:00:00 -0500</pubDate></channel></rss>'
            if url == RSS + "stat":
                return 200, {}, b"<rss><channel>"
            return fake_get(url)

        second = _build(first, feeds, NOW + dt.timedelta(hours=14))
        self.assertEqual(second["views"]["new"]["feeds"]["cs"]["status"], "quiet")
        self.assertEqual(second["views"]["new"]["feeds"]["cs"]["date"], first["views"]["new"]["feeds"]["cs"]["date"])
        self.assertEqual(second["views"]["new"]["feeds"]["cs"]["items"], first["views"]["new"]["feeds"]["cs"]["items"])
        carried_ml = second["views"]["new"]["feeds"]["stat"]
        prior_ml = first["views"]["new"]["feeds"]["stat"]
        self.assertEqual(carried_ml["status"], "carried")
        for key in ("date", "checked_at", "items"):
            self.assertEqual(carried_ml[key], prior_ml[key])

    def test_all_positive_candidates_unresolved_carry_then_any_archive_ranks(self):
        first = _build()

        def unresolved(url):
            if url.startswith(ATOM + "?"):
                return 200, {}, b'<feed xmlns="http://www.w3.org/2005/Atom" />'
            return fake_get(url)

        carried = _build(first, unresolved, NOW + dt.timedelta(hours=7))
        for name in ("hot", "24h"):
            self.assertEqual(carried["views"][name], _status_view(first["views"][name]))

        def out_of_scope(url):
            if url.startswith(ATOM + "?"):
                # All requested movers are validly resolved in non-CS archives.
                from test_contract import atom, ENTRIES
                ids = [key for key, value in ENTRIES.items() if key in url]
                return 200, {}, atom(ids).replace("cs.LG", "math.NT").replace("cs.DC", "math.NT")
            return fake_get(url)

        # The fixture's B and C are cached in this prior document. Make them stale so
        # the valid Atom response, rather than cache reuse, determines exclusion.
        stale = copy.deepcopy(first)
        for pid in ("2612.00002", "2612.00003"):
            stale["papers"][pid]["checked_at"] = "2026-12-01T00:00:00Z"
        ranked = _build(stale, out_of_scope, NOW + dt.timedelta(hours=1))
        for name in ("hot", "24h"):
            self.assertEqual(ranked["views"][name]["status"], "ok")
            self.assertEqual(ranked["views"][name]["rows"], first["views"][name]["rows"])
        self.assertEqual(ranked["papers"]["2612.00002"]["subjects"], ["math.NT"])

    def test_optional_code_failure_preserves_safe_cached_links(self):
        first = _build()
        second = _build(first, _fail_prefixes(META), NOW + dt.timedelta(hours=14))
        self.assertEqual(second["papers"]["2612.00001"]["code"], "https://github.com/example/index")
        self.assertEqual(second["papers"]["2612.00002"]["code"], first["papers"]["2612.00002"]["code"])
        for name in ("hot", "24h"):
            self.assertEqual(second["views"][name]["rows"], first["views"][name]["rows"])

    def test_missing_counter_is_not_converted_to_zero(self):
        def missing_upvotes(url):
            result = fake_get(url)
            if "/resolve/" in url and url.endswith("/data.json") and SHA[0] in url:
                rows = json.loads(result[2])
                for row in rows:
                    if row["arxiv_id"] == "2612.00001":
                        row.pop("upvotes")
                return 200, result[1], json.dumps(rows).encode()
            return result

        doc = _build(_build(), missing_upvotes, NOW + dt.timedelta(hours=1))
        for name in ("hot", "24h"):
            self.assertEqual(doc["views"][name]["status"], "carried")
            self.assertNotIn(0, [row["hf"]["total"] for row in doc["views"][name]["rows"] if row["hf"]])

    def test_new_is_not_pruned_by_counter_rank_or_missing_votes(self):
        doc = _build()
        self.assertEqual(doc["views"]["new"], EXPECTED["views"]["new"])
        self.assertIn("2612.00005", doc["papers"])
        self.assertIn("2612.00006", doc["papers"])
        # E has no HF counter: it ranks only through its HN story, with no invented HF gain.
        ranked_e = [row for row in doc["views"]["hot"]["rows"] if row["id"] == "2612.00005"]
        self.assertEqual([(row["gains"], row["hf"]) for row in ranked_e], [({"hn": 25, "bsky": 6}, None)])

    def test_35_candidates_from_every_archive_all_rank(self):
        from test_contract import stamp
        ids = [f"2612.{100 + index:05d}" for index in range(35)]
        target = ids[-1]
        shas = {hours: f"{index + 101:040x}" for index, hours in enumerate((0, 1, 6, 24, 26))}
        base_get = fake_get

        def rss_item(paper_id):
            return (f"<item><title>Paper {paper_id}</title><dc:creator>Author</dc:creator>"
                    f"<guid>oai:arXiv.org:{paper_id}v1</guid>"
                    f"<link>https://arxiv.org/abs/{paper_id}</link><category>cs.PL</category>"
                    "<arxiv:announce_type>new</arxiv:announce_type>"
                    "<pubDate>Fri, 11 Dec 2026 00:00:00 -0500</pubDate></item>")

        cs_feed = ("<rss xmlns:arxiv=\"http://arxiv.org/schemas/atom\" "
                   "xmlns:dc=\"http://purl.org/dc/elements/1.1/\"><channel>"
                   "<pubDate>Fri, 11 Dec 2026 00:00:00 -0500</pubDate>" + rss_item(target) + "</channel></rss>")
        quiet_ml = ('<rss xmlns:arxiv="http://arxiv.org/schemas/atom"><channel>'
                    '<pubDate>Fri, 11 Dec 2026 00:00:00 -0500</pubDate></channel></rss>')

        def get(url):
            if url.startswith(HN + "?"):
                return 200, {}, b'{"hits": []}'
            if url.startswith(BSKY + "?"):
                return 200, {}, b'{"posts": []}'
            if url == COMMITS:
                rows = [{"id": shas[h], "date": stamp(h), "title": "Upload data.json"}
                        for h in (0, 1, 6, 24, 26)]
                return 200, {"link": f'<{COMMITS}?cursor=second>; rel="next"'}, json.dumps(rows[:2]).encode()
            if url == COMMITS + "?cursor=second":
                rows = [{"id": shas[h], "date": stamp(h), "title": "Upload data.json"}
                        for h in (6, 24, 26)]
                return 200, {}, json.dumps(rows).encode()
            if "/resolve/" in url and url.endswith("/data.json"):
                hours = next((h for h in shas if url.endswith(f"/{shas[h]}/data.json")), None)
                if hours is None:
                    return base_get(url)
                rows = []
                for index, paper_id in enumerate(ids):
                    count = 100 + 35 - index if hours == 0 else 100
                    rows.append({"arxiv_id": paper_id, "upvotes": count, "num_comments": 0})
                return 200, {}, json.dumps(rows).encode()
            if url == RSS + "cs":
                return 200, {}, cs_feed.encode()
            if url.startswith(RSS) and url != RSS + "cs":
                return 200, {}, quiet_ml.encode()
            if url.startswith(ATOM + "?"):
                from urllib.parse import parse_qs, urlsplit
                requested = parse_qs(urlsplit(url).query)["id_list"][0].split(",")
                body = '<feed xmlns="http://www.w3.org/2005/Atom">' + "".join(
                    f"<entry><id>https://arxiv.org/abs/{paper_id}v1</id><title>Number theory</title>"
                    "<author><name>Author</name></author><category term=\"math.NT\"/></entry>"
                    for paper_id in requested) + "</feed>"
                return 200, {}, body.encode()
            return base_get(url)

        doc = _build(get=get)
        self.assertEqual(sorted(row["id"] for row in doc["views"]["hot"]["rows"]), ids)
        self.assertEqual(sorted(row["id"] for row in doc["views"]["24h"]["rows"]), ids)
        self.assertEqual(doc["views"]["new"]["rows"][0]["id"], target)

    def test_failure_table_stale_history_and_missing_fresh_endpoint(self):
        first = _build()
        stale_now = NOW + dt.timedelta(days=2)
        no_fresh = _build(first, fake_get, stale_now)
        for name in ("hot", "24h"):
            self.assertEqual(no_fresh["views"][name], _status_view(first["views"][name]))

        no_history = _build(first, _fail_prefixes(COMMITS), NOW + dt.timedelta(hours=5))
        self.assertEqual(no_history["views"]["hot"], _status_view(first["views"]["hot"]))
        self.assertEqual(no_history["views"]["24h"], _status_view(first["views"]["24h"]))

        # The same valid snapshots are now older than the already published T.
        def older_history(url):
            result = fake_get(url)
            if url.startswith(COMMITS) and result[0] == 200:
                rows = json.loads(result[2])
                for row in rows:
                    parsed = dt.datetime.fromisoformat(row["date"].replace("Z", "+00:00"))
                    row["date"] = (parsed - dt.timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
                return result[0], result[1], json.dumps(rows).encode()
            return result

        rollback = _build(first, older_history, NOW + dt.timedelta(hours=1))
        for name in ("hot", "24h"):
            self.assertEqual(rollback["views"][name], _status_view(first["views"][name]))

    def test_partial_resolution_and_no_compatible_view(self):
        first = _build()
        stale = copy.deepcopy(first)
        for pid in ("2612.00002", "2612.00003"):
            stale["papers"][pid]["checked_at"] = "2026-12-01T00:00:00Z"

        def one_resolved(url):
            if url.startswith(ATOM + "?"):
                from test_contract import atom
                return 200, {}, atom(["2612.00002"]).encode()
            return fake_get(url)

        partial = _build(stale, one_resolved, NOW + dt.timedelta(hours=1))
        self.assertEqual(partial["views"]["hot"]["status"], "partial")
        self.assertGreater(partial["views"]["hot"]["missing"], 0)
        self.assertTrue(partial["views"]["hot"]["rows"], "a resolved candidate must survive beside missing metadata")

        incompatible = copy.deepcopy(first)
        incompatible["hot_hours"] = 12
        incompatible["views"]["hot"] = {
            "status": "unavailable", "as_of": None, "baseline": None, "missing": 0, "rows": []
        }
        unavailable = _build(incompatible, fake_get, NOW + dt.timedelta(hours=1), hot_hours=12)
        self.assertEqual(unavailable["views"]["hot"]["status"], "unavailable")
        self.assertEqual(unavailable["views"]["24h"]["status"], "ok")

    def test_retired_schema_1_previous_starts_cold(self):
        from scripts.update import _read_previous
        for schema in (1, 2, 3, 4):
            legacy = dict(copy.deepcopy(EXPECTED), schema=schema)
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "data.json"
                path.write_text(json.dumps(legacy))
                self.assertIsNone(_read_previous(path, fake_get, NOW))

    def test_hn_failure_keeps_prior_discussion_and_never_blocks(self):
        first = _build()
        second = _build(first, _fail_prefixes(HN), NOW + dt.timedelta(hours=1))
        self.assertEqual(second["papers"]["2612.00001"]["hn"], first["papers"]["2612.00001"]["hn"])
        self.assertEqual(second["history"]["hn"], first["history"]["hn"])
        cold = _build(get=_fail_prefixes(HN, BSKY))
        self.assertTrue(all(p["hn"] is None for p in cold["papers"].values()))
        self.assertEqual(cold["history"], {"hn": [], "lobsters": [{"at": NOW.strftime("%Y-%m-%dT%H:%M:%SZ"), "points": {}}], "bsky": []})
        for name, order in (("hot", ["2612.00008", "2612.00001", "2612.00003", "2612.00002"]),
                            ("24h", ["2612.00002", "2612.00008", "2612.00001", "2612.00003"])):
            self.assertEqual([row["id"] for row in cold["views"][name]["rows"]], order)
            self.assertEqual(set(cold["views"][name]["scales"]), {"hf"})
        partial = _build(get=_fail_prefixes(BSKY))  # one social source down: the other still counts
        self.assertEqual(partial["views"]["hot"]["scales"], {"hf": 20, "hn": 42})

    def test_hn_history_measures_points_gained_inside_the_window(self):
        first = _build()
        later = NOW + dt.timedelta(hours=6)
        boosted = [dict(hit) for hit in HN_HITS]
        for hit in boosted:
            hit["points"] += 10 if hit["objectID"] == "9001" else 0
        def get(url):
            if url.startswith(HN + "?"):
                return 200, {}, json.dumps({"hits": boosted}).encode()
            return fake_get(url)
        # Six hours on, the baseline reading is first's own reading: A gained exactly 10 HN points.
        from scripts.update import _story_gains, _story_history
        from scripts.sources import fetch_hn
        stories = fetch_hn(get, later)
        gains = _story_gains(stories, _story_history(first, "hn", later), later - dt.timedelta(hours=6), "points")
        self.assertEqual(gains, {"2612.00001": 10})

    def test_bluesky_history_counts_only_new_engagement(self):
        from test_contract import BSKY_LATEST, BSKY_TOP
        from scripts.update import _story_gains, _story_history
        from scripts.sources import fetch_bsky
        first = _build()
        later = NOW + dt.timedelta(hours=6)
        def get(url):
            sort = "latest" if "sort=latest" in url else "top"
            posts = [dict(p) for p in (BSKY_LATEST if sort == "latest" else BSKY_TOP)]
            for post in posts:
                if post["uri"].endswith("3aaaaaaaaaab2"):
                    post["likeCount"] += 9  # the old post on B gains 9 likes after first's reading
            return 200, {}, json.dumps({"posts": posts}).encode()
        gains = _story_gains(fetch_bsky(get, later), _story_history(first, "bsky", later),
                             later - dt.timedelta(hours=6), "engagement")
        self.assertEqual(gains, {"2612.00002": 9})

    def test_semantic_scholar_is_one_daily_batch_and_failure_keeps_values(self):
        first = _build()
        batches = []
        def counting(url, payload):
            batches.append(payload["ids"])
            return fake_post(url, payload)
        same_day = _build(first, now=NOW + dt.timedelta(hours=1), post=counting)
        self.assertEqual(batches, [])
        self.assertEqual(same_day["papers"]["2612.00001"]["s2"], first["papers"]["2612.00001"]["s2"])
        _build(first, now=NOW + dt.timedelta(hours=10), post=counting)
        self.assertEqual(len(batches), 1)
        self.assertEqual(set(batches[0]), {"ARXIV:" + k for k, p in first["papers"].items() if p["s2"]})
        down = _build(first, now=NOW + dt.timedelta(hours=10), post=lambda url, payload: (429, {}, b""))
        self.assertEqual(down["papers"]["2612.00001"]["s2"], first["papers"]["2612.00001"]["s2"])
        none = _build(post=None)  # no POST transport: Semantic Scholar is skipped, never guessed
        self.assertTrue(all(p["s2"] is None for p in none["papers"].values()))

    def test_schema_5_previous_upgrades_in_place(self):
        from scripts.update import _read_previous
        legacy = copy.deepcopy(EXPECTED)
        legacy["schema"] = 5
        for key in ("aliases", "alias_evidence", "alias_conflicts"):
            legacy.pop(key, None)
        for server in ("biorxiv", "medrxiv"):
            legacy["views"]["new"]["feeds"].pop(server, None)
        for paper in legacy["papers"].values():
            del paper["s2"]
            for key in ("source", "page", "pdf", "fields", "venue"):
                paper.pop(key, None)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "data.json"
            path.write_text(json.dumps(legacy))
            upgraded = _read_previous(path, fake_get, NOW)
        self.assertEqual(upgraded["schema"], 8)
        self.assertEqual(upgraded["history"], EXPECTED["history"])
        self.assertEqual(upgraded["aliases"], {})
        self.assertEqual(upgraded["views"]["new"]["feeds"]["biorxiv"]["status"], "unavailable")
        self.assertTrue(all(p["s2"] is None for p in upgraded["papers"].values()))

    def test_schema_7_public_pair_upgrades_to_schema_8(self):
        from scripts import update
        pub_doc, state_doc = update.split_artifact(EXPECTED)
        pub_doc["schema"] = 7
        pub_doc["weights"] = {"hf": 1.0, "hn": 0.8, "bsky": 0.5}
        for paper in pub_doc["papers"].values():
            del paper["lobsters"], paper["retracted"]
        for feed in ("osf", "pubmed", "europepmc", "ssrn"):
            pub_doc["views"]["new"]["feeds"].pop(feed)
        state_doc["schema"] = 7
        state_doc["history"].pop("lobsters")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "data.json"
            (Path(tmp) / "state.json").write_text(json.dumps(state_doc))
            path.write_text(json.dumps(pub_doc))
            upgraded = update._read_previous(path, fake_get, NOW)
        self.assertEqual(upgraded["schema"], 8)
        self.assertEqual(upgraded["weights"], update.ranking.WEIGHTS)
        self.assertEqual(upgraded["history"]["lobsters"], [])
        self.assertTrue(all(p["retracted"] is False and p["lobsters"] is None
                            for p in upgraded["papers"].values()))
        for feed in ("osf", "pubmed", "europepmc", "ssrn"):
            self.assertEqual(upgraded["views"]["new"]["feeds"][feed]["status"], "unavailable")

    def test_openreview_is_checked_once_per_day_and_capped(self):
        first = _build()
        calls = []
        def counting(url):
            if url.startswith(OPENREVIEW + "?"):
                calls.append(url)
            return fake_get(url)
        same_day = _build(first, counting, NOW + dt.timedelta(hours=1))
        self.assertEqual(calls, [])
        self.assertEqual(same_day["papers"]["2612.00001"]["openreview"], first["papers"]["2612.00001"]["openreview"])
        next_day = _build(first, counting, NOW + dt.timedelta(hours=10))
        self.assertEqual(len(calls), 4)  # "Beyond CS" is too short to match safely and is never sent
        self.assertEqual(next_day["papers"]["2612.00001"]["openreview"]["checked"], "2026-12-12")
        from scripts import update
        with patch.object(update, "OPENREVIEW_LOOKUPS", 1):
            calls.clear()
            _build(first, counting, NOW + dt.timedelta(hours=10))
            self.assertEqual(len(calls), 1)

    def test_quiet_feeds_block_cold_start_unless_allowed(self):
        from scripts.update import build, validate
        with self.assertRaisesRegex(ValueError, "nonempty New edition"):
            build(now=NOW, previous=None, get=_quiet_feeds_get)
        doc = build(now=NOW, previous=None, get=_quiet_feeds_get, allow_quiet_start=True)
        validate(doc)
        self.assertEqual(doc["views"]["hot"]["status"], "partial")
        self.assertEqual(doc["views"]["new"]["rows"], [])
        self.assertEqual({f["status"] for f in doc["views"]["new"]["feeds"].values()}, {"quiet"})

    def test_all_required_sources_failed_blocks_cold_publication(self):
        def failed_everywhere(_url):
            return 503, {}, b"source unavailable"
        with self.assertRaises(ValueError):
            _build(get=failed_everywhere)

    def test_cli_check_and_atomic_write_failure(self):
        from scripts import update
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            fixture = root / "fixture.json"
            fixture.write_text(json.dumps(EXPECTED), encoding="utf-8")
            self.assertEqual(update.main(["--check", str(fixture)]), 0)
            corrupt = root / "corrupt.json"
            corrupt.write_text("{bad json", encoding="utf-8")
            self.assertEqual(update.main(["--check", str(corrupt)]), 1)

            pub_doc, state_doc = update.split_artifact(EXPECTED)
            pub_file = root / "pair.json"
            state_file = root / "pair.state.json"
            pub_file.write_text(json.dumps(pub_doc), encoding="utf-8")
            state_file.write_text(json.dumps(state_doc), encoding="utf-8")
            self.assertEqual(update.main(["--check", str(pub_file), "--state", str(state_file)]), 0)
            self.assertEqual(update.main(["--check", str(pub_file)]), 0)
            bad_state = copy.deepcopy(state_doc)
            bad_state["generation"] = "0" * 32
            bad_state_file = root / "bad.state.json"
            bad_state_file.write_text(json.dumps(bad_state), encoding="utf-8")
            self.assertEqual(update.main(["--check", str(pub_file), "--state", str(bad_state_file)]), 1)

            output = root / "data.json"
            state_out = root / "state.json"
            original = b"keep these exact bytes\x00\n"
            original_state = b"keep state bytes\x00\n"
            output.write_bytes(original)
            state_out.write_bytes(original_state)
            with patch.object(update, "build", return_value=EXPECTED), \
                    patch.object(update.os, "replace", side_effect=OSError("simulated interrupted replace")):
                self.assertEqual(update.main(["--out", str(output)]), 1)
            self.assertEqual(output.read_bytes(), original)
            self.assertEqual(state_out.read_bytes(), original_state)
            self.assertEqual(list(root.glob(".data.json.*")), [])
            self.assertEqual(list(root.glob(".state.json.*")), [])

            real_replace = update.os.replace
            calls = []
            def fail_second_replace(src, dst):
                calls.append((src, dst))
                if len(calls) == 2:
                    raise OSError("simulated second replace failure")
                return real_replace(src, dst)

            with patch.object(update, "build", return_value=EXPECTED), \
                    patch.object(update.os, "replace", side_effect=fail_second_replace):
                self.assertEqual(update.main(["--out", str(output)]), 1)
            self.assertEqual(output.read_bytes(), original)
            self.assertEqual(state_out.read_bytes(), original_state)
            self.assertEqual(list(root.glob(".data.json.*")), [])
            self.assertEqual(list(root.glob(".state.json.*")), [])

            # Also verify rollback unlinks newly created data.json when there was no prior file.
            output.unlink()
            state_out.unlink()
            calls.clear()
            with patch.object(update, "build", return_value=EXPECTED), \
                    patch.object(update.os, "replace", side_effect=fail_second_replace):
                self.assertEqual(update.main(["--out", str(output)]), 1)
            self.assertFalse(output.exists())
            self.assertFalse(state_out.exists())
            self.assertEqual(list(root.glob(".data.json.*")), [])
            self.assertEqual(list(root.glob(".state.json.*")), [])

    def test_cli_write_produces_valid_compact_document(self):
        from scripts import update
        with tempfile.TemporaryDirectory() as td, patch("scripts.sources.get", side_effect=fake_get), \
                patch("scripts.sources.post", side_effect=fake_post):
            output = Path(td) / "data.json"
            state_output = Path(td) / "state.json"
            real_datetime = dt.datetime
            class FrozenDateTime(real_datetime):
                @classmethod
                def now(cls, tz=None):
                    base = NOW if tz is None else NOW.astimezone(tz)
                    return cls(base.year, base.month, base.day, base.hour, base.minute, base.second, base.microsecond, base.tzinfo)
                def astimezone(self, tz=None):
                    base = super().astimezone(tz)
                    return type(self)(base.year, base.month, base.day, base.hour, base.minute, base.second, base.microsecond, base.tzinfo)
                def replace(self, *args, **kwargs):
                    base = super().replace(*args, **kwargs)
                    return type(self)(base.year, base.month, base.day, base.hour, base.minute, base.second, base.microsecond, base.tzinfo)
            with patch.object(update.dt, "datetime", FrozenDateTime):
                self.assertEqual(update.main(["--out", str(output)]), 0)
            expected_pub, expected_state = update.split_artifact(EXPECTED)
            self.assertEqual(json.loads(output.read_text(encoding="utf-8")), expected_pub)
            self.assertEqual(json.loads(state_output.read_text(encoding="utf-8")), expected_state)
            self.assertTrue(output.read_bytes().endswith(b"\n"))
            self.assertTrue(state_output.read_bytes().endswith(b"\n"))
            self.assertEqual(update.main(["--check", str(output), "--state", str(state_output)]), 0)
            self.assertEqual(update.rehydrate(expected_pub, expected_state), EXPECTED)
            feed_output = Path(td) / "feed.xml"
            self.assertTrue(feed_output.exists())
            from xml.etree import ElementTree as ET
            rss_root = ET.fromstring(feed_output.read_bytes())
            self.assertEqual(rss_root.tag, "rss")
            self.assertTrue(rss_root.findall("channel/item"))

            # Non-data.json --out skips feed.xml unless --feed-out is explicitly passed.
            other_out = Path(td) / "snapshot.json"
            custom_feed = Path(td) / "custom.xml"
            with patch.object(update.dt, "datetime", FrozenDateTime):
                self.assertEqual(update.main(["--out", str(other_out)]), 0)
            self.assertFalse((Path(td) / "snapshot.feed.xml").exists())
            with patch.object(update.dt, "datetime", FrozenDateTime):
                self.assertEqual(update.main(["--out", str(other_out), "--feed-out", str(custom_feed)]), 0)
            self.assertEqual(custom_feed.read_bytes(), feed_output.read_bytes())
            with self.assertRaises(SystemExit) as cm:
                update.main(["--check", str(output), "--feed-out", str(custom_feed)])
            self.assertEqual(cm.exception.code, 2)

    def test_schema_6_migration_preserves_gains_and_order(self):
        from scripts import update
        schema_6 = copy.deepcopy(EXPECTED)
        schema_6["schema"] = 6
        for key in ("aliases", "alias_evidence", "alias_conflicts"):
            schema_6.pop(key, None)
        for server in ("biorxiv", "medrxiv"):
            schema_6["views"]["new"]["feeds"].pop(server, None)
        for paper in schema_6["papers"].values():
            for key in ("source", "page", "pdf", "fields", "venue"):
                paper.pop(key, None)

        with tempfile.TemporaryDirectory() as td:
            prev_path = Path(td) / "prev6.json"
            prev_path.write_text(json.dumps(schema_6), encoding="utf-8")
            migrated = update._read_previous(prev_path, fake_get, NOW)

        carried = _build(migrated, _fail_prefixes(COMMITS), NOW + dt.timedelta(hours=4))
        for name in ("hot", "24h"):
            self.assertEqual(carried["views"][name]["rows"], EXPECTED["views"][name]["rows"])
            self.assertEqual(carried["views"][name]["scales"], EXPECTED["views"][name]["scales"])
            self.assertEqual(carried["views"][name]["status"], "carried")
        self.assertEqual(carried["views"]["new"]["rows"], EXPECTED["views"]["new"]["rows"])

        # Migrated HN history is preserved so live scoring measures only new delta (+10), not full points.
        later = NOW + dt.timedelta(hours=6)
        boosted_hits = [dict(hit) for hit in HN_HITS]
        for hit in boosted_hits:
            if hit["objectID"] == "9001":
                hit["points"] += 10
        from test_contract import HOURS, SHA, counters, stamp
        def shifted_get(url):
            if url == COMMITS:
                rows = [{"id": SHA[h], "date": stamp(h - 6), "title": "Upload data.json with huggingface_hub"}
                        for h in HOURS]
                return 200, {}, json.dumps(rows).encode()
            if url == COMMITS + "?cursor=second":
                return 200, {}, b"[]"
            if url.startswith(HN + "?"):
                from urllib.parse import parse_qs, urlsplit
                query = parse_qs(urlsplit(url).query).get("query", [None])[0]
                return 200, {}, json.dumps({"hits": boosted_hits if query == "arxiv.org" else []}).encode()
            if url.startswith(BSKY + "?"):
                return 200, {}, b'{"posts": []}'
            return fake_get(url)

        live = _build(migrated, shifted_get, later)
        hot_by_id = {row["id"]: row for row in live["views"]["hot"]["rows"]}
        self.assertEqual(hot_by_id["2612.00001"]["gains"]["hn"], 10)
        self.assertEqual([r["id"] for r in live["views"]["hot"]["rows"]],
                         ["2612.00001", "2612.00008", "2612.00003", "2612.00002"])

    def test_missing_or_mismatched_companion_state_carries_without_manufacturing_gains(self):
        from scripts import update
        from test_contract import ENTRIES, HOURS, SHA, stamp
        pub_doc, state_doc = update.split_artifact(EXPECTED)
        later = NOW + dt.timedelta(hours=6)

        all_entries = dict(ENTRIES, **{
            "2612.00001": ("Index &amp; Search", "Ada Reed, Sam Xu", "cs.IR", 1, "2026-12-11T00:00:00Z"),
            "2612.00005": ("Untallied &lt;paper&gt;", "Eve Roy", "cs.PL", 1, "2026-12-11T00:00:00Z"),
            "2612.00006": ("Across Fields", "Fatima Kim", "stat.ML", 1, "2026-12-11T00:00:00Z"),
        })

        def atom_all(ids):
            body = ""
            for key in reversed(ids):
                title, author, subject, version, submitted = all_entries[key]
                body += (f'<entry><id>http://arxiv.org/abs/{key}v{version}</id>'
                         f'<published>{submitted}</published><title>{title}</title>'
                         f'<author><name>{author}</name></author><category term="{subject}"/></entry>')
            return '<feed xmlns="http://www.w3.org/2005/Atom">' + body + '</feed>'

        def shifted_get(url):
            if url == COMMITS:
                rows = [{"id": SHA[h], "date": stamp(h - 6), "title": "Upload data.json with huggingface_hub"}
                        for h in HOURS]
                return 200, {}, json.dumps(rows).encode()
            if url == COMMITS + "?cursor=second":
                return 200, {}, b"[]"
            if url.startswith(ATOM + "?"):
                from urllib.parse import parse_qs, urlsplit
                ids = parse_qs(urlsplit(url).query)["id_list"][0].split(",")
                return 200, {}, atom_all([i for i in ids if i in all_entries]).encode()
            if url.startswith(BSKY + "?"):
                return 200, {}, b'{"posts": []}'
            return fake_get(url)

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            pub_path = root / "data.json"
            state_path = root / "state.json"
            pub_path.write_text(json.dumps(pub_doc), encoding="utf-8")

            # Missing companion state: carries views on feed/history outage and never invents HN gains for old stories.
            no_state_prev = update._read_previous(pub_path, fake_get, NOW)
            self.assertEqual(no_state_prev["history"], {"hn": [], "lobsters": [], "bsky": []})
            carried = _build(no_state_prev, _fail_prefixes(COMMITS, ATOM), NOW + dt.timedelta(hours=4))
            for name in ("hot", "24h"):
                self.assertEqual(carried["views"][name], _status_view(EXPECTED["views"][name]))

            live_no_state = _build(no_state_prev, shifted_get, later)
            self.assertEqual(live_no_state["views"]["hot"]["status"], "ok")
            hot_rows = {row["id"]: row for row in live_no_state["views"]["hot"]["rows"]}
            self.assertNotIn("hn", hot_rows["2612.00001"]["gains"])

            # Mismatched companion state generation: falls back cleanly without using mismatched history.
            bad_state = copy.deepcopy(state_doc)
            bad_state["generation"] = "f" * 32
            state_path.write_text(json.dumps(bad_state), encoding="utf-8")
            mismatched_prev = update._read_previous(pub_path, fake_get, NOW)
            self.assertEqual(mismatched_prev["history"], {"hn": [], "lobsters": [], "bsky": []})
            live_mismatched = _build(mismatched_prev, shifted_get, later)
            self.assertEqual(live_mismatched["views"]["hot"]["status"], "ok")
            hot_rows_mismatched = {row["id"]: row for row in live_mismatched["views"]["hot"]["rows"]}
            self.assertNotIn("hn", hot_rows_mismatched["2612.00001"]["gains"])

    def test_story_history_keeps_full_26h_and_4h_buckets_to_170h(self):
        from scripts.update import _story_history
        readings = [
            {"at": (NOW - dt.timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M:%SZ"), "points": {"1": h}}
            for h in range(175, 0, -1)
        ]
        old = {"history": {"hn": readings}}
        kept = _story_history(old, "hn", NOW)
        ages = [int((NOW - dt.datetime.fromisoformat(r["at"].replace("Z", "+00:00"))).total_seconds() // 3600) for r in kept]
        self.assertTrue(all(h in ages for h in range(1, 27)))
        self.assertTrue(all(a <= 170 for a in ages))
        older_buckets = [
            int(dt.datetime.fromisoformat(r["at"].replace("Z", "+00:00")).timestamp()) // (4 * 3600)
            for r in kept
            if (NOW - dt.datetime.fromisoformat(r["at"].replace("Z", "+00:00"))) > dt.timedelta(hours=26)
        ]
        self.assertEqual(len(older_buckets), len(set(older_buckets)))
        self.assertGreaterEqual(len(older_buckets), 34)

    def test_week_view_build_cap_150_carry_and_rehydrate(self):
        from scripts import update
        from scripts.validation import validate
        from test_contract import CS, ML, QUIET, RSS, ATOM, stamp

        week_ids = [f"2612.{300 + i:05d}" for i in range(160)]
        hours = [0, 1, 6, 24, 168]
        shas = {h: f"{h + 700:040x}" for h in hours}

        def get(url):
            if url == COMMITS:
                rows = [{"id": shas[h], "date": stamp(h), "title": "Upload data.json with huggingface_hub"} for h in hours]
                return 200, {}, json.dumps(rows).encode()
            if url == COMMITS + "?cursor=second":
                return 200, {}, b"[]"
            if "/resolve/" in url and url.endswith("/data.json"):
                h = next((hr for hr in hours if url.endswith(f"/{shas[hr]}/data.json")), None)
                if h is None:
                    return fake_get(url)
                if h == 168:
                    rows = [{"arxiv_id": pid, "upvotes": 10} for pid in week_ids]
                elif h in (6, 24):
                    rows = [{"arxiv_id": pid, "upvotes": 100} for pid in week_ids[:5]]
                else:
                    rows = [{"arxiv_id": pid, "upvotes": 200 - idx if idx < 5 else 20 + (160 - idx)}
                            for idx, pid in enumerate(week_ids)]
                return 200, {}, json.dumps(rows).encode()
            if url.startswith(ATOM + "?"):
                from urllib.parse import parse_qs, urlsplit
                ids = parse_qs(urlsplit(url).query)["id_list"][0].split(",")
                entries = "".join(
                    f'<entry><id>http://arxiv.org/abs/{pid}v1</id>'
                    f'<published>2026-12-01T00:00:00Z</published><title>Week Paper {pid}</title>'
                    f'<author><name>Ada</name></author><category term="cs.AI"/>'
                    f'<summary>Summary for {pid}.</summary></entry>'
                    for pid in ids
                )
                return 200, {}, ('<feed xmlns="http://www.w3.org/2005/Atom">' + entries + '</feed>').encode()
            if url.startswith(RSS):
                return 200, {}, (CS if url == RSS + "cs" else (ML if url == RSS + "stat" else QUIET)).encode()
            if url.startswith(HN + "?"):
                return 200, {}, b'{"hits": []}'
            if url.startswith(BSKY + "?"):
                return 200, {}, b'{"posts": []}'
            return fake_get(url)

        prev_hist = {
            "schema": 8,
            "generated_at": (NOW - dt.timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "source": "archive",
            "hot_hours": 6,
            "code_checked_at": None,
            "weights": dict(update.ranking.WEIGHTS),
            "history": {
                "hn": [{"at": stamp(167), "points": {"9999": 5}}],
                "lobsters": [],
                "bsky": [],
            },
            "aliases": {},
            "alias_evidence": [],
            "alias_conflicts": [],
            "papers": {},
            "views": {
                "hot": {"status": "unavailable", "as_of": None, "baseline": None, "missing": 0, "rows": [], "scales": {}},
                "24h": {"status": "unavailable", "as_of": None, "baseline": None, "missing": 0, "rows": [], "scales": {}},
                "new": {"feeds": {s: {"status": "unavailable", "date": None, "checked_at": None, "items": {}, "dates": {}}
                                    if s in ("biorxiv", "medrxiv", "osf", "pubmed", "europepmc", "ssrn")
                                    else {"status": "unavailable", "date": None, "checked_at": None, "items": {}}
                                  for s in update.arxiv.ARCHIVES + ("biorxiv", "medrxiv", "osf", "pubmed", "europepmc", "ssrn")},
                        "rows": []},
            },
        }
        doc = _build(previous=prev_hist, get=get, now=NOW)
        validate(doc)
        self.assertIn("week", doc["views"])
        week = doc["views"]["week"]
        self.assertEqual(week["status"], "ok")
        self.assertEqual(week["as_of"], stamp(0))
        self.assertEqual(week["baseline"], stamp(168))
        self.assertEqual(len(week["rows"]), 150)
        self.assertEqual(doc["papers"][week_ids[10]]["abstract"], f"Summary for {week_ids[10]}.")

        pub, state = update.split_artifact(doc)
        self.assertIn("week", pub["views"])
        self.assertEqual(pub["papers"][week_ids[10]]["abstract"], f"Summary for {week_ids[10]}.")
        self.assertEqual(update.rehydrate(pub, state), doc)

        carried = _build(doc, _fail_prefixes(COMMITS), NOW + dt.timedelta(hours=2))
        self.assertEqual(carried["views"]["week"], _status_view(doc["views"]["week"]))

    def test_europe_pmc_feed_uses_lookback_window_in_build(self):
        seen_urls = []

        def epmc_get(url):
            if url.startswith("https://www.ebi.ac.uk/europepmc/webservices/rest/search?"):
                seen_urls.append(url)
                return 200, {}, json.dumps({
                    "hitCount": 1,
                    "nextCursorMark": None,
                    "resultList": {"result": [{
                        "id": "PPR12345",
                        "source": "PPR",
                        "doi": "10.20944/preprints202612.0001.v1",
                        "title": "Preprint from two days ago",
                        "authorString": "Ada Lovelace",
                        "firstPublicationDate": "2026-12-09",
                        "bookOrReportDetails": {"publisher": "Preprints.org"},
                        "abstractText": "Short abstract. Second sentence.",
                    }]},
                }).encode()
            return fake_get(url)

        doc = _build(get=epmc_get)
        self.assertEqual(len(seen_urls), 1)
        self.assertIn("2026-12-09+TO+2026-12-11", seen_urls[0])
        epmc_feed = doc["views"]["new"]["feeds"]["europepmc"]
        self.assertEqual(epmc_feed["status"], "ok")
        self.assertEqual(epmc_feed["dates"]["doi:10.20944/preprints202612.0001.v1"], "2026-12-09")
        self.assertEqual(doc["papers"]["doi:10.20944/preprints202612.0001.v1"]["abstract"],
                         "Short abstract. Second sentence.")


class PeopleLookupTests(unittest.TestCase):
    NOW = dt.datetime(2026, 12, 14, 0, tzinfo=dt.timezone.utc)

    @staticmethod
    def _get(seen):
        from urllib.parse import parse_qs, urlsplit

        def get(url):
            seen.append(url)
            doi_urls = parse_qs(urlsplit(url).query)["filter"][0].removeprefix("doi:").split("|")
            rows = [{"doi": doi_url, "authorships": [{"author": {
                "id": "https://openalex.org/A5000000001", "display_name": "Jane Doe"}, "institutions": []}]}
                for doi_url in doi_urls]
            return 200, {}, json.dumps({"results": rows}).encode()
        return get

    def test_prior_people_is_carried_when_authors_are_unchanged(self):
        from scripts import update
        prior = {"ids": ["A5000000001", None], "orcid": {}, "institutions": ["MIT"]}
        papers = {"2612.00001": {"authors": "Jane Doe, Bob Ray"}}
        old = {"papers": {"2612.00001": {"authors": "Jane Doe, Bob Ray", "people": copy.deepcopy(prior)}}}
        seen = []
        update._people(papers, self._get(seen), old, self.NOW)
        self.assertEqual(papers["2612.00001"]["people"], prior)
        self.assertEqual(seen, [])

    def test_prior_people_is_dropped_when_authors_change(self):
        from scripts import update
        prior = {"ids": ["A5000000009", None], "orcid": {}, "institutions": []}
        # same count, different people: the old alignment must not be reused
        papers = {"2612.00001": {"authors": "Bob Ray, Jane Doe"}}
        old = {"papers": {"2612.00001": {"authors": "Ann Lee, Bob Ray", "people": prior}}}
        seen = []
        update._people(papers, self._get(seen), old, self.NOW)
        self.assertEqual(len(seen), 1)
        self.assertEqual(papers["2612.00001"]["people"]["ids"], [None, "A5000000001"])

    def test_all_unmatched_prior_is_retried(self):
        from scripts import update
        papers = {"2612.00001": {"authors": "Jane Doe"}}
        old = {"papers": {"2612.00001": {"authors": "Jane Doe", "people": {"ids": [None], "orcid": {}, "institutions": []}}}}
        seen = []
        update._people(papers, self._get(seen), old, self.NOW)
        self.assertEqual(len(seen), 1)
        self.assertEqual(papers["2612.00001"]["people"]["ids"], ["A5000000001"])

    def test_people_reused_from_last_build_record_is_rederived(self):
        from scripts import update
        # earlier build steps copy whole prior records, so papers can arrive with a stale value
        stale = {"ids": [None], "orcid": {}, "institutions": []}
        papers = {"2612.00001": {"authors": "Jane Doe", "people": copy.deepcopy(stale)}}
        old = {"papers": {"2612.00001": {"authors": "Jane Doe", "people": copy.deepcopy(stale)}}}
        seen = []
        update._people(papers, self._get(seen), old, self.NOW)
        self.assertEqual(len(seen), 1)
        self.assertEqual(papers["2612.00001"]["people"]["ids"], ["A5000000001"])

    def test_unmatched_papers_stay_due(self):
        from scripts import update
        papers = {"2612.00001": {"authors": "Bob Ray"}}
        update._people(papers, self._get([]), None, self.NOW)
        self.assertNotIn("people", papers["2612.00001"])

    def test_failed_batch_keeps_other_batches(self):
        from unittest.mock import patch
        from scripts import update
        papers = {f"2612.{i:05d}": {"authors": "Jane Doe"} for i in range(1, 101)}
        good, calls = self._get([]), []

        def flaky(url):
            calls.append(url)
            if len(calls) == 1:
                raise OSError("source unavailable")
            return good(url)

        update._people(papers, flaky, None, self.NOW)
        self.assertEqual(len(calls), 2)
        self.assertEqual(sum("people" in paper for paper in papers.values()), 50)

    def test_lookup_failure_leaves_papers_without_people(self):
        from scripts import update

        def failing(url):
            raise OSError("source unavailable")

        papers = {"2612.00001": {"authors": "Jane Doe"}, "2612.00002": {"authors": "Bob Ray"}}
        update._people(papers, failing, None, self.NOW)
        self.assertNotIn("people", papers["2612.00001"])
        self.assertNotIn("people", papers["2612.00002"])

    def test_people_lookups_are_capped_per_build(self):
        from unittest.mock import patch
        from scripts import update
        papers = {f"2612.0000{i}": {"authors": "Jane Doe"} for i in range(1, 6)}
        seen = []
        with patch.object(update, "PEOPLE_LOOKUPS", 2):
            update._people(papers, self._get(seen), None, self.NOW)
        self.assertEqual(len(seen), 1)
        self.assertEqual(sorted(key for key, paper in papers.items() if "people" in paper),
                         ["2612.00001", "2612.00002"])


if __name__ == "__main__":
    unittest.main()
