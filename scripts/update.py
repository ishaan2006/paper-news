"""Paper News artifact builder and command line interface."""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import gzip
import json
import logging
import os
import re
from pathlib import Path
import tempfile
import time
from urllib.parse import urlencode, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

from scripts import arxiv, europe_pmc_pilot, feed, paper_ids, preprints, ranking, sources, tex
from scripts.validation import valid_paper_id, validate, validate_pair, validate_public, validate_state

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
            abstract = chosen.get("abstract") or old.get("abstract") or item.get("abstract")
            if isinstance(abstract, str) and abstract:
                chosen["abstract"] = abstract
            else:
                chosen.pop("abstract", None)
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
        if prior and prior.get("checked_at"):
            kept = copy.deepcopy(prior)
            kept["status"] = "carried"
        else:
            kept = {"status": "unavailable", "date": None, "checked_at": None, "items": {}}
        return kept, {}, False


def _prior_feed(previous, source):
    return previous.get("views", {}).get("new", {}).get("feeds", {}).get(source) if previous else None


def _rxiv_edition(previous, server, now, get):
    prior = _prior_feed(previous, server)
    try:
        today = _stamp(now)[:10]
        yesterday = _stamp(now - dt.timedelta(days=1))[:10]
        # Once yesterday has been read in full after midnight, only today's pages can grow.
        if (prior and prior.get("status") in ("ok", "carried") and (prior.get("checked_at") or "")[:10] == today
                and yesterday in prior["dates"].values()):
            edition, papers, evidence = preprints.fetch_rxiv(get, server, now, today_only=True)
            for key, day in prior["dates"].items():
                if day == yesterday:
                    edition["items"][key] = "new"
                    edition["dates"][key] = day
            edition.update(date=max(edition["dates"].values()), status="ok")
        else:
            edition, papers, evidence = preprints.fetch_rxiv(get, server, now)
        edition.update(checked_at=_stamp(now), status=edition.get("status", "ok"))
        return edition, papers, evidence, False
    except (OSError, ValueError) as exc:
        LOG.warning("%s feed failed: %s", server, exc)
        kept = copy.deepcopy(prior) if prior else {
            "status": "unavailable", "date": None, "checked_at": None, "items": {}, "dates": {}}
        if prior and prior.get("checked_at"):
            kept["status"] = "carried"
        return kept, {}, [], False


def _dated_edition(previous, source, fetch, now):
    """Reuse daily editions except SSRN, whose registrations arrive throughout the day."""
    prior = _prior_feed(previous, source)
    today = _stamp(now)[:10]
    if (source != "ssrn" and isinstance(prior, dict) and prior.get("status") == "ok"
            and (prior.get("checked_at") or "")[:10] == today):
        return copy.deepcopy(prior), {}, True
    try:
        edition, papers = fetch()
        edition["checked_at"] = _stamp(now)
        edition.setdefault("dates", {})
        return edition, papers, False
    except (OSError, ValueError) as exc:
        LOG.warning("%s feed failed: %s", source, exc)
        kept = copy.deepcopy(prior) if prior else {
            "status": "unavailable", "date": None, "checked_at": None, "items": {}, "dates": {}}
        if prior and prior.get("checked_at"):
            kept["status"] = "carried"
        return kept, {}, False


HISTORY_HOURS = 178
STORY_SOURCES = {"hn": "points", "lobsters": "points", "bsky": "engagement"}  # source -> the count each story accumulates
OPENREVIEW_LOOKUPS = 20  # per build; ranked papers are checked at most once per UTC day
PEOPLE_LOOKUPS = 500
RXIV_REQUESTS = 20  # per server per build, including edition pages and DOI lookups


def _story_history(old, source, now):
    """Previous readings (story ID -> count) of *source*, full within 26h and 4h-bucketed through the weekly baseline tolerance."""
    readings = (old or {}).get("history", {}).get(source, [])
    full_window = dt.timedelta(hours=26)
    max_window = dt.timedelta(hours=HISTORY_HOURS)
    thinned = {}
    recent = []
    for reading in readings:
        at = _parse_stamp(reading["at"])
        age = now - at
        if at < now and age <= max_window:
            if age <= full_window:
                recent.append(copy.deepcopy(reading))
            else:
                bucket = int(at.timestamp()) // (4 * 3600)
                thinned[bucket] = copy.deepcopy(reading)
    return [thinned[b] for b in sorted(thinned)] + recent


def _story_gains(stories_by_paper, history, base, field, tolerance=dt.timedelta(hours=1), *, metrics=None, end=None):
    """Count gained since *base*: stories absent from the baseline reading count from zero
    only if they were posted after it; otherwise their earlier count is unknown and skipped."""
    near = [r for r in history if abs(_parse_stamp(r["at"]) - base) <= tolerance]
    baseline = min(near, key=lambda r: (abs(_parse_stamp(r["at"]) - base), r["at"])) if near else None
    reading = baseline["points"] if baseline else {}
    measured = _parse_stamp(baseline["at"]).timestamp() if baseline else None
    cutoff = base.timestamp()
    gains = {}
    for key, stories in stories_by_paper.items():
        gain = net = reliability = 0
        for story in stories:
            if story["id"] in reading:
                delta, start = story[field] - reading[story["id"]], measured
            elif story["created"] > cutoff:
                delta, start = story[field], story["created"]
            else:
                continue
            # Keep the legacy positive sum for Hot. Discovery reconciles declines too.
            gain += max(0, delta)
            net += delta
            if metrics is not None and delta > 0:
                reliability += delta * (max(0, end.timestamp() - max(cutoff, start)) / 3600) ** .5
        if gain > 0:
            gains[key] = gain
            if metrics is not None:
                metrics[key] = {"gain": max(0, net), "hours": round((reliability / gain) ** 2, 6)}
    return gains


def _daily_activity(old, stories, now):
    """UTC observation-day gains per paper, so stories aging out of search remain measurable."""
    history = (old or {}).get("history", {})
    cutoff = (now.date() - dt.timedelta(days=365)).isoformat()
    days = {day: values for day, values in history.get("daily", {}).items() if day >= cutoff}
    today = now.date().isoformat()
    if today in days:
        days[today] = copy.deepcopy(days[today])
    for source, field in STORY_SOURCES.items():
        readings = history.get(source, [])
        if stories[source] is None or not readings or _parse_stamp(readings[-1]["at"]) >= now:
            continue
        # Use the last observation of each story even when an intermediate page omitted it.
        last = {}
        for reading in readings:
            last.update(reading["points"])
        baseline = _parse_stamp(readings[-1]["at"]).timestamp()
        totals = days.setdefault(today, {}).setdefault(source, {})
        for key, rows in stories[source].items():
            for row in rows:
                before = last.get(row["id"], 0 if row["created"] > baseline else None)
                if before is not None and row[field] > before:
                    totals[key] = totals.get(key, 0) + row[field] - before
    # Leave room for raw counters and cache records under the companion file limit.
    size = 0
    for day in sorted(days, reverse=True):
        size += len(json.dumps(days[day], separators=(",", ":")))
        if size > 10 << 20:
            del days[day]
    return days


def _eligible_doi_candidates(stories, histories, selected, samples, old, hot_hours):
    """Return DOI papers with positive gains in a publishable ranked window, highest gain first."""
    priorities = {}
    windows = [("hot", "Bhot", hot_hours), ("24h", "Bday", 24)]
    if selected.get("Bweek") is not None:
        windows.append(("week", "Bweek", 168))
    for name, base_key, hours in windows:
        end, base = selected["T"], selected[base_key]
        if end is None or base is None or not ranking.usable(samples, end, base):
            continue
        prior = _previous_view(old, name, hours, end)
        if prior and end < _parse_stamp(prior["as_of"]):
            continue
        tol = dt.timedelta(hours=24) if name in ("month", "3month", "6month", "year") else (
            dt.timedelta(hours=4) if name == "week" else dt.timedelta(hours=1))
        for source, field in STORY_SOURCES.items():
            if source not in ranking.weights_for_view(name):
                continue
            entries = stories[source]
            if entries is None:
                continue
            for key, gain in _story_gains(entries, histories[source], base, field, tolerance=tol).items():
                if key.startswith("doi:"):
                    priorities[key] = max(gain, priorities.get(key, 0))
    return priorities


def _limited_rxiv_get(get, server, used):
    def request(url):
        if used[server] >= RXIV_REQUESTS:
            raise OSError(f"{server} request budget exhausted")
        used[server] += 1
        return get(url)
    return request


def _prior_paper(old, key, aliases=None):
    records = (old or {}).get("papers", {})
    if key in records:
        return records[key]
    return next((records[alias] for alias, canonical in sorted((aliases or {}).items())
                 if canonical == key and alias in records), {})


def _lookup_order(ranked, new_rows):
    """Give New-only papers one lookup per four ranked papers while both queues have work."""
    ranked = list(dict.fromkeys(ranked))
    seen = set(ranked)
    fresh = iter(row["id"] for row in new_rows if row["id"] not in seen)
    order = []
    for index, key in enumerate(ranked, 1):
        order.append(key)
        if index % 4 == 0:
            candidate = next(fresh, None)
            if candidate:
                order.append(candidate)
    order.extend(fresh)
    return order


def _semantic_scholar(papers, order, old, now, post, evidence=None, aliases=None):
    """One batch per build for papers not checked today; failures keep the last values."""
    today = _stamp(now)[:10]
    for key in papers:
        papers[key]["s2"] = copy.deepcopy(_prior_paper(old, key, aliases).get("s2"))
    due = [key for key in order if not papers[key]["s2"] or papers[key]["s2"]["checked"] != today][:500]
    if post is None or not due:
        return
    s2_evidence = []
    try:
        found = sources.fetch_s2(post, due, evidence=s2_evidence)
    except (OSError, ValueError) as exc:
        LOG.warning("optional Semantic Scholar lookup failed: %s", exc)
        return
    if evidence is not None and s2_evidence:
        for pair in s2_evidence:
            item = [pair[0], pair[1]]
            if item not in evidence:
                evidence.append(item)
        evidence.sort()
    empty = {"url": None, "citations": None, "influential": None, "tldr": None}
    for key in due:
        previous = papers[key]["s2"] or empty
        current = found.get(key) or empty
        papers[key]["s2"] = {"checked": today, **{
            k: current[k] if current.get(k) is not None else previous[k] for k in empty}}


def _openreview(papers, order, old, now, get, aliases=None):
    """Attach venue badges in priority order, re-checking each at most once per UTC day."""
    today = _stamp(now)[:10]
    budget, failures = OPENREVIEW_LOOKUPS, 0
    for key in papers:
        papers[key]["openreview"] = copy.deepcopy(_prior_paper(old, key, aliases).get("openreview"))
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
                    fresh_abs = value.get("abstract")
                    value = copy.deepcopy(prior)
                    if not value.get("abstract") and isinstance(fresh_abs, str) and fresh_abs:
                        value["abstract"] = fresh_abs
                else:
                    value["submitted_at"] = prior.get("submitted_at") or value.get("submitted_at")
                    if not value.get("abstract") and isinstance(prior.get("abstract"), str) and prior.get("abstract"):
                        value["abstract"] = prior["abstract"]
            if not isinstance(value.get("abstract"), str) or not value.get("abstract"):
                value.pop("abstract", None)
            output[key] = value
        elif key in old_papers:
            try:
                age = now - _parse_stamp(old_papers[key]["checked_at"])
            except (KeyError, ValueError, TypeError):
                age = dt.timedelta.max
            if age < dt.timedelta(days=7):
                cached = copy.deepcopy(old_papers[key])
                if not isinstance(cached.get("abstract"), str) or not cached.get("abstract"):
                    cached.pop("abstract", None)
                output[key] = cached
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
                        fresh_abs = value.get("abstract")
                        value = copy.deepcopy(prior)
                        if not value.get("abstract") and isinstance(fresh_abs, str) and fresh_abs:
                            value["abstract"] = fresh_abs
                    else:
                        value["submitted_at"] = prior.get("submitted_at") or value.get("submitted_at")
                        if not value.get("abstract") and isinstance(prior.get("abstract"), str) and prior.get("abstract"):
                            value["abstract"] = prior["abstract"]
                if not isinstance(value.get("abstract"), str) or not value.get("abstract"):
                    value.pop("abstract", None)
                output[key] = value
                unresolved.discard(key)
        except (OSError, ValueError) as exc:
            LOG.warning("Atom batch failed (%d IDs): %s", len(batch), exc)
    return output, unresolved


def _add_v8_defaults(value):
    """Add the per-paper and per-feed fields introduced by schema 8, in place."""
    for paper in value.get("papers", {}).values():
        if isinstance(paper, dict):
            paper.setdefault("lobsters", None)
            paper.setdefault("retracted", False)
    feeds = value.get("views", {}).get("new", {}).get("feeds")
    if isinstance(feeds, dict):
        for source in ("osf", "pubmed", "europepmc", "ssrn"):
            feeds.setdefault(source, {"status": "unavailable", "date": None,
                                      "checked_at": None, "items": {}, "dates": {}})


def _upgrade_state(doc):
    """Return a copied schema-8 companion state document."""
    value = copy.deepcopy(doc)
    if not isinstance(value, dict):
        raise ValueError("state must be an object")
    if value.get("schema") in (6, 7):
        value.setdefault("history", {})
        if isinstance(value["history"], dict):
            value["history"].setdefault("lobsters", [])
        value.setdefault("alias_evidence", [])
        value.setdefault("alias_conflicts", [])
        value["schema"] = 8
    return value


def _upgrade_public(doc):
    """Return a copied schema-8 public document, adding schema-8 fields to older artifacts."""
    value = copy.deepcopy(doc)
    if not isinstance(value, dict):
        raise ValueError("public artifact must be an object")
    if value.get("schema") == 7:
        _add_v8_defaults(value)
        value["weights"] = dict(ranking.WEIGHTS)
        value["schema"] = 8
    return value


def upgrade_legacy(doc):
    """Return a copied internal schema-8 document; schemas 6 and 7 gain metadata defaults."""
    value = copy.deepcopy(doc)
    if not isinstance(value, dict) or value.get("schema") not in (6, 7, 8):
        raise ValueError("only internal schema 6, 7 or 8 documents can be upgraded")
    if value["schema"] == 8:
        return value
    if value["schema"] == 6:
        for key, paper in value.get("papers", {}).items():
            paper.setdefault("source", "arxiv")
            paper.setdefault("page", f"https://arxiv.org/abs/{key}")
            paper.setdefault("pdf", f"https://arxiv.org/pdf/{key}.pdf")
            paper.setdefault("fields", _fields(paper.get("subjects", [])))
            paper.setdefault("venue", None)
        value["aliases"] = {}
        value.setdefault("alias_evidence", [])
        value.setdefault("alias_conflicts", [])
        feeds = value.get("views", {}).get("new", {}).get("feeds")
        if isinstance(feeds, dict):
            for server in ("biorxiv", "medrxiv"):
                feeds.setdefault(server, {"status": "unavailable", "date": None, "checked_at": None, "items": {}, "dates": {}})
    _add_v8_defaults(value)
    if isinstance(value.get("history"), dict):
        value["history"].setdefault("lobsters", [])
    value["schema"] = 8
    return value


def _fields(subjects):
    return paper_ids.paper_fields(subjects)


PREPRINT_SOURCES = {"biorxiv", "medrxiv", "ssrn", "osf", "europepmc"}


def _confirmed_alias_evidence(evidence, papers):
    """Keep Crossref suggestions only when a known preprint record confirms one endpoint."""
    arxiv_id = re.compile(r"[0-9]{2}(?:0[1-9]|1[0-2])\.[0-9]{4,5}\Z")

    def preprint(key):
        return (bool(arxiv_id.fullmatch(key))
                or papers.get(key, {}).get("source") in PREPRINT_SOURCES)

    confirmed = set()
    for pair in evidence:
        if not isinstance(pair, (tuple, list)) or len(pair) != 2:
            continue
        left, right = pair
        left_pre, right_pre = preprint(left), preprint(right)
        if left_pre != right_pre:
            confirmed.add((left, right) if left_pre else (right, left))
    return [list(pair) for pair in sorted(confirmed)]


def _aliases(old, evidence, papers):
    """Build direct aliases from oriented preprint-to-journal evidence."""
    old = old or {}
    prior_evidence = old.get("alias_evidence", [])
    known_papers = {**old.get("papers", {}), **papers}
    arxiv_id = re.compile(r"[0-9]{2}(?:0[1-9]|1[0-2])\.[0-9]{4,5}\Z")

    def saved_preprint(key):
        return (bool(arxiv_id.fullmatch(key))
                or key.startswith(("doi:10.1101/", "doi:10.64898/"))
                or known_papers.get(key, {}).get("source") in PREPRINT_SOURCES)

    trusted_prior = [pair for pair in prior_evidence if isinstance(pair, (tuple, list))
                     and len(pair) == 2 and isinstance(pair[0], str) and saved_preprint(pair[0])]
    pairs = sorted({tuple(pair) for pair in [*trusted_prior, *evidence]
                    if isinstance(pair, (list, tuple)) and len(pair) == 2
                    and all(isinstance(key, str) for key in pair) and pair[0] != pair[1]})
    outgoing, incoming, adjacent = {}, {}, {}
    for left, right in pairs:
        outgoing.setdefault(left, set()).add(right)
        incoming.setdefault(right, set()).add(left)
        adjacent.setdefault(left, set()).add(right)
        adjacent.setdefault(right, set()).add(left)

    bad = {key for key, targets in outgoing.items() if len(targets) > 1}
    for key, sources in incoming.items():
        # Multiple arXiv IDs may share a journal DOI when each external ID was explicitly confirmed.
        if len(sources) > 1 and not all(arxiv_id.fullmatch(source) for source in sources):
            bad.add(key)

    # A component with a directed cycle cannot have a safe canonical target.
    indegree = {key: len(incoming.get(key, ())) for key in adjacent}
    ready = [key for key, count in indegree.items() if count == 0]
    processed = set()
    while ready:
        key = ready.pop()
        processed.add(key)
        for target in outgoing.get(key, ()):
            indegree[target] -= 1
            if indegree[target] == 0:
                ready.append(target)
    bad.update(set(adjacent) - processed)

    components, seen = [], set()
    for start in sorted(adjacent):
        if start in seen:
            continue
        component, pending = set(), [start]
        while pending:
            key = pending.pop()
            if key in component:
                continue
            component.add(key)
            pending.extend(adjacent[key] - component)
        seen.update(component)
        components.append(component)

    def priority(key):
        source = papers.get(key, {}).get("source") or ""
        if arxiv_id.fullmatch(key):
            return 0, key
        if source in PREPRINT_SOURCES or (key in outgoing and key not in incoming):
            return 1, key
        return (2 if key in outgoing else 3), key

    aliases, conflicts = {}, []
    for component in components:
        if component & bad:
            conflicts.extend(pair for pair in pairs if pair[0] in component)
            continue
        canonical = min(component, key=priority)
        aliases.update((key, canonical) for key in component if key != canonical)
    return aliases, [list(pair) for pair in pairs], [list(pair) for pair in sorted(conflicts)]


def _preserve_abstract(paper, prior):
    """Retain a non-empty prior abstract when the refreshed record omits one."""
    if not paper.get("abstract") and isinstance(prior.get("abstract"), str) and prior.get("abstract"):
        paper["abstract"] = prior["abstract"]
    if not isinstance(paper.get("abstract"), str) or not paper.get("abstract"):
        paper.pop("abstract", None)


def _resolve_dois(priorities, hints, fresh, old, now, get, rxiv_gets, aliases):
    """Resolve only eligible DOI candidates, in observed-gain order."""
    result, unresolved, evidence, missing, priors = {}, set(), [], [], {}
    rxiv_down = set()
    crossref_budget = 30
    for key in sorted(priorities, key=lambda item: (-priorities[item], item)):
        canonical = aliases.get(key, key)
        prior = _prior_paper(old, canonical, aliases) or _prior_paper(old, key, aliases)
        if canonical in fresh:
            item = copy.deepcopy(fresh[canonical])
            _preserve_abstract(item, prior)
            result[canonical] = item
            continue
        if prior:
            try:
                if now - _parse_stamp(prior["checked_at"]) < dt.timedelta(days=7):
                    cached = copy.deepcopy(prior)
                    if not isinstance(cached.get("abstract"), str) or not cached.get("abstract"):
                        cached.pop("abstract", None)
                    result[canonical] = cached
                    continue
            except (KeyError, TypeError, ValueError):
                pass
        paper, links = None, []
        servers = hints.get(key, set())
        if len(servers) == 1:
            server = next(iter(servers))
            if server not in rxiv_down:
                try:
                    paper, links = preprints.lookup_rxiv(rxiv_gets[server], server, canonical, now)
                except OSError as exc:
                    rxiv_down.add(server)
                    LOG.warning("optional preprint lookup failed: %s", exc)
                except ValueError as exc:
                    LOG.warning("optional preprint lookup failed: %s", exc)
        if paper is None and crossref_budget:
            crossref_budget -= 1
            try:
                paper, links = sources.fetch_crossref(get, canonical, now)
            except (OSError, ValueError) as exc:
                LOG.warning("optional Crossref lookup failed: %s", exc)
        if paper is not None:
            _preserve_abstract(paper, prior)
            result[canonical] = paper
            evidence.extend(links)
            if paper.get("source") == "crossref" and not paper.get("subjects"):
                missing.append(canonical)
        else:
            unresolved.add(canonical)
            if prior:
                priors.setdefault(canonical, prior)
    if missing:
        try:
            enriched = sources.fetch_openalex_subjects(get, missing)
        except (OSError, ValueError) as exc:
            LOG.warning("optional OpenAlex lookup failed: %s", exc)
        else:
            for key, subjects in enriched.items():
                if key in result:
                    result[key]["subjects"] = subjects
                    result[key]["fields"] = paper_ids.paper_fields(subjects)
    if unresolved:
        try:
            fallback = sources.fetch_openalex_fallback(get, sorted(unresolved), now)
        except (OSError, ValueError) as exc:
            LOG.warning("optional OpenAlex fallback lookup failed: %s", exc)
        else:
            for key, paper in fallback.items():
                _preserve_abstract(paper, priors.get(key) or {})
                result[key] = paper
                unresolved.discard(key)
    for key in unresolved.intersection((old or {}).get("papers", {})):
        result[key] = copy.deepcopy(old["papers"][key])
        unresolved.remove(key)
    return result, unresolved, evidence


def _source_class(url):
    """Classify a request without retaining its query or full URL."""
    parts = urlsplit(url)
    path = parts.path
    if parts.hostname == "arxiv.org" and path.startswith("/src/"):
        return "arxiv_source"
    if parts.hostname == "rss.arxiv.org":
        return "rss_" + path.rsplit("/", 1)[-1]
    if parts.hostname == "export.arxiv.org":
        return "atom"
    if parts.hostname == "api.biorxiv.org":
        return "rxiv"
    if parts.hostname == "api.crossref.org":
        return "crossref"
    if parts.hostname == "api.openalex.org":
        return "openalex"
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
    if parts.hostname == "lobste.rs":
        return "lobsters"
    if parts.hostname == "api.osf.io":
        return "osf"
    if parts.hostname == "eutils.ncbi.nlm.nih.gov":
        return "pubmed"
    if parts.hostname == "www.ebi.ac.uk":
        return "europepmc"
    if parts.hostname == "api.bsky.app":
        return "bsky"
    if parts.hostname == "api2.openreview.net":
        return "openreview"
    return "other"


def _openalex_metrics(papers, get, old, ranked, now, aliases=None):
    """Refresh ranked papers and DOIs, rotating through New arXiv papers."""
    # A ranked-only paper drops out of papers when retracted, so remember its ID separately.
    aliases = aliases or {}
    withdrawn = set((old or {}).get("history", {}).get("retracted", []))
    other = []
    keys = [key for key, target in aliases.items() if target in papers and key not in papers]
    for key, paper in papers.items():
        prior = (old or {}).get("papers", {}).get(key, {})
        if paper.get("retracted") or prior.get("retracted"):
            withdrawn.add(key)
        if "publication" in prior:
            paper.setdefault("publication", prior["publication"])
        if "openalex_citations" in prior:
            paper["openalex_citations"] = prior["openalex_citations"]
        if key in ranked or key.startswith("doi:"):
            keys.append(key)
        else:
            other.append(key)
    if other:
        start = (int(now.timestamp() // 3600) * 500) % len(other)
        keys.extend((other[start:] + other[:start])[:500])
    failures = 0
    for start in range(0, len(keys), 50):
        try:
            works = sources.fetch_openalex_works(get, keys[start:start + 50])
        except (OSError, ValueError) as exc:
            LOG.warning("OpenAlex metrics batch failed: %s", exc)
            failures += 1
            if failures >= 3:
                break
            continue
        for key, entry in works.items():
            if entry.get("retracted") is True:
                withdrawn.add(key)
            elif entry.get("retracted") is False:
                withdrawn.discard(key)
            target = papers.get(aliases.get(key, key))
            published = entry.get("publication")
            if target is not None and published:
                if published == "preprint":
                    target.setdefault("publication", published)
                elif published <= _stamp(now)[:10] and target.get("publication", "preprint") == "preprint":
                    target["publication"] = published
            if key not in papers:
                continue
            paper = papers[key]
            if "citations" in entry:
                paper["openalex_citations"] = entry["citations"]
            if key.startswith("doi:") and not paper.get("fields") and entry.get("subjects"):
                paper["subjects"] = sorted(set(paper.get("subjects", []) + entry["subjects"]))
                paper["fields"] = paper_ids.paper_fields(paper["subjects"])
            for field in ("abstract", "code"):
                if not paper.get(field) and entry.get(field):
                    paper[field] = entry[field]
    blocked = withdrawn | {aliases[key] for key in withdrawn if key in aliases}
    for key, paper in papers.items():
        paper["retracted"] = key in blocked
    return sorted(withdrawn)


def _people(papers, get, old, now, aliases=None):
    """Attach OpenAlex author IDs once per paper; unresolved papers retry in a rotating window."""
    for key, paper in papers.items():
        # records reused from the last build arrive with its value; re-derive it under the rules below
        paper.pop("people", None)
        prior_paper = _prior_paper(old, key, aliases)
        prior = prior_paper.get("people")
        # IDs align with name positions, so any change to the author list invalidates them
        # an all-unmatched record is retried: OpenAlex may have filled in its authorships since
        if isinstance(prior, dict) and prior_paper.get("authors") == paper.get("authors") and any(prior.get("ids") or []):
            paper["people"] = copy.deepcopy(prior)
    due = sorted(key for key, paper in papers.items() if "people" not in paper)
    if not due:
        return
    start = (now.hour * PEOPLE_LOOKUPS) % len(due)
    due = (due[start:] + due[:start])[:PEOPLE_LOOKUPS]
    failures = 0
    for first in range(0, len(due), 50):
        # one bad batch must not discard the others
        try:
            works = sources.fetch_openalex_works(get, due[first:first + 50], include_retracted=False, people=True)
        except (OSError, ValueError) as exc:
            LOG.warning("optional OpenAlex author lookup failed: %s", exc)
            failures += 1
            if failures >= 3:
                return
            continue
        for key, entry in works.items():
            if key in papers:
                found = sources.match_people(papers[key].get("authors") or "", entry["authorships"])
                # OpenAlex can list a new work before its authorships fill in; keep it due until a name matches
                if any(found["ids"]):
                    papers[key]["people"] = found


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


def build(*, now, previous, get, hot_hours=6, allow_quiet_start=False, post=None, candidates=None):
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
        try:
            response = get(url)
        except (ValueError, OSError):
            stats.setdefault("source_errors", {}).setdefault(category, []).append("failure")
            raise
        if response[0] >= 400:
            stats.setdefault("source_errors", {}).setdefault(category, []).append(response[0])
        return response

    try:
        doc = _build(now=now, previous=previous, get=tracked_get, hot_hours=hot_hours, stats=stats,
                     allow_quiet_start=allow_quiet_start, post=post, candidates=candidates)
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
                          if (provider == "arxiv") == category.startswith(("rss_", "atom", "arxiv_source")))
            retries = max(0, attempts - logical)
            if attempts or logical:
                stats["source_retries"][provider] = retries
        stats["elapsed"] = time.monotonic() - started
        if candidates is not None and "coverage" in candidates:
            candidates["coverage"].update(requests=stats["source_calls"], errors=stats.get("source_errors", {}),
                                          elapsed_seconds=round(stats["elapsed"], 2))
        _LAST_BUILD_SUMMARY = stats
        if not _DEFER_BUILD_SUMMARY:
            _log_build_summary(stats)


def _build(*, now, previous, get, hot_hours, stats, allow_quiet_start=False, post=None, candidates=None):
    """Build the public document, isolating independent provider failures."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    now = now.astimezone(UTC).replace(microsecond=0)
    if hot_hours not in (6, 12, 24):
        raise ValueError("hot_hours must be 6, 12, or 24")
    old = upgrade_legacy(previous) if previous is not None else None
    feeds, rss_meta, rxiv_meta, alias_evidence = {}, {}, {}, []
    rxiv_used = {server: 0 for server in preprints.SERVERS}
    cache_hits = 0
    for source in arxiv.ARCHIVES:
        feeds[source], rss_meta[source], reused = _edition(old, source, now, get)
        cache_hits += int(reused)
        stats["feeds"][source] = {"status": feeds[source]["status"], "date": feeds[source]["date"]}
    for server in ("biorxiv", "medrxiv"):
        feeds[server], papers, evidence, reused = _rxiv_edition(
            old, server, now, _limited_rxiv_get(get, server, rxiv_used))
        rxiv_meta.update(papers)
        alias_evidence.extend(evidence)
        cache_hits += int(reused)
        stats["feeds"][server] = {"status": feeds[server]["status"], "date": feeds[server]["date"]}

    def _osf_feed():
        latest, items, dates, meta = sources.fetch_osf_preprints(get, now)
        return {"status": "ok" if items else "quiet", "date": latest, "items": items, "dates": dates}, meta

    def _pubmed_feed():
        latest, items, dates, meta = sources.fetch_pubmed_preprints(get, now)
        return {"status": "ok" if items else "quiet", "date": latest, "items": items, "dates": dates}, meta

    def _ssrn_feed():
        latest, items, dates, meta = sources.fetch_ssrn_preprints(get, now, evidence=alias_evidence)
        return {"status": "ok" if items else "quiet", "date": latest, "items": items, "dates": dates}, meta

    def _epmc_feed():
        day = now.astimezone(UTC).date().isoformat()
        complete, items, dates, meta = europe_pmc_pilot.fetch_epmc_feed(get, day, now)
        if not complete:
            raise ValueError("Europe PMC day incomplete")
        return {"status": "ok" if items else "quiet", "date": max(dates.values()) if dates else None,
                "items": items, "dates": dates}, meta

    for source, fetch in (("osf", _osf_feed), ("pubmed", _pubmed_feed), ("europepmc", _epmc_feed),
                          ("ssrn", _ssrn_feed)):
        feeds[source], papers, reused = _dated_edition(old, source, fetch, now)
        rxiv_meta.update(papers)
        cache_hits += int(reused)
        stats["feeds"][source] = {"status": feeds[source]["status"], "date": feeds[source]["date"]}
    stats["cache_hits"] = cache_hits

    # Discussion sources are optional: a failure removes their contribution and never blocks a build.
    stories, histories = {}, {}
    for source, fetch in (("hn", sources.fetch_hn), ("lobsters", sources.fetch_lobsters),
                          ("bsky", sources.fetch_bsky)):
        try:
            fetched = fetch(get, now)
            stories[source] = {key: rows for key, rows in fetched.items() if valid_paper_id(key)}
            if len(fetched) != len(stories[source]):
                LOG.warning("Skipped %d invalid %s paper IDs", len(fetched) - len(stories[source]), source)
        except (OSError, ValueError) as exc:
            LOG.warning("optional %s lookup failed: %s", source, exc)
            stories[source] = None
        histories[source] = _story_history(old, source, now)

    fresh = _merge_rss(rss_meta)
    fresh.update(rxiv_meta)
    aliases, alias_evidence, alias_conflicts = _aliases(old, alias_evidence, fresh)
    canonical_stories = {source: ranking.canonical_gains(rows, aliases) if rows is not None else None
                         for source, rows in stories.items()}

    samples, endpoint_sha = {}, {}
    selected = {"T": None, "P": None, "Bhot": None, "Bday": None, "Bweek": None,
                "Bmonth": None, "B3month": None, "B6month": None, "Byear": None}
    try:
        commits = sources.commits(get, now, now - dt.timedelta(days=366, hours=6))
        commit_times = [t for t, _ in commits]
        selected = ranking.select(commit_times, now, hot_hours)
        week_sel = ranking.select_week(commit_times, now)
        selected["Bweek"] = week_sel["Bweek"]
        range_windows = (
            ("Bmonth", 720, 24),
            ("B3month", 2160, 168),
            ("B6month", 4320, 336),
            ("Byear", 8760, 720),
        )
        for base_key, hours, tolerance in range_windows:
            selected[base_key] = ranking.select_range(commit_times, now, hours, tolerance)["B"]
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
        selected = {"T": None, "P": None, "Bhot": None, "Bday": None, "Bweek": None,
                    "Bmonth": None, "B3month": None, "B6month": None, "Byear": None}

    doi_priorities = _eligible_doi_candidates(canonical_stories, histories, selected, samples, old, hot_hours)
    hints = {}
    for source in feeds:
        for key in feeds[source]["items"]:
            canonical = aliases.get(key, key)
            if canonical.startswith("doi:"):
                doi_priorities.setdefault(canonical, 0)
                if source in preprints.SERVERS:
                    hints.setdefault(canonical, set()).add(source)
    for entries in stories.values():
        for key, rows in (entries or {}).items():
            canonical = aliases.get(key, key)
            if canonical not in doi_priorities:
                continue
            servers = {row.get("server") for row in rows if row.get("server") in preprints.SERVERS}
            if servers:
                hints.setdefault(canonical, set()).update(servers)
    rxiv_gets = {server: _limited_rxiv_get(get, server, rxiv_used) for server in preprints.SERVERS}
    doi_meta, unresolved_dois, doi_evidence = _resolve_dois(
        doi_priorities, hints, fresh, old, now, get, rxiv_gets, aliases)
    fresh.update(doi_meta)
    alias_evidence.extend(_confirmed_alias_evidence(
        doi_evidence, {**(old or {}).get("papers", {}), **fresh}))
    aliases, alias_evidence, alias_conflicts = _aliases(old, alias_evidence, fresh)
    canonical_stories = {source: ranking.canonical_gains(rows, aliases) if rows is not None else None
                         for source, rows in stories.items()}
    daily = _daily_activity(old, canonical_stories, now)
    if daily:
        histories["daily"] = daily
    unresolved_dois = {aliases.get(key, key) for key in unresolved_dois}
    for source in canonical_stories:
        if canonical_stories[source] is not None:
            canonical_stories[source] = {key: rows for key, rows in canonical_stories[source].items()
                                         if key not in unresolved_dois}

    provisional, scales = {}, {}
    endpoints = {"hot": (selected["T"], selected["Bhot"]),
                 "24h": (selected["T"], selected["Bday"]),
                 "week": (selected["T"], selected["Bweek"]),
                 "month": (selected["T"], selected["Bmonth"]),
                 "3month": (selected["T"], selected["B3month"]),
                 "6month": (selected["T"], selected["B6month"]),
                 "year": (selected["T"], selected["Byear"])}
    window_hours = {"hot": hot_hours, "24h": 24, "week": 168, "month": 720,
                    "3month": 2160, "6month": 4320, "year": 8760}
    for name, (end, base) in endpoints.items():
        if end is None or base is None or end not in samples or base not in samples:
            provisional[name] = None
            continue
        prior_view = _previous_view(old, name, window_hours[name], now)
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
        # Reuse measured shorter starts across builds instead of losing them as P advances.
        readings = dict(samples)
        for row in (prior_view or {}).get("rows", []):
            hf = row["hf"]
            if hf and row["id"] not in base_values:
                start = _parse_stamp(hf["from"])
                if base < start < end and start not in samples:
                    readings.setdefault(start, {})[row["id"]] = hf["before"]
        hf_rows = ranking.rank(readings, end, base, readings)
        base_text = _stamp(base)
        stats["short_spans"][name] = sum(row["from"] > base_text for row in hf_rows)
        by_source = {"hf": {aliases.get(row["id"], row["id"]): row["total"] - row["before"] for row in hf_rows}}
        tol = dt.timedelta(hours=24) if name in ("month", "3month", "6month", "year") else (
            dt.timedelta(hours=4) if name == "week" else dt.timedelta(hours=1))
        measured = {}
        for source, field in STORY_SOURCES.items():
            if source in ranking.weights_for_view(name) and canonical_stories[source] is not None:
                by_source[source] = _story_gains(canonical_stories[source], histories[source], base, field, tolerance=tol,
                                                metrics=measured.setdefault(source, {}) if candidates is not None else None, end=end)
        combined, scales[name] = ranking.combine(by_source, weights=ranking.weights_for_view(name))
        detail = {row["id"]: {k: row[k] for k in ("from", "before", "total")} for row in hf_rows}
        provisional[name] = [dict(row, hf=detail.get(row["id"])) for row in combined]
        stats["candidates"][name] = len(provisional[name])
        if candidates is not None:
            full = [dict(row, story_metrics={source: entries[row["id"]] for source, entries in measured.items()
                                             if row["id"] in entries}) for row in provisional[name]]
            candidates["views"][name] = {"rows": full, "baseline": base_text,
                                          "as_of": _stamp(end), "scales": scales[name]}
        if name in ("week", "month", "3month", "6month", "year"):
            provisional[name] = provisional[name][:150]

    positive_order = []
    positions = {}
    for name in ("hot", "24h", "week", "month", "3month", "6month", "year"):
        rows = provisional[name] or []
        for pos, row in enumerate(rows):
            positions[row["id"]] = min(pos, positions.get(row["id"], pos))
    positive_order = sorted(positions, key=lambda key: (positions[key], key))
    ids = set(positive_order)
    retained_ids = set()
    for feed_data in feeds.values():
        ids.update(feed_data["items"])
        retained_ids.update(feed_data["items"])
    # A carried view remains a published reference and keeps its prior metadata.
    for name, hours in (("hot", hot_hours), ("24h", 24), ("week", 168),
                        ("month", 720), ("3month", 2160), ("6month", 4320), ("year", 8760)):
        if provisional[name] is None:
            carried = _previous_view(old, name, hours, now)
            if carried:
                ids.update(row["id"] for row in carried["rows"])
                retained_ids.update(row["id"] for row in carried["rows"])
    ids.update(aliases.get(key, key) for key in list(ids))
    retained_ids.update(aliases.get(key, key) for key in list(retained_ids))
    if candidates is not None:
        # Resolve overflow after the public movers under the existing Atom request limit.
        overflow = [r["id"] for r in candidates["views"].get("week", {}).get("rows", [])[150:]
                    if r["id"] not in ids]
        positive_order.extend(overflow)
        ids.update(overflow)
    arxiv_ids = {key for key in ids if not key.startswith("doi:")}
    papers, unresolved = _resolve(arxiv_ids, fresh, old, now, positive_order, get)
    papers.update(doi_meta)
    unresolved.update(unresolved_dois)
    if old:
        for key in retained_ids:
            if key not in papers and key in old.get("papers", {}):
                papers[key] = copy.deepcopy(old["papers"][key])
    for key, paper in papers.items():
        paper.setdefault("source", "arxiv" if not key.startswith("doi:") else "crossref")
        paper.setdefault("page", f"https://arxiv.org/abs/{key}" if paper["source"] == "arxiv"
                         else "https://doi.org/" + key.removeprefix("doi:"))
        paper.setdefault("pdf", f"https://arxiv.org/pdf/{key}.pdf" if paper["source"] == "arxiv" else None)
        paper["fields"] = paper_ids.paper_fields(paper.get("subjects", []))
        paper.setdefault("venue", None)
        paper.setdefault("lobsters", None)
        paper.setdefault("retracted", False)
        abstract = paper.get("abstract")
        if not isinstance(abstract, str) or not abstract:
            prior_abs = _prior_paper(old, key, aliases).get("abstract")
            if isinstance(prior_abs, str) and prior_abs:
                paper["abstract"] = prior_abs
            else:
                paper.pop("abstract", None)
        submitted = paper.get("submitted_at")
        if isinstance(submitted, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", submitted):
            submitted = submitted + "T00:00:00Z"
        if isinstance(submitted, str):
            try:
                if _parse_stamp(submitted) > now:
                    submitted = None
            except ValueError:
                submitted = None
        paper["submitted_at"] = submitted

    views = {}
    old_views = old.get("views") if isinstance(old, dict) else {}
    old_views = old_views if isinstance(old_views, dict) else {}
    for name, (end, base) in endpoints.items():
        hours = window_hours[name]
        candidate = provisional[name]
        if name in ("week", "month", "3month", "6month", "year") and candidate is None and name not in old_views:
            continue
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
            if paper.get("source", "arxiv") == "arxiv" and not paper.get("subjects"):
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
    feeds_out = feeds
    new_rows = ranking.new_rows(feeds_out, aliases)
    ranked_names = ("hot", "24h", "week", "month", "3month", "6month", "year")
    referenced = {row["id"] for name in ranked_names if name in views for row in views[name]["rows"]}
    new_ids = {row["id"] for row in new_rows}
    if candidates is not None:
        candidates["papers"] = {key: paper for key, paper in papers.items()
                                if key not in referenced and key not in new_ids}
        candidates["coverage"] = {"attention": {s: None if v is None else len(v) for s, v in stories.items()},
                                  "unresolved": len(unresolved), "alias_conflicts": len(alias_conflicts)}
    papers = {key: papers[key] for key in sorted(referenced | new_ids) if key in papers}
    withdrawn = _openalex_metrics(papers, get, old, referenced, now, aliases)
    if withdrawn:
        histories["retracted"] = withdrawn
    # Retractions remain visible in New with a warning, including during provider outages.
    for name, view in views.items():
        view["rows"] = [r for r in view["rows"] if r["id"] in papers and not papers[r["id"]]["retracted"]]
        if not view["rows"] and view["missing"]:
            view.update(status="unavailable", missing=0, scales={}, as_of=None, baseline=None)
            stats["views"][name] = {"status": "unavailable", "as_of": None, "baseline": None}
            stats["missing"][name] = 0
    for key in referenced - new_ids:
        if papers.get(key, {}).get("retracted"):
            del papers[key]
    _people(papers, get, old, now, aliases)

    code_checked = old.get("code_checked_at") if old else None
    should_fetch_code = not code_checked or code_checked[:10] != _stamp(now)[:10]
    codes = None
    if should_fetch_code:
        try:
            codes = sources.fetch_codes(get)
            code_checked = _stamp(now)
        except (OSError, ValueError) as exc:
            LOG.warning("optional code lookup failed: %s", exc)
    for key, paper in papers.items():
        prior = _prior_paper(old, key, aliases)
        cached = sources.safe_code(prior.get("code")) if codes is None else None
        paper["code"] = ((codes or {}).get(key) or cached or sources.safe_code(paper.get("code"))
                         or sources.abstract_code(paper.get("abstract")))

    display = {"hn": ("id", "points", "comments"), "lobsters": ("id", "points", "comments"),
               "bsky": ("post", "engagement")}
    for key, paper in papers.items():
        for source, fields in display.items():
            if stories[source] is not None:
                best = (canonical_stories[source].get(key) or [None])[0]
                # a zero-engagement post (typically an announcement bot) is not worth a link
                paper[source] = {k: best[k] for k in fields} if best and best[STORY_SOURCES[source]] > 0 else None
            else:
                paper[source] = _prior_paper(old, key, aliases).get(source)
    for source, field in STORY_SOURCES.items():
        if stories[source] is not None:
            histories[source].append({"at": _stamp(now), "points": {
                story["id"]: story[field] for entries in stories[source].values() for story in entries}})
    ranked_order = [row["id"] for name in ranked_names if name in views for row in views[name]["rows"] if row["id"] in papers]
    lookup_order = _lookup_order(ranked_order, new_rows)
    _openreview(papers, lookup_order, old, now, get, aliases)
    _semantic_scholar(papers, lookup_order, old, now, post, alias_evidence, aliases)

    tex.enrich(papers, old["papers"] if old else {}, get)

    doc_views = {"hot": views["hot"], "24h": views["24h"]}
    if "week" in views:
        doc_views["week"] = views["week"]
    for name in ("month", "3month", "6month", "year"):
        if name in views:
            doc_views[name] = views[name]
    doc_views["new"] = {"feeds": feeds_out, "rows": new_rows}
    doc = {"schema": 8, "generated_at": _stamp(now), "source": "archive",
           "hot_hours": hot_hours, "code_checked_at": code_checked,
           "weights": dict(ranking.WEIGHTS), "history": histories,
           "aliases": aliases, "alias_evidence": alias_evidence, "alias_conflicts": alias_conflicts,
           "papers": papers,
           "views": doc_views}
    if old is None:
        if any(doc["views"][name]["status"] not in ("ok", "partial")
               or doc["views"][name]["as_of"] is None for name in ("hot", "24h")):
            raise ValueError("cold start requires both ranked comparisons with real endpoints")
        # a first build may land on a quiet weekend; New fills on the next announcement
        if not allow_quiet_start and not any(feed["status"] in ("ok", "quiet") and feed["items"]
                   for feed in feeds_out.values()):
            raise ValueError("cold start requires at least one nonempty New edition")
    validate(doc)
    return doc


def split_artifact(doc):
    """Split a validated internal schema-8 document into a matching (public, state) pair."""
    validate(doc)
    canonical_bytes = json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    generation = __import__("hashlib").sha256(canonical_bytes).hexdigest()[:32]
    public_papers, state_papers = {}, {}
    for key, paper in doc["papers"].items():
        pub = {k: copy.deepcopy(v) for k, v in paper.items() if k != "checked_at"}
        or_val = pub.get("openreview")
        or_day = or_val.pop("checked") if isinstance(or_val, dict) else None
        s2_val = pub.get("s2")
        s2_day = s2_val.pop("checked") if isinstance(s2_val, dict) else None
        public_papers[key] = pub
        state_papers[key] = {"checked_at": paper["checked_at"], "openreview": or_day, "s2": s2_day}
    public_doc = {
        "schema": 8,
        "generation": generation,
        "generated_at": doc["generated_at"],
        "source": doc["source"],
        "hot_hours": doc["hot_hours"],
        "weights": copy.deepcopy(doc["weights"]),
        "aliases": copy.deepcopy(doc["aliases"]),
        "papers": public_papers,
        "views": copy.deepcopy(doc["views"]),
    }
    state_doc = {
        "schema": 8,
        "generation": generation,
        "generated_at": doc["generated_at"],
        "code_checked_at": doc["code_checked_at"],
        "history": copy.deepcopy(doc["history"]),
        "alias_evidence": copy.deepcopy(doc["alias_evidence"]),
        "alias_conflicts": copy.deepcopy(doc["alias_conflicts"]),
        "papers": state_papers,
    }
    validate_pair(public_doc, state_doc)
    return public_doc, state_doc


def rehydrate(public_doc, state_doc=None):
    """Rehydrate a public schema-8 document (and optional matching state) into internal schema 8."""
    validate_public(public_doc)
    if state_doc is not None:
        validate_pair(public_doc, state_doc)
    papers = {}
    state_papers = state_doc["papers"] if state_doc is not None else {}
    for key, paper in public_doc["papers"].items():
        merged = copy.deepcopy(paper)
        sp = state_papers.get(key)
        merged["checked_at"] = sp["checked_at"] if sp else "1970-01-01T00:00:00Z"
        if merged["openreview"] is not None:
            merged["openreview"]["checked"] = sp["openreview"] if sp else "1970-01-01"
        if merged["s2"] is not None:
            merged["s2"]["checked"] = sp["s2"] if sp else "1970-01-01"
        papers[key] = merged
    internal = {
        "schema": 8,
        "generated_at": public_doc["generated_at"],
        "source": public_doc["source"],
        "hot_hours": public_doc["hot_hours"],
        "code_checked_at": state_doc["code_checked_at"] if state_doc is not None else None,
        "weights": copy.deepcopy(public_doc["weights"]),
        "history": copy.deepcopy(state_doc["history"]) if state_doc is not None else {"hn": [], "lobsters": [], "bsky": []},
        "aliases": copy.deepcopy(public_doc["aliases"]),
        "alias_evidence": copy.deepcopy(state_doc["alias_evidence"]) if state_doc is not None else [],
        "alias_conflicts": copy.deepcopy(state_doc["alias_conflicts"]) if state_doc is not None else [],
        "papers": papers,
        "views": copy.deepcopy(public_doc["views"]),
    }
    validate(internal)
    return internal


def _default_state_path(path_or_url):
    text = str(path_or_url)
    if text.startswith("https://"):
        parts = urlsplit(text)
        base, _, name = parts.path.rpartition("/")
        state_name = "state.json" if name == "data.json" else (name.removesuffix(".json") + ".state.json")
        return urlunsplit((parts.scheme, parts.netloc, f"{base}/{state_name}", parts.query, parts.fragment))
    p = Path(path_or_url)
    state_name = "state.json" if p.name == "data.json" else (p.stem + ".state.json")
    return p.with_name(state_name)


def _read_json_source(path_or_url, get, now, label):
    text = str(path_or_url)
    if text.startswith("https://"):
        parts = urlsplit(text)
        query = parts.query + ("&" if parts.query else "") + urlencode({"_": int(now.timestamp())})
        url = urlunsplit((parts.scheme, parts.netloc, parts.path, query, ""))
        status, _, body = get(url)
        if status == 404:
            return None
        if status != 200:
            raise ValueError(f"{label} returned HTTP {status}")
        if len(body) > MAX_ARTIFACT:
            raise ValueError(f"{label} exceeds size limit")
        try:
            return json.loads(body.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"invalid {label}") from exc
    p = Path(path_or_url)
    if not p.exists():
        return None
    raw = p.read_bytes()
    if len(raw) > MAX_ARTIFACT:
        raise ValueError(f"{label} exceeds size limit")
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid {label}") from exc


def _read_previous(path, get, now, state_path=None):
    if path is None:
        return None
    value = _read_json_source(path, get, now, "previous artifact")
    if value is None:
        return None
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
    if isinstance(value, dict) and value.get("schema") == 6:
        value = upgrade_legacy(value)
    if (isinstance(value, dict) and value.get("schema") in (7, 8)
            and "generation" in value and "history" not in value):
        value = _upgrade_public(value)
        validate_public(value)
        resolved_state = state_path or _default_state_path(path)
        state_doc = None
        try:
            candidate = _read_json_source(resolved_state, get, now, "previous companion state")
            if candidate is None:
                LOG.warning("companion state missing; carrying public artifact without build state")
            else:
                candidate = _upgrade_state(candidate)
                validate_pair(value, candidate)
                state_doc = candidate
        except (OSError, ValueError) as exc:
            LOG.warning("companion state unavailable or mismatched (%s); carrying public artifact without build state", exc)
        value = rehydrate(value, state_doc)
    else:
        if isinstance(value, dict) and value.get("schema") == 7:
            value = upgrade_legacy(value)
        validate(value)
    if _parse_stamp(value["generated_at"]) > now:
        raise ValueError("previous artifact is from the future")
    return value


def _serialize_json(doc):
    payload = (json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")
    if len(payload) > MAX_ARTIFACT:
        raise ValueError("output exceeds 16 MiB")
    return payload


def _atomic_write(path, doc):
    payload = _serialize_json(doc)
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


def _atomic_write_pair(out_path, state_path, public_doc, state_doc):
    pub_payload = _serialize_json(public_doc)
    state_payload = _serialize_json(state_doc)
    validate_pair(public_doc, state_doc)
    out_dest = Path(out_path)
    state_dest = Path(state_path)
    out_dest.parent.mkdir(parents=True, exist_ok=True)
    state_dest.parent.mkdir(parents=True, exist_ok=True)
    pub_tmp = state_tmp = None
    prior_out = out_dest.read_bytes() if out_dest.exists() else None
    try:
        with tempfile.NamedTemporaryFile(mode="wb", dir=out_dest.parent, prefix="." + out_dest.name + ".", suffix=".tmp", delete=False) as stream:
            pub_tmp = Path(stream.name)
            stream.write(pub_payload)
            stream.flush()
            os.fsync(stream.fileno())
        with tempfile.NamedTemporaryFile(mode="wb", dir=state_dest.parent, prefix="." + state_dest.name + ".", suffix=".tmp", delete=False) as stream:
            state_tmp = Path(stream.name)
            stream.write(state_payload)
            stream.flush()
            os.fsync(stream.fileno())
        pub_check = json.loads(pub_tmp.read_text(encoding="utf-8"))
        state_check = json.loads(state_tmp.read_text(encoding="utf-8"))
        validate_pair(pub_check, state_check)
        os.replace(pub_tmp, out_dest)
        pub_tmp = None
        try:
            os.replace(state_tmp, state_dest)
            state_tmp = None
        except BaseException:
            if prior_out is not None:
                out_dest.write_bytes(prior_out)
            else:
                try: out_dest.unlink()
                except FileNotFoundError: pass
            raise
    finally:
        for tmp in (pub_tmp, state_tmp):
            if tmp is not None:
                try: tmp.unlink()
                except FileNotFoundError: pass


def _atomic_write_bytes(path, payload):
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(mode="wb", dir=destination.parent, prefix="." + destination.name + ".", suffix=".tmp", delete=False) as stream:
            tmp = Path(stream.name)
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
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
    parser.add_argument("--state-out", metavar="FILE")
    parser.add_argument("--feed-out", metavar="FILE")
    parser.add_argument("--prev")
    parser.add_argument("--prev-state")
    parser.add_argument("--state", metavar="FILE")
    parser.add_argument("--allow-quiet-start", action="store_true", help="allow a first build while every arXiv feed is quiet")
    args = parser.parse_args(argv)
    if (args.prev or args.prev_state or args.state_out or args.feed_out or args.allow_quiet_start) and not args.out:
        parser.error("--prev, --prev-state, --state-out, --feed-out and --allow-quiet-start are valid only with --out")
    if args.state and not args.check:
        parser.error("--state is valid only with --check")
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
            if args.state:
                state_raw = Path(args.state).read_bytes()
                if len(state_raw) > MAX_ARTIFACT: raise ValueError("state artifact exceeds 16 MiB")
                doc = _upgrade_public(doc)
                state_doc = _upgrade_state(json.loads(state_raw.decode("utf-8")))
                validate_pair(doc, state_doc)
            elif isinstance(doc, dict) and doc.get("schema") in (7, 8) and "generation" in doc and "history" not in doc:
                doc = _upgrade_public(doc)
                default_state = _default_state_path(args.check)
                if Path(default_state).exists():
                    state_raw = Path(default_state).read_bytes()
                    if len(state_raw) > MAX_ARTIFACT: raise ValueError("state artifact exceeds 16 MiB")
                    validate_pair(doc, _upgrade_state(json.loads(state_raw.decode("utf-8"))))
                else:
                    validate_public(doc)
            else:
                validate(doc)
            print("valid")
            return 0
        previous = _read_previous(args.prev, sources.get, now, state_path=args.prev_state)
        _DEFER_BUILD_SUMMARY = True
        candidates = {"views": {}}
        doc = build(now=now, previous=previous, get=sources.get, hot_hours=HOT_HOURS,
                    allow_quiet_start=args.allow_quiet_start, post=sources.post, candidates=candidates)
        public_doc, state_doc = split_artifact(doc)
        state_out = args.state_out or _default_state_path(args.out)
        feed_out = args.feed_out or (Path(args.out).with_name("feed.xml") if Path(args.out).name == "data.json" else None)
        _atomic_write_pair(args.out, state_out, public_doc, state_doc)
        if feed_out is not None:
            _atomic_write_bytes(feed_out, feed.render_rss(public_doc))
        if Path(args.out).name == "data.json":
            from scripts.archive import candidate_index
            index = candidate_index(public_doc, state_doc, candidates, os.getenv("PN_PREVIOUS_CANDIDATES"))
            _atomic_write_bytes(Path(args.out).with_name("candidates.json"),
                                json.dumps(index, separators=(",", ":"), ensure_ascii=False,
                                           allow_nan=False, sort_keys=True).encode())
        if _LAST_BUILD_SUMMARY is not None:
            _LAST_BUILD_SUMMARY["written"] = True
            _LAST_BUILD_SUMMARY["output_bytes"] = len(_serialize_json(public_doc))
            _LAST_BUILD_SUMMARY["gzip_bytes"] = len(gzip.compress(_serialize_json(public_doc), mtime=0))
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
