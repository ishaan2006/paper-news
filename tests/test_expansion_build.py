import copy
import datetime as dt
import unittest
from unittest.mock import patch

from scripts import ranking
from scripts.update import _aliases, _eligible_doi_candidates, _limited_rxiv_get, _resolve_dois, _stamp, upgrade_legacy


class ExpansionBuildTests(unittest.TestCase):
    def test_schema_six_upgrade_is_copying_and_adds_arxiv_defaults(self):
        old = {"schema": 6, "papers": {"2612.00001": {
            "subjects": ["cs.AI", "stat.ML"], "checked_at": "2026-12-11T00:00:00Z"}}}
        upgraded = upgrade_legacy(old)
        self.assertEqual(old["schema"], 6)
        self.assertEqual(upgraded["schema"], 8)
        self.assertEqual(upgraded["aliases"], {})
        paper = upgraded["papers"]["2612.00001"]
        self.assertEqual(paper["source"], "arxiv")
        self.assertEqual(paper["page"], "https://arxiv.org/abs/2612.00001")
        self.assertEqual(paper["pdf"], "https://arxiv.org/pdf/2612.00001.pdf")
        self.assertEqual(paper["fields"], ["computing", "math-stat"])
        self.assertIsNone(paper["venue"])
        self.assertIsNone(paper["lobsters"])
        self.assertFalse(paper["retracted"])

    def test_schema_seven_upgrade_adds_v8_defaults(self):
        old = {"schema": 7, "aliases": {"doi:old": "doi:new"},
               "papers": {"2612.00001": {"source": "arxiv"}},
               "views": {"new": {"feeds": {}}}}
        upgraded = upgrade_legacy(old)
        self.assertEqual(old["schema"], 7)
        self.assertEqual(upgraded["schema"], 8)
        self.assertEqual(old["aliases"], {"doi:old": "doi:new"})
        self.assertIsNone(upgraded["papers"]["2612.00001"]["lobsters"])
        self.assertFalse(upgraded["papers"]["2612.00001"]["retracted"])
        self.assertEqual(set(upgraded["views"]["new"]["feeds"]), {"osf", "pubmed", "europepmc", "ssrn"})

    def test_schema_eight_upgrade_is_idempotent(self):
        doc = {"schema": 8, "aliases": {"doi:old": "doi:new"}, "papers": {}}
        self.assertEqual(upgrade_legacy(doc), doc)
        self.assertEqual(doc["aliases"], {"doi:old": "doi:new"})

    def test_canonical_attention_deduplicates_linked_versions(self):
        stories = {
            "doi:preprint": [{"id": "same", "points": 5, "created": 100},
                              {"id": "pre-only", "points": 2, "created": 100}],
            "doi:journal": [{"id": "same", "points": 5, "created": 100},
                            {"id": "journal-only", "points": 7, "created": 100}],
        }
        grouped = ranking.canonical_gains(stories, {"doi:journal": "doi:preprint"})
        self.assertEqual({s["id"] for s in grouped["doi:preprint"]},
                         {"same", "pre-only", "journal-only"})
        self.assertEqual([s["id"] for s in grouped["doi:preprint"]],
                         ["journal-only", "same", "pre-only"])

    def test_two_preprints_claiming_one_journal_are_quarantined(self):
        pre1, pre2, journal = "doi:10.5555/pre1", "doi:10.5555/pre2", "doi:10.5555/journal"
        evidence = [(pre1, journal), (pre2, journal)]
        result = _aliases(None, evidence, {pre1: {"source": "biorxiv"}, pre2: {"source": "medrxiv"}})
        self.assertEqual(result[0], {})
        self.assertEqual(result[2], [[pre1, journal], [pre2, journal]])

    def test_conflicting_journal_arriving_later_removes_old_alias(self):
        pre, one, two = "doi:10.5555/pre", "doi:10.5555/one", "doi:10.5555/two"
        first = _aliases(None, [(pre, one)], {pre: {"source": "biorxiv"}})
        self.assertEqual(first[0], {one: pre})
        second = _aliases({"aliases": first[0], "alias_evidence": first[1],
                           "papers": {pre: {"source": "biorxiv"}}}, [(pre, two)], {})
        self.assertEqual(second[0], {})
        self.assertEqual(second[2], [[pre, one], [pre, two]])

    def test_persisted_orientation_keeps_preprint_canonical_without_fresh_metadata(self):
        pre, journal = "doi:10.5555/pre", "doi:10.5555/journal"
        old = {"aliases": {pre: journal}, "alias_evidence": [[pre, journal]],
               "papers": {pre: {"source": "biorxiv"}}}
        aliases, _evidence, conflicts = _aliases(old, [], {})
        self.assertEqual(aliases, {journal: pre})
        self.assertEqual(conflicts, [])
        stale, _evidence, _conflicts = _aliases({"aliases": {journal: pre}}, [], {})
        self.assertEqual(stale, {})

    def test_explicit_arxiv_identities_can_share_a_journal(self):
        first, second, journal = "2612.00001", "2612.00002", "doi:10.5555/journal"
        aliases, _evidence, conflicts = _aliases(None, [(second, journal), (first, journal)], {})
        self.assertEqual(aliases, {second: first, journal: first})
        self.assertEqual(conflicts, [])

    def test_cycles_are_quarantined_and_aliases_are_direct(self):
        pre, middle, journal = "doi:10.5555/pre", "doi:10.5555/middle", "doi:10.5555/journal"
        aliases, _evidence, conflicts = _aliases(None, [(pre, middle), (middle, journal), (journal, pre)], {})
        self.assertEqual(aliases, {})
        self.assertEqual(len(conflicts), 3)
        aliases, _evidence, conflicts = _aliases(None, [(pre, middle), (middle, journal)], {})
        self.assertEqual(aliases, {middle: pre, journal: pre})
        self.assertEqual(conflicts, [])

    def test_doi_candidates_require_a_real_window_gain(self):
        from datetime import timedelta
        from tests.test_contract import NOW

        base = NOW - timedelta(hours=6)
        stories = {"hn": {
            "doi:10.5555/old": [{"id": "old", "points": 80, "created": int((base - timedelta(hours=1)).timestamp())}],
            "doi:10.5555/flat": [{"id": "flat", "points": 10, "created": int((base - timedelta(hours=1)).timestamp())}],
            "doi:10.5555/mover": [{"id": "mover", "points": 2, "created": int((base + timedelta(seconds=1)).timestamp())}],
        }, "lobsters": None, "bsky": None}
        history = {"hn": [{"at": _stamp(base), "points": {"flat": 10}}], "lobsters": [], "bsky": []}
        selected = {"T": NOW, "Bhot": base, "Bday": base}
        samples = {base: {"paper": 1}, NOW: {"paper": 2}}
        self.assertEqual(_eligible_doi_candidates(stories, history, selected, samples, None, 6),
                         {"doi:10.5555/mover": 2})

    def test_rxiv_budget_reserves_feed_pages_before_detail_lookups(self):
        from tests.test_contract import NOW

        used = {"biorxiv": 0, "medrxiv": 0}
        get = _limited_rxiv_get(lambda _url: (200, {}, b""), "biorxiv", used)
        for page in range(18):
            get(f"https://api.biorxiv.org/page/{page}")
        detail_calls, crossref_calls = [], []

        def lookup(request, server, key, _now):
            request("https://api.biorxiv.org/lookup/" + key)
            detail_calls.append(key)
            return {"title": key}, []

        keys = ("doi:10.5555/a-low", "doi:10.5555/m-mid", "doi:10.5555/z-active")
        with patch("scripts.preprints.lookup_rxiv", side_effect=lookup), \
             patch("scripts.sources.fetch_crossref", side_effect=lambda _get, key, _now: (crossref_calls.append(key) or {"title": key}, [])):
            _resolve_dois({keys[0]: 1, keys[1]: 2, keys[2]: 100},
                          {key: {"biorxiv"} for key in keys},
                          {}, None, NOW, lambda _url: (200, {}, b""), {"biorxiv": get}, {})
        self.assertEqual(detail_calls, [keys[2], keys[1]])
        self.assertEqual(used["biorxiv"], 20)
        self.assertEqual(crossref_calls, [keys[0]])

    def test_unverified_crossref_preprint_cannot_replace_article_then_confirmed_alias_persists(self):
        from scripts import update, sources
        from tests.test_contract import NOW, fake_get

        journal, suggested = "doi:10.1158/0008-5472.can-25-5751", "doi:10.1158/0008-5472.c.8775287"
        preprint = "doi:10.5555/verified-preprint"
        meta = {"title": "Journal article", "authors": "A Author", "subjects": ["crossref:oncology"],
                "version": 1, "submitted_at": "2026-12-11T00:00:00Z", "checked_at": "2026-12-11T16:10:00Z",
                "code": None, "hn": None, "bsky": None, "openreview": None, "s2": None, "source": "crossref",
                "page": "https://doi.org/10.1158/0008-5472.can-25-5751", "pdf": None,
                "fields": ["medicine"], "venue": None}
        pre_meta = dict(meta, title="Verified preprint", source="biorxiv",
                        page="https://www.biorxiv.org/content/10.5555/verified-preprintv1",
                        pdf="https://www.biorxiv.org/content/10.5555/verified-preprintv1.full.pdf")
        calls = []

        def crossref(_get, key, _now):
            calls.append(key)
            if key == suggested:
                raise OSError("source returned 404")
            return dict(meta), [(suggested, journal)]

        def hn(_get, now):
            points = 4 if now == NOW else 9
            row = {"id": "900001", "points": points, "comments": 1, "created": int(NOW.timestamp())}
            return {journal: [row], suggested: [{**row, "id": "900002", "points": 100}]}

        def build(previous, now, confirmed=False):
            stats = {"feeds": {}, "cache_hits": 0, "selected": {}, "raw_counts": {}, "absent_counters": {},
                     "negative_deltas": {}, "short_spans": {}, "candidates": {}, "views": {}, "missing": {}, "excluded": 0}
            quiet = {"status": "quiet", "date": None, "dates": {}, "items": {}}
            feed = {"status": "ok", "date": "2026-12-11", "dates": {preprint: "2026-12-11"},
                    "items": {preprint: "new"}}
            rxiv = (feed, {preprint: dict(pre_meta, checked_at=update._stamp(now))}, [(preprint, journal)]) if confirmed else (quiet, {}, [])
            with patch.object(update.preprints, "fetch_rxiv", side_effect=[rxiv, (quiet, {}, [])]), \
                 patch.object(sources, "fetch_hn", hn), \
                 patch.object(sources, "fetch_bsky", side_effect=OSError("domain unavailable")), \
                 patch.object(sources, "fetch_crossref", side_effect=crossref), \
                 patch.object(sources, "fetch_codes", return_value={}), \
                 patch.object(sources, "fetch_openreview", return_value=None), \
                 patch.object(sources, "fetch_s2", return_value={}), \
                 patch.object(update, "validate"):
                return update._build(now=now, previous=previous, get=fake_get, hot_hours=6,
                                     stats=stats, allow_quiet_start=True, post=lambda *_: (200, {}, b"[]"))

        first = build(None, NOW)
        first_ids = {row["id"] for row in first["views"]["hot"]["rows"]}
        self.assertEqual((first["views"]["hot"]["status"], first["views"]["hot"]["missing"]), ("ok", 0))
        self.assertIn(journal, first_ids)
        self.assertNotIn(suggested, first_ids)
        self.assertEqual(first["papers"][journal]["title"], "Journal article")
        self.assertNotIn(journal, first["aliases"])
        self.assertEqual(first["views"]["hot"]["scales"]["hn"], 20)
        self.assertIn("2612.00001", first_ids)

        second = build(first, NOW + dt.timedelta(hours=1), confirmed=True)
        second_ids = {row["id"] for row in second["views"]["hot"]["rows"]}
        self.assertEqual((second["views"]["hot"]["status"], second["views"]["hot"]["missing"]), ("ok", 0))
        self.assertIn(preprint, second_ids)
        self.assertNotIn(journal, second_ids)
        self.assertEqual(second["aliases"][journal], preprint)
        self.assertEqual(second["papers"][preprint]["title"], "Verified preprint")
        self.assertEqual(second["views"]["hot"]["scales"]["hn"], 20)
        self.assertIn("2612.00001", second_ids)
        self.assertEqual(calls, [suggested, journal, suggested])

        offline = _aliases({"alias_evidence": second["alias_evidence"], "papers": second["papers"]}, [], {})[0]
        self.assertEqual(offline[journal], preprint)

    def test_new_feed_uses_per_paper_dates(self):
        feeds = {"biorxiv": {"date": "2026-12-10", "dates": {
            "doi:10.1/a": "2026-12-09", "doi:10.1/b": "2026-12-10"},
            "items": {"doi:10.1/a": "new", "doi:10.1/b": "new"}}}
        rows = ranking.new_rows(feeds, {"doi:10.1/a": "doi:10.1/canonical"})
        self.assertEqual({row["id"]: row["date"] for row in rows},
                         {"doi:10.1/canonical": "2026-12-09", "doi:10.1/b": "2026-12-10"})

    def test_two_builds_carry_a_failed_feed_and_apply_delayed_alias_evidence(self):
        from scripts import update, sources
        from tests.test_contract import A, NOW, fake_get

        pre, journal, unsupported = "doi:10.5555/preprint", "doi:10.5555/journal", "doi:10.5555/unsupported"
        metadata = {"title": "A preprint", "authors": "A Author", "subjects": ["biorxiv:neuroscience"],
                    "version": 1, "submitted_at": "2026-12-11T00:00:00Z", "checked_at": "2026-12-11T16:10:00Z",
                    "code": None, "hn": None, "bsky": None, "openreview": None, "s2": None,
                    "source": "biorxiv", "page": "https://www.biorxiv.org/content/10.5555/preprintv1",
                    "pdf": "https://www.biorxiv.org/content/10.5555/preprintv1.full.pdf",
                    "fields": ["biology"], "venue": None}
        journal_meta = dict(metadata, title="Journal article", source="crossref",
                            page="https://doi.org/10.5555/journal", pdf=None, subjects=["crossref:biology"])
        entries = {pre: [{"id": "900001", "points": 4, "comments": 1, "created": int(NOW.timestamp()), "server": "biorxiv"}],
                   journal: [{"id": "900001", "points": 4, "comments": 1, "created": int(NOW.timestamp())}]}
        for index in range(40):
            key = f"doi:10.5555/old{index:02d}"
            entries[key] = [{"id": str(910000 + index), "points": 30,
                             "comments": 1, "created": int(NOW.timestamp()) - 36 * 3600}]
        entries[unsupported] = [{"id": "920001", "points": 99, "comments": 1, "created": int(NOW.timestamp())}]
        crossref_calls = []

        def rxiv(_get, server, now):
            if server == "medrxiv" and now > NOW:
                raise OSError("one feed down")
            if server == "medrxiv":
                return {"status": "quiet", "date": None, "dates": {}, "items": {}}, {}, []
            item = {"status": "ok", "date": "2026-12-11", "dates": {pre: "2026-12-11"}, "items": {pre: "new"}}
            evidence = [(pre, journal)] if now > NOW else []
            return item, {pre: dict(metadata, checked_at=update._stamp(now))}, evidence

        def hn(_get, now):
            return {key: [dict(rows[0], points=4 if now == NOW else 9)] for key, rows in entries.items()}

        def crossref(_get, key, _now):
            crossref_calls.append(key)
            if key == unsupported:
                return None, []
            return journal_meta, []

        def build(previous, now):
            stats = {"feeds": {}, "cache_hits": 0, "selected": {}, "raw_counts": {}, "absent_counters": {},
                     "negative_deltas": {}, "short_spans": {}, "candidates": {}, "views": {}, "missing": {}, "excluded": 0}
            with patch.object(update.preprints, "fetch_rxiv", side_effect=rxiv), \
                 patch.object(sources, "fetch_hn", hn), \
                 patch.object(sources, "fetch_bsky", side_effect=OSError("domain unavailable")), \
                 patch.object(sources, "fetch_crossref", side_effect=crossref), \
                 patch.object(sources, "fetch_codes", return_value={}), \
                 patch.object(sources, "fetch_openreview", return_value=None), \
                 patch.object(sources, "fetch_s2", return_value={}), \
                 patch.object(update, "validate"):
                return update._build(now=now, previous=previous, get=fake_get, hot_hours=6,
                                     stats=stats, allow_quiet_start=True, post=lambda *_: (200, {}, b"[]"))

        first = build(None, NOW)
        self.assertEqual(set(crossref_calls), {unsupported, journal})
        self.assertEqual(len(crossref_calls), 2)
        self.assertNotIn(unsupported, {row["id"] for row in first["views"]["hot"]["rows"]})
        self.assertEqual(first["views"]["hot"]["scales"]["hn"], 20)
        self.assertIn(journal, {row["id"] for row in first["views"]["hot"]["rows"]})
        crossref_calls.clear()
        second = build(first, NOW + dt.timedelta(hours=1))
        self.assertEqual(crossref_calls, [unsupported])
        self.assertEqual(second["views"]["new"]["feeds"]["medrxiv"]["status"], "carried")
        self.assertEqual(second["aliases"][journal], pre)
        second_ids = [row["id"] for row in second["views"]["hot"]["rows"]]
        self.assertIn(pre, second_ids)
        self.assertNotIn(journal, second_ids)
        self.assertEqual(second["papers"][pre]["hn"], {"id": "900001", "points": 9, "comments": 1})
        self.assertEqual(len(second_ids), len(set(second_ids)))
        first_hf = {row["id"]: row["hf"] for row in first["views"]["hot"]["rows"] if row["hf"]}
        second_hf = {row["id"]: row["hf"] for row in second["views"]["hot"]["rows"] if row["hf"]}
        self.assertIn(A, first_hf)
        self.assertEqual(first_hf, second_hf)

    def test_semantic_scholar_normalizes_alias_evidence_lists(self):
        import json
        from scripts import update
        from scripts.validation import validate
        from tests.test_contract import A, B, EXPECTED, NOW, S2_RECORDS

        doc = copy.deepcopy(EXPECTED)
        for key in (A, B):
            doc["papers"][key]["s2"] = None
        doc["alias_evidence"] = [[B, "doi:10.5555/beta"]]

        def post(_url, payload):
            rows = []
            for raw in payload["ids"]:
                key = raw.removeprefix("ARXIV:")
                row = copy.deepcopy(S2_RECORDS[key])
                row["externalIds"]["DOI"] = "10.5555/alpha" if key == A else "10.5555/beta"
                rows.append(row)
            return 200, {}, json.dumps(rows).encode()

        update._semantic_scholar(doc["papers"], [B, A], None, NOW, post, doc["alias_evidence"], doc["aliases"])
        self.assertEqual(doc["alias_evidence"], [[A, "doi:10.5555/alpha"], [B, "doi:10.5555/beta"]])
        for pair in doc["alias_evidence"]:
            self.assertIsInstance(pair, list)
            self.assertEqual(len(pair), 2)
        validate(doc)
        public_doc, state_doc = update.split_artifact(doc)
        self.assertEqual(state_doc["alias_evidence"], doc["alias_evidence"])
        self.assertEqual(public_doc["schema"], 8)

    def test_resolve_dois_openalex_enrichment_and_failure_fallback(self):
        import json
        from scripts import sources, update
        from tests.test_contract import NOW

        empty_doi = "doi:10.5555/empty-subjects"
        already_doi = "doi:10.5555/has-subjects"
        cached_doi = "doi:10.5555/cached-empty"
        base_meta = {
            "title": "Study", "authors": "A Author", "subjects": [], "version": None,
            "submitted_at": "2026-12-11T00:00:00Z", "checked_at": update._stamp(NOW),
            "code": None, "source": "crossref", "page": "https://doi.org/10.5555/x",
            "pdf": None, "fields": [], "venue": "Journal",
        }
        old = {"papers": {cached_doi: dict(base_meta, page="https://doi.org/10.5555/cached-empty")}}
        priorities = {empty_doi: 10, already_doi: 5, cached_doi: 2}

        def crossref(_get, key, _now):
            if key == already_doi:
                return dict(base_meta, subjects=["crossref:Biology"], fields=["biology"]), []
            return dict(base_meta, page="https://doi.org/" + key[4:]), []

        def openalex_get(url):
            self.assertEqual(update._source_class(url), "openalex")
            self.assertIn("10.5555%2Fempty-subjects", url)
            self.assertNotIn("has-subjects", url)
            self.assertNotIn("cached-empty", url)
            return 200, {}, json.dumps({"results": [{
                "doi": "https://doi.org/10.5555/empty-subjects",
                "primary_topic": {
                    "field": {"display_name": "Medicine"},
                    "subfield": {"display_name": "Public Health, Environmental and Occupational Health"},
                },
            }]}).encode()

        with patch.object(sources, "fetch_crossref", side_effect=crossref):
            resolved, unresolved, _ = _resolve_dois(
                priorities, {}, {}, old, NOW, openalex_get, {}, {})
        self.assertEqual(unresolved, set())
        self.assertEqual(resolved[empty_doi]["subjects"], [
            "crossref:Medicine",
            "crossref:Public Health, Environmental and Occupational Health",
        ])
        self.assertEqual(resolved[empty_doi]["fields"], ["medicine"])
        self.assertEqual(resolved[already_doi]["subjects"], ["crossref:Biology"])
        self.assertEqual(resolved[cached_doi]["subjects"], [])

        with patch.object(sources, "fetch_crossref", side_effect=crossref), \
             self.assertLogs(update.LOG, level="WARNING") as logs:
            resolved_fallback, unresolved_fallback, _ = _resolve_dois(
                {empty_doi: 10}, {}, {}, None, NOW, lambda _url: (503, {}, b""), {}, {})
        self.assertEqual(unresolved_fallback, set())
        self.assertEqual(resolved_fallback[empty_doi]["subjects"], [])
        self.assertEqual(resolved_fallback[empty_doi]["fields"], [])
        self.assertTrue(any("OpenAlex" in msg for msg in logs.output))

    def test_abstract_preservation_across_resolve_and_doi_lookup(self):
        from scripts import sources, update
        from tests.test_contract import NOW

        old = {"papers": {
            "2612.00001": {
                "title": "Old", "authors": "A", "subjects": ["cs.AI"], "version": 1,
                "submitted_at": "2026-12-10T00:00:00Z", "checked_at": "2026-12-11T00:00:00Z",
                "code": None, "abstract": "Prior arXiv abstract.",
            },
            "doi:10.5555/doi1": {
                "title": "DOI Old", "authors": "B", "subjects": ["crossref:Biology"], "version": None,
                "submitted_at": "2026-12-10T00:00:00Z", "checked_at": "2026-12-01T00:00:00Z",
                "code": None, "source": "crossref", "page": "https://doi.org/10.5555/doi1",
                "pdf": None, "fields": ["biology"], "venue": "Journal",
                "abstract": "Prior DOI abstract.",
            },
        }}
        fresh_rss = {
            "2612.00001": {
                "title": "Newer", "authors": "A", "subjects": ["cs.AI"], "version": 2,
                "submitted_at": None, "checked_at": update._stamp(NOW), "code": None,
            },
            "2612.00002": {
                "title": "Fresh Abs", "authors": "B", "subjects": ["cs.AI"], "version": 1,
                "submitted_at": None, "checked_at": update._stamp(NOW), "code": None,
                "abstract": "Fresh RSS abstract.",
            },
            "2612.00003": {
                "title": "Empty Abs", "authors": "C", "subjects": ["cs.AI"], "version": 1,
                "submitted_at": None, "checked_at": update._stamp(NOW), "code": None,
                "abstract": "",
            },
        }
        resolved, unresolved = update._resolve(["2612.00001", "2612.00002", "2612.00003"], fresh_rss, old, NOW, [], lambda _u: (404, {}, b""))
        self.assertEqual(unresolved, set())
        self.assertEqual(resolved["2612.00001"]["abstract"], "Prior arXiv abstract.")
        self.assertEqual(resolved["2612.00002"]["abstract"], "Fresh RSS abstract.")
        self.assertNotIn("abstract", resolved["2612.00003"])

        doi_meta = {
            "title": "DOI Fresh", "authors": "B", "subjects": ["crossref:Biology"], "version": None,
            "submitted_at": "2026-12-10T00:00:00Z", "checked_at": update._stamp(NOW),
            "code": None, "source": "crossref", "page": "https://doi.org/10.5555/doi1",
            "pdf": None, "fields": ["biology"], "venue": "Journal",
        }
        with patch.object(sources, "fetch_crossref", return_value=(dict(doi_meta), [])):
            res_dois, _, _ = _resolve_dois({"doi:10.5555/doi1": 10}, {}, {}, old, NOW, lambda _u: (404, {}, b""), {}, {})
        self.assertEqual(res_dois["doi:10.5555/doi1"]["abstract"], "Prior DOI abstract.")

        with patch.object(sources, "fetch_crossref", return_value=(dict(doi_meta, abstract="Fresh DOI abstract."), [])):
            res_dois_fresh, _, _ = _resolve_dois({"doi:10.5555/doi1": 10}, {}, {}, old, NOW, lambda _u: (404, {}, b""), {}, {})
        self.assertEqual(res_dois_fresh["doi:10.5555/doi1"]["abstract"], "Fresh DOI abstract.")

    def test_eligible_doi_candidates_include_week_window(self):
        from datetime import timedelta
        from tests.test_contract import NOW

        bhot = NOW - timedelta(hours=6)
        bweek = NOW - timedelta(days=7)
        stories = {"hn": {
            "doi:10.5555/week-mover": [{"id": "777", "points": 25, "created": int((bweek + timedelta(hours=1)).timestamp())}],
        }, "lobsters": None, "bsky": None}
        history = {"hn": [{"at": _stamp(bhot), "points": {"777": 25}}, {"at": _stamp(bweek), "points": {"777": 5}}], "lobsters": [], "bsky": []}
        selected = {"T": NOW, "Bhot": bhot, "Bday": bhot, "Bweek": bweek}
        samples = {bweek: {"paper": 1}, bhot: {"paper": 1}, NOW: {"paper": 2}}
        self.assertEqual(_eligible_doi_candidates(stories, history, selected, samples, None, 6),
                         {"doi:10.5555/week-mover": 20})

    def test_resolve_dois_circuit_breaks_rxiv_down_and_rescues_via_openalex_fallback(self):
        import json
        from scripts import preprints, sources, update
        from tests.test_contract import NOW

        bio1, bio2, med1 = "doi:10.1101/bio1", "doi:10.1101/bio2", "doi:10.1101/med1"
        priorities = {bio1: 30, bio2: 20, med1: 10}
        hints = {bio1: {"biorxiv"}, bio2: {"biorxiv"}, med1: {"medrxiv"}}
        old = {"papers": {
            bio1: {
                "title": "Old Bio1", "authors": "A", "subjects": [], "version": None,
                "submitted_at": "2026-12-01T00:00:00Z", "checked_at": "2026-12-01T00:00:00Z",
                "code": None, "source": "biorxiv", "page": "https://doi.org/10.1101/bio1",
                "pdf": None, "fields": [], "venue": None, "abstract": "Saved bio1 abstract.",
            },
        }}
        rxiv_calls = []

        def fake_lookup(_get, server, key, _now):
            rxiv_calls.append((server, key))
            if server == "biorxiv":
                raise OSError("biorxiv timed out")
            return {
                "title": "Med1", "authors": "M", "subjects": ["medrxiv:epidemiology"], "version": 1,
                "submitted_at": "2026-12-10T00:00:00Z", "checked_at": update._stamp(NOW),
                "code": None, "source": "medrxiv", "page": "https://www.medrxiv.org/content/10.1101/med1v1",
                "pdf": None, "fields": ["medicine"], "venue": None,
            }, []

        oa_calls = []

        def openalex_get(url):
            oa_calls.append(url)
            return 200, {}, json.dumps({"results": [{
                "doi": "https://doi.org/10.1101/bio1",
                "title": "Rescued Bio1",
                "type": "preprint",
                "publication_date": "2026-12-09",
                "authorships": [{"author": {"display_name": "Ada Lovelace"}}],
                "primary_topic": {"field": {"display_name": "Biology"}},
                "primary_location": {"source": {"display_name": "bioRxiv"}},
                "best_oa_location": None,
                "is_retracted": False,
            }]}).encode()

        rxiv_gets = {"biorxiv": lambda _u: (200, {}, b""), "medrxiv": lambda _u: (200, {}, b"")}
        with patch.object(preprints, "lookup_rxiv", side_effect=fake_lookup), \
             patch.object(sources, "fetch_crossref", return_value=(None, [])), \
             self.assertLogs(update.LOG, level="WARNING"):
            resolved, unresolved, _ = _resolve_dois(
                priorities, hints, {}, old, NOW, openalex_get, rxiv_gets, {})

        self.assertEqual(rxiv_calls, [("biorxiv", bio1), ("medrxiv", med1)])
        self.assertEqual(len(oa_calls), 1)
        self.assertIn(bio1, resolved)
        self.assertIn(med1, resolved)
        self.assertEqual(resolved[bio1]["title"], "Rescued Bio1")
        self.assertEqual(resolved[bio1]["abstract"], "Saved bio1 abstract.")
        self.assertEqual(resolved[bio1]["fields"], ["biology"])
        self.assertEqual(unresolved, {bio2})

        with patch.object(preprints, "lookup_rxiv", side_effect=OSError("down")), \
             patch.object(sources, "fetch_crossref", return_value=(None, [])), \
             self.assertLogs(update.LOG, level="WARNING") as logs:
            res_err, unres_err, _ = _resolve_dois(
                {bio1: 10}, {bio1: {"biorxiv"}}, {}, None, NOW, lambda _u: (503, {}, b""), rxiv_gets, {})
        self.assertEqual(res_err, {})
        self.assertEqual(unres_err, {bio1})
        self.assertTrue(any("OpenAlex fallback" in msg for msg in logs.output))


if __name__ == "__main__":
    unittest.main()
