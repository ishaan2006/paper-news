"""Bounded HTTP and parsing helpers for Paper News sources."""
from __future__ import annotations

import json
import logging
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


def _read_request(url, limit, timeout):
    if urllib.parse.urlsplit(url).scheme.lower() != "https":
        raise OSError("HTTPS required")
    req = urllib.request.Request(url, headers=HEADERS, method="GET")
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
    limit = LIMITS["xml"] if is_arxiv else LIMITS["counts"]
    if "/commits/" in url: limit = LIMITS["commits"]
    if "/daily_papers?" in url: limit = LIMITS["daily"]
    if "/daily-papers/resolve/" in url: limit = LIMITS["code"]
    if is_arxiv and "api/query" in url: limit = LIMITS["xml"]
    if is_arxiv and _budget["arxiv"] >= 60: raise OSError("arXiv request budget exhausted")
    if hub and _budget["hub"] >= 30 and _mode == "live": raise OSError("Hub request budget exhausted")
    for attempt in range(3):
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
            if attempt == 2:
                return 0, {}, b""
            time.sleep((2, 8)[attempt]); continue
        if status not in _RETRY or attempt == 2:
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


_HN_PATH = re.compile(r"/(?:abs|pdf|html)/([0-9]{4}\.[0-9]{4,5})(?:v[1-9][0-9]*)?(?:\.pdf)?/?\Z")


def _hn_key(url):
    """Map an HN story URL to a canonical arXiv ID, or None."""
    if not isinstance(url, str):
        return None
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or parts.hostname not in ("arxiv.org", "www.arxiv.org", "export.arxiv.org"):
        return None
    match = _HN_PATH.search(parts.path)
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
        key = _hn_key(hit.get("url"))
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

