"""Paper News v2 contract: every arXiv archive feed. Fixture lives in expected.json."""
import datetime as dt
import hashlib
import json
import math
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from xml.etree import ElementTree as ET

EXPECTED = json.loads(Path(__file__).with_name("expected.json").read_text())
NOW = dt.datetime.fromisoformat("2026-12-11T16:17:00Z")
A, B, C, D, E, F, G, H = [f"2612.{n:05d}" for n in range(1, 9)]
HF = "https://huggingface.co"
STATS = "hysts-bot-data/daily-papers-stats"
COMMITS = f"{HF}/api/datasets/{STATS}/commits/main"
META = HF + "/datasets/hysts-bot-data/daily-papers/resolve/main/data.json"
RSS = "https://rss.arxiv.org/rss/"
ATOM = "https://export.arxiv.org/api/query"
HN = "https://hn.algolia.com/api/v1/search_by_date"
BSKY = "https://api.bsky.app/xrpc/app.bsky.feed.searchPosts"
OPENREVIEW = "https://api2.openreview.net/notes/search"
DID = "did:plc:" + "a" * 24
ATTENTION_DOMAINS = ("arxiv.org", "biorxiv.org", "medrxiv.org", "doi.org", "nature.com", "science.org",
                     "pnas.org", "cell.com", "ssrn.com", "journals.plos.org", "link.springer.com",
                      "onlinelibrary.wiley.com")


def bsky_post(rkey, hours_ago, likes, links=(), card=None, media=None):
    at = (NOW - dt.timedelta(hours=hours_ago)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    record = {"createdAt": at, "facets": [{"features": [{"$type": "app.bsky.richtext.facet#link", "uri": u}]} for u in links]}
    if card:
        record["embed"] = {"$type": "app.bsky.embed.external", "external": {"uri": card}}
    if media:
        record["embed"] = {"$type": "app.bsky.embed.recordWithMedia", "media": {"external": {"uri": media}}}
    return {"uri": f"at://{DID}/app.bsky.feed.post/{rkey}", "indexedAt": at, "record": record,
            "likeCount": likes, "repostCount": likes // 3, "quoteCount": 0}


BSKY_LATEST = [  # C is in both pages; a zero-engagement bot post and a non-arXiv link add nothing
    bsky_post("3aaaaaaaaaac2", 1, 23, links=[f"https://arxiv.org/abs/{C}"]),
    bsky_post("3aaaaaaaaaah2", 3, 3, card=f"https://arxiv.org/abs/{H}v1"),
    bsky_post("3aaaaaaaaaae2", 5, 5, media=f"https://arxiv.org/pdf/{E}"),
    bsky_post("3aaaaaaaaaaf2", 0.5, 0, links=[f"https://arxiv.org/abs/{F}"]),
    bsky_post("3aaaaaaaaaax2", 1, 40, links=["https://example.com/abs/2612.00004"]),
]
BSKY_TOP = [BSKY_LATEST[0], bsky_post("3aaaaaaaaaab2", 48, 38, links=[f"https://arxiv.org/abs/{B}"])]


def openreview_notes(title):
    if title.lower() != "index & search":
        return []
    def note(forum, venue, venueid):
        return {"id": forum, "forum": forum, "content": {"title": {"value": "Index & Search"},
                "venue": {"value": venue}, "venueid": {"value": venueid}}}
    return [note("corrMirror1", "CoRR 2026", "dblp.org/journals/CORR/2026"),
            note("wkshp_1", "ODI 2026 Poster", "NeurIPS.cc/2026/Workshop/ODI"),
            note("abcDEF123", "ICLR 2027 Conference Submission", "ICLR.cc/2027/Conference/Submission")]


S2 = "https://api.semanticscholar.org/graph/v1/paper/batch"
S2_RECORDS = {
    A: {"paperId": "a" * 40, "externalIds": {"ArXiv": A}, "url": "https://www.semanticscholar.org/paper/" + "a" * 40,
        "citationCount": 12, "influentialCitationCount": 3,
        "tldr": {"model": "tldr@v2.0.0", "text": "A fast   index for\nsearch."}},
    B: {"paperId": "b" * 40, "externalIds": {"ArXiv": B}, "url": "https://www.semanticscholar.org/paper/" + "b" * 40,
        "citationCount": 0, "influentialCitationCount": 0, "tldr": None},
}


def fake_post(url, payload):
    if not url.startswith(S2 + "?fields=") or set(payload) != {"ids"} or not 0 < len(payload["ids"]) <= 500:
        raise AssertionError(url)
    rows = [S2_RECORDS.get(raw.removeprefix("ARXIV:")) for raw in payload["ids"]]
    return 200, {}, json.dumps(rows).encode()


HN_HITS = [  # cold start: only stories posted inside a window count; other hosts and URL-less stories are ignored
    {"objectID": "9002", "url": f"https://arxiv.org/pdf/{A}", "points": 5, "num_comments": 0, "created_at_i": int(NOW.timestamp()) - 3 * 86400},
    {"objectID": "9001", "url": f"https://arxiv.org/abs/{A}v2", "points": 42, "num_comments": 17, "created_at_i": int(NOW.timestamp()) - 7200},
    {"objectID": "9003", "url": f"https://www.arxiv.org/pdf/{B}v2.pdf", "points": 3, "num_comments": 1, "created_at_i": int(NOW.timestamp()) - 30 * 3600},
    {"objectID": "9004", "url": f"https://example.com/abs/{C}", "points": 99, "num_comments": 9, "created_at_i": int(NOW.timestamp()) - 3600},
    {"objectID": "9005", "url": None, "points": 50, "num_comments": 4, "created_at_i": int(NOW.timestamp()) - 3600},
    {"objectID": "9006", "url": f"https://arxiv.org/abs/{G}", "points": 7, "num_comments": 2, "created_at_i": int(NOW.timestamp()) - 40 * 3600},
    {"objectID": "9007", "url": f"https://arxiv.org/html/{E}v1", "points": 25, "num_comments": 3, "created_at_i": int(NOW.timestamp()) - 7200},
]
HOURS = [0, 1, 6, 24, 26]
SHA = {h: f"{h+1:040x}" for h in HOURS}
VALUES = {
    A: [41, 36, 23, 20, 20],
    B: [172, 171, 170, 100, 100],
    C: [87, 80, None, None, None],
    D: [39, 37, 45, 40, 40],
    G: [500, None, None, None, None],
    H: [60, 55, 40, 10, 10],
}


def stamp(h):
    return (NOW - dt.timedelta(hours=h, minutes=7)).strftime("%Y-%m-%dT%H:%M:%SZ")


def counters(h):
    return [{"arxiv_id": k, "upvotes": v[HOURS.index(h)], "num_comments": 0}
            for k, v in VALUES.items() if v[HOURS.index(h)] is not None]


def item(key, title, by, subject, kind="new", version=1):
    return f"""<item><title>{title}</title><dc:creator>{by}</dc:creator>
      <guid isPermaLink="false">oai:arXiv.org:{key}v{version}</guid>
      <link>https://arxiv.org/abs/{key}</link><category>{subject}</category>
      <arxiv:announce_type>{kind}</arxiv:announce_type>
      <pubDate>Fri, 11 Dec 2026 00:00:00 -0500</pubDate></item>"""


def rss(body):
    return f"""<rss version="2.0" xmlns:arxiv="http://arxiv.org/schemas/atom"
      xmlns:dc="http://purl.org/dc/elements/1.1/"><channel>
      <pubDate>Fri, 11 Dec 2026 00:00:00 -0500</pubDate>{body}</channel></rss>"""


QUIET = rss("")
ARCHIVES = ("astro-ph", "cond-mat", "cs", "econ", "eess", "gr-qc", "hep-ex", "hep-lat", "hep-ph",
            "hep-th", "math", "math-ph", "nlin", "nucl-ex", "nucl-th", "physics", "q-bio", "q-fin",
            "quant-ph", "stat")


CS = rss(item(A, "Index &amp; Search", "Ada Reed, Sam Xu", "cs.IR")
         + item(E, "Untallied &lt;paper&gt;", "Eve Roy", "cs.PL")
         + item(D, "Correction", "Dee Hou", "cs.DC", "replace", 2))
ML = rss(item(A, "Index &amp; Search", "Ada Reed, Sam Xu", "stat.ML", "cross")
         + item(F, "Across Fields", "Fatima Kim", "stat.ML", "cross"))
ENTRIES = {
    B: ("Earlier\n Peak", "Bo Singh", "cs.LG", 2, "2026-12-03T12:00:00Z"),
    C: ("Newly Tracked", "Cal Liu", "cs.DC", 1, "2026-12-04T09:00:00Z"),
    H: ("Beyond CS", "Han Wu", "math.NT", 1, "2026-12-04T09:00:00Z"),
}


def atom(ids):
    body = ""
    for key in reversed(ids):
        title, author, subject, version, submitted = ENTRIES[key]
        body += f"""<entry><id>http://arxiv.org/abs/{key}v{version}</id>
          <published>{submitted}</published><title>{title}</title>
          <author><name>{author}</name></author><category term="{subject}"/></entry>"""
    return '<feed xmlns="http://www.w3.org/2005/Atom">' + body + '</feed>'


def fake_get(url):
    headers = {}
    if url in (COMMITS, COMMITS + "?cursor=second"):
        hours = HOURS[:2] if url == COMMITS else HOURS[2:]
        if url == COMMITS:
            headers["link"] = f'<{COMMITS}?cursor=second>; rel="next"'
        data = [{"id": SHA[h], "date": stamp(h), "title": "Upload data.json with huggingface_hub"}
                for h in hours]
    elif url.startswith(f"{HF}/datasets/{STATS}/resolve/"):
        h = next((h for h in HOURS if url == f"{HF}/datasets/{STATS}/resolve/{SHA[h]}/data.json"), None)
        if h is None:
            raise AssertionError(url)
        data = counters(h)
    elif url == META:
        data = [{"arxiv_id": A, "github": "https://github.com/example/index/"},
                {"arxiv_id": B, "github": "https://github.com.invalid/b/evil"}]
    elif url.startswith(RSS) and url[len(RSS):] in ARCHIVES:
        data = {"cs": CS, "stat": ML}.get(url[len(RSS):], QUIET)
    elif url.startswith("https://api.biorxiv.org/details/"):
        path = urlsplit(url).path.strip("/").split("/")
        if len(path) != 5 or path[0] != "details" or path[1] not in ("biorxiv", "medrxiv") or path[4] != "0":
            raise AssertionError("Unexpected Rxiv request " + url)
        try:
            start, end = dt.date.fromisoformat(path[2]), dt.date.fromisoformat(path[3])
        except ValueError as exc:
            raise AssertionError("Invalid Rxiv date range " + url) from exc
        if (end - start).days not in (0, 1):
            raise AssertionError("Unexpected Rxiv date range " + url)
        data = {"messages": [{"status": "ok", "count": 0, "cursor": 0}], "collection": []}
    elif url.startswith(HN + "?"):
        query = parse_qs(urlsplit(url).query)
        window = query["numericFilters"][0].removeprefix("created_at_i>")
        if (not window.isdigit() or query["tags"] != ["story"] or query["restrictSearchableAttributes"] != ["url"]
                or query.get("query", [None])[0] not in ATTENTION_DOMAINS):
            raise AssertionError(url)
        data = {"hits": HN_HITS if query["query"] == ["arxiv.org"] else []}
    elif url.startswith(BSKY + "?"):
        query = parse_qs(urlsplit(url).query)
        domain = query.get("q", [""])[0].removeprefix("domain:")
        if domain not in ATTENTION_DOMAINS or "cursor" in query:
            raise AssertionError(url)
        if query.get("sort") not in (["latest"], ["top"]) or query.get("limit") != ["100"]:
            raise AssertionError(url)
        data = {"posts": (BSKY_LATEST if query["sort"] == ["latest"] else BSKY_TOP)
                if domain == "arxiv.org" else []}
    elif url.startswith(OPENREVIEW + "?"):
        query = parse_qs(urlsplit(url).query)
        data = {"notes": openreview_notes(query["term"][0].strip('"')), "count": 0}
    elif url.startswith("https://lobste.rs/"):
        data = []
    elif url.startswith("https://api.crossref.org/works?"):
        data = {"message": {"items": []}}
    elif url.startswith("https://api.osf.io/v2/preprints/?"):
        data = {"data": []}
    elif url.startswith("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?"):
        data = {"esearchresult": {"idlist": []}}
    elif url.startswith("https://www.ebi.ac.uk/europepmc/webservices/rest/search?"):
        data = {"hitCount": 0, "resultList": {"result": []}, "nextCursorMark": None}
    elif url.startswith("https://api.openalex.org/works?"):
        data = {"results": []}
    elif url.startswith(ATOM + "?"):
        query = parse_qs(urlsplit(url).query)
        ids = query["id_list"][0].split(",")
        if query["max_results"] != [str(len(ids))] or not set(ids) <= ENTRIES.keys():
            raise AssertionError(url)
        data = atom(ids)
    else:
        raise AssertionError("Unexpected GET " + url)
    return 200, headers, (data if isinstance(data, str) else json.dumps(data)).encode()


class Contract(unittest.TestCase):
    maxDiff = None

    def test_fixture(self):
        doc = EXPECTED
        self.assertEqual(doc["generated_at"], NOW.strftime("%Y-%m-%dT%H:%M:%SZ"))
        self.assertEqual(set(doc["papers"]), {A, B, C, E, F, H})
        self.assertEqual(tuple(doc["views"]["new"]["feeds"]),
                         ARCHIVES + ("biorxiv", "medrxiv", "osf", "pubmed", "europepmc", "ssrn"))
        for source in ("osf", "pubmed", "europepmc", "ssrn"):
            self.assertEqual(doc["views"]["new"]["feeds"][source]["status"], "quiet")
            self.assertEqual(doc["views"]["new"]["feeds"][source]["date"], None)
            self.assertEqual(doc["views"]["new"]["feeds"][source]["items"], {})
        self.assertEqual(doc["papers"][A]["hn"], {"id": "9001", "points": 42, "comments": 17})
        self.assertEqual(doc["papers"][B]["hn"], {"id": "9003", "points": 3, "comments": 1})
        self.assertEqual(doc["papers"][E]["hn"], {"id": "9007", "points": 25, "comments": 3})
        self.assertEqual({k for k, p in doc["papers"].items() if p["hn"]}, {A, B, E})
        self.assertEqual(doc["papers"][C]["bsky"], {"post": DID + "/3aaaaaaaaaac2", "engagement": 30})
        self.assertIsNone(doc["papers"][F]["bsky"])  # the bot post has no engagement
        self.assertEqual(doc["papers"][A]["openreview"], {
            "checked": "2026-12-11", "forum": "abcDEF123", "venue": "ICLR 2027 Conference Submission"})
        self.assertEqual(doc["papers"][B]["openreview"], {"checked": "2026-12-11", "forum": None, "venue": None})
        self.assertEqual(doc["papers"][F]["openreview"]["checked"], "2026-12-11")
        self.assertEqual(doc["papers"][A]["s2"], {"checked": "2026-12-11", "url": S2_RECORDS[A]["url"],
                                                  "citations": 12, "influential": 3, "tldr": "A fast index for search."})
        self.assertEqual(doc["papers"][B]["s2"]["tldr"], None)
        self.assertEqual(doc["papers"][C]["s2"], {"checked": "2026-12-11", "url": None, "citations": None,
                                                  "influential": None, "tldr": None})
        self.assertEqual(doc["papers"][F]["s2"]["checked"], "2026-12-11")
        self.assertEqual(len(doc["history"]["bsky"][0]["points"]), 5)
        self.assertEqual(doc["history"]["lobsters"], [{"at": doc["generated_at"], "points": {}}])
        self.assertFalse(any(p["retracted"] for p in doc["papers"].values()))
        self.assertIsNone(doc["papers"][A]["lobsters"])
        self.assertEqual(doc["history"]["hn"], [{"at": doc["generated_at"], "points": {
            "9001": 42, "9002": 5, "9003": 3, "9006": 7, "9007": 25}}])
        for url in (RSS+"cs", RSS+"stat", ATOM+"?id_list="+",".join(ENTRIES)+"&max_results=3"):
            ET.fromstring(fake_get(url)[2])
        # Score = sum of weight * log1p(gain) / log1p(scale); scale = p90 of the source's gains.
        for name, hours, order, scales in [("hot", 6, [A, H, C, E, B], {"hf": 20, "hn": 42, "bsky": 30}),
                                           ("24h", 24, [A, H, B, C, E], {"hf": 72, "hn": 42, "bsky": 30})]:
            view = doc["views"][name]
            self.assertEqual(view["as_of"], stamp(0))
            self.assertEqual(view["baseline"], stamp(hours))
            self.assertEqual([r["id"] for r in view["rows"]], order)
            self.assertEqual(view["scales"], scales)
            self.assertEqual(doc["views"][name]["rows"][order.index(A)]["gains"]["hn"], 42)
            self.assertEqual(doc["views"][name]["rows"][order.index(E)], {
                "id": E, "score": round(0.8 * math.log1p(25) / math.log1p(42) + 0.5 * math.log1p(6) / math.log1p(30), 6),
                "gains": {"hn": 25, "bsky": 6}, "hf": None})
            # B's high-engagement Bluesky post predates both windows, so it adds nothing on a cold start
            self.assertNotIn("bsky", doc["views"][name]["rows"][order.index(B)]["gains"])
            self.assertEqual(doc["views"][name]["rows"][order.index(C)]["gains"]["bsky"], 30)
            for row in view["rows"]:
                key = row["id"]
                if key == E:
                    continue
                baseline = 1 if key == C else hours
                self.assertEqual(row["hf"]["from"], stamp(baseline))
                self.assertEqual(row["hf"]["before"], VALUES[key][HOURS.index(baseline)])
                self.assertEqual(row["hf"]["total"], VALUES[key][0])
                self.assertEqual(row["gains"]["hf"], VALUES[key][0] - row["hf"]["before"])
        ordered = sorted([A, E, F], key=lambda i: hashlib.sha256(("2026-12-11|"+i).encode()).digest())
        self.assertEqual([r["id"] for r in doc["views"]["new"]["rows"]], ordered)

    def test_build(self):
        from scripts.update import build
        with patch("socket.getaddrinfo", side_effect=AssertionError("offline test")):
            first = build(now=NOW, previous=None, get=fake_get, hot_hours=6, post=fake_post)
            self.assertEqual(first, EXPECTED)

            def failed_history(url):
                if url.startswith(COMMITS):
                    return 503, {}, b""
                return fake_get(url)

            later = NOW + dt.timedelta(hours=4)
            second = build(now=later, previous=first, get=failed_history, hot_hours=6, post=fake_post)
            for name in ("hot", "24h"):
                self.assertEqual(second["views"][name], dict(EXPECTED["views"][name], status="carried"))
            self.assertEqual(second["views"]["new"]["rows"], EXPECTED["views"]["new"]["rows"])
            for source, feed in second["views"]["new"]["feeds"].items():
                # quiet feeds are rechecked each hour, so only their check time moves
                self.assertEqual(dict(feed, checked_at=None), dict(EXPECTED["views"]["new"]["feeds"][source], checked_at=None))
            self.assertEqual(first, EXPECTED)


if __name__ == "__main__":
    unittest.main()
