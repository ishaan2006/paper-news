"""Pure ranking helpers for archive observations and arXiv editions."""

from datetime import datetime, timedelta
import math
import hashlib


def _select_end(times, cutoff):
    ordered = sorted({t for t in times if t <= cutoff})
    if not ordered or cutoff - ordered[-1] > timedelta(hours=3):
        return None, ordered
    return ordered[-1], ordered


def select(times, cutoff, hot_hours):
    """Choose the accepted end, optional previous reading, and two baselines."""
    end, ordered = _select_end(times, cutoff)
    result = {"T": None, "P": None, "Bhot": None, "Bday": None}
    if end is None:
        return result
    result["T"] = end

    earlier = [t for t in ordered if t < end]
    previous = [t for t in earlier if end - t <= timedelta(hours=2)]
    if previous:
        result["P"] = previous[-1]

    def baseline(hours):
        target = timedelta(hours=hours)
        candidates = [t for t in earlier if abs((end - t) - target) <= timedelta(seconds=3600)]
        return min(candidates, key=lambda t: (abs((end - t) - target), t), default=None)

    result["Bhot"] = baseline(hot_hours)
    result["Bday"] = result["Bhot"] if hot_hours == 24 else baseline(24)
    return result


def select_week(times, cutoff, *, tolerance_hours=6) -> dict[str, datetime | None]:
    """Choose the accepted end and optional 7-day baseline."""
    end, ordered = _select_end(times, cutoff)
    if end is None:
        return {"T": None, "Bweek": None}
    target = timedelta(days=7)
    tolerance = timedelta(hours=tolerance_hours)
    candidates = [t for t in ordered if t < end and abs((end - t) - target) <= tolerance]
    bweek = min(candidates, key=lambda t: (abs((end - t) - target), t), default=None)
    return {"T": end, "Bweek": bweek}


def select_range(times, cutoff, hours, tolerance_hours) -> dict[str, datetime | None]:
    """Choose an end and a baseline for a longer ranked window."""
    end, ordered = _select_end(times, cutoff)
    if end is None:
        return {"T": None, "B": None}
    target = timedelta(hours=hours)
    tolerance = timedelta(hours=tolerance_hours)
    candidates = [t for t in ordered if t < end and abs((end - t) - target) <= tolerance]
    baseline = min(candidates, key=lambda t: (abs((end - t) - target), t), default=None)
    return {"T": end, "B": baseline}


def rank(samples, end, base, interior):
    times = [base] + sorted({t for t in interior if t is not None and base < t < end})
    rows = []
    for key, total in samples[end].items():
        start = next((t for t in times if key in samples[t]), None)
        if start is not None:
            before = samples[start][key]
            if total > before:
                rows.append({"id": key, "from": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                             "before": before, "total": total})
    return sorted(rows, key=lambda row: (row["before"] - row["total"], row["from"], row["id"]))


def new_rows(feeds, aliases=None):
    aliases = aliases or {}
    latest = {}
    for feed in feeds.values():
        dates = feed.get("dates", {})
        for paper_id, kind in feed["items"].items():
            date = dates.get(paper_id, feed["date"])
            paper_id = aliases.get(paper_id, paper_id)
            old = latest.get(paper_id)
            if old is None or (date, kind == "new") > (old["date"], old["kind"] == "new"):
                latest[paper_id] = {"id": paper_id, "date": date, "kind": kind}

    def key(row):
        day = row["date"]
        token = (day + "|" + row["id"]).encode("ascii")
        return (-int(day.replace("-", "")), hashlib.sha256(token).digest(), row["id"])

    return sorted(latest.values(), key=key)


def canonical_gains(stories_by_paper, aliases):
    """Group linked versions by canonical key and count each stable story once."""
    grouped = {}
    for key, stories in stories_by_paper.items():
        canonical = aliases.get(key, key)
        for story in stories:
            old = grouped.setdefault(canonical, {}).get(story["id"])
            rank = lambda item: (item.get("points", 0), item.get("engagement", 0),
                                 tuple(sorted((name, repr(value)) for name, value in item.items())))
            if old is None or rank(story) > rank(old):
                grouped[canonical][story["id"]] = story
    def story_order(story):
        if "points" in story:
            story_id = story["id"]
            return (-story["points"], -story.get("comments", 0),
                    (0, int(story_id)) if story_id.isdigit() else (1, story_id))
        return (-story.get("engagement", 0), story["id"])

    return {key: sorted(stories.values(), key=story_order) for key, stories in grouped.items()}


def usable(samples, end, base):
    """Return whether baseline IDs meet the archive's 90% retention floor."""
    if end not in samples or base not in samples or not samples[base]:
        return False
    baseline = samples[base]
    return sum(paper_id in samples[end] for paper_id in baseline) / len(baseline) >= 0.9


# Cross-source attention score. Weights are static trust levels; scales are dynamic per build,
# so one unit means "as large as a top-10% mover on that source" whatever the source's units.
WEIGHTS = {"hf": 1.0, "hn": 0.8, "lobsters": 0.6, "bsky": 0.5}
FLOORS = {"hf": 5, "hn": 20, "lobsters": 10, "bsky": 10}  # a quiet source cannot make a tiny gain look like a top mover
LONG_RANGE_VIEWS = frozenset({"month", "3month", "6month", "year"})


def weights_for_view(name):
    """Use only the year-long source for views beyond the retained story-history horizon."""
    return {"hf": WEIGHTS["hf"]} if name in LONG_RANGE_VIEWS else WEIGHTS


def scale(gains, floor):
    """Nearest-rank 90th percentile of positive gains, never below *floor*."""
    values = sorted(g for g in gains if g > 0)
    if not values:
        return floor
    return max(floor, values[-(-9 * len(values) // 10) - 1])


def score(gains, scales, weights=WEIGHTS):
    total = sum(weights[s] * math.log1p(g) / math.log1p(scales[s]) for s, g in gains.items())
    return round(total, 6)


def combine(by_source, weights=WEIGHTS, floors=FLOORS):
    """Merge {source: {id: positive gain}} into rows sorted by score, then HF gain, then ID."""
    scales = {s: scale(g.values(), floors[s]) for s, g in by_source.items() if g}
    ids = sorted({key for g in by_source.values() for key in g})
    rows = []
    for key in ids:
        gains = {s: g[key] for s, g in by_source.items() if g.get(key, 0) > 0}
        rows.append({"id": key, "score": score(gains, scales, weights), "gains": gains})
    rows.sort(key=lambda r: (-r["score"], -r["gains"].get("hf", 0), r["id"]))
    return rows, scales
