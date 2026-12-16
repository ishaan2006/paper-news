"""Build deterministic, generation-bound recommendations. Hot stays independent."""
import argparse
import gzip
import hashlib
import json
import math
import re
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from xml.etree import ElementTree as ET

from scripts import feed, ranking, validation

TRACKS = {
    "quant": r"q-fin|econ\.EM|quantitative finance|finance|econometrics?|financial markets?|asset pricing|portfolio optimization|market microstructure|order books?|trading|arbitrage|hedging|option pricing|volatility|time[- ]series|stochastic control|change[- ]?point detection|optimal stopping|kalman filter|cointegration|garch|probabilistic forecasting",
    "interp": r"mechanistic interpretability|activation patching|sparse autoencoders?|feature steering|steering vectors?|circuit discovery|representation analysis",
    "neuro": r"neuroscience|neurobiology|cortex|cortical|neurons?|brain|neural coding|synaptic|q-bio.NC",
}


def tracks(paper):
    text = " ".join([paper["title"], paper.get("abstract") or "", *paper["subjects"]])
    return ({name for name, pattern in TRACKS.items() if re.search(r"\b(?:" + pattern + r")\b", text, re.I)}
            | set(paper["fields"]) | {"global"})


def order(row):
    return -row["score"], row["age_days"], row["id"]


def diversify(rows, papers, day):
    """Select the first page, leaving all other records in score order."""
    chosen, fields, authors = {}, Counter(), Counter()
    low = [r for r in rows if r["low"]]
    seeds = {r["id"]: hashlib.sha256((day + r["id"]).encode()).digest() for r in low}
    for slot in range(1, min(20, len(rows)) + 1):
        reserved = slot % 5 == 0
        pool = sorted(low, key=lambda r: (fields[r["field"]], seeds[r["id"]])) if reserved else []
        for relax in range(3):
            for row in pool + rows:
                key = row["id"]
                ids = (papers[key].get("people") or {}).get("ids") or [None]
                lead = ids[0]
                if key in chosen or (not relax and fields[row["field"]] >= 6):
                    continue
                if lead and relax < 2 and authors[lead] >= 2:
                    continue
                fields[row["field"]] += 1
                authors[lead] += 1
                chosen[key] = dict(row, reason="Overlooked work" if reserved and row["low"] else row["reason"])
                break
            else:
                continue
            break
    return list(chosen.values()) + [r for r in rows if r["id"] not in chosen]


def score(signals, age):
    product = 1
    for source, s in signals.items():
        if (source not in ranking.WEIGHTS or type(s["gain"]) is not int or s["gain"] <= 0
                or not 0 < s["hours"] <= s["window"] <= 168
                or type(s["scale"]) is not int or s["scale"] < ranking.FLOORS[source]):
            raise ValueError("invalid discovery signal")
        normalized = min(1, math.log1p(s["gain"]) / math.log1p(s["scale"]))
        product *= 1 - ranking.WEIGHTS[source] * normalized * math.sqrt(s["hours"] / s["window"])
    attention = 1 - product
    breadth = min(1, max(0, len(signals) - 1) / 2)
    freshness = 2 ** (-age / 7)
    return dict(score=round(.65 * attention + .15 * breadth + .2 * freshness, 6),
                attention=round(attention, 6), breadth=breadth, freshness=round(freshness, 6))


def build(data, candidates=None):
    now = datetime.fromisoformat(data["generated_at"])
    candidates = candidates or {}
    if candidates and candidates["generation"] != data["generation"]:
        raise ValueError("candidate generation mismatch")
    papers = candidates.get("papers", {}) | data["papers"]
    views = data["views"] | candidates.get("views", {})
    dates = {r["id"]: r["date"] for r in data["views"]["new"]["rows"]}
    seen = candidates.get("first_seen", {})
    window = next((k for k in ("week", "24h", "hot") if views.get(k, {}).get("as_of")), None)
    view = views.get(window, {})
    movers = {r["id"]: r for r in view.get("rows", [])}
    if window:
        end, base = (datetime.fromisoformat(view[k]) for k in ("as_of", "baseline"))
        if not base < end <= now:
            raise ValueError("invalid discovery window")
        hours = {"week": 168, "24h": 24, "hot": data["hot_hours"]}[window]
    groups, records = defaultdict(list), []
    for key, paper in papers.items():
        if paper["retracted"] or key in data.get("aliases", {}):
            continue
        if key not in data["papers"]:
            validation._id(key, "candidate")
            validation._paper(paper, key, now)
        stamp = paper.get("submitted_at")
        basis = "submitted"
        if not stamp:
            stamp = dates.get(key)
            basis = "registration" if paper["source"] == "ssrn" else "announcement"
        if not stamp:
            stamp, basis = seen.get(key, data["generated_at"]), "observed"
        start = datetime.fromisoformat(stamp if len(stamp) > 10 else stamp + "T00:00:00Z")
        age = round((now - start).total_seconds() / 86400, 6)
        if age < 0 or (age > 30 and key not in movers and key not in dates):
            continue
        field = (paper["fields"] or ["unknown"])[0]
        band = 0 if age < 2 else 1 if age <= 7 else 2
        row = movers.get(key, {})
        signals = {}
        for src, gain in row.get("gains", {}).items():
            metric = row.get("story_metrics", {}).get(src)
            if metric:
                gain = metric["gain"]
                if gain <= 0:
                    continue
            if src not in ranking.WEIGHTS or type(gain) is not int or gain <= 0:
                raise ValueError("invalid gain")
            since = base
            if src == "hf" and row.get("hf"):
                since = datetime.fromisoformat(row["hf"]["from"])
            span = min(hours, metric["hours"] if metric else (end - since).total_seconds() / 3600)
            if round(span, 6) <= 0:
                continue
            signals[src] = dict(gain=gain, hours=round(span, 6), window=hours)
            for group in ((src, field, band), (src, field), (src,)):
                groups[group].append(gain)
        records.append(dict(id=key, date=stamp[:10], basis=basis, field=field, band=band,
                            age_days=age, signals=signals))
    scales = {k: ranking.scale(values, ranking.FLOORS[k[0]]) for k, values in groups.items()}
    by_field = defaultdict(list)
    for r in records:
        band = r.pop("band")
        field, signals = r["field"], r["signals"]
        notes = []
        for src, signal in signals.items():
            group = next(g for g in ((src, field, band), (src, field), (src,)) if len(groups[g]) >= 30 or len(g) == 1)
            signal.update(scale=scales[group], n=len(groups[group]))
            notes.append(f"{src} +{signal['gain']} in {signal['hours']:.1f}h (scale {scales[group]}, n={signal['n']})")
        r.update(score(signals, r["age_days"]))
        if signals:
            by_field[field].append(r["attention"])
        r["details"] = " · ".join(notes or ["No measured positive gain"]) + f" · {r['basis']} {r['date']}"
        r["reason"] = "Multiple communities" if len(signals) > 1 else "Rising attention" if signals else "Recent research"
    cut = {k: sorted(v)[(len(v)-1)//4] for k, v in by_field.items()}
    for r in records:
        # Absent counters cannot substantiate a measured zero.
        r["low"] = bool(r["signals"]) and r["attention"] <= cut[r["field"]]
    rows = diversify(sorted(records, key=order), papers, now.date().isoformat())
    extra = {r["id"]: papers[r["id"]] for r in rows if r["id"] not in data["papers"]}
    return dict(generation=data["generation"], model=1, window=window, rows=rows, papers=extra)


def validate(data, result):
    if result["generation"] != data["generation"] or result["model"] != 1:
        raise ValueError("discovery generation or model mismatch")
    papers = result["papers"] | data["papers"]
    seen = set()
    for r in result["rows"]:
        key = r["id"]
        if key in seen or key not in papers or papers[key]["retracted"] or key in data.get("aliases", {}):
            raise ValueError("duplicate or ineligible discovery result")
        seen.add(key)
        if not 0 <= r["age_days"] < 1e6 or any(r[k] != v for k,v in score(r["signals"], r["age_days"]).items()):
            raise ValueError("unverifiable discovery score")


def rss(rows, papers, topic):
    root = ET.Element("rss", version="2.0")
    channel = ET.SubElement(root, "channel")
    ET.SubElement(channel, "title").text = "Paper News · " + topic.title()
    ET.SubElement(channel, "link").text = "https://ishaan2006.github.io/paper-news/#" + topic
    ET.SubElement(channel, "description").text = "Research discovery recommendations"
    for row in rows[:30]:
        p = papers[row["id"]]
        url = feed._page_url(p, row["id"])
        if url:
            item = ET.SubElement(channel, "item")
            ET.SubElement(item, "title").text = feed._paper_text(p["title"])
            ET.SubElement(item, "link").text = ET.SubElement(item, "guid").text = url
            ET.SubElement(item, "description").text = feed._clean_text(row["details"])
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def bounded(result, limit=500 * 1024):
    """Retain current IDs first, then the highest ranked historical records that fit."""
    rows, extras = result["rows"], result["papers"]
    result["total"] = len(rows)
    keys = [r["id"] for r in rows if r["id"] in extras]
    n = len(keys)
    while True:
        result["papers"] = {k: extras[k] for k in keys[:n]}
        result["rows"] = [r for r in rows if r["id"] not in extras or r["id"] in result["papers"]]
        payload = json.dumps(result, allow_nan=False, separators=(",", ":"), ensure_ascii=False).encode()
        size = len(gzip.compress(payload, compresslevel=6, mtime=0))
        if size <= limit or not n:
            return payload
        n = int(n * .95 * limit / size)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    path = parser.parse_args().data
    data = json.loads(path.read_bytes())
    validation.validate_public(data)
    cache = path.with_name("candidates.json")
    result = build(data, json.loads(cache.read_bytes()) if cache.exists() else None)
    validate(data, result)
    payload = bounded(result)
    papers = data["papers"] | result["papers"]
    topics = {k: tracks(p) for k,p in papers.items()}
    for name, match in (("discover", {"global"}), ("quant", {"quant"}), ("interp", {"interp","neuro"})):
        rows = [r for r in result["rows"] if topics[r["id"]] & match]
        path.with_name(name + ".xml").write_bytes(rss(rows, papers, name))
    path.with_name("discover.json").write_bytes(payload)


if __name__ == "__main__":
    main()
