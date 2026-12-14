"""Focused schema, invariant, and non-mutation checks for the public artifact."""
import copy
import json
import unittest
from pathlib import Path

from scripts.update import split_artifact
from scripts.validation import validate, validate_pair, validate_public, validate_state


FIXTURE = json.loads(Path(__file__).with_name("expected.json").read_text(encoding="utf-8"))


class ValidationTests(unittest.TestCase):
    def test_fixture_and_input_are_unchanged(self):
        doc = copy.deepcopy(FIXTURE)
        before = copy.deepcopy(doc)
        self.assertIsNone(validate(doc))
        self.assertEqual(doc, before)

    def test_legacy_long_range_scores_remain_readable_for_rebuild(self):
        from datetime import datetime, timedelta, timezone
        from scripts.ranking import score

        doc = copy.deepcopy(FIXTURE)
        as_of = datetime.strptime(doc["views"]["hot"]["as_of"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        paper_id = "2612.00001"
        baseline = (as_of - timedelta(hours=720)).strftime("%Y-%m-%dT%H:%M:%SZ")
        doc["views"]["month"] = {
            "status": "ok",
            "as_of": doc["views"]["hot"]["as_of"],
            "baseline": baseline,
            "missing": 0,
            "rows": [{
                "id": paper_id,
                "score": 0,
                "gains": {"hf": 20, "hn": 20},
                "hf": {"from": baseline, "before": 5, "total": 25},
            }],
            "scales": {"hf": 20, "hn": 20},
        }
        doc["views"]["month"]["rows"][0]["score"] = score(
            doc["views"]["month"]["rows"][0]["gains"],
            doc["views"]["month"]["scales"],
            doc["weights"],
        )
        validate(doc)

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

    def test_schema_8_doi_subjects_and_unclassified_journals(self):
        doc = copy.deepcopy(FIXTURE)
        bio_doi = "doi:10.1101/2026.12.10.100001"
        med_doi = "doi:10.1101/2026.12.10.200001"
        journal_doi = "doi:10.1038/s41586-026-00001-0"
        plain_journal_doi = "doi:10.5555/unclassified-journal"

        doc["papers"][bio_doi] = {
            "title": "Bio Preprint", "authors": "A Author", "subjects": ["biorxiv:neuroscience"],
            "version": 1, "submitted_at": "2026-12-10T00:00:00Z", "checked_at": "2026-12-11T16:17:00Z",
            "code": None, "hn": None, "lobsters": None, "bsky": None, "openreview": None, "s2": None,
            "source": "biorxiv", "page": "https://www.biorxiv.org/content/10.1101/2026.12.10.100001v1",
            "pdf": "https://www.biorxiv.org/content/10.1101/2026.12.10.100001v1.full.pdf",
            "fields": ["biology"], "venue": None, "retracted": False,
        }
        doc["papers"][med_doi] = {
            "title": "Med Preprint", "authors": "B Author", "subjects": ["medrxiv:infectious-diseases"],
            "version": 1, "submitted_at": "2026-12-11T00:00:00Z", "checked_at": "2026-12-11T16:17:00Z",
            "code": None, "hn": None, "lobsters": None, "bsky": None, "openreview": None, "s2": None,
            "source": "medrxiv", "page": "https://www.medrxiv.org/content/10.1101/2026.12.10.200001v1",
            "pdf": "https://www.medrxiv.org/content/10.1101/2026.12.10.200001v1.full.pdf",
            "fields": ["medicine"], "venue": None, "retracted": False,
        }
        doc["papers"][journal_doi] = {
            "title": "Journal Article", "authors": "C Author", "subjects": ["crossref:multidisciplinary"],
            "version": None, "submitted_at": "2026-12-11T00:00:00Z", "checked_at": "2026-12-11T16:17:00Z",
            "code": None, "hn": None, "lobsters": None, "bsky": None, "openreview": None, "s2": None,
            "source": "crossref", "page": "https://doi.org/10.1038/s41586-026-00001-0",
            "pdf": None, "fields": [], "venue": "Nature", "retracted": False,
        }
        doc["papers"][plain_journal_doi] = {
            "title": "Unclassified Journal", "authors": "", "subjects": [],
            "version": None, "submitted_at": None, "checked_at": "2026-12-11T16:17:00Z",
            "code": None, "hn": None, "lobsters": None, "bsky": None, "openreview": None, "s2": None,
            "source": "crossref", "page": "https://doi.org/10.5555/unclassified-journal",
            "pdf": None, "fields": [], "venue": "Journal of Things", "retracted": False,
        }

        aliased_doi = "doi:10.1038/s41586-026-00002-1"
        doc["aliases"] = {aliased_doi: bio_doi}
        doc["alias_evidence"] = [[bio_doi, aliased_doi]]
        doc["views"]["new"]["feeds"]["biorxiv"] = {
            "status": "ok", "date": "2026-12-10", "checked_at": "2026-12-11T16:17:00Z",
            "items": {bio_doi: "new", aliased_doi: "new"},
            "dates": {bio_doi: "2026-12-10", aliased_doi: "2026-12-11"},
        }
        doc["views"]["new"]["feeds"]["medrxiv"] = {
            "status": "ok", "date": "2026-12-11", "checked_at": "2026-12-11T16:17:00Z",
            "items": {med_doi: "new"}, "dates": {med_doi: "2026-12-11"},
        }
        doc["views"]["new"]["feeds"]["stat"]["items"][journal_doi] = "new"
        doc["views"]["new"]["feeds"]["stat"]["items"][plain_journal_doi] = "new"
        from scripts.ranking import new_rows
        doc["views"]["new"]["rows"] = new_rows(doc["views"]["new"]["feeds"], doc["aliases"])
        validate(doc)

        # Reject invalid DOI keys (uppercase or malformed) and empty arXiv subjects.
        bad_doi = copy.deepcopy(doc)
        bad_doi["papers"]["doi:10.5555/UPPER"] = bad_doi["papers"].pop(plain_journal_doi)
        with self.assertRaises(ValueError):
            validate(bad_doi)

        bad_subj = copy.deepcopy(doc)
        bad_subj["papers"][bio_doi]["subjects"] = ["unknown:neuroscience"]
        with self.assertRaises(ValueError):
            validate(bad_subj)

        bad_arxiv = copy.deepcopy(doc)
        bad_arxiv["papers"]["2612.00001"]["subjects"] = []
        with self.assertRaises(ValueError):
            validate(bad_arxiv)

        bad_retracted = copy.deepcopy(doc)
        bad_retracted["papers"][bio_doi]["retracted"] = "yes"
        with self.assertRaises(ValueError):
            validate(bad_retracted)

        bad_lobsters = copy.deepcopy(doc)
        bad_lobsters["papers"][bio_doi]["lobsters"] = {"id": "ABCD", "points": 1, "comments": 0}
        with self.assertRaises(ValueError):
            validate(bad_lobsters)

    def test_public_state_and_pair_validation(self):
        pub, state = split_artifact(FIXTURE)
        pub_before = copy.deepcopy(pub)
        state_before = copy.deepcopy(state)
        self.assertIsNone(validate_public(pub))
        self.assertIsNone(validate_state(state))
        self.assertIsNone(validate_pair(pub, state))
        self.assertEqual(pub, pub_before)
        self.assertEqual(state, state_before)

        # Build-only fields must be stripped from the public artifact.
        for key in ("code_checked_at", "history", "alias_evidence", "alias_conflicts"):
            self.assertNotIn(key, pub)
            leaked = copy.deepcopy(pub)
            leaked[key] = FIXTURE[key]
            with self.assertRaises(ValueError):
                validate_public(leaked)

        for paper in pub["papers"].values():
            self.assertNotIn("checked_at", paper)
            if paper["openreview"] is not None:
                self.assertNotIn("checked", paper["openreview"])
            if paper["s2"] is not None:
                self.assertNotIn("checked", paper["s2"])

        leaked_paper = copy.deepcopy(pub)
        leaked_paper["papers"]["2612.00001"]["checked_at"] = "2026-12-11T16:17:00Z"
        with self.assertRaises(ValueError):
            validate_public(leaked_paper)

        leaked_or = copy.deepcopy(pub)
        leaked_or["papers"]["2612.00001"]["openreview"]["checked"] = "2026-12-11"
        with self.assertRaises(ValueError):
            validate_public(leaked_or)

        leaked_s2 = copy.deepcopy(pub)
        leaked_s2["papers"]["2612.00001"]["s2"]["checked"] = "2026-12-11"
        with self.assertRaises(ValueError):
            validate_public(leaked_s2)

        # Internal fixture cannot pass validate_public, and public cannot pass internal validate.
        with self.assertRaises(ValueError):
            validate_public(copy.deepcopy(FIXTURE))
        with self.assertRaises(ValueError):
            validate(copy.deepcopy(pub))

        # Generation, timestamp, paper set, and enrichment mismatches fail validate_pair.
        bad_gen = copy.deepcopy(state)
        bad_gen["generation"] = "0" * 32
        with self.assertRaises(ValueError):
            validate_pair(pub, bad_gen)

        bad_time = copy.deepcopy(state)
        bad_time["generated_at"] = "2026-12-11T16:18:00Z"
        with self.assertRaises(ValueError):
            validate_pair(pub, bad_time)

        bad_papers = copy.deepcopy(state)
        bad_papers["papers"].pop("2612.00001")
        with self.assertRaises(ValueError):
            validate_pair(pub, bad_papers)

        bad_s2 = copy.deepcopy(state)
        bad_s2["papers"]["2612.00001"]["s2"] = None
        with self.assertRaises(ValueError):
            validate_pair(pub, bad_s2)

        # Invalid state fields fail validate_state.
        bad_state_schema = copy.deepcopy(state)
        bad_state_schema["schema"] = 6
        with self.assertRaises(ValueError):
            validate_state(bad_state_schema)

    def test_abstract_and_week_view_validation(self):
        from datetime import datetime, timedelta, timezone
        from scripts.ranking import score

        doc = copy.deepcopy(FIXTURE)
        doc["papers"]["2612.00001"]["abstract"] = "A concise summary."
        validate(doc)
        pub, state = split_artifact(doc)
        self.assertEqual(pub["papers"]["2612.00001"]["abstract"], "A concise summary.")
        validate_public(pub)
        validate_pair(pub, state)

        for bad_abstract in ("", "  leading space", "double  space", "new\nline", "x" * 401, None, 123):
            bad_doc = copy.deepcopy(doc)
            bad_doc["papers"]["2612.00001"]["abstract"] = bad_abstract
            with self.subTest(bad_abstract=bad_abstract), self.assertRaises(ValueError):
                validate(bad_doc)
            bad_pub = copy.deepcopy(pub)
            bad_pub["papers"]["2612.00001"]["abstract"] = bad_abstract
            with self.subTest(bad_pub_abstract=bad_abstract), self.assertRaises(ValueError):
                validate_public(bad_pub)

        as_of = datetime.strptime(doc["views"]["hot"]["as_of"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        week_only_id = "2612.00099"
        doc["papers"][week_only_id] = copy.deepcopy(doc["papers"]["2612.00001"])
        doc["papers"][week_only_id]["title"] = "Week Only"
        doc["papers"][week_only_id]["code"] = None
        doc["papers"][week_only_id]["hn"] = None
        doc["papers"][week_only_id]["openreview"] = None
        doc["papers"][week_only_id]["s2"] = None
        scales = {"hf": 20}
        gains = {"hf": 10}
        doc["views"]["week"] = {
            "status": "ok",
            "as_of": as_of.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "baseline": (as_of - timedelta(hours=168)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "missing": 0,
            "rows": [{
                "id": week_only_id,
                "score": score(gains, scales, doc["weights"]),
                "gains": gains,
                "hf": {"from": (as_of - timedelta(hours=168)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                       "before": 5, "total": 15},
            }],
            "scales": scales,
        }
        validate(doc)
        pub_w, state_w = split_artifact(doc)
        validate_public(pub_w)
        validate_pair(pub_w, state_w)

        # +/- 6h tolerance is accepted for week, +/- 7h is rejected.
        for offset, should_pass in ((162, True), (174, True), (161, False), (175, False)):
            cand = copy.deepcopy(doc)
            cand["views"]["week"]["baseline"] = (as_of - timedelta(hours=offset)).strftime("%Y-%m-%dT%H:%M:%SZ")
            cand["views"]["week"]["rows"][0]["hf"]["from"] = cand["views"]["week"]["baseline"]
            if should_pass:
                validate(cand)
            else:
                with self.assertRaises(ValueError):
                    validate(cand)

        bad_views = copy.deepcopy(doc)
        bad_views["views"]["month"] = copy.deepcopy(doc["views"]["week"])
        with self.assertRaises(ValueError):
            validate(bad_views)

    def test_people_field_is_optional_and_strictly_validated(self):
        doc = copy.deepcopy(FIXTURE)
        paper_id = next(key for key, paper in doc["papers"].items() if paper["authors"])
        tokens = [t.strip() for t in doc["papers"][paper_id]["authors"].split(",")]
        ids = ["A5000000001"] + [None] * (len(tokens) - 1)
        valid = {"ids": ids, "orcid": {"A5000000001": "0000-0002-1825-0097"}, "institutions": ["MIT"]}
        doc["papers"][paper_id]["people"] = copy.deepcopy(valid)
        self.assertIsNone(validate(doc))

        bad_cases = {
            "wrong ids length": {**valid, "ids": ids + [None]},
            "non-OpenAlex id": {**valid, "ids": ["B123"] + ids[1:]},
            "orcid key not in ids": {**valid, "orcid": {"A5000000009": "0000-0002-1825-0097"}},
            "six institutions": {**valid, "institutions": ["A", "B", "C", "D", "E", "F"]},
            "extra key": {**valid, "extra": 1},
        }
        for label, people in bad_cases.items():
            bad = copy.deepcopy(doc)
            bad["papers"][paper_id]["people"] = people
            with self.subTest(label=label), self.assertRaises(ValueError):
                validate(bad)


if __name__ == "__main__":
    unittest.main()
