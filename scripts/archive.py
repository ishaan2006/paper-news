"""Private rolling discovery input and independently verifiable daily snapshots."""
import argparse
import gzip
import hashlib
import json
import logging
import os
from datetime import timedelta
from pathlib import Path

from scripts import validation


def _cache(path, now):
    if not path or not Path(path).exists():
        return {}
    try:
        if Path(path).stat().st_size > 256 << 20:
            raise ValueError("cache exceeds 256 MiB")
        old = json.loads(Path(path).read_bytes())
        if (old["schema"] != 1 or validation._stamp(old["generated_at"], "cache") > now
                or not all(isinstance(old[k], dict) for k in ("papers", "first_seen"))):
            raise ValueError("invalid or future cache")
        return old
    except (OSError, ValueError, KeyError, TypeError, RecursionError) as exc:
        logging.warning("Ignoring invalid candidate cache: %s", exc)
        return {}


def candidate_index(data, state, capture, previous=None):
    now = validation._stamp(data["generated_at"], "generated_at")
    old = _cache(previous, now)
    seen = {}
    papers = {}
    aliases = data["aliases"]
    blocked = set(state["history"].get("retracted", []))
    blocked.update(aliases.get(k, k) for k in list(blocked))
    blocked.update(k for k, p in data["papers"].items() if p["retracted"])
    for key, paper in old.get("papers", {}).items():
        try:
            validation._id(key, "cached ID")
            validation._paper(paper, key, now)
            stamp = old["first_seen"][key]
            observed = validation._stamp(stamp, "first_seen")
            if observed > now or (observed < now - timedelta(days=30) and key not in data["papers"]):
                continue
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        target = aliases.get(key, key)
        if target not in blocked and not paper["retracted"]:
            seen[target] = min(stamp, seen.get(target, stamp))
            if target == key:
                papers[key] = paper
    for key, raw in capture.get("papers", {}).items():
        if key in aliases or key in blocked or raw.get("retracted"):
            continue
        paper = {k: v for k, v in raw.items() if k != "checked_at"}
        for field in ("openreview", "s2", "hn", "bsky", "lobsters", "code"):
            paper.setdefault(field, None)
            if isinstance(paper[field], dict):
                paper[field] = {k: v for k, v in paper[field].items() if k != "checked"}
        try:
            validation._id(key, "candidate")
            validation._paper(paper, key, now)
        except (TypeError, ValueError):
            continue
        papers[key] = paper
    papers.update((k, p) for k, p in data["papers"].items() if k not in blocked)
    coverage = capture.get("coverage", {})
    coverage["feeds"] = {}
    for name, feed in data["views"]["new"]["feeds"].items():
        dates = list(feed.get("dates", {}).values())
        count = len(feed["items"])
        # Hitting a page limit warrants review even when the request succeeded.
        limit = {"pubmed": 100, "europepmc": 150, "osf": 75, "ssrn": 3000}.get(name)
        coverage["feeds"][name] = dict(status=feed["status"], count=count,
                                       oldest=min(dates, default=feed["date"]),
                                       newest=max(dates, default=feed["date"]),
                                       at_limit=bool(limit and count >= limit))
    views = {k: dict(v) for k, v in capture["views"].items()}
    for name, view in views.items():
        view["rows"] = [r for r in view["rows"] if r["id"] not in blocked and r["id"] not in aliases]
        view["missing_metadata"] = sum(r["id"] not in papers for r in view["rows"])
    return dict(schema=1, generation=data["generation"], generated_at=data["generated_at"],
                papers=papers, views=views, coverage=coverage,
                first_seen={k: seen.get(k, data["generated_at"]) for k in papers})


def snapshot(path, root):
    from scripts.update import _atomic_write_bytes
    data = json.loads(path.read_bytes())
    validation.validate_pair(data, json.loads(path.with_name("state.json").read_bytes()))
    generation = data["generation"]
    folder = root / data["generated_at"][:10] / generation
    manifest = dict(schema=1, generated_at=data["generated_at"], generation=generation, files={})
    for name in ("data", "state", "candidates", "discover", "graph", "pilots"):
        file = path if name == "data" else path.with_name(name + ".json")
        if name in ("graph", "pilots") and not file.exists():
            continue
        raw = file.read_bytes()
        obj = json.loads(raw)
        if obj.get("generation") != generation:
            raise ValueError(f"mixed generation in {name}")
        if name == "candidates":
            manifest["coverage"] = obj["coverage"]
        payload = gzip.compress(raw, compresslevel=3, mtime=0)
        filename = name + ".json.gz"
        _atomic_write_bytes(folder / filename, payload)
        manifest["files"][filename] = dict(schema=obj.get("schema", 1), bytes=len(payload),
                                            sha256=hashlib.sha256(payload).hexdigest())
    _atomic_write_bytes(folder / "manifest.json", json.dumps(manifest, sort_keys=True).encode())
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    result = snapshot(args.data, args.directory)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
            print("\n### Collection coverage\n\nFeed | Status | Items | Oldest | Latest\n---|---|---:|---|---", file=summary)
            coverage = result["coverage"]
            for name, info in coverage["feeds"].items():
                label = info["status"] + (" (at limit)" if info["at_limit"] else "")
                print(name, label, info["count"], info["oldest"], info["newest"], sep=" | ", file=summary)
            print("\nRequest failures by source", coverage.get("errors", {}), file=summary)
            print("\nUnresolved IDs", coverage.get("unresolved"), "· Alias conflicts",
                  coverage.get("alias_conflicts"), "· Build seconds", coverage.get("elapsed_seconds"), file=summary)
