"""Compare frozen snapshots. --export blind.jsonl, grade 0..3, then --grades blind.jsonl."""
import argparse
import gzip
import hashlib
import json
import math
import random
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean

from scripts import discovery

QUERIES = ("global", "quant", "interp", "neuro", "biology", "economics")


def read(path):
    with (gzip.open if path.suffix == ".gz" else open)(path, "rt") as src:
        return json.load(src)


def variants(data, result, candidates):
    views = data["views"] | candidates.get("views", {})
    rows = result["rows"]
    eligible = {r["id"] for r in rows}
    sets = {"A": views.get(result["window"], {}).get("rows", []),
            "B": rows, "C": sorted(rows, key=discovery.order),
            "New": data["views"]["new"]["rows"]}
    return {name: [r["id"] for r in items if r["id"] in eligible] for name, items in sets.items()}


def metrics(ids, grades, low):
    values = [grades[k] for k in ids[:20]]
    def dcg(labels):
        return sum((2**v - 1)/math.log2(i + 2) for i,v in enumerate(labels[:10]))
    ideal = dcg(sorted(grades.values(), reverse=True))
    return (dcg(values)/ideal if ideal else 0, sum(x >= 2 for x in values[:10])/10,
            sum(k in low and grades[k] >= 2 for k in ids[:20]))


def gates(days):
    if len(days) < 28:
        return "Pending 28 fully judged days"
    held = [days[k] for k in sorted(days)[14:28]]
    def avg(model, idx, query=None):
        return mean(score[model][idx] for day in held for q,score in day.items() if not query or query == q)
    base = max(("A", "C", "New"), key=lambda m: avg(m, 0))
    diffs = [mean(x["B"][0] - x[base][0] for x in day.values()) for day in held]
    rng = random.Random(0)
    lower = sorted(mean(rng.choices(diffs, k=len(diffs))) for _ in range(2000))[49]
    worst = min(avg("B", 0, q) - avg(base, 0, q) for q in QUERIES)
    extra = avg("B", 2) - avg(base, 2)
    passed = lower > 0 and worst >= -.03 and extra >= 1 and avg("B", 0) >= avg(base, 0)*1.05
    return (f"{'Eligible for manual review' if passed else 'Hold'} vs {base}, "
            f"lower 95% bound {lower:.3f}, worst track {worst:+.3f}, useful low-attention delta {extra:+.2f}")


def evaluate(path, export, labels, days, previous):
    def sibling(name):
        return path.with_name(name + (".json.gz" if path.suffix == ".gz" else ".json"))
    data = read(path)
    result = read(sibling("discover"))
    discovery.validate(data, result)
    cache = sibling("candidates")
    candidates = read(cache) if cache.exists() else {}
    if candidates and candidates["generation"] != data["generation"]:
        raise ValueError("mismatched benchmark input")
    papers = data["papers"] | result["papers"]
    models = variants(data, result, candidates)
    top = set(models["B"][:20])
    day = data["generated_at"][:10]
    mix = Counter(src for r in result["rows"][:20] for src in r["signals"])
    print(f"### Discover · {day} · {result['window']}")
    print(f"{len(result['rows'])} of {result.get('total', len(result['rows']))} candidates, {sum(not papers[k]['fields'] for k in models['B'])} unclassified. "
          f"Top 20 overlap with A {len(top.intersection(models['A'][:20]))}, "
          f"distinct fields {len({r['field'] for r in result['rows'][:20]})}, "
          f"churn {len(top-previous) if previous else 'unknown'}, sources {dict(mix)}.")
    print("Window coverage", {k: len(v["rows"]) for k,v in (data["views"] | candidates.get("views", {})).items()})
    if export is None and not labels:
        return top
    topics = {k: discovery.tracks(p) for k,p in papers.items()}
    low = {r["id"] for r in result["rows"] if r["low"]}
    complete = {}
    for query in QUERIES:
        lists = {m: [k for k in ids if query in topics[k]][:20] for m,ids in models.items()}
        pool = set().union(*lists.values())
        grades = {}
        for key in pool:
            token = hashlib.sha256(json.dumps([data["generation"],query,key]).encode()).hexdigest()
            if export is not None:
                export[token] = dict(token=token, query=query, title=papers[key]["title"],
                                     abstract=papers[key].get("abstract"), grade=None)
            if token in labels:
                grades[key] = labels[token]
        if len(grades) == len(pool) and pool:
            complete[query] = {m: metrics(ids, grades, low) for m,ids in lists.items()}
            print(query, "nDCG@10, precision@10, useful low attention@20", complete[query])
    if len(complete) == len(QUERIES):
        days[day] = complete
    return top


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path, nargs="+", help="data.json files or archive directories")
    parser.add_argument("--export", type=Path)
    parser.add_argument("--grades", type=Path)
    args = parser.parse_args()
    labels, days, previous = {}, {}, set()
    export = {} if args.export else None
    if args.grades:
        for line in args.grades.read_text().splitlines():
            row = json.loads(line)
            if row["grade"] is None:
                continue
            if type(row["grade"]) is not int or row["grade"] not in range(4) or row["token"] in labels:
                raise ValueError("invalid or duplicate judgment")
            labels[row["token"]] = row["grade"]
    for path in args.data:
        for item in sorted(path.rglob("data.json.gz")) if path.is_dir() else [path]:
            previous = evaluate(item, export, labels, days, previous)
    if args.export:
        with args.export.open("x") as f:
            for key in sorted(export):
                print(json.dumps(export[key], ensure_ascii=False), file=f)
    print(gates(days))


if __name__ == "__main__":
    main()
