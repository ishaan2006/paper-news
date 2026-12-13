"""Bounded HTTP and parsing helpers for Paper News sources."""
from __future__ import annotations

import json
import logging
import os
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

LOG = logging.getLogger(__name__)
HUB = "https://huggingface.co"
COMMIT_URL = HUB + "/api/datasets/hysts-bot-data/daily-papers-stats/commits/main"
CODE_URL = HUB + "/datasets/hysts-bot-data/daily-papers/resolve/main/data.json"
DAILY_URL = HUB + "/api/daily_papers"
HN_URL = "https://hn.algolia.com/api/v1/search_by_date"
BSKY_URL = "https://api.bsky.app/xrpc/app.bsky.feed.searchPosts"
OPENREVIEW_URL = "https://api2.openreview.net/notes/search"
S2_BATCH_URL = ("https://api.semanticscholar.org/graph/v1/paper/batch"
                "?fields=externalIds,url,citationCount,influentialCitationCount,tldr")
HEADERS = {"User-Agent": "PaperNews/1.0", "Accept-Encoding": "identity"}
LIMITS = {"commits": 4 << 20, "counts": 16 << 20, "xml": 32 << 20,
          "daily": 32 << 20, "code": 128 << 20, "prior": 16 << 20}
_RETRY = (408, 429, 500, 502, 503, 504)
_mode = "live"
_budget = None


def configure(mode: str) -> None:
    """Start fresh per-process request budgets for a live build or replay."""
    global _mode, _budget
    if mode not in ("live", "replay"):
        raise ValueError("mode must be live or replay")
    _mode = mode
    _budget = {"hub": 0, "arxiv": 0, "started": time.monotonic(), "last_arxiv": None}


def _ensure_budget():
    global _budget
    if _budget is None:
        configure(_mode)


def _host(url):
    return urllib.parse.urlsplit(url).hostname or ""


def _retry_after(headers, now):
    value = headers.get("retry-after") or headers.get("Retry-After")
    if not value:
        # Hub's reset interval is commonly exposed as a remaining-seconds value.
        value = headers.get("x-ratelimit-reset") or headers.get("RateLimit-Reset")
    if not value:
        return 0
    try:
        seconds = float(value)
        # Reset headers may be epoch seconds; delta-seconds remain unchanged.
        if seconds > 1_000_000_000:
            seconds -= now().timestamp()
        return max(0, seconds)
    except (ValueError, TypeError):
        try:
            from email.utils import parsedate_to_datetime
            return max(0, (parsedate_to_datetime(value) - now()).total_seconds())
        except (ValueError, TypeError, OverflowError):
            return 0


class _HTTPSRedirect(urllib.request.HTTPRedirectHandler):
    def __init__(self):
        super().__init__(); self.hops = 0
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self.hops += 1
        if self.hops > 5 or urllib.parse.urlsplit(newurl).scheme.lower() != "https":
            raise OSError("unsafe or excessive redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _read_request(url, limit, timeout, data=None, extra=None):
    if urllib.parse.urlsplit(url).scheme.lower() != "https":
        raise OSError("HTTPS required")
    req = urllib.request.Request(url, data=data, headers={**HEADERS, **(extra or {})},
                                 method="POST" if data is not None else "GET")
    opener = urllib.request.build_opener(_HTTPSRedirect())
    try:
        with opener.open(req, timeout=timeout) as response:
            body = response.read(limit + 1)
            if len(body) > limit:
                raise OSError("response exceeds size limit")
            return response.status, {k.lower(): v for k, v in response.headers.items()}, body
    except urllib.error.HTTPError as exc:
        body = exc.read(limit + 1)
        if len(body) > limit:
            raise OSError("response exceeds size limit")
        return exc.code, {k.lower(): v for k, v in exc.headers.items()}, body


def get(url: str):
    """GET one URL with source budgets, bounded retry, and serialized arXiv access."""
    _ensure_budget()
    host = _host(url)
    is_arxiv = host in ("export.arxiv.org", "rss.arxiv.org", "arxiv.org")
    hub = host == "huggingface.co"
    if host == "api2.openreview.net":
        time.sleep(0.5)  # well under OpenReview's 180 requests/minute
    limit = LIMITS["xml"] if is_arxiv else LIMITS["counts"]
    if "/commits/" in url: limit = LIMITS["commits"]
    if "/daily_papers?" in url: limit = LIMITS["daily"]
    if "/daily-papers/resolve/" in url: limit = LIMITS["code"]
    if is_arxiv and "api/query" in url: limit = LIMITS["xml"]
    if is_arxiv and _budget["arxiv"] >= 60: raise OSError("arXiv request budget exhausted")
    if hub and _budget["hub"] >= 30 and _mode == "live": raise OSError("Hub request budget exhausted")
    # OpenReview search rate-limits in bursts; an optional badge is not worth waiting on.
    last = 0 if host == "api2.openreview.net" else 2
    for attempt in range(last + 1):
        if time.monotonic() - _budget["started"] >= 1200 and _mode == "live":
            raise OSError("request time budget exhausted")
        if is_arxiv:
            previous = _budget["last_arxiv"]
            if previous is not None:
                time.sleep(max(0, 3 - (time.monotonic() - previous)))
            _budget["last_arxiv"] = time.monotonic()
        if hub: _budget["hub"] += 1
        if is_arxiv: _budget["arxiv"] += 1
        try:
            status, headers, body = _read_request(url, limit, 30)
        except (TimeoutError, socket.timeout, urllib.error.URLError, ConnectionError, OSError):
            if attempt == last:
                return 0, {}, b""
            time.sleep((2, 8)[attempt]); continue
        if status not in _RETRY or attempt == last:
            return status, headers, body
        delay = max((2, 8)[attempt], _retry_after(headers, lambda: datetime.now(timezone.utc)))
        if delay > 120: return status, headers, body
        time.sleep(delay)
    return 0, {}, b""


def _json(body):
    def pairs(items):
        result = {}
        for key, val in items:
            if key in result: raise ValueError("duplicate JSON key")
            result[key] = val
        return result
    def constant(value): raise ValueError("non-finite JSON number")
    try:
        return json.loads(body.decode("utf-8", "strict"), object_pairs_hook=pairs, parse_constant=constant)
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("invalid UTF-8 JSON") from exc


def _identity(raw):
    try:
        from scripts.arxiv import identity
        return identity(raw)
    except ImportError:
        val = raw
        if val.startswith("oai:arXiv.org:"): val = val[len("oai:arXiv.org:"):]
        elif val.startswith("arXiv:"): val = val[len("arXiv:"):]
        elif val.startswith(("http://", "https://")):
            u = urllib.parse.urlsplit(val)
            if u.hostname not in ("arxiv.org", "www.arxiv.org") or u.username or u.password or u.port or u.query or u.fragment:
                raise ValueError("invalid arXiv URL")
            bits = u.path.split("/")
            if len(bits) != 3 or bits[1] != "abs": raise ValueError("invalid arXiv URL")
            val = bits[2]
        m = re.fullmatch(r"([0-9]{2}(?:0[1-9]|1[0-2])\.[0-9]{4,5})(?:v([1-9][0-9]*))?", val)
        if not m: raise ValueError("invalid arXiv ID")
        return m.group(1), int(m.group(2)) if m.group(2) else None


def _norm(value):
    return " ".join(value.split()) if isinstance(value, str) else value


def commits(get, cutoff, oldest):
    """Read a bounded, validated window of Hub commits using Link pagination."""
    url = COMMIT_URL
    visited, found = set(), []
    origin = urllib.parse.urlsplit(COMMIT_URL)
    for _ in range(30 if _mode == "replay" else 5):
        if url in visited: raise ValueError("commit pagination cycle")
        visited.add(url)
        status, headers, body = get(url)
        if status != 200: raise OSError(f"commit listing returned {status}")
        if len(body) > LIMITS["commits"]: raise ValueError("commit page exceeds size limit")
        page = _json(body)
        if not isinstance(page, list): raise ValueError("commit page must be an array")
        for item in page:
            if not isinstance(item, dict): continue
            sha, stamp, title = item.get("id"), item.get("date"), item.get("title", "")
            try:
                if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha): raise ValueError()
                dt = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
                if dt.tzinfo is None: raise ValueError()
                dt = dt.astimezone(timezone.utc).replace(microsecond=0)
            except (AttributeError, TypeError, ValueError):
                LOG.warning("skipping malformed commit title=%s", _norm(title)); continue
            if "data.json" not in _norm(title):
                LOG.warning("skipping non-data commit title=%s", _norm(title)); continue
            if dt <= cutoff and dt >= oldest: found.append((dt, sha))
        nxt = _next_link(headers.get("link", ""))
        if not nxt or any(dt < oldest for dt, _ in found): break
        candidate = urllib.parse.urljoin(url, nxt)
        parsed = urllib.parse.urlsplit(candidate)
        if (parsed.scheme, parsed.hostname, parsed.path) != (origin.scheme, origin.hostname, origin.path) or parsed.username or parsed.password:
            raise ValueError("unsafe commit pagination URL")
        url = candidate
    found.sort(key=lambda x: x[0], reverse=True)
    seen, out = set(), []
    for row in found:
        if row[1] not in seen: seen.add(row[1]); out.append(row)
    return out


def _next_link(link):
    for part in re.split(r",(?=\s*<)", link or ""):
        m = re.match(r"\s*<([^>]+)>\s*((?:;\s*[^,]*)*)", part)
        if m and re.search(r";\s*rel\s*=\s*(?:\"next\"|next)(?:\s*;|$)", m.group(2), re.I): return m.group(1)
    return None


def counters(body):
    rows = _json(body)
    if not isinstance(rows, list) or not rows: raise ValueError("counter snapshot must be a nonempty array")
    result = {}
    for row in rows:
        if not isinstance(row, dict) or "arxiv_id" not in row or "upvotes" not in row: raise ValueError("invalid counter row")
        raw, count = row["arxiv_id"], row["upvotes"]
        if not isinstance(raw, str) or not isinstance(count, int) or isinstance(count, bool) or not 0 <= count <= 9007199254740991: raise ValueError("invalid counter value")
        try: key, _ = _identity(raw)
        except ValueError:
            if re.fullmatch(r"\d{4}/\d{7}(?:v[1-9][0-9]*)?", raw): LOG.info("skipping legacy arXiv ID")
            else: raise
        else:
            if key in result and result[key] != count: raise ValueError("conflicting duplicate counters")
            result[key] = count
    if not result: raise ValueError("no usable counters")
    return result


def _fetch_json(get, url, limit):
    status, _, body = get(url)
    if status != 200: raise OSError(f"source returned {status}")
    if len(body) > limit: raise ValueError("response exceeds size limit")
    return _json(body)


def fetch_counts(get, sha):
    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha): raise ValueError("invalid commit SHA")
    return counters(_get_body(get, f"{HUB}/datasets/hysts-bot-data/daily-papers-stats/resolve/{sha}/data.json", LIMITS["counts"]))


def _get_body(get, url, limit):
    status, _, body = get(url)
    if status != 200: raise OSError(f"source returned {status}")
    if len(body) > limit: raise ValueError("response exceeds size limit")
    return body


def safe_code(value):
    if not isinstance(value, str): return None
    value = value[:-1] if value.endswith("/") else value
    try:
        u = urllib.parse.urlsplit(value)
        if u.scheme != "https" or u.netloc != "github.com" or u.username or u.password or u.port or u.query or u.fragment: return None
        if "%2f" in value.lower() or "%5c" in value.lower(): return None
    except ValueError: return None
    if not re.fullmatch(r"https://github\.com/[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", value): return None
    if any(p in (".", "..") for p in u.path.split("/")[1:]): return None
    return value


def fetch_codes(get):
    rows = _fetch_json(get, CODE_URL, LIMITS["code"])
    if not isinstance(rows, list) or not rows: raise ValueError("code table must be a nonempty array")
    result, conflicts = {}, set()
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("arxiv_id"), str): raise ValueError("invalid code row")
        try: key, _ = _identity(row["arxiv_id"])
        except ValueError: continue
        link = safe_code(row.get("github"))
        if link:
            if key in conflicts: continue
            if key in result and result[key] != link:
                result.pop(key, None); conflicts.add(key)
            elif key not in result: result[key] = link
    return result


_ARXIV_PATH = re.compile(r"/(?:abs|pdf|html)/([0-9]{4}\.[0-9]{4,5})(?:v[1-9][0-9]*)?(?:\.pdf)?/?\Z")


def _arxiv_url_key(url):
    """Map an arxiv.org abs/pdf/html URL to a canonical arXiv ID, or None."""
    if not isinstance(url, str):
        return None
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or parts.hostname not in ("arxiv.org", "www.arxiv.org", "export.arxiv.org"):
        return None
    match = _ARXIV_PATH.search(parts.path)
    if not match:
        return None
    try:
        return _identity(match.group(1))[0]
    except ValueError:
        return None


def fetch_hn(get, now):
    """HN stories linking to arXiv over the last 7 days: {paper id: [story, ...]}.

    Each story is {"id", "points", "comments", "created"} with created in Unix seconds,
    sorted best first (points, comments, lower story ID)."""
    since = int((now - timedelta(days=7)).timestamp())
    url = HN_URL + "?" + urllib.parse.urlencode({
        "query": "arxiv.org", "restrictSearchableAttributes": "url", "tags": "story",
        "numericFilters": f"created_at_i>{since}", "hitsPerPage": 1000})
    data = _fetch_json(get, url, LIMITS["daily"])
    hits = data.get("hits") if isinstance(data, dict) else None
    if not isinstance(hits, list):
        raise ValueError("HN response must contain a hits array")
    papers, seen = {}, set()
    for hit in hits:
        if not isinstance(hit, dict):
            raise ValueError("invalid HN hit")
        key = _arxiv_url_key(hit.get("url"))
        story = hit.get("objectID")
        numbers = (hit.get("points"), hit.get("num_comments"), hit.get("created_at_i"))
        if key is None or not isinstance(story, str) or not re.fullmatch(r"[1-9][0-9]{0,11}", story) or story in seen:
            continue
        if not all(isinstance(n, int) and not isinstance(n, bool) and n >= 0 for n in numbers):
            continue
        seen.add(story)
        papers.setdefault(key, []).append(
            {"id": story, "points": numbers[0], "comments": numbers[1], "created": numbers[2]})
    for stories in papers.values():
        stories.sort(key=lambda x: (-x["points"], -x["comments"], int(x["id"])))
    return papers


_DID = re.compile(r"did:(?:plc:[a-z2-7]{24}|web:[a-z0-9.-]{1,253})\Z")
_RKEY = re.compile(r"[a-z2-7]{13}\Z")


def _bsky_links(post):
    """Every link a post carries: rich-text facets, link cards and quote-with-media cards."""
    record = post.get("record") if isinstance(post.get("record"), dict) else {}
    links = []
    for facet in record.get("facets") or []:
        for feature in (facet.get("features") or []) if isinstance(facet, dict) else []:
            if isinstance(feature, dict):
                links.append(feature.get("uri"))
    for embed in (record.get("embed"), post.get("embed")):
        if isinstance(embed, dict):
            for holder in (embed, embed.get("media")):
                if isinstance(holder, dict) and isinstance(holder.get("external"), dict):
                    links.append(holder["external"].get("uri"))
    return links


def fetch_bsky(get, now):
    """Bluesky posts linking to arXiv: {paper id: [post, ...]}, best first.

    Unauthenticated search serves only the first page, so this reads the latest 100 and the
    top 100 posts. Each post is {"id": stable hash, "post": "did/rkey", "engagement", "created"}."""
    import base64, hashlib
    posts = {}
    for sort in ("latest", "top"):
        data = _fetch_json(get, BSKY_URL + "?" + urllib.parse.urlencode(
            {"q": "domain:arxiv.org", "sort": sort, "limit": 100}), LIMITS["daily"])
        rows = data.get("posts") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            raise ValueError("Bluesky response must contain a posts array")
        for post in rows:
            if isinstance(post, dict) and isinstance(post.get("uri"), str):
                posts[post["uri"]] = post
    papers = {}
    for uri, post in posts.items():
        parts = uri.removeprefix("at://").split("/")
        if len(parts) != 3 or parts[1] != "app.bsky.feed.post" or not _DID.fullmatch(parts[0]) or not _RKEY.fullmatch(parts[2]):
            continue
        counts = [post.get(k) for k in ("likeCount", "repostCount", "quoteCount")]
        if not all(isinstance(n, int) and not isinstance(n, bool) and n >= 0 for n in counts):
            continue
        try:
            created = datetime.fromisoformat(post["indexedAt"].replace("Z", "+00:00"))
        except (KeyError, AttributeError, TypeError, ValueError):
            continue
        if created.tzinfo is None or created > now + timedelta(minutes=5):
            continue
        keys = {k for k in map(_arxiv_url_key, _bsky_links(post)) if k}
        digest = base64.b32encode(hashlib.sha256(uri.encode()).digest()).decode().lower()[:12]
        entry = {"id": digest, "post": f"{parts[0]}/{parts[2]}", "engagement": sum(counts),
                 "created": int(created.timestamp())}
        for key in keys:
            papers.setdefault(key, []).append(dict(entry))
    for entries in papers.values():
        entries.sort(key=lambda x: (-x["engagement"], x["id"]))
    return papers


def _title_key(title):
    return " ".join(re.sub(r"[^0-9a-z]+", " ", title.lower()).split())


def fetch_openreview(get, title):
    """Best OpenReview forum whose title equals *title*: {"forum", "venue"} or None.

    Prefers main-track over workshop entries, newer years, and decided over pending venues;
    dblp/CoRR mirror records are ignored."""
    wanted = _title_key(title)
    if len(wanted) < 12:
        return None
    url = OPENREVIEW_URL + "?" + urllib.parse.urlencode(
        {"term": '"' + title.replace('"', " ") + '"', "source": "forum", "limit": 10})
    data = _fetch_json(get, url, LIMITS["daily"])
    notes = data.get("notes") if isinstance(data, dict) else None
    if not isinstance(notes, list):
        raise ValueError("OpenReview response must contain a notes array")
    found = []
    for note in notes:
        if not isinstance(note, dict) or not isinstance(note.get("content"), dict):
            continue
        content = note["content"]
        value = lambda k: (content.get(k) or {}).get("value") if isinstance(content.get(k), dict) else None
        note_title, venue, venueid, forum = value("title"), value("venue"), value("venueid"), note.get("forum")
        if not all(isinstance(x, str) for x in (note_title, venue, venueid, forum)) or _title_key(note_title) != wanted:
            continue
        if venueid.startswith(("dblp.org", "OpenReview.net/Public_Article")) or not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", forum):
            continue
        venue = " ".join(venue.split())[:120]
        years = [int(y) for y in re.findall(r"\b(20[0-9]{2})\b", venue)]
        pending = bool(re.search(r"Submission|Submitted", venue))
        found.append(((("/Workshop/" in venueid), -max(years, default=0), pending, forum), {"forum": forum, "venue": venue}))
    return min(found)[1] if found else None


def post(url, payload):
    """POST JSON to Semantic Scholar, the one source that needs it.

    Sends S2_API_KEY as x-api-key when set; never logs it. Without a key the shared public pool
    often answers 429, so keyless calls get more spaced attempts."""
    if _host(url) != "api.semanticscholar.org":
        raise OSError("POST is only used for Semantic Scholar")
    key = os.environ.get("S2_API_KEY", "").strip()
    extra = {"Content-Type": "application/json", **({"x-api-key": key} if key else {})}
    data = json.dumps(payload).encode("utf-8")
    last = 2 if key else 5
    for attempt in range(last + 1):
        try:
            status, headers, body = _read_request(url, LIMITS["daily"], 30, data, extra)
        except (TimeoutError, socket.timeout, urllib.error.URLError, ConnectionError, OSError):
            status, headers, body = 0, {}, b""
        if (status and status not in _RETRY) or attempt == last:
            return status, headers, body
        time.sleep(min(30, max(5, _retry_after(headers, lambda: datetime.now(timezone.utc)))))
    return 0, {}, b""


_S2_URL = re.compile(r"https://www\.semanticscholar\.org/paper/[0-9a-f]{40}\Z")


def fetch_s2(post_json, ids):
    """Semantic Scholar context for up to 500 arXiv IDs: {id: {"url", "citations", "influential", "tldr"} or None}."""
    ids = list(ids)
    if not 0 < len(ids) <= 500:
        raise ValueError("a Semantic Scholar batch holds 1 to 500 IDs")
    status, _headers, body = post_json(S2_BATCH_URL, {"ids": [f"ARXIV:{key}" for key in ids]})
    if status != 200:
        raise OSError(f"Semantic Scholar returned {status}")
    if len(body) > LIMITS["daily"]:
        raise ValueError("Semantic Scholar response exceeds size limit")
    rows = _json(body)
    if not isinstance(rows, list) or len(rows) != len(ids):
        raise ValueError("Semantic Scholar batch must return one entry per ID")
    count = lambda v: v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None
    result = {}
    for key, row in zip(ids, rows):
        if not isinstance(row, dict):
            result[key] = None
            continue
        if (row.get("externalIds") or {}).get("ArXiv") not in (None, key):
            raise ValueError("Semantic Scholar returned a different paper")
        url = row.get("url") if isinstance(row.get("url"), str) and _S2_URL.fullmatch(row["url"]) else None
        tldr = (row.get("tldr") or {}).get("text") if isinstance(row.get("tldr"), dict) else None
        tldr = " ".join(tldr.split())[:600] if isinstance(tldr, str) and tldr.strip() else None
        result[key] = {"url": url, "citations": count(row.get("citationCount")),
                       "influential": count(row.get("influentialCitationCount")), "tldr": tldr}
    return result


def daily(get, date):
    if not isinstance(date, str) or not re.fullmatch(r"\d{4}-\d\d-\d\d", date): raise ValueError("date must be YYYY-MM-DD")
    url = DAILY_URL + "?" + urllib.parse.urlencode({"date": date, "p": 0, "limit": 50})
    status, _, body = get(url)
    if status != 200: raise OSError(f"daily comparison returned {status}")
    if len(body) > LIMITS["daily"]: raise ValueError("daily comparison exceeds size limit")
    rows = _json(body)
    if not isinstance(rows, list): raise ValueError("daily comparison must be an array")
    result = {}
    for entry in rows:
        if not isinstance(entry, dict): raise ValueError("invalid daily entry")
        paper = entry.get("paper")
        paper = paper if isinstance(paper, dict) else {}
        raw = paper.get("id", entry.get("id"))
        count = paper.get("upvotes", entry.get("upvotes"))
        if not isinstance(raw, str) or not isinstance(count, int) or isinstance(count, bool) or count < 0: raise ValueError("invalid daily entry")
        key, _ = _identity(raw)
        if key in result and result[key] != count: raise ValueError("conflicting daily counters")
        result[key] = count
    return result


def parse_rss(body, source, now):
    from scripts.arxiv import parse_rss as parser
    return parser(body, source, now)


def parse_atom(body, requested_ids, now):
    from scripts.arxiv import parse_atom as parser
    return parser(body, requested_ids, now)

