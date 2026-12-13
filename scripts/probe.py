"""Read-only checks of the live source interfaces used by Paper News."""

from __future__ import annotations

import json
import re
import time
from datetime import date, datetime, timedelta, timezone

HISTORY = "https://huggingface.co/api/datasets/hysts-bot-data/daily-papers-stats/commits/main"
COUNTERS = "https://huggingface.co/datasets/hysts-bot-data/daily-papers-stats/resolve/{sha}/data.json"
RSS = "https://rss.arxiv.org/rss/{source}"
CODE = "https://huggingface.co/datasets/hysts-bot-data/daily-papers/resolve/main/data.json"
DAILY = "https://huggingface.co/api/daily_papers"
UTC = timezone.utc


def _stamp(value: datetime | None) -> str | None:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ") if value else None


def _json(get, url):
    status, _headers, body = get(url)
    if status != 200:
        raise OSError(f"HTTP {status} from {url.split('?')[0]}")
    try:
        return json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid JSON from {url.split('?')[0]}: {exc}") from exc


def _records(value):
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        for key in ("data", "items", "papers"):
            if isinstance(value.get(key), list):
                return value[key]
    raise ValueError("expected a JSON array of records")


def _overlap(a, b):
    return len(a.keys() & b.keys()) / len(a) if a else 0.0


def _feed_counts(edition, papers):
    actions = {"new": 0, "cross": 0, "replace": 0, "replace-cross": 0, "absonly": 0, "unknown": 0}
    items = edition.get("items", {}) if isinstance(edition, dict) else {}
    if isinstance(items, dict):
        for action in items.values():
            actions[action if action in actions else "unknown"] += 1
    if isinstance(papers, dict):
        for paper in papers.values():
            if isinstance(paper, dict):
                action = paper.get("announce_type", paper.get("action"))
                if action in ("replace", "replace-cross", "absonly"):
                    actions[action] += 1
    return {"date": edition.get("date") if isinstance(edition, dict) else None,
            "status": edition.get("status") if isinstance(edition, dict) else None,
            "counts_by_action": actions, "metadata_records": len(papers)}


def run(*, now, get) -> dict:
    """Probe archive, arXiv and optional Hub APIs using an injected transport."""
    from scripts import arxiv, ranking, sources

    started = time.monotonic()
    now = now.astimezone(UTC).replace(microsecond=0)
    report = {"started_at": _stamp(now), "ok": True, "archive": {}, "arxiv": {}, "daily": {}, "code": {}}
    failures = []

    archive = report["archive"]
    archive["observations"] = {}
    try:
        commits = sources.commits(get, now, now - timedelta(hours=30))
        selected = ranking.select([t for t, _ in commits], now, 6)
        sha_by_time = {t: sha for t, sha in commits}
        missing = [key for key in ("T", "P", "Bhot", "Bday") if selected.get(key) is None]
        if missing:
            failures.append("archive selection missing " + ", ".join(missing))
        samples = {}
        for key in ("T", "P", "Bhot", "Bday"):
            when = selected.get(key)
            if when is None:
                continue
            sha = sha_by_time.get(when)
            if sha is None:
                archive["observations"][key] = {"at": _stamp(when), "ok": False, "reason": "selected revision has no commit SHA"}
                failures.append(f"archive {key} has no matching revision")
                continue
            try:
                status, _headers, body = get(COUNTERS.format(sha=sha))
                if status != 200:
                    raise OSError(f"HTTP {status} resolving {sha}")
                counts = sources.counters(body)
                if not counts:
                    raise ValueError("counter snapshot is empty")
                samples[when] = counts
                archive["observations"][key] = {"at": _stamp(when), "sha": sha, "bytes": len(body), "unique_ids": len(counts), "ok": True}
            except (OSError, ValueError) as exc:
                archive["observations"][key] = {"at": _stamp(when), "sha": sha, "ok": False, "reason": str(exc)}
                failures.append(f"archive {key}: {exc}")
        archive["selected"] = {key: _stamp(selected.get(key)) for key in ("T", "P", "Bhot", "Bday")}
        archive["comparisons"] = {}
        end = selected.get("T")
        for key in ("P", "Bhot", "Bday"):
            base = selected.get(key)
            result = {"baseline": _stamp(base), "end": _stamp(end)}
            before, after = samples.get(base), samples.get(end)
            if base is None or end is None or before is None or after is None:
                result.update(ok=False, reason="selected endpoint is missing or malformed")
                archive["comparisons"][key] = result
                continue
            fraction = _overlap(before, after)
            positive = decreases = first = missing_ids = 0
            for paper_id, total in after.items():
                if paper_id not in before:
                    first += 1
                elif total > before[paper_id]:
                    positive += 1
                elif total < before[paper_id]:
                    decreases += 1
            missing_ids = len(before.keys() - after.keys())
            delta = (end - base).total_seconds()
            target = {"P": 0, "Bhot": 6 * 3600, "Bday": 24 * 3600}[key]
            tolerance = 7200 if key == "P" else 3600
            age = (now - end).total_seconds()
            lag_error = delta if key == "P" else abs(delta - target)
            valid = 0 <= delta and age <= 3 * 3600 and lag_error <= tolerance and fraction >= .9
            reason = None if valid else ("end is stale" if age > 3 * 3600 else "collection lag is outside tolerance" if lag_error > tolerance or delta < 0 else "snapshot overlap below 90%")
            result.update({"lag_seconds": delta, "end_age_seconds": age, "overlap_fraction": fraction,
                           "positive_changes": positive, "decreases": decreases, "first_observations": first,
                           "missing_counters": missing_ids, "ok": valid})
            if reason:
                result["reason"] = reason
                failures.append(f"archive {key}: {reason}")
            archive["comparisons"][key] = result
    except (OSError, ValueError) as exc:
        archive["reason"] = str(exc)
        failures.append(f"archive: {exc}")

    rss_quiet = True
    candidate_ids = []
    for source in ("cs", "stat.ML"):
        try:
            edition, papers = arxiv.fetch_rss(get, source, now)
            info = _feed_counts(edition, papers)
            report["arxiv"][source] = {**info, "ok": True}
            if info["counts_by_action"]["new"] or info["counts_by_action"]["cross"]:
                rss_quiet = False
            if isinstance(papers, dict):
                candidate_ids.extend(papers)
        except (OSError, ValueError) as exc:
            report["arxiv"][source] = {"ok": False, "reason": str(exc)}
            failures.append(f"arXiv RSS {source}: {exc}")
    # Quiet feeds still exercise Atom; use canonical positive archive IDs when available.
    if rss_quiet:
        positive = sorted({pid for snapshot in locals().get("samples", {}).values() for pid, n in snapshot.items() if n > 0})
        requested = positive[:2]
        atom = {"requested_ids": requested, "ok": False}
        if requested:
            try:
                papers = arxiv.fetch_atom(get, requested, now)
                verified = [pid for pid, paper in papers.items() if paper.get("title") and paper.get("subjects")]
                atom.update({"returned_ids": sorted(papers), "verified_ids": sorted(verified), "ok": bool(verified)})
                if not verified:
                    atom["reason"] = "Atom returned no record with title and recognized subjects"
                    failures.append("arXiv Atom verification inconclusive")
            except (OSError, ValueError) as exc:
                atom["reason"] = str(exc)
                failures.append(f"arXiv Atom: {exc}")
        else:
            atom["reason"] = "no positive archive candidates available"
            failures.append("arXiv Atom verification inconclusive: no candidates")
        report["arxiv"]["atom"] = atom

    try:
        daily = _records(_json(get, DAILY))
        values = {}
        for envelope in daily:
            if not isinstance(envelope, dict):
                continue
            paper = envelope.get("paper") if isinstance(envelope.get("paper"), dict) else {}
            pid = paper.get("id", envelope.get("id"))
            count = paper.get("upvotes", envelope.get("upvotes"))
            if isinstance(pid, str) and isinstance(count, int) and not isinstance(count, bool) and count >= 0:
                values[pid] = count
        end_sample = locals().get("samples", {}).get(locals().get("selected", {}).get("T"), {})
        common = sorted(values.keys() & end_sample.keys())[:10]
        report["daily"] = {"ok": bool(common), "records": len(values), "comparisons": [
            {"id": pid, "archive_count": end_sample[pid], "daily_count": values[pid], "difference": values[pid] - end_sample[pid]}
            for pid in common]}
        if not common:
            report["daily"]["reason"] = "no IDs shared with the current archive snapshot"
            failures.append("Daily Papers comparison has no shared IDs")
    except (OSError, ValueError) as exc:
        report["daily"] = {"ok": False, "reason": str(exc)}
        failures.append(f"Daily Papers: {exc}")

    try:
        code_rows = _records(_json(get, CODE))
        links = sum(1 for row in code_rows if isinstance(row, dict) and sources.safe_code(row.get("github")) is not None)
        old_changed = 0
        before = locals().get("samples", {}).get(locals().get("selected", {}).get("P"), {})
        after = locals().get("samples", {}).get(locals().get("selected", {}).get("T"), {})
        for row in code_rows:
            listed = row.get("date", row.get("listed_at")) if isinstance(row, dict) else None
            try:
                listed_day = date.fromisoformat(listed[:10]) if isinstance(listed, str) else None
            except ValueError:
                listed_day = None
            if listed_day and (now.date() - listed_day).days > 30 and row.get("arxiv_id") in before and row.get("arxiv_id") in after and before[row["arxiv_id"]] != after[row["arxiv_id"]]:
                old_changed += 1
        report["code"] = {"ok": True, "records": len(code_rows), "valid_code_links": links,
                           "coverage": links / len(code_rows) if code_rows else 0.0,
                           "older_than_30_days_changed_counts": old_changed,
                           "warning": "zero changed old-paper counts is inconclusive" if old_changed == 0 else None}
    except (OSError, ValueError) as exc:
        report["code"] = {"ok": True, "warning": f"optional code table unavailable: {exc}", "records": None, "valid_code_links": None}

    report["duration_seconds"] = round(time.monotonic() - started, 3)
    report["ok"] = not failures
    report["failures"] = failures
    return report


if __name__ == "__main__":
    import sys

    result = run(now=datetime.now(UTC).replace(microsecond=0), get=__import__("scripts.sources", fromlist=["get"]).get)
    print(json.dumps(result, sort_keys=True, separators=(",", ":")))
    raise SystemExit(0 if result["ok"] else 1)
