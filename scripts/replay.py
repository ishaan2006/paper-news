"""Pinned, deterministic historical evaluation of Paper News ranking windows."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from statistics import median
from urllib.parse import urlencode

UTC = timezone.utc
WINDOWS = ("3h", "6h", "12h", "24h", "total")
MAX_SNAPSHOTS = 500
MAX_ATOM_BATCHES = 100


def _stamp(value: datetime) -> str:
    return value.astimezone(UTC).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("timestamp must include timezone")
    return parsed.astimezone(UTC).replace(microsecond=0)


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _atomic_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _load_json(path: Path):
    def pairs(items):
        out = {}
        for key, value in items:
            if key in out:
                raise ValueError("duplicate JSON key")
            out[key] = value
        return out
    def constant(_):
        raise ValueError("non-finite JSON number")
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=pairs, parse_constant=constant)


def _tick_times(start: datetime, end: datetime):
    cur = start.replace(minute=17, second=0, microsecond=0)
    if cur < start:
        cur += timedelta(hours=1)
    while cur < end:
        yield cur
        cur += timedelta(hours=1)


def _baseline(times, end, hours):
    from scripts.ranking import select
    return select(times, end, hours)["Bhot"]


def _select_at(times, tick):
    """Select only revisions knowable at this tick, using production tolerances."""
    from scripts.ranking import select
    known = sorted({t for t in times if t <= tick})
    selected = select(known, tick, 6)
    result = {"T": selected["T"], "P": selected["P"], "B24": selected["Bday"]}
    for hours in (3, 6, 12):
        result[f"B{hours}"] = _baseline(known, tick, hours)
    # Production select's T age rule is shared with the live path.
    return result


def _load_manifest(cache: Path):
    path = cache / "manifest.json"
    if not path.exists():
        return None
    value = _load_json(path)
    if value.get("schema") != 1 or not isinstance(value.get("commits"), list):
        raise ValueError("invalid replay manifest")
    return value


def _valid_snapshot(path: Path, expected_digest: str | None = None):
    from scripts.sources import counters
    raw = path.read_bytes()
    digest = _digest(raw)
    if expected_digest is not None and digest != expected_digest:
        raise ValueError(f"cached snapshot digest mismatch: {path.stem}")
    counts = counters(raw)
    return raw, digest, counts


def _pin_inputs(cache: Path, start: datetime, end: datetime, offline: bool, existing):
    from scripts import sources
    sources.configure("replay")
    warm_start = start - timedelta(hours=30)
    if offline:
        if existing is None:
            raise ValueError("offline replay requires a pinned manifest")
        if _parse(existing["start"]) != start or _parse(existing["end"]) != end:
            raise ValueError("offline interval does not match pinned manifest")
        commits = [( _parse(row["at"]), row["sha"]) for row in existing["commits"]]
    else:
        if existing and _parse(existing["start"]) == start and _parse(existing["end"]) == end:
            commits = [(_parse(row["at"]), row["sha"]) for row in existing["commits"]]
        else:
            commits = sources.commits(sources.get, end - timedelta(seconds=1), warm_start)
    by_sha = {}
    for at, sha in commits:
        if warm_start <= at < end and sha not in by_sha:
            by_sha[sha] = at
    commits = sorted(((at, sha) for sha, at in by_sha.items()), reverse=True)
    scheduled = list(_tick_times(warm_start, end))
    required = {}
    for tick in scheduled:
        selected = _select_at([at for at, _ in commits], tick)
        for at in selected.values():
            if at is None:
                continue
            sha = next((sha for rev_at, sha in commits if rev_at == at), None)
            if sha:
                required[sha] = at
    if len(required) > MAX_SNAPSHOTS:
        raise ValueError(f"replay requires {len(required)} snapshots; limit is {MAX_SNAPSHOTS}")

    old_files = existing.get("snapshots", {}) if existing else {}
    snapshots, snapshot_records = {}, {}
    for sha, at in sorted(required.items(), key=lambda row: (row[1], row[0])):
        dest = cache / "snapshots" / f"{sha}.json"
        prior_digest = old_files.get(sha, {}).get("sha256")
        if dest.exists():
            try:
                raw, digest, counts = _valid_snapshot(dest, prior_digest)
                snapshots[sha] = counts
                snapshot_records[sha] = {"at": _stamp(at), "sha256": digest}
                continue
            except (ValueError, OSError):
                if offline:
                    raise
        if offline:
            raise ValueError(f"offline replay missing required snapshot {sha}")
        if len(snapshot_records) >= MAX_SNAPSHOTS:
            raise ValueError("snapshot download budget exhausted")
        url = f"{sources.HUB}/datasets/hysts-bot-data/daily-papers-stats/resolve/{sha}/data.json"
        status, _, raw = sources.get(url)
        if status != 200:
            raise OSError(f"snapshot {sha} returned HTTP {status}")
        counts = sources.counters(raw)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(raw)
        digest = _digest(raw)
        snapshots[sha] = counts
        snapshot_records[sha] = {"at": _stamp(at), "sha256": digest}
    manifest = {"schema": 1, "start": _stamp(start), "end": _stamp(end),
                "interval": {"warmup_start": _stamp(warm_start), "tick": "hourly at :17 UTC"},
                "commits": [{"at": _stamp(at), "sha": sha} for at, sha in commits],
                "snapshots": snapshot_records}
    if existing and existing.get("metadata_sha256"):
        manifest["metadata_sha256"] = existing["metadata_sha256"]
    _atomic_json(cache / "manifest.json", manifest)
    return manifest, snapshots


def _load_metadata(cache: Path, ids, offline: bool):
    """Resolve retrospective classifications in bounded cached Atom batches."""
    path = cache / "metadata.json"
    metadata = _load_json(path) if path.exists() else {}
    if not isinstance(metadata, dict):
        raise ValueError("invalid metadata cache")
    missing = sorted(set(ids) - metadata.keys())
    if missing and offline:
        raise ValueError(f"offline replay missing metadata for {len(missing)} IDs")
    if missing:
        from scripts import sources
        from scripts.arxiv import fetch_atom
        batches = [missing[i:i + 50] for i in range(0, len(missing), 50)]
        allowed, deferred = batches[:MAX_ATOM_BATCHES], batches[MAX_ATOM_BATCHES:]
        for batch in allowed:
            # Cache misses explicitly as null so repeated offline runs have a fixed cohort.
            try:
                resolved = fetch_atom(sources.get, batch, datetime(2000, 1, 1, tzinfo=UTC))
            except (ValueError, OSError):
                resolved = {}
            for key in batch:
                metadata[key] = resolved.get(key)
        for batch in deferred:
            for key in batch:
                metadata[key] = None
        _atomic_json(path, metadata)
    return metadata


def _candidate_ids(snapshots, commits, start, end):
    """Counter-only launch cohort: positive movers plus per-tick total leaders."""
    from scripts.ranking import rank
    ids = set()
    times = [at for at, _ in commits]
    for tick in _tick_times(start, end):
        chosen = _select_at(times, tick)
        t = chosen["T"]
        if t is None:
            continue
        at_sha = {at: sha for at, sha in commits}
        if t not in at_sha:
            continue
        end_counts = snapshots.get(at_sha[t])
        if end_counts is None:
            continue
        def sample(at):
            sha = at_sha.get(at)
            return snapshots.get(sha, {}) if sha else {}
        for h in (3, 6, 12, 24):
            b = chosen.get("B24") if h == 24 else chosen.get(f"B{h}")
            if b is None or b not in at_sha:
                continue
            chosen_interior = [chosen["P"], chosen["B6"] if h == 24 else None]
            compact = {t: end_counts, b: sample(b)}
            for x in chosen_interior:
                if x is not None and x in at_sha:
                    compact[x] = sample(x)
            rows = rank(compact, t, b, chosen_interior)
            ids.update(r["id"] for r in rows)
        total = sorted(end_counts.items(), key=lambda row: (-row[1], row[0]))
        # Resolve enough of the total leaderboard to find ten eligible records.
        # The exact eligible prefix is selected after metadata resolution below.
        ids.update(paper_id for paper_id, _ in total[:50])
    return ids


def _metric_template():
    return {"breadth": {"weekday": None, "weekend": None, "weekday_ticks": 0, "weekend_ticks": 0},
            "turnover": {"mean": None, "samples": 0},
            "short_readings": {"fraction": None, "short": 0, "displayed": 0},
            "coverage": {"distinct_ids": 0, "subjects": {}},
            "lead_time": {"median_hours": None, "pairs": 0, "missed": 0},
            "examples": {"largest_positive_leads": [], "short_lived": []},
            "fresh_ticks": 0, "missing_ticks": 0, "scheduled_ticks": 0}


def _evaluate(start, end, commits, snapshots, metadata, candidate_ids=None):
    from scripts.ranking import rank, usable
    times = [at for at, _ in commits]
    at_sha = {at: sha for at, sha in commits}
    ticks = list(_tick_times(start, end))
    resolved = {key: val for key, val in metadata.items() if isinstance(val, dict)}
    all_candidate_ids = set(metadata) if candidate_ids is None else set(candidate_ids)
    covered = sum(isinstance(metadata.get(key), dict) for key in all_candidate_ids)
    coverage = covered / len(all_candidate_ids) if all_candidate_ids else None
    per_window = {key: _metric_template() for key in WINDOWS}
    tick_rows = {key: [] for key in WINDOWS}
    day_ends = {}

    for tick in ticks:
        chosen = _select_at(times, tick)
        t = chosen["T"]
        fresh_base = chosen["B24"]
        freshness = t is not None and fresh_base is not None and t in at_sha and fresh_base in at_sha
        end_counts = snapshots.get(at_sha.get(t)) if t is not None else None
        if not end_counts or not freshness:
            for key in WINDOWS:
                per_window[key]["missing_ticks"] += 1
                per_window[key]["scheduled_ticks"] += 1
            continue
        # Fresh comparable means common 24h and 6h baseline overlap are valid.
        b6 = chosen["B6"]
        if b6 is None or b6 not in at_sha or not usable({t: end_counts, fresh_base: snapshots.get(at_sha[fresh_base], {})}, t, fresh_base):
            for key in WINDOWS:
                per_window[key]["missing_ticks"] += 1
                per_window[key]["scheduled_ticks"] += 1
            continue
        day_ends[tick.date()] = (tick, chosen, end_counts)
        for key in WINDOWS:
            metric = per_window[key]
            metric["fresh_ticks"] += 1
            metric["scheduled_ticks"] += 1
        for h in (3, 6, 12, 24):
            key = f"{h}h"
            baseline = chosen["B24"] if h == 24 else chosen[f"B{h}"]
            if baseline is None or baseline not in at_sha:
                per_window[key]["fresh_ticks"] -= 1
                per_window[key]["missing_ticks"] += 1
                continue
            base_counts = snapshots.get(at_sha[baseline], {})
            if not usable({t: end_counts, baseline: base_counts}, t, baseline):
                per_window[key]["fresh_ticks"] -= 1
                per_window[key]["missing_ticks"] += 1
                continue
            interior = [chosen["P"]]
            if h == 24:
                interior.append(chosen["B6"])
            compact = {t: end_counts, baseline: base_counts}
            for stamp in interior:
                if stamp is not None and stamp in at_sha:
                    compact[stamp] = snapshots.get(at_sha[stamp], {})
            ranked = rank(compact, t, baseline, interior)
            eligible = [row for row in ranked if row["id"] in resolved and resolved[row["id"]].get("subjects")]
            tick_rows[key].append({"tick": tick, "T": t, "baseline": baseline, "rows": eligible[:10], "all": eligible})
        # Lifetime total diagnostic is ordered only by T counts, common metadata cohort.
        total_rank = []
        for paper_id, value in sorted(end_counts.items(), key=lambda row: (-row[1], row[0])):
            if paper_id in resolved and resolved[paper_id].get("subjects"):
                total_rank.append({"id": paper_id, "from": _stamp(t), "before": 0, "total": value})
                if len(total_rank) == 10:
                    break
        tick_rows["total"].append({"tick": tick, "T": t, "baseline": t, "rows": total_rank, "all": total_rank})

    # Summaries per ranked window.
    for key, readings in tick_rows.items():
        metric = per_window[key]
        weekdays = [len(r["all"]) >= 10 for r in readings if r["tick"].weekday() < 5]
        weekends = [len(r["all"]) >= 10 for r in readings if r["tick"].weekday() >= 5]
        metric["breadth"] = {"weekday": sum(weekdays) / len(weekdays) if weekdays else None,
                              "weekend": sum(weekends) / len(weekends) if weekends else None,
                              "weekday_ticks": len(weekdays), "weekend_ticks": len(weekends)}
        pairs = []
        for left, right in zip(readings, readings[1:]):
            if left["T"] == right["T"] or len(left["rows"]) < 10 or len(right["rows"]) < 10:
                continue
            pairs.append(len({r["id"] for r in left["rows"]} & {r["id"] for r in right["rows"]}) / 10)
        metric["turnover"] = {"mean": sum(pairs) / len(pairs) if pairs else None, "samples": len(pairs)}
        displayed = [row for reading in readings for row in reading["rows"]]
        short = sum(_parse(row["from"]) > reading["baseline"] for reading in readings for row in reading["rows"])
        metric["short_readings"] = {"fraction": short / len(displayed) if displayed else None,
                                    "short": short, "displayed": len(displayed)}
        ids = {row["id"] for row in displayed}
        subjects = {}
        for paper_id in ids:
            for subject in resolved[paper_id].get("subjects", []):
                subjects[subject] = subjects.get(subject, 0) + 1
        metric["coverage"] = {"distinct_ids": len(ids), "subjects": dict(sorted(subjects.items()))}

    # Daily leaders and paired discovery leads; each candidate gets the same daily leader cohort.
    lead_examples = {key: [] for key in WINDOWS}
    missed_leads = {key: 0 for key in ("3h", "6h", "12h")}
    for day, (tick, chosen, _counts) in day_ends.items():
        if tick < datetime.combine(day, time(22, 0), tzinfo=UTC):
            continue
        leaders = next((r["rows"] for r in reversed(tick_rows["24h"]) if r["tick"].date() == day), [])[:10]
        midnight = datetime.combine(day + timedelta(days=1), time(), tzinfo=UTC)
        for key in ("3h", "6h", "12h"):
            same_day = [r for r in tick_rows[key] if r["tick"].date() == day]
            for leader in leaders:
                appearances = [r["tick"] for r in same_day if any(row["id"] == leader["id"] for row in r["rows"])]
                if not appearances:
                    missed_leads[key] += 1
                candidate_time = min(appearances) if appearances else midnight
                ref_appearances = [r["tick"] for r in tick_rows["24h"] if r["tick"].date() == day and any(row["id"] == leader["id"] for row in r["rows"])]
                ref_time = min(ref_appearances) if ref_appearances else midnight
                lead = (ref_time - candidate_time).total_seconds() / 3600
                lead_examples[key].append({"id": leader["id"], "day": day.isoformat(), "hours": lead})
    for key in ("3h", "6h", "12h"):
        vals = lead_examples[key]
        per_window[key]["lead_time"] = {"median_hours": median([x["hours"] for x in vals]) if vals else None,
                                         "pairs": len(vals), "missed": missed_leads[key]}
        per_window[key]["examples"]["largest_positive_leads"] = sorted(
            (x for x in vals if x["hours"] > 0), key=lambda x: (-x["hours"], x["id"]))[:5]
    # A short-lived row appears at one distinct T and neither adjacent distinct T.
    distinct = []
    for reading in tick_rows["24h"]:
        if not distinct or distinct[-1]["T"] != reading["T"]:
            distinct.append(reading)
    seen = {}
    for i, reading in enumerate(distinct):
        for row in reading["rows"]:
            seen.setdefault(row["id"], []).append(i)
    transient = []
    for paper_id, indexes in seen.items():
        if len(indexes) == 1:
            i = indexes[0]
            if (i == 0 or paper_id not in {x["id"] for x in distinct[i - 1]["rows"]}) and (i == len(distinct) - 1 or paper_id not in {x["id"] for x in distinct[i + 1]["rows"]}):
                transient.append(paper_id)
    short_examples = [{"id": value} for value in sorted(transient)[:5]]
    for key in WINDOWS:
        per_window[key]["examples"]["short_lived"] = short_examples

    scheduled_count = len(ticks)
    for key in WINDOWS:
        m = per_window[key]
        m["availability"] = m["fresh_ticks"] / scheduled_count if scheduled_count else None
        # Short lived items reflect the common benchmark's top-ten stream.
    return per_window, (covered / len(all_candidate_ids) if all_candidate_ids else None), len(all_candidate_ids)


def decide(windows, metadata_coverage):
    reasons = []
    candidates = ("6h", "12h")
    adequate = True
    for key in candidates:
        item = windows[key]
        if item["availability"] is None or item["availability"] < 0.9:
            adequate = False
            reasons.append(f"{key}: tick availability below 90%")
        if item["lead_time"]["pairs"] < 30:
            adequate = False
            reasons.append(f"{key}: fewer than 30 leader pairs")
    if metadata_coverage is None or metadata_coverage < 0.95:
        adequate = False
        reasons.append("metadata coverage below 95%")
    if not adequate:
        return "inconclusive", reasons
    for key in candidates:
        breadth = windows[key]["breadth"]["weekday"]
        lead = windows[key]["lead_time"]["median_hours"]
        if breadth is not None and breadth >= 0.8 and lead is not None and lead > 0:
            return key, reasons + [f"{key} meets weekday breadth and positive median lead"]
    return "24h", reasons + ["neither 6h nor 12h meets both signal thresholds"]


def replay(*, days=14, end=None, cache=".work/replay", out=None, offline=False):
    cache = Path(cache)
    existing = _load_manifest(cache)
    if end is None:
        if offline:
            if existing is None:
                raise ValueError("offline replay requires a pinned manifest")
            end_dt = _parse(existing["end"])
        else:
            now = datetime.now(UTC)
            end_dt = datetime.combine(now.date(), time(), tzinfo=UTC)
    else:
        end_dt = datetime.combine(date.fromisoformat(end), time(), tzinfo=UTC)
    start_dt = end_dt - timedelta(days=days)
    if offline and existing:
        start_dt = _parse(existing["start"])
    manifest, snapshots = _pin_inputs(cache, start_dt, end_dt, offline, existing)
    commits = [(_parse(row["at"]), row["sha"]) for row in manifest["commits"]]
    ids = _candidate_ids(snapshots, commits, start_dt, end_dt)
    metadata = _load_metadata(cache, ids, offline)
    metadata_path = cache / "metadata.json"
    if not metadata_path.exists():
        _atomic_json(metadata_path, metadata)
    metadata_digest = _digest(metadata_path.read_bytes())
    pinned_metadata_digest = manifest.get("metadata_sha256")
    if offline and pinned_metadata_digest != metadata_digest:
        raise ValueError("offline metadata cache does not match pinned manifest")
    manifest["metadata_sha256"] = metadata_digest
    _atomic_json(cache / "manifest.json", manifest)
    windows, metadata_coverage, cohort_size = _evaluate(start_dt, end_dt, commits, snapshots, metadata, ids)
    decision, reasons = decide(windows, metadata_coverage)
    last_t, delayed_updates = None, 0
    for tick in _tick_times(start_dt, end_dt):
        selected_t = _select_at([at for at, _ in commits], tick)["T"]
        if selected_t is not None and selected_t == last_t:
            delayed_updates += 1
        last_t = selected_t
    report = {"start": _stamp(start_dt), "end": _stamp(end_dt),
              "ticks": {"scheduled": len(list(_tick_times(start_dt, end_dt))),
                        "fresh": windows["6h"]["fresh_ticks"], "missing": windows["6h"]["missing_ticks"],
                        "delayed_updates": delayed_updates},
              "availability": windows["6h"]["availability"],
              "metadata_coverage": {"fraction": metadata_coverage, "resolved": sum(isinstance(metadata.get(x), dict) for x in ids), "union": cohort_size},
              "windows": windows, "decision": decision, "reasons": reasons,
              "limitations": ["Current arXiv classifications are applied retrospectively and may differ from historical classifications.",
                              "Leader sets are diagnostic targets, not scientific quality labels."],
              "manifest_sha256": _digest((cache / "manifest.json").read_bytes())}
    if out:
        _atomic_json(Path(out), report)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=14)
    parser.add_argument("--end", help="UTC end date YYYY-MM-DD")
    parser.add_argument("--cache", default=".work/replay")
    parser.add_argument("--out")
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args(argv)
    if args.days < 1 or args.days > 366:
        parser.error("--days must be between 1 and 366")
    try:
        report = replay(days=args.days, end=args.end, cache=args.cache, out=args.out, offline=args.offline)
    except (OSError, ValueError) as exc:
        print(f"replay: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, sort_keys=True, separators=(",", ":"), allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
