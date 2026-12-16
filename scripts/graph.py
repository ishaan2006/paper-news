"""Optional public evidence for Discover. Never used as ranking input."""
import json
import re
import sys
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from scripts.paper_ids import doi_key
from scripts.sources import safe_code, OPENALEX_URL


def download(url):
    with urlopen(Request(url, headers={"User-Agent": "PaperNews/1.0 (+https://github.com/ishaan2006/paper-news)"}), timeout=7) as r:
        body = r.read(4000001)
        if len(body) > 4000000:
            raise ValueError("oversize response")
        return body


def fetch(url):
    from scripts.cache import read
    return read(url, 6 * 3600, 4000000, lambda: download(url), json.loads)


def doi(key):
    return key[4:] if key.startswith("doi:") else "10.48550/arxiv." + key


def build(data, ids, get=fetch):
    deadline = time.monotonic() + 150
    papers = data["papers"]
    edges, metrics, stars, candidates = {}, {}, {}, []

    def query(provider, base, **params):
        counts = metrics.setdefault(provider, dict(requests=0, errors=0, links=0))
        if time.monotonic() >= deadline:
            counts["partial"] = True
            return {}
        counts["requests"] += 1
        try:
            result = get(base + ("?" + urlencode(params) if params else ""))
            if isinstance(result, dict):
                return result
        except HTTPError as exc:
            if exc.code == 404 and base.endswith("/releases/latest"):
                counts["no_release"] = counts.get("no_release", 0) + 1
                return {}
        except (OSError, ValueError):
            pass
        counts["errors"] += 1
        return {}

    def add(provider, key, label, title, url):
        if not isinstance(title, str) or not title.strip():
            return
        links = edges.setdefault(key, [])
        edge = dict(label=label, title=title.strip()[:240], url=url)
        if edge not in links:
            links.append(edge)
            metrics[provider]["links"] += 1

    def works(field, values, select):
        if not values:
            return []
        return query("OpenAlex", OPENALEX_URL, filter=field + ":" + "|".join(values),
                     select=select, **{"per-page": 50}).get("results", [])

    for start in range(0, min(250, len(ids)), 50):
        batch = ids[start:start+50]
        refs, targets = {}, {}
        for w in works("doi", [doi(i) for i in batch], "id,doi,referenced_works,is_retracted"):
            key = doi_key(w.get("doi"))
            if key not in batch or w.get("is_retracted"):
                continue
            targets[w["id"]] = key
            for ref in (w.get("referenced_works") or [])[:2]:
                if re.fullmatch(r"https://openalex.org/W[0-9]+", ref):
                    refs.setdefault(ref, []).append(key)
        for field, lookup in (("openalex", refs), ("cites", targets)):
            for i in range(0, len(lookup), 50):
                for w in works(field, [v.split("/")[-1] for v in list(lookup)[i:i+50]],
                               "id,title,referenced_works,is_retracted"):
                    url = w["id"]
                    if w.get("is_retracted") or not re.fullmatch(r"https://openalex.org/W[0-9]+", url):
                        continue
                    if field == "openalex":
                        for key in refs.get(url, []):
                            add("OpenAlex", key, "References", w.get("title"), url)
                    else:
                        for ref in set(w.get("referenced_works") or []) & targets.keys():
                            add("OpenAlex", targets[ref], "Cited by", w.get("title"), url)

    for key in [k for k in ids if safe_code(papers[k].get("code"))][:10]:
        repo = safe_code(papers[key]["code"])
        name = repo.split("github.com/")[1]
        info = query("GitHub", "https://api.github.com/repos/" + name)
        if info.get("html_url", "").lower() == repo.lower():
            stars[repo] = info.get("stargazers_count")
            add("GitHub", key, "Linked repository", name, repo)
            release = query("GitHub", "https://api.github.com/repos/" + name + "/releases/latest")
            if release.get("published_at"):
                add("GitHub", key, "Latest release", release["published_at"][:10], repo + "/releases/latest")

    for start in range(0, min(200, len(ids)), 20):
        terms = " OR ".join(json.dumps(doi(k)) for k in ids[start:start+20])
        result = query("DataCite", "https://api.datacite.org/dois",
                       query="relatedIdentifiers.relatedIdentifier:(" + terms + ")",
                       **{"page[size]": 50})
        for row in result.get("data", []):
            attrs = row["attributes"]
            kind = attrs["types"].get("resourceTypeGeneral")
            target = doi_key(row["id"])
            if kind not in ("Software", "Dataset") or not target:
                continue
            for rel in attrs.get("relatedIdentifiers", []):
                key = doi_key(rel.get("relatedIdentifier"))
                if key in papers and attrs.get("titles"):
                    add("DataCite", key, kind + " · " + str(rel.get("relationType", "related")),
                        attrs["titles"][0]["title"], "https://doi.org/" + quote(doi(target)))

    # Economics pilot stays in the evaluation archive until manually reviewed.
    result = query("Crossref", "https://api.crossref.org/works",
                   filter="type:posted-content", sort="created", order="desc", rows=50,
                   **{"query.bibliographic": "economics econometrics", "select": "DOI,title,created,relation"})
    for row in result.get("message", {}).get("items", []):
        key = doi_key(row.get("DOI"))
        if key and row.get("title"):
            candidates.append(dict(id=key, title=row["title"][0], known=key in papers,
                                   registered=row.get("created", {}).get("date-time")))
            for rel in row.get("relation", {}).get("is-preprint-of", []):
                other = doi_key(rel.get("id"))
                if other in papers:
                    add("Crossref", other, "Preprint", row["title"][0], "https://doi.org/" + quote(doi(key)))
    return dict(generation=data["generation"], edges=edges), dict(
        generation=data["generation"], generated_at=data["generated_at"], providers=metrics, stars=stars, economics=candidates)


def main(path):
    data = json.loads(path.read_bytes())
    discovery = json.loads(path.with_name("discover.json").read_bytes())
    if discovery["generation"] != data["generation"]:
        raise ValueError("generation mismatch")
    data["papers"].update(discovery.get("papers", {}))
    ids = [r["id"] for r in discovery["rows"]]
    graph, report = build(data, ids)
    for name, doc in [("pilots", report), ("graph", graph)]:
        path.with_name(name + ".json").write_text(json.dumps(doc, separators=(",", ":")))
    print(report["providers"])
    print("Economics pilot records:", len(report["economics"]))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
