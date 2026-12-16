"""Validation for the public Paper News JSON document."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone

from scripts import tex
from scripts.arxiv import ARCHIVES, SUBJECT as _SUBJECT

_ID = re.compile(r"[0-9]{2}(?:0[1-9]|1[0-2])\.[0-9]{4,5}\Z", re.ASCII)
_STAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z\Z", re.ASCII)
_SAFE_COUNT = 9_007_199_254_740_991
_FIELDS = {"computing", "math-stat", "physics", "biology", "medicine", "economics", "engineering"}
_SOURCES = {"arxiv", "biorxiv", "medrxiv", "crossref", "europepmc", "osf", "pubmed", "ssrn"}
_DOI = re.compile(r"doi:10\.[0-9]{4,9}/[\x21-\x7e]+\Z", re.ASCII)
_FEEDS = tuple(ARCHIVES) + ("biorxiv", "medrxiv", "osf", "pubmed", "europepmc", "ssrn")
_NON_ARXIV_PREFIXES = ("biorxiv:", "medrxiv:", "crossref:", "europepmc:", "osf:", "pubmed:")
_GENERATION = re.compile(r"[0-9a-f]{16,64}\Z", re.ASCII)
_OA_AUTHOR = re.compile(r"A[1-9][0-9]{3,11}")
_ORCID = re.compile(r"[0-9]{4}-[0-9]{4}-[0-9]{4}-[0-9]{3}[0-9X]")


def _fail(message: str) -> None:
    raise ValueError(message)


def _keys(value, expected, where):
    if not isinstance(value, dict) or set(value) != set(expected):
        _fail(f"{where} must have exactly {sorted(expected)}")


def _stamp(value, where, nullable=False):
    if value is None and nullable:
        return None
    if not isinstance(value, str) or not _STAMP.fullmatch(value):
        _fail(f"{where} must be a UTC timestamp")
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError as exc:
        raise ValueError(f"{where} is impossible") from exc


def _day(value, where, nullable=False):
    if value is None and nullable:
        return None
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value, re.ASCII):
        _fail(f"{where} must be a calendar date")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{where} is impossible") from exc


def valid_paper_id(value):
    return isinstance(value, str) and bool(_ID.fullmatch(value) or
                                           (_DOI.fullmatch(value) and value == value.lower()))


def _id(value, where):
    if not valid_paper_id(value):
        _fail(f"{where} must be a canonical paper ID")


def _subject_ok(subject, source):
    if not isinstance(subject, str):
        return False
    if source == "arxiv":
        return bool(_SUBJECT.fullmatch(subject))
    if not subject.startswith(_NON_ARXIV_PREFIXES):
        return False
    _, _, rest = subject.partition(":")
    return bool(rest) and not rest.startswith(" ") and " ".join(subject.split()) == subject


def _count(value, where):
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= _SAFE_COUNT:
        _fail(f"{where} must be a safe nonnegative integer")


def _plain(value, where, empty=False):
    if not isinstance(value, str) or (not empty and not value) or " ".join(value.split()) != value:
        _fail(f"{where} must be collapsed plain text")


def _people(people, authors, paper_id):
    where = f"papers[{paper_id}].people"
    _keys(people, ("ids", "orcid", "institutions"), where)
    tokens = [t.strip() for t in authors.split(",")] if authors else []
    ids = people["ids"]
    if not isinstance(ids, list) or len(ids) != min(len(tokens), 50):
        _fail(f"{where}.ids must have one entry per author name")
    for value in ids:
        if value is not None and (not isinstance(value, str) or not _OA_AUTHOR.fullmatch(value)):
            _fail(f"{where}.ids entries must be OpenAlex author IDs or null")
    orcid = people["orcid"]
    if not isinstance(orcid, dict):
        _fail(f"{where}.orcid must be an object")
    for key, value in orcid.items():
        if key not in ids or not isinstance(value, str) or not _ORCID.fullmatch(value):
            _fail(f"{where}.orcid must map listed IDs to ORCID iDs")
    institutions = people["institutions"]
    if not isinstance(institutions, list) or len(institutions) > 5 or len(set(map(str, institutions))) != len(institutions):
        _fail(f"{where}.institutions must be at most 5 unique names")
    for name in institutions:
        _plain(name, f"{where}.institutions")
        if len(name) > 150:
            _fail(f"{where}.institutions entry is too long")


def _paper(record, paper_id, generated, internal=False):
    keys = ("title", "authors", "subjects", "version", "submitted_at", "code", "hn", "lobsters", "bsky",
            "openreview", "s2", "source", "page", "pdf", "fields", "venue", "retracted")
    if internal: keys += ("checked_at",)
    expected = set(keys)
    if isinstance(record, dict) and "publication" in record:
        expected.add("publication")
        pub = record["publication"]
        if pub != "preprint" and (not isinstance(pub, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", pub)
                                  or date.fromisoformat(pub) > generated.date()):
            _fail("invalid publication date")
    if isinstance(record, dict) and "openalex_citations" in record:
        expected.add("openalex_citations")
        _count(record["openalex_citations"], f"papers[{paper_id}].openalex_citations")
    if isinstance(record, dict) and "tex_macros" in record:
        expected.add("tex_macros")
        macros = record["tex_macros"]
        if (record.get("source") != "arxiv" or not record.get("version") or not isinstance(macros, dict)
                or any(not isinstance(k, str) or not tex.NAME.fullmatch(k)
                       or not isinstance(v, str) or not tex.VALUE.fullmatch(v) for k, v in macros.items())):
            _fail(f"papers[{paper_id}].tex_macros is invalid")
    if isinstance(record, dict) and "abstract" in record:
        expected.add("abstract")
    if isinstance(record, dict) and "people" in record:
        expected.add("people")
    _keys(record, expected, f"papers[{paper_id}]")
    s2 = record["s2"]
    if s2 is not None:
        _keys(s2, (("checked", "url", "citations", "influential", "tldr") if internal else ("url", "citations", "influential", "tldr")), f"papers[{paper_id}].s2")
        if internal: _day(s2["checked"], f"papers[{paper_id}].s2.checked")
        if s2["url"] is not None and (not isinstance(s2["url"], str)
                                      or not re.fullmatch(r"https://www\.semanticscholar\.org/paper/[0-9a-f]{40}", s2["url"], re.ASCII)):
            _fail(f"papers[{paper_id}].s2.url must be a Semantic Scholar paper URL")
        for field in ("citations", "influential"):
            if s2[field] is not None:
                _count(s2[field], f"papers[{paper_id}].s2.{field}")
        if s2["tldr"] is not None:
            _plain(s2["tldr"], f"papers[{paper_id}].s2.tldr")
            if len(s2["tldr"]) > 600:
                _fail(f"papers[{paper_id}].s2.tldr is too long")
    bsky = record["bsky"]
    if bsky is not None:
        _keys(bsky, ("post", "engagement"), f"papers[{paper_id}].bsky")
        if not isinstance(bsky["post"], str) or not _BSKY_POST.fullmatch(bsky["post"]):
            _fail(f"papers[{paper_id}].bsky.post must be a did/rkey pair")
        _count(bsky["engagement"], f"papers[{paper_id}].bsky.engagement")
    review = record["openreview"]
    if review is not None:
        _keys(review, (("checked", "forum", "venue") if internal else ("forum", "venue")), f"papers[{paper_id}].openreview")
        if internal: _day(review["checked"], f"papers[{paper_id}].openreview.checked")
        if (review["forum"] is None) != (review["venue"] is None):
            _fail(f"papers[{paper_id}].openreview forum and venue go together")
        if review["forum"] is not None:
            if not isinstance(review["forum"], str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", review["forum"], re.ASCII):
                _fail(f"papers[{paper_id}].openreview.forum must be a forum ID")
            _plain(review["venue"], f"papers[{paper_id}].openreview.venue")
            if len(review["venue"]) > 120:
                _fail(f"papers[{paper_id}].openreview.venue is too long")
    hn = record["hn"]
    if hn is not None:
        _keys(hn, ("id", "points", "comments"), f"papers[{paper_id}].hn")
        if not isinstance(hn["id"], str) or not re.fullmatch(r"[1-9][0-9]{0,11}", hn["id"], re.ASCII):
            _fail(f"papers[{paper_id}].hn.id must be an HN item number")
        _count(hn["points"], f"papers[{paper_id}].hn.points")
        _count(hn["comments"], f"papers[{paper_id}].hn.comments")
    lobsters = record["lobsters"]
    if lobsters is not None:
        _keys(lobsters, ("id", "points", "comments"), f"papers[{paper_id}].lobsters")
        if not isinstance(lobsters["id"], str) or not re.fullmatch(r"[a-z0-9]{4,16}", lobsters["id"], re.ASCII):
            _fail(f"papers[{paper_id}].lobsters.id must be a Lobste.rs story ID")
        _count(lobsters["points"], f"papers[{paper_id}].lobsters.points")
        _count(lobsters["comments"], f"papers[{paper_id}].lobsters.comments")
    if not isinstance(record["retracted"], bool):
        _fail(f"papers[{paper_id}].retracted must be a boolean")
    _plain(record["title"], f"papers[{paper_id}].title")
    _plain(record["authors"], f"papers[{paper_id}].authors", empty=True)
    source = record["source"]
    if source not in _SOURCES:
        _fail(f"papers[{paper_id}].source is invalid")
    subjects = record["subjects"]
    if not isinstance(subjects, list):
        _fail(f"papers[{paper_id}].subjects must be a list")
    if source == "arxiv" and not subjects:
        _fail(f"papers[{paper_id}].subjects must be nonempty")
    for subject in subjects:
        if not _subject_ok(subject, source):
            _fail(f"papers[{paper_id}].subjects contains an invalid classification")
    if subjects != sorted(set(subjects)):
        _fail(f"papers[{paper_id}].subjects must be sorted and unique")
    version = record["version"]
    if version is not None and (not isinstance(version, int) or isinstance(version, bool) or version <= 0):
        _fail(f"papers[{paper_id}].version must be a positive integer or null")
    submitted = _stamp(record["submitted_at"], f"papers[{paper_id}].submitted_at", nullable=True)
    checked = _stamp(record["checked_at"], f"papers[{paper_id}].checked_at") if internal else generated
    if checked > generated or (submitted is not None and submitted > generated):
        _fail(f"papers[{paper_id}] contains a future timestamp")
    code = record["code"]
    if code is not None:
        if not isinstance(code, str):
            _fail(f"papers[{paper_id}].code must be a URL or null")
        # Use the source module's authoritative allowlist and require its canonical form.
        from scripts.sources import safe_code
        if safe_code(code) != code:
            _fail(f"papers[{paper_id}].code is not a canonical safe GitHub URL")
    for field in ("page", "pdf"):
        value = record[field]
        if value is None and field == "pdf": continue
        if not isinstance(value, str) or not re.fullmatch(r"https://[^\s/]+(?:/[^\s]*)?", value, re.ASCII):
            _fail(f"papers[{paper_id}].{field} must be HTTPS")
    fields = record["fields"]
    if not isinstance(fields, list) or not set(fields) <= _FIELDS or fields != sorted(set(fields)):
        _fail(f"papers[{paper_id}].fields contains invalid field slugs")
    if not isinstance(record["venue"], (str, type(None))): _fail(f"papers[{paper_id}].venue must be text or null")
    if record["venue"] is not None: _plain(record["venue"], f"papers[{paper_id}].venue")
    if "abstract" in record:
        _plain(record["abstract"], f"papers[{paper_id}].abstract")
        if len(record["abstract"]) > 400:
            _fail(f"papers[{paper_id}].abstract is too long")
    if "people" in record:
        _people(record["people"], record["authors"], paper_id)


def _ranked(view, name, generated, hot_hours, papers, weights):
    _keys(view, ("status", "as_of", "baseline", "missing", "rows", "scales"), f"views.{name}")
    status = view["status"]
    if status not in ("ok", "partial", "carried", "unavailable"):
        _fail(f"views.{name}.status is invalid")
    missing = view["missing"]
    if not isinstance(missing, int) or isinstance(missing, bool) or missing < 0:
        _fail(f"views.{name}.missing must be a nonnegative integer")
    rows = view["rows"]
    if not isinstance(rows, list):
        _fail(f"views.{name}.rows must be an array")
    scales = view["scales"]
    if not isinstance(scales, dict) or not set(scales) <= set(weights):
        _fail(f"views.{name}.scales must map known sources")
    for source, value in scales.items():
        if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
            _fail(f"views.{name}.scales.{source} must be a positive integer")
    as_of = _stamp(view["as_of"], f"views.{name}.as_of", nullable=True)
    baseline = _stamp(view["baseline"], f"views.{name}.baseline", nullable=True)
    if status == "unavailable":
        if as_of is not None or baseline is not None or missing != 0 or rows or scales:
            _fail(f"views.{name} unavailable status has inconsistent values")
        return set()
    if as_of is None or baseline is None or baseline >= as_of:
        _fail(f"views.{name} requires increasing UTC endpoints")
    if as_of > generated:
        _fail(f"views.{name}.as_of is after generated_at")
    if status == "ok" and missing != 0:
        _fail(f"views.{name} ok status cannot have missing candidates")
    if status == "partial" and (missing == 0 or not rows):
        _fail(f"views.{name} partial status requires rows and missing candidates")
    if status == "carried" and missing > 0 and not rows:
        _fail(f"views.{name} carried status cannot lose its prior rows")
    ranges = {
        "week": (168, timedelta(hours=6)),
        "month": (720, timedelta(hours=24)),
        "3month": (2160, timedelta(days=7)),
        "6month": (4320, timedelta(days=14)),
        "year": (8760, timedelta(days=30)),
    }
    if name in ranges:
        target, tolerance = ranges[name]
    else:
        target, tolerance = (hot_hours if name == "hot" else 24), timedelta(seconds=3600)
    if abs((as_of - baseline) - timedelta(hours=target)) > tolerance:
        _fail(f"views.{name} endpoints are outside nominal tolerance")

    from scripts.ranking import score
    seen = set()
    keys = []
    for index, row in enumerate(rows):
        where = f"views.{name}.rows[{index}]"
        _keys(row, ("id", "score", "gains", "hf"), where)
        paper_id = row["id"]
        _id(paper_id, f"{where}.id")
        if paper_id in seen:
            _fail(f"views.{name} contains duplicate IDs")
        seen.add(paper_id)
        gains = row["gains"]
        if not isinstance(gains, dict) or not gains or not set(gains) <= set(scales):
            _fail(f"{where}.gains must be nonempty and use scaled sources")
        for source, gain in gains.items():
            _count(gain, f"{where}.gains.{source}")
            if gain <= 0:
                _fail(f"{where}.gains.{source} must be positive")
        hf = row["hf"]
        if ("hf" in gains) != (hf is not None):
            _fail(f"{where}.hf detail must accompany an HF gain")
        if hf is not None:
            _keys(hf, ("from", "before", "total"), f"{where}.hf")
            start = _stamp(hf["from"], f"{where}.hf.from")
            if not baseline <= start < as_of:
                _fail(f"{where}.hf.from must be within the comparison interval")
            _count(hf["before"], f"{where}.hf.before")
            _count(hf["total"], f"{where}.hf.total")
            if hf["total"] - hf["before"] != gains["hf"]:
                _fail(f"{where}.hf detail does not match its gain")
        value = row["score"]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value != score(gains, scales, weights):
            _fail(f"{where}.score does not match its gains, scales and weights")
        if paper_id not in papers:
            _fail(f"{where} has no paper metadata")
        keys.append((-value, -gains.get("hf", 0), paper_id))
    if keys != sorted(keys):
        _fail(f"views.{name}.rows are not in canonical score order")
    return seen


_BSKY_POST = re.compile(r"did:(?:plc:[a-z2-7]{24}|web:[a-z0-9.-]{1,253})/[a-z2-7]{13}\Z", re.ASCII)
_STORY_KEY = {"hn": re.compile(r"[1-9][0-9]{0,11}\Z", re.ASCII),
              "lobsters": re.compile(r"[a-z0-9]{4,16}\Z", re.ASCII),
              "bsky": re.compile(r"[a-z2-7]{12}\Z", re.ASCII)}


def _history(history, generated):
    expected = set(_STORY_KEY)
    if isinstance(history, dict) and "retracted" in history:
        expected.add("retracted")
        ids = history["retracted"]
        if not isinstance(ids, list):
            _fail("history.retracted must be an array")
        for key in ids:
            _id(key, "retracted paper ID")
        if sorted(set(ids)) != ids:
            _fail("history.retracted must be sorted and unique")
    if isinstance(history, dict) and "daily" in history:
        expected.add("daily")
        if not isinstance(history["daily"], dict):
            _fail("history.daily must be an object")
        for day, sources in history["daily"].items():
            if _day(day, "history.daily key") > generated.date():
                _fail("future daily observation")
            if not isinstance(sources, dict) or not set(sources) <= set(_STORY_KEY):
                _fail("invalid daily sources")
            for gains in sources.values():
                if not isinstance(gains, dict):
                    _fail("daily gains must be an object")
                for key, gain in gains.items():
                    _id(key, "daily gains key")
                    _count(gain, "daily gain")
    _keys(history, expected, "history")
    for source, pattern in _STORY_KEY.items():
        _readings(history[source], source, pattern, generated)


def _readings(readings, source, pattern, generated):
    if not isinstance(readings, list):
        _fail(f"history.{source} must be an array")
    previous = None
    for index, reading in enumerate(readings):
        where = f"history.{source}[{index}]"
        _keys(reading, ("at", "points"), where)
        at = _stamp(reading["at"], f"{where}.at")
        if at > generated or (previous is not None and at <= previous):
            _fail(f"{where}.at must increase and not be in the future")
        previous = at
        if not isinstance(reading["points"], dict):
            _fail(f"{where}.points must be an object")
        for story, points in reading["points"].items():
            if not isinstance(story, str) or not pattern.fullmatch(story):
                _fail(f"{where}.points keys must be {source} story IDs")
            _count(points, f"{where}.points[{story}]")


def _aliases(aliases, where="aliases"):
    if not isinstance(aliases, dict):
        _fail(f"{where} must be an object")
    for src, dst in aliases.items():
        _id(src, f"{where} key")
        _id(dst, f"{where}[{src}]")
        if src == dst:
            _fail(f"{where} cannot self-alias {src}")
    for src in aliases:
        at, seen = src, set()
        while at in aliases:
            if at in seen:
                _fail(f"{where} contains a cycle")
            seen.add(at)
            at = aliases[at]


def _pairs(pairs, where):
    if not isinstance(pairs, list):
        _fail(f"{where} must be an array")
    for index, pair in enumerate(pairs):
        if not isinstance(pair, list) or len(pair) != 2:
            _fail(f"{where}[{index}] must be a two-item ID list")
        _id(pair[0], f"{where}[{index}][0]")
        _id(pair[1], f"{where}[{index}][1]")
        if pair[0] == pair[1]:
            _fail(f"{where}[{index}] cannot pair an ID with itself")


def _new(view, generated, papers, aliases=None):
    _keys(view, ("feeds", "rows"), "views.new")
    feeds = view["feeds"]
    _keys(feeds, _FEEDS if isinstance(feeds, dict) and "ssrn" in feeds else _FEEDS[:-1], "views.new.feeds")
    for source, feed in feeds.items():
        where = f"views.new.feeds.{source}"
        is_dated = source in ("biorxiv", "medrxiv", "osf", "pubmed", "europepmc", "ssrn")
        expected_keys = ("status", "date", "checked_at", "items", "dates") if is_dated else ("status", "date", "checked_at", "items")
        _keys(feed, expected_keys, where)
        status = feed["status"]
        if status not in ("ok", "quiet", "carried", "unavailable"):
            _fail(f"{where}.status is invalid")
        d = _day(feed["date"], f"{where}.date", nullable=True)
        checked = _stamp(feed["checked_at"], f"{where}.checked_at", nullable=True)
        items = feed["items"]
        if not isinstance(items, dict):
            _fail(f"{where}.items must be an object")
        if is_dated:
            dates = feed["dates"]
            if not isinstance(dates, dict) or set(dates) != set(items):
                _fail(f"{where}.dates must match items keys")
            for pid, pday in dates.items():
                _id(pid, f"{where}.dates key")
                _day(pday, f"{where}.dates[{pid}]")
        if status == "unavailable":
            if d is not None or checked is not None or items:
                _fail(f"{where} unavailable status has inconsistent values")
        else:
            if checked is None or checked > generated:
                _fail(f"{where} requires a nonfuture successful check")
            if status == "ok" and (d is None or not items):
                _fail(f"{where} ok status requires a dated nonempty edition")
            if status == "quiet" and ((d is None) != (not items)):
                _fail(f"{where} quiet status has inconsistent retained contents")
            if status == "carried" and ((d is None) != (not items)):
                _fail(f"{where} carried status has inconsistent retained contents")
        for paper_id, kind in items.items():
            _id(paper_id, f"{where}.items key")
            if kind not in ("new", "cross"):
                _fail(f"{where}.items value must be new or cross")
            canonical = (aliases or {}).get(paper_id, paper_id)
            if canonical not in papers:
                _fail(f"{where}.items references missing paper metadata")
    try:
        from scripts.ranking import new_rows
        expected = new_rows(feeds, aliases)
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("New feed memberships cannot be reconstructed") from exc
    rows = view["rows"]
    if not isinstance(rows, list):
        _fail("views.new.rows must be an array")
    for index, row in enumerate(rows):
        where = f"views.new.rows[{index}]"
        _keys(row, ("id", "date", "kind"), where)
        _id(row["id"], f"{where}.id")
        _day(row["date"], f"{where}.date")
        if row["kind"] not in ("new", "cross"):
            _fail(f"{where}.kind must be new or cross")
        if row["id"] not in papers:
            _fail(f"{where} has no paper metadata")
    if rows != expected:
        _fail("views.new.rows do not match canonical feed reconstruction")
    return {row["id"] for row in rows}


def _validate_body(doc, internal):
    if type(doc["schema"]) is not int or doc["schema"] != 8:
        _fail("unknown schema")
    generated = _stamp(doc["generated_at"], "generated_at")
    if doc["source"] != "archive":
        _fail("source must be archive")
    hot_hours = doc["hot_hours"]
    if type(hot_hours) is not int or hot_hours not in (6, 12, 24):
        _fail("hot_hours must be 6, 12 or 24")
    _aliases(doc["aliases"], "aliases")
    papers = doc["papers"]
    if not isinstance(papers, dict):
        _fail("papers must be an object")
    for paper_id, record in papers.items():
        _id(paper_id, "paper key")
        _paper(record, paper_id, generated, internal=internal)
    views = doc["views"]
    if not isinstance(views, dict):
        _fail("views must be an object")
    optional = {"week", "month", "3month", "6month", "year"}
    if not {"hot", "24h", "new"} <= set(views) or not set(views) <= {"hot", "24h", "new"} | optional:
        _fail("views must contain hot, 24h, and new with optional ranked range views")
    referenced = set()
    from scripts.ranking import WEIGHTS
    if doc["weights"] != WEIGHTS:
        _fail("weights must match the published ranking weights")
    ranked_names = ("hot", "24h") + tuple(name for name in ("week", "month", "3month", "6month", "year") if name in views)
    for name in ranked_names:
        referenced.update(_ranked(views[name], name, generated, hot_hours, papers, doc["weights"]))
    referenced.update(_new(views["new"], generated, papers, doc["aliases"]))
    if set(papers) != referenced:
        _fail("papers must equal the union of IDs in all published rows")
    return generated


def validate(doc) -> None:
    """Raise ValueError unless *doc* satisfies the internal schema-8 contract."""
    _keys(doc, ("schema", "generated_at", "source", "hot_hours", "code_checked_at", "weights",
                "history", "aliases", "alias_evidence", "alias_conflicts", "papers", "views"), "document")
    generated = _validate_body(doc, internal=True)
    code_checked = _stamp(doc["code_checked_at"], "code_checked_at", nullable=True)
    if code_checked is not None and code_checked > generated:
        _fail("code_checked_at is after generated_at")
    _history(doc["history"], generated)
    _pairs(doc["alias_evidence"], "alias_evidence")
    _pairs(doc["alias_conflicts"], "alias_conflicts")


def validate_public(doc) -> None:
    """Raise ValueError unless *doc* satisfies the public schema-8 UI contract."""
    _keys(doc, ("schema", "generation", "generated_at", "source", "hot_hours", "weights",
                "aliases", "papers", "views"), "document")
    if not isinstance(doc["generation"], str) or not _GENERATION.fullmatch(doc["generation"]):
        _fail("generation must be a hex ID")
    _validate_body(doc, internal=False)


def validate_state(state) -> None:
    """Raise ValueError unless *state* satisfies the companion state schema-8 contract."""
    _keys(state, ("schema", "generation", "generated_at", "code_checked_at", "history",
                  "alias_evidence", "alias_conflicts", "papers"), "state")
    if type(state["schema"]) is not int or state["schema"] != 8:
        _fail("unknown state schema")
    if not isinstance(state["generation"], str) or not _GENERATION.fullmatch(state["generation"]):
        _fail("state.generation must be a hex ID")
    generated = _stamp(state["generated_at"], "state.generated_at")
    code_checked = _stamp(state["code_checked_at"], "state.code_checked_at", nullable=True)
    if code_checked is not None and code_checked > generated:
        _fail("state.code_checked_at is after generated_at")
    _history(state["history"], generated)
    _pairs(state["alias_evidence"], "state.alias_evidence")
    _pairs(state["alias_conflicts"], "state.alias_conflicts")
    papers = state["papers"]
    if not isinstance(papers, dict):
        _fail("state.papers must be an object")
    for paper_id, record in papers.items():
        _id(paper_id, "state paper key")
        _keys(record, ("checked_at", "openreview", "s2"), f"state.papers[{paper_id}]")
        checked = _stamp(record["checked_at"], f"state.papers[{paper_id}].checked_at")
        if checked > generated:
            _fail(f"state.papers[{paper_id}].checked_at is after generated_at")
        for field in ("openreview", "s2"):
            _day(record[field], f"state.papers[{paper_id}].{field}", nullable=True)


def validate_pair(public_doc, state_doc) -> None:
    """Raise ValueError unless *public_doc* and *state_doc* form a matching schema-8 pair."""
    validate_public(public_doc)
    validate_state(state_doc)
    if public_doc["generation"] != state_doc["generation"]:
        _fail("public and state generation IDs do not match")
    if public_doc["generated_at"] != state_doc["generated_at"]:
        _fail("public and state generated_at timestamps do not match")
    if set(public_doc["papers"]) != set(state_doc["papers"]):
        _fail("public and state paper sets do not match")
    for paper_id, paper in public_doc["papers"].items():
        state_paper = state_doc["papers"][paper_id]
        if (paper["openreview"] is not None) != (state_paper["openreview"] is not None):
            _fail(f"state openreview timestamp mismatch for {paper_id}")
        if (paper["s2"] is not None) != (state_paper["s2"] is not None):
            _fail(f"state s2 timestamp mismatch for {paper_id}")
