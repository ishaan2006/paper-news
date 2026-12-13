"""Paper News artifact builder and command line interface."""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import gzip
import json
import logging
import os
from pathlib import Path
import tempfile
import time
from urllib.parse import urlencode, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

from scripts import arxiv, ranking, sources
from scripts.validation import validate

LOG = logging.getLogger(__name__)
HOT_HOURS = 6
UTC = dt.timezone.utc
EASTERN = ZoneInfo("America/New_York")
ATOM_URL = "https://export.arxiv.org/api/query"
MAX_ARTIFACT = 16 << 20
_DEFER_BUILD_SUMMARY = False
_LAST_BUILD_SUMMARY = None


def _stamp(value):
    return value.astimezone(UTC).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_stamp(value):
    if not isinstance(value, str):
        raise ValueError("timestamp must be text")
    try:
        result = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("invalid timestamp") from exc
    if result.tzinfo is None or _stamp(result) != value:
        raise ValueError("timestamp must be canonical UTC seconds")
    return result.astimezone(UTC)


def _previous_view(old, name, hours, now):
    if not isinstance(old, dict):
        return None
    view = old.get("views", {}).get(name)
    if not isinstance(view, dict) or view.get("status") not in ("ok", "partial", "carried"):
        return None
    try:
        end, base = _parse_stamp(view["as_of"]), _parse_stamp(view["baseline"])
        if end > now or base >= end or end > _parse_stamp(old["generated_at"]):
            return None
        if name == "hot" and old.get("hot_hours") != hours:
            return None
        rows = copy.deepcopy(view["rows"])
        return {"status": "carried", "as_of": view["as_of"], "baseline": view["baseline"],
                "missing": view["missing"], "rows": rows, "scales": copy.deepcopy(view["scales"])}
    except (KeyError, TypeError, ValueError):
        return None


def _failed_view(old, name, hours, now):
    return _previous_view(old, name, hours, now) or {
        "status": "unavailable", "as_of": None, "baseline": None, "missing": 0, "rows": [], "scales": {}}


def _merge_rss(by_source):
    """Merge fresh source metadata; the first archive listing a paper keeps title and creator unless a later one has a newer version."""
    result = {}
    for source in arxiv.ARCHIVES:
        for key, item in by_source.get(source, {}).items():
            old = result.get(key)
            if old is None:
                result[key] = copy.deepcopy(item)
                continue
            ov, nv = old.get("version") or 0, item.get("version") or 0
            subjects = sorted(set(old.get("subjects", [])) | set(item.get("subjects", [])))
            chosen = copy.deepcopy(item if nv > ov else old)
            chosen["subjects"] = subjects
            if not chosen.get("authors"):
                chosen["authors"] = old.get("authors") or item.get("authors", "")
            if (chosen.get("version") or 0) < max(ov, nv):
                chosen["version"] = max(ov, nv)
            chosen["submitted_at"] = old.get("submitted_at") or item.get("submitted_at")
            result[key] = chosen
    return result


def _edition(previous, source, now, get):
    """Fetch a feed independently, applying same-day reuse and carryover."""
    prior = None
    if previous:
        prior = previous.get("views", {}).get("new", {}).get("feeds", {}).get(source)
    today = now.astimezone(EASTERN).date().isoformat()
    if isinstance(prior, dict) and prior.get("status") == "ok" and prior.get("date") == today:
        ed = copy.deepcopy(prior)
        return ed, {}, True
    try:
        edition, papers = arxiv.fetch_rss(get, source, now)
        announced = edition.get("date")
        if announced and prior and prior.get("date") and announced < prior["date"]:
            raise ValueError("RSS edition regressed")
        if edition["status"] == "quiet":
            if prior:
                edition["date"] = prior.get("date")
                edition["items"] = copy.deepcopy(prior.get("items", {}))
            edition["checked_at"] = _stamp(now)
        else:
            edition["checked_at"] = _stamp(now)
        return edition, papers, False
    except (ValueError, OSError) as exc:
        LOG.warning("%s feed failed: %s", source, exc)
        if prior:
            kept = copy.deepcopy(prior)
            kept["status"] = "carried"
        else:
            kept = {"status": "unavailable", "date": None, "checked_at": None, "items": {}}
        return kept, {}, False


HISTORY_HOURS = 26
STORY_SOURCES = {"hn": "points", "bsky": "engagement"}  # source -> the count each story accumulates
OPENREVIEW_LOOKUPS = 20  # per build; ranked papers are checked at most once per UTC day


def _story_history(old, source, now):
    """Previous readings (story ID -> count) of *source* newer than the longest window plus tolerance."""
    readings = (old or {}).get("history", {}).get(source, [])
    keep = []
    for reading in readings:
        at = _parse_stamp(reading["at"])
        if at < now and now - at <= dt.timedelta(hours=HISTORY_HOURS):
            keep.append(copy.deepcopy(reading))
    return keep


def _story_gains(stories_by_paper, history, base, field):
    """Count gained since *base*: stories absent from the baseline reading count from zero
    only if they were posted after it; otherwise their earlier count is unknown and skipped."""
    near = [r for r in history if abs(_parse_stamp(r["at"]) - base) <= dt.timedelta(hours=1)]
    reading = min(near, key=lambda r: (abs(_parse_stamp(r["at"]) - base), r["at"]))["points"] if near else {}
    cutoff = base.timestamp()
    gains = {}
    for key, stories in stories_by_paper.items():
        gain = 0
        for story in stories:
            if story["id"] in reading:
                gain += max(0, story[field] - reading[story["id"]])
            elif story["created"] > cutoff:
                gain += story[field]
        if gain > 0:
            gains[key] = gain
    return gains


def _semantic_scholar(papers, order, old, now, post):
    """One batch per build for ranked papers not checked today; failures keep the last values."""
    today = _stamp(now)[:10]
    prior = (old or {}).get("papers", {})
    for key in papers:
        papers[key]["s2"] = copy.deepcopy(prior.get(key, {}).get("s2"))
    due = [key for key in order if not papers[key]["s2"] or papers[key]["s2"]["checked"] != today][:500]
    if post is None or not due:
        return
    try:
        found = sources.fetch_s2(post, due)
    except (OSError, ValueError) as exc:
        LOG.warning("optional Semantic Scholar lookup failed: %s", exc)
        return
    empty = {"url": None, "citations": None, "influential": None, "tldr": None}
    for key in due:
        papers[key]["s2"] = {"checked": today, **(found.get(key) or empty)}


def _openreview(papers, order, old, now, get):
    """Attach venue badges to ranked papers, re-checking each at most once per UTC day."""
    today = _stamp(now)[:10]
    prior = (old or {}).get("papers", {})
    budget, failures = OPENREVIEW_LOOKUPS, 0
    for key in papers:
        papers[key]["openreview"] = copy.deepcopy(prior.get(key, {}).get("openreview"))
    for key in order:
        cached = papers[key]["openreview"]
        if cached and cached["checked"] == today:
            continue
        if budget <= 0 or failures >= 3:
            break
        budget -= 1
        try:
            match = sources.fetch_openreview(get, papers[key]["title"])
        except (OSError, ValueError) as exc:
            failures += 1
            LOG.warning("OpenReview lookup failed: %s", exc)
            continue
        papers[key]["openreview"] = {"checked": today, "forum": match and match["forum"],
                                     "venue": match and match["venue"]}


def _atom_batches(ids):
    ids = sorted(ids)
    batches = []
    while ids:
        batch = ids[:50]
        while len(batch) > 1:
            query = urlencode({"id_list": ",".join(batch), "max_results": len(batch)})
            if len(ATOM_URL + "?" + query) <= 1800:
                break
            batch = batch[:len(batch)//2]
        batches.append(batch)
        ids = ids[len(batch):]
    return batches


def _resolve(ids, fresh_rss, previous, now, preferred_order, get):
    old_papers = previous.get("papers", {}) if isinstance(previous, dict) else {}
    output = {}
    unresolved = set()
    for key in ids:
        if key in fresh_rss:
            value = copy.deepcopy(fresh_rss[key])
            prior = old_papers.get(key)
            if prior:
                pv, nv = prior.get("version") or 0, value.get("version") or 0
                if pv > nv:
                    value = copy.deepcopy(prior)
                else:
                    value["submitted_at"] = prior.get("submitted_at") or value.get("submitted_at")
            output[key] = value
        elif key in old_papers:
            try:
                age = now - _parse_stamp(old_papers[key]["checked_at"])
            except (KeyError, ValueError, TypeError):
                age = dt.timedelta.max
            if age < dt.timedelta(days=7):
                output[key] = copy.deepcopy(old_papers[key])
            else:
                unresolved.add(key)
        else:
            unresolved.add(key)
    ordered = [key for key in preferred_order if key in unresolved]
    ordered.extend(sorted(unresolved - set(ordered)))
    for index, batch in enumerate(_atom_batches(ordered)):
        if index >= 25:
            break
        try:
            returned = arxiv.fetch_atom(get, batch, now)
            for key, value in returned.items():
                prior = old_papers.get(key)
                if prior:
                    pv, nv = prior.get("version") or 0, value.get("version") or 0
                    if pv > nv:
                        value = copy.deepcopy(prior)
                    else:
                        value["submitted_at"] = prior.get("submitted_at") or value.get("submitted_at")
                output[key] = value
                unresolved.discard(key)
        except (OSError, ValueError) as exc:
            LOG.warning("Atom batch failed (%d IDs): %s", len(batch), exc)
    return output, unresolved


def _source_class(url):
    """Classify a request without retaining its query or full URL."""
    parts = urlsplit(url)
    path = parts.path
    if parts.hostname == "rss.arxiv.org":
        return "rss_" + path.rsplit("/", 1)[-1]
    if parts.hostname == "export.arxiv.org":
        return "atom"
    if "/commits/" in path:
        return "commit_listing"
    if "/daily-papers-stats/resolve/" in path:
        return "archive_snapshot"
    if "/daily-papers/resolve/" in path:
        return "code"
    if "/api/query" in path:
        return "atom"
    if parts.hostname == "hn.algolia.com":
        return "hn"
    if parts.hostname == "api.bsky.app":
        return "bsky"
    if parts.hostname == "api2.openreview.net":
        return "openreview"
    return "other"


def _log_build_summary(stats):
    """Write one compact, credential-free summary line for a build attempt."""
    LOG.info(
        "build_summary build_at=%s result=%s views=%s selected=%s raw_counts=%s "
        "candidates=%s absent_counters=%s negative_deltas=%s short_spans=%s "
        "excluded=%s missing=%s source_calls=%s source_retries=%s feeds=%s "
        "cache_hits=%s output_bytes=%s gzip_bytes=%s written=%s elapsed=%.3fs",
        stats.get("build_at"), stats.get("result", "failed"),
        json.dumps(stats.get("views", {}), sort_keys=True, separators=(",", ":")),
        json.dumps(stats.get("selected", {}), sort_keys=True, separators=(",", ":")),
        json.dumps(stats.get("raw_counts", {}), sort_keys=True, separators=(",", ":")),
        json.dumps(stats.get("candidates", {}), sort_keys=True, separators=(",", ":")),
        json.dumps(stats.get("absent_counters", {}), sort_keys=True, separators=(",", ":")),
        json.dumps(stats.get("negative_deltas", {}), sort_keys=True, separators=(",", ":")),
        json.dumps(stats.get("short_spans", {}), sort_keys=True, separators=(",", ":")),
        stats.get("excluded", 0), json.dumps(stats.get("missing", {}), sort_keys=True, separators=(",", ":")),
        json.dumps(stats.get("source_calls", {}), sort_keys=True, separators=(",", ":")),
        json.dumps(stats.get("source_retries", {}), sort_keys=True, separators=(",", ":")),
        json.dumps(stats.get("feeds", {}), sort_keys=True, separators=(",", ":")),
        stats.get("cache_hits", 0), stats.get("output_bytes", 0), stats.get("gzip_bytes", 0),
        stats.get("written", False), stats.get("elapsed", 0.0))


def build(*, now, previous, get, hot_hours=6, allow_quiet_start=False, post=None):
    """Build the public document and always report the run's source evidence."""
    global _LAST_BUILD_SUMMARY
    started = time.monotonic()
    now = now.astimezone(UTC).replace(microsecond=0) if now.tzinfo else now
    stats = {"build_at": _stamp(now) if now.tzinfo else str(now), "selected": {},
             "raw_counts": {}, "candidates": {}, "absent_counters": {},
             "negative_deltas": {}, "short_spans": {}, "views": {},
             "missing": {}, "excluded": 0, "feeds": {}, "source_calls": {},
             "source_retries": {}, "cache_hits": 0, "output_bytes": 0,
             "gzip_bytes": 0, "written": False}
    budget_before = dict(getattr(sources, "_budget", {}) or {})

    def tracked_get(url):
        category = _source_class(url)
        calls = stats["source_calls"]
        calls[category] = calls.get(category, 0) + 1
        return get(url)

    try:
        doc = _build(now=now, previous=previous, get=tracked_get, hot_hours=hot_hours, stats=stats,
                     allow_quiet_start=allow_quiet_start, post=post)
        payload = (json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")
        stats["output_bytes"] = len(payload)
        stats["gzip_bytes"] = len(gzip.compress(payload, mtime=0))
        stats["result"] = "ok"
        return doc
    except Exception as exc:
        stats["result"] = "failed:" + type(exc).__name__
        raise
    finally:
        budget_after = dict(getattr(sources, "_budget", {}) or {})
        for provider, key in (("huggingface", "hub"), ("arxiv", "arxiv")):
            attempts = max(0, budget_after.get(key, 0) - budget_before.get(key, 0))
            logical = sum(count for category, count in stats["source_calls"].items()
                          if (provider == "arxiv") == category.startswith(("rss_", "atom")))
            retries = max(0, attempts - logical)
            if attempts or logical:
                stats["source_retries"][provider] = retries
        stats["elapsed"] = time.monotonic() - started
        _LAST_BUILD_SUMMARY = stats
        if not _DEFER_BUILD_SUMMARY:
            _log_build_summary(stats)


def _build(*, now, previous, get, hot_hours, stats, allow_quiet_start=False, post=None):
    """Build the public document, isolating independent provider failures."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    now = now.astimezone(UTC).replace(microsecond=0)
    if hot_hours not in (6, 12, 24):
        raise ValueError("hot_hours must be 6, 12, or 24")
    old = copy.deepcopy(previous) if previous is not None else None
    feeds, rss_meta = {}, {}
    cache_hits = 0
    for source in arxiv.ARCHIVES:
        feeds[source], rss_meta[source], reused = _edition(old, source, now, get)
        cache_hits += int(reused)
        stats["feeds"][source] = {"status": feeds[source]["status"], "date": feeds[source]["date"]}
    stats["cache_hits"] = cache_hits

    # Discussion sources are optional: a failure removes their contribution and never blocks a build.
    stories, histories = {}, {}
    for source, fetch in (("hn", sources.fetch_hn), ("bsky", sources.fetch_bsky)):
        try:
            stories[source] = fetch(get, now)
        except (OSError, ValueError) as exc:
            LOG.warning("optional %s lookup failed: %s", source, exc)
            stories[source] = None
        histories[source] = _story_history(old, source, now)

    samples, endpoint_sha = {}, {}
    selected = {"T": None, "P": None, "Bhot": None, "Bday": None}
    try:
        commits = sources.commits(get, now, now - dt.timedelta(hours=30))
        selected = ranking.select([t for t, _ in commits], now, hot_hours)
        sha_by_time = {t: sha for t, sha in commits}
        stats["selected"] = {
            name: ({"time": _stamp(value), "sha": sha_by_time.get(value)} if value is not None else None)
            for name, value in selected.items()
        }
        required = sorted({t for t in selected.values() if t is not None})
        for endpoint in required:
            try:
                samples[endpoint] = sources.fetch_counts(get, sha_by_time[endpoint])
                endpoint_sha[endpoint] = sha_by_time[endpoint]
                stats["raw_counts"][_stamp(endpoint)] = len(samples[endpoint])
            except (OSError, ValueError) as exc:
                LOG.warning("archive snapshot failed at %s: %s", _stamp(endpoint), exc)
        if selected["T"] not in samples or now - selected["T"] > dt.timedelta(hours=3):
            raise ValueError("latest archive reading missing or stale")
    except (OSError, ValueError) as exc:
        LOG.warning("archive history unavailable: %s", exc)
        selected = {"T": None, "P": None, "Bhot": None, "Bday": None}

    provisional, scales = {}, {}
    endpoints = {"hot": (selected["T"], selected["Bhot"]),
                 "24h": (selected["T"], selected["Bday"])}
    for name, (end, base) in endpoints.items():
        if end is None or base is None or end not in samples or base not in samples:
            provisional[name] = None
            continue
        prior_view = _previous_view(old, name, hot_hours if name == "hot" else 24, now)
        if prior_view and end < _parse_stamp(prior_view["as_of"]):
            # A valid cached view is a monotonic source clock for this window.
            provisional[name] = None
            continue
        if not ranking.usable(samples, end, base):
            provisional[name] = None
            continue
        end_values, base_values = samples[end], samples[base]
        stats["absent_counters"][name] = sum(key not in end_values for key in base_values)
        stats["negative_deltas"][name] = sum(end_values[key] < value for key, value in base_values.items()
                                               if key in end_values)
        interiors = [t for t in (selected["P"],) if t in samples]
        if name == "24h" and hot_hours != 24:
            if selected["Bhot"] in samples:
                interiors.append(selected["Bhot"])
        hf_rows = ranking.rank(samples, end, base, interiors)
        base_text = _stamp(base)
        stats["short_spans"][name] = sum(row["from"] > base_text for row in hf_rows)
        by_source = {"hf": {row["id"]: row["total"] - row["before"] for row in hf_rows}}
        for source, field in STORY_SOURCES.items():
            if stories[source] is not None:
                by_source[source] = _story_gains(stories[source], histories[source], base, field)
        combined, scales[name] = ranking.combine(by_source)
        detail = {row["id"]: {k: row[k] for k in ("from", "before", "total")} for row in hf_rows}
        provisional[name] = [dict(row, hf=detail.get(row["id"])) for row in combined]
        stats["candidates"][name] = len(provisional[name])

    positive_order = []
    positions = {}
    for name in ("hot", "24h"):
        rows = provisional[name] or []
        for pos, row in enumerate(rows):
            positions[row["id"]] = min(pos, positions.get(row["id"], pos))
    positive_order = sorted(positions, key=lambda key: (positions[key], key))
    ids = set(positive_order)
    retained_ids = set()
    for feed in feeds.values():
        ids.update(feed["items"])
        retained_ids.update(feed["items"])
    # A carried view remains a published reference and keeps its prior metadata.
    for name, hours in (("hot", hot_hours), ("24h", 24)):
        if provisional[name] is None:
            carried = _previous_view(old, name, hours, now)
            if carried:
                ids.update(row["id"] for row in carried["rows"])
                retained_ids.update(row["id"] for row in carried["rows"])
    fresh = _merge_rss(rss_meta)
    papers, unresolved = _resolve(ids, fresh, old, now, positive_order, get)
    if old:
        for key in retained_ids:
            if key not in papers and key in old.get("papers", {}):
                papers[key] = copy.deepcopy(old["papers"][key])

    views = {}
    for name, (end, base) in endpoints.items():
        hours = hot_hours if name == "hot" else 24
        candidate = provisional[name]
        if candidate is None:
            views[name] = _failed_view(old, name, hours, now)
            stats["views"][name] = {"status": views[name]["status"], "as_of": views[name]["as_of"],
                                    "baseline": views[name]["baseline"]}
            stats["missing"][name] = views[name]["missing"]
            continue
        kept, missing = [], 0
        for row in candidate:
            key = row["id"]
            if key in unresolved:
                missing += 1
                continue
            paper = papers.get(key)
            if paper is None:
                missing += 1
                continue
            if not paper.get("subjects"):
                stats["excluded"] += 1
                continue
            kept.append(copy.deepcopy(row))
        if candidate and not kept and missing:
            views[name] = _failed_view(old, name, hours, now)
            stats["views"][name] = {"status": views[name]["status"], "as_of": views[name]["as_of"],
                                    "baseline": views[name]["baseline"]}
            stats["missing"][name] = views[name]["missing"]
            continue
        views[name] = {"status": "partial" if missing else "ok",
                       "as_of": _stamp(end), "baseline": _stamp(base),
                       "missing": missing, "rows": kept, "scales": scales[name]}
        stats["views"][name] = {"status": views[name]["status"], "as_of": views[name]["as_of"],
                                "baseline": views[name]["baseline"]}
        stats["missing"][name] = missing

    # New membership is edition based, never vote based.
    feeds_out = {key: feeds[key] for key in arxiv.ARCHIVES}
    new_rows = ranking.new_rows(feeds_out)
    referenced = {row["id"] for name in ("hot", "24h") for row in views[name]["rows"]}
    referenced.update(row["id"] for row in new_rows)
    papers = {key: papers[key] for key in sorted(referenced) if key in papers}

    code_checked = old.get("code_checked_at") if old else None
    should_fetch_code = not code_checked or code_checked[:10] != _stamp(now)[:10]
    if should_fetch_code:
        try:
            codes = sources.fetch_codes(get)
            for key, paper in papers.items():
                paper["code"] = codes.get(key)
            code_checked = _stamp(now)
        except (OSError, ValueError) as exc:
            LOG.warning("optional code lookup failed: %s", exc)
            for key, paper in papers.items():
                prior = old.get("papers", {}).get(key, {}) if old else {}
                paper["code"] = sources.safe_code(prior.get("code"))
    else:
        for key, paper in papers.items():
            prior = old.get("papers", {}).get(key, {}) if old else {}
            paper["code"] = sources.safe_code(prior.get("code"))

    display = {"hn": ("id", "points", "comments"), "bsky": ("post", "engagement")}
    for key, paper in papers.items():
        for source, fields in display.items():
            if stories[source] is not None:
                best = (stories[source].get(key) or [None])[0]
                # a zero-engagement post (typically an announcement bot) is not worth a link
                paper[source] = {k: best[k] for k in fields} if best and best[STORY_SOURCES[source]] > 0 else None
            else:
                paper[source] = (old.get("papers", {}).get(key, {}) if old else {}).get(source)
    for source, field in STORY_SOURCES.items():
        if stories[source] is not None:
            # shortcut: history rides in the public artifact (~100 KB); split it out if payload matters
            histories[source].append({"at": _stamp(now), "points": {
                story["id"]: story[field] for entries in stories[source].values() for story in entries}})
    ranked_order = [row["id"] for name in ("hot", "24h") for row in views[name]["rows"] if row["id"] in papers]
    _openreview(papers, list(dict.fromkeys(ranked_order)), old, now, get)
    _semantic_scholar(papers, list(dict.fromkeys(ranked_order)), old, now, post)

    doc = {"schema": 6, "generated_at": _stamp(now), "source": "archive",
           "hot_hours": hot_hours, "code_checked_at": code_checked,
           "weights": dict(ranking.WEIGHTS), "history": histories,
           "papers": papers,
           "views": {"hot": views["hot"], "24h": views["24h"],
                     "new": {"feeds": feeds_out, "rows": new_rows}}}
    if old is None:
        if any(doc["views"][name]["status"] not in ("ok", "partial")
               or doc["views"][name]["as_of"] is None for name in ("hot", "24h")):
            raise ValueError("cold start requires both ranked comparisons with real endpoints")
        # a first build may land on a quiet weekend; New fills on the next announcement
        if not allow_quiet_start and not any(feed["status"] in ("ok", "quiet") and feed["items"]
                   for feed in feeds_out.values()):
            raise ValueError("cold start requires at least one nonempty New edition")
    # Drop rows whose metadata is unavailable; this also protects the exact union invariant.
    for name in ("hot", "24h"):
        view = doc["views"][name]
        if view["rows"]:
            view["rows"] = [r for r in view["rows"] if r["id"] in papers]
    validate(doc)
    return doc


def _read_previous(path, get, now):
    if path is None:
        return None
    text = str(path)
    if text.startswith("https://"):
        parts = urlsplit(text)
        query = parts.query + ("&" if parts.query else "") + urlencode({"_": int(now.timestamp())})
        url = urlunsplit((parts.scheme, parts.netloc, parts.path, query, ""))
        status, _, body = get(url)
        if status == 404:
            return None
        if status != 200:
            raise ValueError(f"previous artifact returned HTTP {status}")
        if len(body) > MAX_ARTIFACT:
            raise ValueError("previous artifact exceeds size limit")
        try:
            value = json.loads(body.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise ValueError("invalid previous artifact") from exc
    else:
        raw = Path(path).read_bytes()
        if len(raw) > MAX_ARTIFACT:
            raise ValueError("previous artifact exceeds size limit")
        try:
            value = json.loads(raw.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise ValueError("invalid previous artifact") from exc
    if isinstance(value, dict) and value.get("schema") == 5 and isinstance(value.get("papers"), dict):
        # schema 6 only adds Semantic Scholar context; upgrade in place to keep HN/Bluesky history
        for paper in value["papers"].values():
            if isinstance(paper, dict):
                paper.setdefault("s2", None)
        value["schema"] = 6
    if isinstance(value, dict) and value.get("schema") in (1, 2, 3, 4):
        # older schemas lack all-archive feeds (1), HN (2), weighted rows (3) or Bluesky/OpenReview (4)
        LOG.warning("previous artifact uses retired schema %s; starting cold", value["schema"])
        return None
    validate(value)
    if _parse_stamp(value["generated_at"]) > now:
        raise ValueError("previous artifact is from the future")
    return value


def _atomic_write(path, doc):
    payload = (json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")
    if len(payload) > MAX_ARTIFACT:
        raise ValueError("output exceeds 16 MiB")
    validate(doc)
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(mode="wb", dir=destination.parent, prefix="." + destination.name + ".", suffix=".tmp", delete=False) as stream:
            tmp = Path(stream.name)
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        check = json.loads(tmp.read_text(encoding="utf-8"))
        validate(check)
        os.replace(tmp, destination)
        tmp = None
    finally:
        if tmp is not None:
            try: tmp.unlink()
            except FileNotFoundError: pass


def main(argv=None):
    global _DEFER_BUILD_SUMMARY, _LAST_BUILD_SUMMARY
    parser = argparse.ArgumentParser(prog="python -m scripts.update")
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--probe", action="store_true")
    modes.add_argument("--check", metavar="FILE")
    modes.add_argument("--out", metavar="FILE")
    parser.add_argument("--prev")
    parser.add_argument("--allow-quiet-start", action="store_true", help="allow a first build while every arXiv feed is quiet")
    args = parser.parse_args(argv)
    if (args.prev or args.allow_quiet_start) and not args.out:
        parser.error("--prev and --allow-quiet-start are valid only with --out")
    logging.basicConfig(level=logging.INFO, stream=__import__("sys").stderr,
                        format="%(levelname)s %(message)s")
    now = dt.datetime.now(UTC).replace(microsecond=0)
    _LAST_BUILD_SUMMARY = None
    try:
        if args.probe:
            from scripts import probe
            report = probe.run(now=now, get=sources.get)
            print(json.dumps(report, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
            return 0 if report.get("ok") else 1
        if args.check:
            raw = Path(args.check).read_bytes()
            if len(raw) > MAX_ARTIFACT: raise ValueError("artifact exceeds 16 MiB")
            doc = json.loads(raw.decode("utf-8"))
            validate(doc)
            print("valid")
            return 0
        previous = _read_previous(args.prev, sources.get, now)
        _DEFER_BUILD_SUMMARY = True
        doc = build(now=now, previous=previous, get=sources.get, hot_hours=HOT_HOURS,
                    allow_quiet_start=args.allow_quiet_start, post=sources.post)
        _atomic_write(args.out, doc)
        if _LAST_BUILD_SUMMARY is not None:
            _LAST_BUILD_SUMMARY["written"] = True
            _log_build_summary(_LAST_BUILD_SUMMARY)
        _DEFER_BUILD_SUMMARY = False
        return 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        LOG.error("update failed: %s", exc)
        if _LAST_BUILD_SUMMARY is not None:
            _log_build_summary(_LAST_BUILD_SUMMARY)
        _DEFER_BUILD_SUMMARY = False
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
