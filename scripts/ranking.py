"""Pure ranking helpers for archive observations and arXiv editions."""

from datetime import timedelta
import hashlib


def select(times, cutoff, hot_hours):
    """Choose the accepted end, optional previous reading, and two baselines."""
    ordered = sorted({t for t in times if t <= cutoff})
    result = {"T": None, "P": None, "Bhot": None, "Bday": None}
    if not ordered:
        return result

    end = ordered[-1]
    if cutoff - end > timedelta(hours=3):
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


def new_rows(feeds):
    latest = {}
    for feed in feeds.values():
        date = feed["date"]
        for paper_id, kind in feed["items"].items():
            old = latest.get(paper_id)
            if old is None or (date, kind == "new") > (old["date"], old["kind"] == "new"):
                latest[paper_id] = {"id": paper_id, "date": date, "kind": kind}

    def key(row):
        day = row["date"]
        token = (day + "|" + row["id"]).encode("ascii")
        return (-int(day.replace("-", "")), hashlib.sha256(token).digest(), row["id"])

    return sorted(latest.values(), key=key)


def usable(samples, end, base):
    """Return whether baseline IDs meet the archive's 90% retention floor."""
    if end not in samples or base not in samples or not samples[base]:
        return False
    baseline = samples[base]
    return sum(paper_id in samples[end] for paper_id in baseline) / len(baseline) >= 0.9
