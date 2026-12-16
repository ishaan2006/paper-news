"""Bounded HTTP and parsing helpers for Paper News sources."""
from __future__ import annotations

import json
from scripts import cache
import logging
import os
import re
import socket
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone

LOG = logging.getLogger(__name__)
HUB = "https://huggingface.co"
COMMIT_URL = HUB + "/api/datasets/hysts-bot-data/daily-papers-stats/commits/main"
CODE_URL = HUB + "/datasets/hysts-bot-data/daily-papers/resolve/main/data.json"
DAILY_URL = HUB + "/api/daily_papers"
HN_URL = "https://hn.algolia.com/api/v1/search_by_date"
BSKY_URL = "https://api.bsky.app/xrpc/app.bsky.feed.searchPosts"
OPENREVIEW_URL = "https://api2.openreview.net/notes/search"
OPENALEX_URL = "https://api.openalex.org/works"
S2_BATCH_URL = ("https://api.semanticscholar.org/graph/v1/paper/batch"
                "?fields=externalIds,url,citationCount,influentialCitationCount,tldr")
LOBSTERS_URLS = (
    "https://lobste.rs/t/compsci.json",
    "https://lobste.rs/t/ai.json",
    "https://lobste.rs/t/security.json",
    "https://lobste.rs/t/science.json",
    "https://lobste.rs/hottest.json",
    "https://lobste.rs/newest.json",
)
OSF_PROVIDERS = ("psyarxiv", "socarxiv", "edarxiv")
_OSF_LABELS = {"psyarxiv": "PsyArXiv", "socarxiv": "SocArXiv", "edarxiv": "EdArXiv"}
PUBMED_QUERY = ('("preprint"[PT] OR "Nature"[Journal] OR "Science"[Journal] '
                'OR "Cell"[Journal] OR "N Engl J Med"[Journal] OR "Lancet"[Journal])')
PUBMED_ESEARCH_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
PUBMED_ESUMMARY_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi"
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
    is_source = url.startswith("https://arxiv.org/src/")
    if is_source: limit = 8 << 20
    if is_arxiv and _budget["arxiv"] >= 60: raise OSError("arXiv request budget exhausted")
    if hub and _budget["hub"] >= 350 and _mode == "live": raise OSError("Hub request budget exhausted")
    # OpenReview search and single-DOI rxiv detail lookups are optional; fail fast on timeouts/bursts.
    last = 0 if (is_source or host == "api2.openreview.net" or (host == "api.biorxiv.org" and url.endswith("/na"))) else 2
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
    for _ in range(300):
        if url in visited: raise ValueError("commit pagination cycle")
        visited.add(url)
        status, headers, body = get(url)
        if status != 200: raise OSError(f"commit listing returned {status}")
        if len(body) > LIMITS["commits"]: raise ValueError("commit page exceeds size limit")
        page = _json(body)
        if not isinstance(page, list): raise ValueError("commit page must be an array")
        reached_oldest = False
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
            if dt < oldest:
                reached_oldest = True
                break
            if "data.json" not in _norm(title):
                LOG.warning("skipping non-data commit title=%s", _norm(title)); continue
            if dt <= cutoff and dt >= oldest: found.append((dt, sha))
        if reached_oldest:
            break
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
    url = f"{HUB}/datasets/hysts-bot-data/daily-papers-stats/resolve/{sha}/data.json"
    limit = LIMITS["counts"]
    return cache.read(url, 366 * 86400, limit, lambda: _get_body(get, url, limit), counters)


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


def abstract_code(text):
    """Accept a single unambiguous repository linked from the abstract."""
    if not isinstance(text, str):
        return None
    links = {safe_code(url.rstrip(".,;:")) for url in re.findall(
        r"""(?<![\w/])https://github\.com/[^\s<>{}\[\]()"']+""", text)}
    links.discard(None)
    return links.pop() if len(links) == 1 else None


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


_ATTENTION_DOMAINS = ("arxiv.org", "biorxiv.org", "medrxiv.org", "doi.org", "nature.com", "science.org",
                     "pnas.org", "cell.com", "ssrn.com", "journals.plos.org", "link.springer.com",
                      "onlinelibrary.wiley.com")


def _domain_url(url):
    from scripts.paper_ids import paper_key
    key = paper_key(url)
    if not key:
        return None, None
    try:
        host = (urllib.parse.urlsplit(url).hostname or "").lower()
    except (ValueError, AttributeError):
        return None, None
    server = "biorxiv" if host.endswith("biorxiv.org") else "medrxiv" if host.endswith("medrxiv.org") else None
    return key, server


def _domain_matches(host, domain):
    return host == domain or host.endswith("." + domain)


def fetch_hn(get, now):
    """HN stories linking to supported paper hosts, grouped by canonical paper."""
    since = int((now - timedelta(days=7)).timestamp())
    papers, seen, succeeded = {}, set(), 0
    resolved = {domain: 0 for domain in _ATTENTION_DOMAINS}
    for domain in _ATTENTION_DOMAINS:
        url = HN_URL + "?" + urllib.parse.urlencode({
            "query": domain, "restrictSearchableAttributes": "url", "tags": "story",
            "numericFilters": f"created_at_i>{since}", "hitsPerPage": 1000})
        try:
            data = _fetch_json(get, url, LIMITS["daily"])
            hits = data.get("hits") if isinstance(data, dict) else None
            if not isinstance(hits, list): raise ValueError("HN response must contain a hits array")
            succeeded += 1
        except (OSError, ValueError) as exc:
            LOG.warning("HN domain query failed domain=%s error=%s", domain, exc)
            continue
        for hit in hits:
            if not isinstance(hit, dict): continue
            url_value = hit.get("url")
            key, server = _domain_url(url_value)
            story = hit.get("objectID")
            numbers = (hit.get("points"), hit.get("num_comments"), hit.get("created_at_i"))
            if (key is None or not isinstance(story, str) or not re.fullmatch(r"[1-9][0-9]{0,11}", story)
                    or not all(isinstance(n, int) and not isinstance(n, bool) and n >= 0 for n in numbers)):
                continue
            host = _host(url_value) if isinstance(url_value, str) else ""
            actual_domain = next((d for d in _ATTENTION_DOMAINS if _domain_matches(host, d)), None)
            if not actual_domain: continue
            if story in seen: continue
            resolved[actual_domain] += 1
            seen.add(story)
            entry = {"id": story, "points": numbers[0], "comments": numbers[1], "created": numbers[2]}
            if server: entry["server"] = server
            papers.setdefault(key, []).append(entry)
    for domain, count in resolved.items(): LOG.info("HN resolved domain=%s links=%d", domain, count)
    if not succeeded: raise OSError("all HN domain queries failed")
    for stories in papers.values():
        stories.sort(key=lambda x: (-x["points"], -x["comments"], int(x["id"])))
    return papers


_DID = re.compile(r"did:(?:plc:[a-z2-7]{24}|web:[a-z0-9.-]{1,253})\Z")
_RKEY = re.compile(r"[a-z2-7]{13}\Z")


def _bsky_links(post):
    """Every link a post carries: rich-text facets, link cards and quote-with-media cards."""
    record = post.get("record") if isinstance(post.get("record"), dict) else {}
    links = []
    if isinstance(record.get("text"), str):
        links.extend(url.rstrip(".,;:") for url in re.findall(r"https://[^\s<>]+", record["text"]))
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
    """Bluesky posts linking to supported paper hosts, grouped by canonical paper."""
    import base64, hashlib
    posts, succeeded = {}, 0
    can_page = True
    resolved = {domain: 0 for domain in _ATTENTION_DOMAINS}
    for domain in _ATTENTION_DOMAINS:
        for sort in ("latest", "top"):
            params = {"q": "domain:" + domain, "sort": sort, "limit": 100}
            for _ in range(3 if can_page and sort == "latest" else 1):
                try:
                    data = _fetch_json(get, BSKY_URL + "?" + urllib.parse.urlencode(params), LIMITS["daily"])
                    rows = data.get("posts") if isinstance(data, dict) else None
                    if not isinstance(rows, list):
                        raise ValueError("Bluesky response must contain a posts array")
                    succeeded += 1
                except (OSError, ValueError) as exc:
                    if "cursor" in params:
                        can_page = False
                    LOG.warning("Bluesky domain query failed domain=%s sort=%s error=%s", domain, sort, exc)
                    break
                for post in rows:
                    if isinstance(post, dict) and isinstance(post.get("uri"), str):
                        posts.setdefault(post["uri"], post)
                cursor = data.get("cursor")
                if not rows or not isinstance(cursor, str) or not cursor or cursor == params.get("cursor"):
                    break
                params["cursor"] = cursor
    if not succeeded: raise OSError("all Bluesky domain queries failed")
    papers = {}
    for uri, post in posts.items():
        parts = uri.removeprefix("at://").split("/")
        if len(parts) != 3 or parts[1] != "app.bsky.feed.post" or not _DID.fullmatch(parts[0]) or not _RKEY.fullmatch(parts[2]):
            continue
        counts = [post.get(k) for k in ("likeCount", "repostCount", "quoteCount")]
        if not all(isinstance(n, int) and not isinstance(n, bool) and n >= 0 for n in counts): continue
        record = post.get("record") if isinstance(post.get("record"), dict) else {}
        # Missing legacy creation time cannot safely establish a new post inside the gain window.
        created_raw = record.get("createdAt")
        try:
            created = datetime.fromisoformat(created_raw.replace("Z", "+00:00")) if isinstance(created_raw, str) else datetime(1970, 1, 1, tzinfo=timezone.utc)
            indexed = datetime.fromisoformat(post["indexedAt"].replace("Z", "+00:00"))
        except (KeyError, AttributeError, TypeError, ValueError):
            continue
        if (created.tzinfo is None or indexed.tzinfo is None or created > indexed
                or created > now + timedelta(minutes=5) or indexed > now + timedelta(minutes=5)):
            continue
        links = []
        for link in dict.fromkeys(link for link in _bsky_links(post) if isinstance(link, str)):
            key, server = _domain_url(link)
            if not key:
                continue
            links.append((key, server))
            host = _host(link)
            domain = next((d for d in _ATTENTION_DOMAINS if _domain_matches(host, d)), None)
            if domain: resolved[domain] += 1
        digest = base64.b32encode(hashlib.sha256(uri.encode()).digest()).decode().lower()[:12]
        entry = {"id": digest, "post": f"{parts[0]}/{parts[2]}", "engagement": sum(counts),
                 "created": int(created.timestamp())}
        for key in {candidate for candidate, _ in links}:
            server = next((server for candidate, server in links if candidate == key and server), None)
            item = dict(entry)
            if server: item["server"] = server
            papers.setdefault(key, []).append(item)
    for domain, count in resolved.items(): LOG.info("Bluesky resolved domain=%s links=%d", domain, count)
    for entries in papers.values(): entries.sort(key=lambda x: (-x["engagement"], x["id"]))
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


def fetch_s2(post_json, ids, *, evidence=None):
    """Semantic Scholar context for up to 500 paper keys; optionally append verified pairs."""
    from scripts.paper_ids import doi_key
    ids = list(ids)
    if not 0 < len(ids) <= 500:
        raise ValueError("a Semantic Scholar batch holds 1 to 500 IDs")
    external = []
    for key in ids:
        if re.fullmatch(r"[0-9]{4}\.[0-9]{4,5}", key): external.append("ARXIV:" + key)
        elif key.startswith("doi:") and doi_key(key[4:]) == key: external.append("DOI:" + key[4:])
        else: raise ValueError("invalid Semantic Scholar paper key")
    status, _headers, body = post_json(S2_BATCH_URL, {"ids": external})
    if status != 200:
        raise OSError(f"Semantic Scholar returned {status}")
    if len(body) > LIMITS["daily"]:
        raise ValueError("Semantic Scholar response exceeds size limit")
    rows = _json(body)
    if not isinstance(rows, list) or len(rows) != len(ids):
        raise ValueError("Semantic Scholar batch must return one entry per ID")
    count = lambda v: v if type(v) is int and 0 <= v <= 2**53 - 1 else None
    result = {}
    for key, row in zip(ids, rows):
        if row is None:
            result[key] = None
            continue
        if not isinstance(row, dict):
            continue
        external_ids = row.get("externalIds") if isinstance(row.get("externalIds"), dict) else {}
        if key.startswith("doi:"):
            returned = external_ids.get("DOI")
            if not isinstance(returned, str) or doi_key(returned) != key:
                LOG.warning("Ignoring unverified Semantic Scholar DOI match")
                continue
        elif external_ids.get("ArXiv") != key:
            LOG.warning("Ignoring mismatched Semantic Scholar arXiv match")
            continue
        url = row.get("url") if isinstance(row.get("url"), str) and _S2_URL.fullmatch(row["url"]) else None
        tldr = (row.get("tldr") or {}).get("text") if isinstance(row.get("tldr"), dict) else None
        tldr = " ".join(tldr.split())[:600] if isinstance(tldr, str) and tldr.strip() else None
        result[key] = {"url": url, "citations": count(row.get("citationCount")),
                       "influential": count(row.get("influentialCitationCount")), "tldr": tldr}
        arxiv_id = external_ids.get("ArXiv")
        doi_id = external_ids.get("DOI")
        arxiv_match = re.fullmatch(r"[0-9]{4}\.[0-9]{4,5}", arxiv_id) if isinstance(arxiv_id, str) else None
        journal_key = doi_key(doi_id) if isinstance(doi_id, str) else None
        if evidence is not None and arxiv_match and journal_key and journal_key.startswith("doi:"):
            pair = (arxiv_match.group(), journal_key)
            if pair not in evidence: evidence.append(pair)
    return result


def fetch_crossref(get, key, now):
    """Fetch verified Crossref journal/proceedings metadata and explicit preprint relations."""
    from scripts.paper_ids import doi_key
    if not isinstance(key, str) or not key.startswith("doi:") or doi_key(key[4:]) != key:
        raise ValueError("Crossref requires a canonical DOI key")
    doi = key[4:]
    url = "https://api.crossref.org/works/" + urllib.parse.quote(doi, safe="")
    data = _fetch_json(get, url, LIMITS["daily"])
    message = data.get("message") if isinstance(data, dict) else None
    return _crossref_paper(message, key, now)


def fetch_ssrn_preprints(get, now, *, evidence=None):
    """Page through two UTC days of registrations. Posting dates often have only a year."""
    from scripts.paper_ids import doi_key
    today = now.astimezone(timezone.utc).date()
    start = today - timedelta(days=1)
    url = ("https://api.crossref.org/works?filter=prefix:10.2139,type:posted-content,"
           f"from-created-date:{start},until-created-date:{today}&sort=created&order=desc&rows=500&cursor=")
    rows, cursor = [], "*"
    for _ in range(6):
        data = _fetch_json(get, url + urllib.parse.quote(cursor, safe=""), LIMITS["daily"])
        message = data.get("message") if isinstance(data, dict) else None
        if not isinstance(message, dict) or not isinstance(message.get("items"), list):
            raise ValueError("invalid Crossref SSRN results")
        page = message["items"]
        rows.extend(page)
        total = message.get("total-results", len(rows))
        if type(total) is not int or total < 0:
            raise ValueError("invalid SSRN total")
        if len(rows) >= total:
            break
        cursor = message.get("next-cursor")
        if not page or not isinstance(cursor, str) or not cursor:
            raise ValueError("incomplete SSRN results")
    else:
        raise ValueError("SSRN page limit reached")
    dates, papers = {}, {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        key = doi_key(row.get("DOI"))
        if not key or not re.fullmatch(r"doi:10\.2139/ssrn\.[0-9]+", key):
            continue
        paper, links = _crossref_paper(row, key, now)
        if not paper or paper["source"] != "ssrn":
            continue
        try:
            day = date.fromisoformat(row["created"]["date-time"][:10])
        except (KeyError, TypeError, ValueError):
            continue
        if start <= day <= today:
            dates[key] = day.isoformat()
            papers[key] = paper
            if evidence is not None:
                evidence.extend(pair for pair in links if pair[0] == key)
    return max(dates.values(), default=None), dict.fromkeys(dates, "new"), dates, papers


def _crossref_paper(message, key, now):
    from scripts.paper_ids import abstract_snippet, doi_key, paper_fields
    doi = key[4:]
    if not isinstance(message, dict) or doi_key(message.get("DOI")) != key:
        return None, []
    kind = message.get("type")
    subtype = message.get("subtype")
    is_preprint = kind == "posted-content" and isinstance(subtype, str) and subtype.strip().lower() == "preprint"
    if kind not in {"journal-article", "proceedings-article"} and not is_preprint:
        return None, []
    titles = message.get("title")
    title = " ".join(titles[0].split()) if isinstance(titles, list) and titles and isinstance(titles[0], str) else ""
    if (not title or len(title) > 1000 or "10.1038/d41586." in key
            or (isinstance(subtype, str) and re.search(r"news|editorial|commentary", subtype, re.I))):
        return None, []
    authors = message.get("author")
    names = []
    if isinstance(authors, list):
        for author in authors:
            if not isinstance(author, dict): continue
            name = " ".join(" ".join(str(author.get(k, "")).split()) for k in ("given", "family")).strip()
            if name: names.append(name)
    issued = message.get("published-print") or message.get("published-online") or message.get("published")
    date_parts = issued.get("date-parts") if isinstance(issued, dict) else None
    submitted = None
    try:
        y, m, d = (date_parts[0] + [1, 1])[:3]
        submitted = datetime(int(y), int(m), int(d), tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError, IndexError, OverflowError):
        pass
    page = "https://doi.org/" + urllib.parse.quote(doi, safe="/():;._-')")
    pdf = None
    links = message.get("link")
    if isinstance(links, list):
        for item in links:
            if not isinstance(item, dict) or item.get("content-type") != "application/pdf" or not isinstance(item.get("URL"), str):
                continue
            try:
                pdf_url = urllib.parse.urlsplit(item["URL"])
                if pdf_url.scheme == "https" and pdf_url.hostname and not pdf_url.username and not pdf_url.password and not pdf_url.port:
                    pdf = item["URL"]
                    break
            except ValueError:
                continue
    subjects_raw = message.get("subject")
    subjects = ["crossref:" + " ".join(x.split()) for x in subjects_raw if isinstance(x, str)] if isinstance(subjects_raw, list) else []
    container = message.get("container-title")
    venue = " ".join(container[0].split())[:200] if isinstance(container, list) and container and isinstance(container[0], str) else None
    stamp = now.astimezone(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")
    metadata = {"title": title, "authors": ", ".join(names), "subjects": sorted(set(subjects)),
                "version": None, "submitted_at": submitted, "checked_at": stamp, "code": abstract_code(message.get("abstract")),
                "source": "crossref", "page": page, "pdf": pdf,
                "fields": paper_fields(subjects), "venue": venue}
    if is_preprint:
        if not isinstance(date_parts, list) or not date_parts or not isinstance(date_parts[0], list) or len(date_parts[0]) < 3:
            metadata["submitted_at"] = None
        metadata["publication"] = "preprint"
    elif submitted and submitted <= stamp and len(date_parts[0]) == 3:
        metadata["publication"] = submitted[:10]
    if is_preprint and re.fullmatch(r"10\.2139/ssrn\.[0-9]+", doi):
        metadata["source"] = "ssrn"
    snippet = abstract_snippet(message.get("abstract"))
    if snippet is not None:
        metadata["abstract"] = snippet
    evidence = []
    relations = message.get("relation")
    if isinstance(relations, dict):
        for relation_type in ("is-preprint-of", "has-preprint"):
            rows = relations.get(relation_type)
            if not isinstance(rows, list): continue
            candidates = {doi_key(row.get("id")) for row in rows if isinstance(row, dict)
                          and row.get("id-type") == "doi" and isinstance(row.get("id"), str)}
            candidates.discard(None)
            if len(candidates) == 1:
                related = next(iter(candidates))
                pair = (key, related) if relation_type == "is-preprint-of" else (related, key)
                evidence.append(pair)
    return metadata, sorted(set(evidence))


def _safe_https(url):
    """Return a clean HTTPS URL without whitespace, credentials, or explicit port."""
    if not isinstance(url, str):
        return None
    value = url.strip()
    if not value.startswith("https://") or any(ch.isspace() for ch in value):
        return None
    try:
        parts = urllib.parse.urlsplit(value)
    except ValueError:
        return None
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password or parts.port:
        return None
    return value


def fetch_lobsters(get, now):
    """Lobste.rs stories linking to supported paper hosts, grouped by canonical paper."""
    papers, seen, succeeded = {}, set(), 0
    for url in LOBSTERS_URLS:
        try:
            rows = _fetch_json(get, url, LIMITS["daily"])
            if not isinstance(rows, list):
                raise ValueError("Lobsters response must be an array")
            succeeded += 1
        except (OSError, ValueError) as exc:
            LOG.warning("Lobsters query failed url=%s error=%s", url, exc)
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            short_id = row.get("short_id")
            score = row.get("score")
            comments = row.get("comment_count")
            created_raw = row.get("created_at")
            if (not isinstance(short_id, str) or not re.fullmatch(r"[a-z0-9]{4,16}", short_id)
                    or not isinstance(score, int) or isinstance(score, bool) or score < 0
                    or not isinstance(comments, int) or isinstance(comments, bool) or comments < 0
                    or not isinstance(created_raw, str)):
                continue
            try:
                created = datetime.fromisoformat(created_raw.replace("Z", "+00:00"))
            except ValueError:
                continue
            if created.tzinfo is None or created.utcoffset() is None or created > now + timedelta(minutes=5):
                continue
            key, server = _domain_url(row.get("url"))
            if key is None or short_id in seen:
                continue
            seen.add(short_id)
            entry = {"id": short_id, "points": score, "comments": comments,
                     "created": int(created.timestamp())}
            if server:
                entry["server"] = server
            papers.setdefault(key, []).append(entry)
    if not succeeded:
        raise OSError("all Lobsters queries failed")
    for stories in papers.values():
        stories.sort(key=lambda x: (-x["points"], -x["comments"], x["id"]))
    return papers


def _osf_authors(item):
    embeds = item.get("embeds")
    contributors = embeds.get("contributors") if isinstance(embeds, dict) else None
    rows = contributors.get("data") if isinstance(contributors, dict) else None
    if not isinstance(rows, list):
        return ""
    names = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        attrs = row.get("attributes") if isinstance(row.get("attributes"), dict) else {}
        if attrs.get("bibliographic") is False:
            continue
        sub_embeds = row.get("embeds") if isinstance(row.get("embeds"), dict) else {}
        users = sub_embeds.get("users") if isinstance(sub_embeds.get("users"), dict) else {}
        user_data = users.get("data") if isinstance(users.get("data"), dict) else {}
        user_attrs = user_data.get("attributes") if isinstance(user_data.get("attributes"), dict) else {}
        name = None
        for source_attrs in (user_attrs, attrs):
            full = source_attrs.get("full_name") or source_attrs.get("name")
            if isinstance(full, str) and full.strip():
                name = " ".join(full.split())
                break
            given = source_attrs.get("given_name")
            family = source_attrs.get("family_name")
            combined = " ".join(" ".join(str(x).split()) for x in (given or "", family or "")).strip()
            if combined:
                name = combined
                break
        if name:
            names.append(name)
    return ", ".join(names)


def _osf_subjects(raw):
    subjects = set()
    stack = [raw]
    while stack:
        node = stack.pop()
        if isinstance(node, list):
            stack.extend(node)
        elif isinstance(node, dict):
            text = node.get("text")
            if isinstance(text, str):
                cleaned = " ".join(text.split())
                if cleaned:
                    subjects.add("osf:" + cleaned)
    return sorted(subjects)


def fetch_osf_preprints(get, now):
    """Fetch recent OSF preprints across configured providers, capped at 60 items."""
    from scripts.paper_ids import abstract_snippet, doi_key, paper_fields
    today = now.astimezone(timezone.utc).date()
    oldest_day = today - timedelta(days=2)
    stamp = now.astimezone(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")
    succeeded = 0
    collected = {}
    for prov in OSF_PROVIDERS:
        url = ("https://api.osf.io/v2/preprints/?filter[provider]="
               + urllib.parse.quote(prov, safe="")
               + "&sort=-date_published&embed=contributors&page[size]=25")
        try:
            payload = _fetch_json(get, url, LIMITS["daily"])
            rows = payload.get("data") if isinstance(payload, dict) else None
            if not isinstance(rows, list):
                raise ValueError("OSF response must contain a data array")
            succeeded += 1
        except (OSError, ValueError) as exc:
            LOG.warning("OSF query failed provider=%s error=%s", prov, exc)
            continue
        for item in rows:
            if not isinstance(item, dict):
                continue
            attrs = item.get("attributes") if isinstance(item.get("attributes"), dict) else {}
            links = item.get("links") if isinstance(item.get("links"), dict) else {}
            key = doi_key(attrs.get("doi")) or doi_key(links.get("preprint_doi"))
            if not key or not key.startswith("doi:") or key in collected:
                continue
            title_raw = attrs.get("title")
            title = " ".join(title_raw.split()) if isinstance(title_raw, str) else ""
            if not title or len(title) > 1000:
                continue
            pub_raw = attrs.get("date_published")
            if not isinstance(pub_raw, str):
                continue
            try:
                pub_dt = datetime.fromisoformat(pub_raw.replace("Z", "+00:00"))
            except ValueError:
                continue
            if pub_dt.tzinfo is None:
                pub_dt = pub_dt.replace(tzinfo=timezone.utc)
            else:
                pub_dt = pub_dt.astimezone(timezone.utc)
            if pub_dt > now + timedelta(minutes=5):
                continue
            pub_day = pub_dt.date()
            if pub_day < oldest_day or pub_day > today:
                continue
            submitted_dt = min(pub_dt, now).astimezone(timezone.utc).replace(microsecond=0)
            submitted_at = submitted_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
            page = _safe_https(links.get("html")) or ("https://doi.org/" + urllib.parse.quote(key[4:], safe="/():;._-')"))
            pdf = _safe_https(links.get("pdf")) or _safe_https(links.get("download"))
            subjects = _osf_subjects(attrs.get("subjects"))
            metadata = {
                "title": title,
                "authors": _osf_authors(item),
                "subjects": subjects,
                "version": None,
                "submitted_at": submitted_at,
                "checked_at": stamp,
                "code": abstract_code(attrs.get("description")),
                "source": "osf",
                "page": page,
                "pdf": pdf,
                "fields": paper_fields(subjects),
                "venue": _OSF_LABELS.get(prov, prov),
                "retracted": False,
            }
            snippet = abstract_snippet(attrs.get("description"))
            if snippet is not None:
                metadata["abstract"] = snippet
            collected[key] = (pub_day.isoformat(), metadata)
    if not succeeded:
        raise OSError("all OSF preprint queries failed")
    ranked = sorted(collected.items(), key=lambda kv: (kv[1][1]["submitted_at"], kv[0]), reverse=True)[:60]
    items = {key: "new" for key, _val in ranked}
    dates = {key: day_str for key, (day_str, _meta) in ranked}
    metadata_by_doi = {key: meta for key, (_day_str, meta) in ranked}
    latest = max(dates.values()) if dates else None
    return latest, items, dates, metadata_by_doi


_MONTHS = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
           "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12}


def _parse_pubmed_date(raw):
    if not isinstance(raw, str):
        return None
    text = " ".join(raw.split())
    if not text:
        return None
    m = re.fullmatch(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})", text)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    m = re.match(r"(\d{4})\s+([A-Za-z]{3})(?:\s+(\d{1,2}))?(?:\b|-)", text)
    if m:
        month = _MONTHS.get(m.group(2).lower())
        if month is None:
            return None
        day = int(m.group(3)) if m.group(3) else 1
        try:
            return date(int(m.group(1)), month, day)
        except ValueError:
            return None
    m = re.match(r"(\d{4})(?:\b|-)", text)
    if m:
        try:
            return date(int(m.group(1)), 1, 1)
        except ValueError:
            return None
    return None


def fetch_pubmed_preprints(get, now):
    """Fetch recent PubMed preprints and flagship journal articles via E-utilities."""
    from scripts.paper_ids import doi_key, paper_fields
    esearch_url = PUBMED_ESEARCH_URL + "?" + urllib.parse.urlencode({
        "db": "pubmed",
        "term": PUBMED_QUERY,
        "reldate": 2,
        "datetype": "edat",
        "retmode": "json",
        "retmax": 100,
    })
    search_data = _fetch_json(get, esearch_url, LIMITS["daily"])
    esearch = search_data.get("esearchresult") if isinstance(search_data, dict) else None
    idlist = esearch.get("idlist") if isinstance(esearch, dict) else None
    if not isinstance(idlist, list):
        raise ValueError("PubMed esearch response must contain an idlist array")
    uids = []
    seen_uids = set()
    for uid in idlist:
        if isinstance(uid, str):
            clean = uid.strip()
            if re.fullmatch(r"[1-9][0-9]{0,15}", clean) and clean not in seen_uids:
                seen_uids.add(clean)
                uids.append(clean)
    if not uids:
        return None, {}, {}, {}
    esummary_url = PUBMED_ESUMMARY_URL + "?" + urllib.parse.urlencode({
        "db": "pubmed",
        "id": ",".join(uids),
        "retmode": "json",
    })
    summary_data = _fetch_json(get, esummary_url, LIMITS["daily"])
    result = summary_data.get("result") if isinstance(summary_data, dict) else None
    if not isinstance(result, dict):
        raise ValueError("PubMed esummary response must contain a result object")
    today = now.astimezone(timezone.utc).date()
    stamp = now.astimezone(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")
    items, dates, metadata_by_doi = {}, {}, {}
    for uid in uids:
        rec = result.get(uid)
        if not isinstance(rec, dict):
            continue
        articleids = rec.get("articleids")
        key = None
        if isinstance(articleids, list):
            for aid in articleids:
                if isinstance(aid, dict) and aid.get("idtype") == "doi":
                    candidate = doi_key(aid.get("value"))
                    if candidate and candidate.startswith("doi:"):
                        key = candidate
                        break
        if not key or key in metadata_by_doi:
            continue
        title_raw = rec.get("title")
        title = " ".join(title_raw.split()) if isinstance(title_raw, str) else ""
        if not title or len(title) > 1000:
            continue
        pub_day = _parse_pubmed_date(rec.get("epubdate")) or _parse_pubmed_date(rec.get("pubdate"))
        if pub_day is None:
            continue
        day_str = pub_day.isoformat()
        submitted_at = f"{day_str}T00:00:00Z" if pub_day <= today else None
        names = []
        if isinstance(rec.get("authors"), list):
            for author in rec["authors"]:
                if not isinstance(author, dict):
                    continue
                if author.get("authtype") not in (None, "Author", "CollectiveName"):
                    continue
                name = author.get("name")
                if isinstance(name, str) and name.strip():
                    names.append(" ".join(name.split()))
        venue_raw = rec.get("source") or rec.get("fulljournalname")
        venue = " ".join(venue_raw.split())[:200] if isinstance(venue_raw, str) and venue_raw.strip() else None
        subjects = sorted({f"pubmed:{venue}"}) if venue else []
        items[key] = "new"
        dates[key] = day_str
        metadata_by_doi[key] = {
            "title": title,
            "authors": ", ".join(names),
            "subjects": subjects,
            "version": None,
            "submitted_at": submitted_at,
            "checked_at": stamp,
            "code": None,
            "source": "pubmed",
            "page": f"https://pubmed.ncbi.nlm.nih.gov/{uid}/",
            "pdf": None,
            "fields": paper_fields(subjects),
            "venue": venue,
            "retracted": False,
        }
    latest = max(dates.values()) if dates else None
    return latest, items, dates, metadata_by_doi


def _openalex_subjects(topic):
    """Return sorted unique crossref:<name> subjects from an OpenAlex primary_topic dict."""
    subjects = set()
    if isinstance(topic, dict):
        for level in ("field", "subfield"):
            node = topic.get(level)
            name = node.get("display_name") if isinstance(node, dict) else None
            if isinstance(name, str):
                cleaned = " ".join(name.split())
                if cleaned:
                    subjects.add("crossref:" + cleaned)
    return sorted(subjects)


PEOPLE_MAX_AUTHORS = 50
PEOPLE_MAX_INSTITUTIONS = 5
_OA_AUTHOR = re.compile(r"A[1-9][0-9]{3,11}")
_ORCID = re.compile(r"[0-9]{4}-[0-9]{4}-[0-9]{4}-[0-9]{3}[0-9X]")


def author_tokens(authors):
    """Split the public authors string exactly as the site does."""
    return [t.strip() for t in authors.split(",")] if authors else []


def _name_words(name):
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z]+", " ", text).split()


def match_people(authors, authorships):
    """Map each name in the authors string to an OpenAlex author ID (or None), plus ORCID iDs and top institutions."""
    rows = authorships if isinstance(authorships, list) else []
    people = []
    for entry in rows:
        author = entry.get("author") if isinstance(entry, dict) else None
        if not isinstance(author, dict) or not isinstance(author.get("display_name"), str):
            continue
        short = str(author.get("id") or "").rsplit("/", 1)[-1]
        if not _OA_AUTHOR.fullmatch(short):
            continue
        orcid = str(author.get("orcid") or "").rsplit("/", 1)[-1]
        people.append((short, _name_words(author["display_name"]), orcid if _ORCID.fullmatch(orcid) else None))
    used, ids, orcids = set(), [], {}
    for i, token in enumerate(author_tokens(authors)[:PEOPLE_MAX_AUTHORS]):
        words, pick = _name_words(token), None
        if words:
            pick = next((j for j, person in enumerate(people) if j not in used and person[1] == words), None)
            if pick is None and len(words) > 1:
                # same surname and first initial, within two positions of the arXiv order
                near = [j for j in range(max(0, i - 2), min(len(people), i + 3))
                        if j not in used and len(people[j][1]) > 1
                        and people[j][1][-1] == words[-1] and people[j][1][0][0] == words[0][0]]
                pick = min(near, key=lambda j: (abs(j - i), j), default=None)
        if pick is None:
            ids.append(None)
            continue
        used.add(pick)
        ids.append(people[pick][0])
        if people[pick][2]:
            orcids[people[pick][0]] = people[pick][2]
    counts = {}
    for entry in rows:
        insts = entry.get("institutions") if isinstance(entry, dict) else None
        for inst in insts if isinstance(insts, list) else []:
            name = " ".join(str(inst.get("display_name") or "").split()) if isinstance(inst, dict) else ""
            if name and len(name) <= 150:
                counts[name] = counts.get(name, 0) + 1
    institutions = [name for name, _n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))][:PEOPLE_MAX_INSTITUTIONS]
    return {"ids": ids, "orcid": orcids, "institutions": institutions}


def _indexed_abstract(index):
    if not isinstance(index, dict):
        return None
    words = {}
    for word, positions in index.items():
        if not isinstance(word, str) or not isinstance(positions, list):
            return None
        for pos in positions:
            if type(pos) is not int or pos < 0 or pos in words:
                return None
            words[pos] = word
    return " ".join(words[pos] for pos in sorted(words))


def fetch_openalex_works(get, keys, *, include_retracted=True, people=False):
    """Fetch OpenAlex fields and optional metrics in batches of 50 for DOI or arXiv keys."""
    from scripts.paper_ids import doi_key
    requested = []
    seen = set()
    for key in keys:
        if not isinstance(key, str):
            raise ValueError("OpenAlex requires canonical doi:... or arXiv keys")
        if key.startswith("doi:"):
            if doi_key(key[4:]) != key:
                raise ValueError("OpenAlex requires canonical doi:... or arXiv keys")
            doi_url = "https://doi.org/" + key[4:]
        elif re.fullmatch(r"[0-9]{4}\.[0-9]{4,5}", key):
            doi_url = "https://doi.org/10.48550/arXiv." + key
        else:
            raise ValueError("OpenAlex requires canonical doi:... or arXiv keys")
        if key not in seen:
            seen.add(key)
            requested.append((key, doi_url))
    if not requested:
        return {}
    select = "doi,primary_topic,is_retracted,cited_by_count,abstract_inverted_index,type,publication_date,primary_location" if include_retracted else "doi,primary_topic"
    if people:
        select += ",authorships"
    result = {}
    for start in range(0, len(requested), 50):
        batch = requested[start:start + 50]
        batch_set = {key for key, _doi_url in batch}
        params = urllib.parse.urlencode({
            "filter": "doi:" + "|".join(doi_url for _key, doi_url in batch),
            "per-page": 50,
            "select": select,
        })
        data = _fetch_json(get, OPENALEX_URL + "?" + params, LIMITS["daily"])
        rows = data.get("results") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            raise ValueError("OpenAlex response must contain a results array")
        for row in rows:
            if not isinstance(row, dict):
                continue
            key = doi_key(row.get("doi"))
            if key is None or key not in batch_set:
                continue
            result[key] = {
                "subjects": _openalex_subjects(row.get("primary_topic")),
                "retracted": row.get("is_retracted") is True,
            }
            if include_retracted and (abstract := _indexed_abstract(row.get("abstract_inverted_index"))):
                from scripts.paper_ids import abstract_snippet
                result[key]["abstract"] = abstract_snippet(abstract)
                result[key]["code"] = abstract_code(abstract)
            location = row.get("primary_location")
            if row.get("type") == "preprint":
                result[key]["publication"] = "preprint"
            elif row.get("type") in ("article", "review") and isinstance(location, dict) and location.get("is_published") is True:
                try:
                    result[key]["publication"] = date.fromisoformat(row.get("publication_date")).isoformat()
                except (TypeError, ValueError):
                    pass
            count = row.get("cited_by_count")
            if include_retracted and type(count) is int and 0 <= count <= 2**53 - 1:
                result[key]["citations"] = count
            if include_retracted and type(row.get("is_retracted")) is not bool:
                result[key].pop("retracted")
            if people:
                result[key]["authorships"] = row["authorships"] if isinstance(row.get("authorships"), list) else []
    return result


def fetch_openalex_fallback(get, keys, now):
    """Fetch fallback DOI paper metadata from OpenAlex in batches of 50."""
    from scripts.paper_ids import doi_key, paper_fields
    requested = []
    seen = set()
    for key in keys:
        if not isinstance(key, str) or not key.startswith("doi:") or doi_key(key[4:]) != key:
            raise ValueError("OpenAlex requires canonical doi:... keys")
        if key not in seen:
            seen.add(key)
            requested.append((key, "https://doi.org/" + key[4:]))
    if not requested:
        return {}
    stamp_now = now.astimezone(timezone.utc).replace(microsecond=0)
    stamp = stamp_now.strftime("%Y-%m-%dT%H:%M:%SZ")
    select = "doi,title,type,publication_date,authorships,primary_topic,primary_location,best_oa_location,is_retracted"
    result = {}
    for start in range(0, len(requested), 50):
        batch = requested[start:start + 50]
        batch_set = {key for key, _doi_url in batch}
        params = urllib.parse.urlencode({
            "filter": "doi:" + "|".join(doi_url for _key, doi_url in batch),
            "per-page": 50,
            "select": select,
        })
        data = _fetch_json(get, OPENALEX_URL + "?" + params, LIMITS["daily"])
        rows = data.get("results") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            raise ValueError("OpenAlex response must contain a results array")
        for row in rows:
            if not isinstance(row, dict):
                continue
            key = doi_key(row.get("doi"))
            if key is None or key not in batch_set:
                continue
            if row.get("type") not in ("article", "preprint"):
                continue
            raw_title = row.get("title")
            title = " ".join(raw_title.split()) if isinstance(raw_title, str) else ""
            if not title or len(title) > 1000:
                continue
            names = []
            authorships = row.get("authorships")
            if isinstance(authorships, list):
                for entry in authorships:
                    if not isinstance(entry, dict):
                        continue
                    author = entry.get("author")
                    raw_name = author.get("display_name") if isinstance(author, dict) else None
                    if isinstance(raw_name, str):
                        cleaned = " ".join(raw_name.split())
                        if cleaned:
                            names.append(cleaned)
            submitted = None
            pub_date = row.get("publication_date")
            if isinstance(pub_date, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", pub_date):
                try:
                    dt_val = datetime.strptime(pub_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
                    if dt_val <= stamp_now:
                        submitted = dt_val.strftime("%Y-%m-%dT%H:%M:%SZ")
                except ValueError:
                    pass
            subjects = _openalex_subjects(row.get("primary_topic"))
            loc = row.get("primary_location")
            loc_source = loc.get("source") if isinstance(loc, dict) else None
            raw_venue = loc_source.get("display_name") if isinstance(loc_source, dict) else None
            venue = (" ".join(raw_venue.split())[:200].strip() or None) if isinstance(raw_venue, str) else None
            best_oa = row.get("best_oa_location")
            best_pdf = _safe_https(best_oa.get("pdf_url")) if isinstance(best_oa, dict) else None
            loc_pdf = _safe_https(loc.get("pdf_url")) if isinstance(loc, dict) else None
            pdf = best_pdf or loc_pdf
            doi = key[4:]
            result[key] = {
                "title": title,
                "authors": ", ".join(names),
                "subjects": subjects,
                "version": None,
                "submitted_at": submitted,
                "checked_at": stamp,
                "code": None,
                "source": "ssrn" if re.fullmatch(r"10\.2139/ssrn\.[0-9]+", doi) else "crossref",
                "page": "https://doi.org/" + urllib.parse.quote(doi, safe="/():;._-')"),
                "pdf": pdf,
                "fields": paper_fields(subjects),
                "venue": venue,
                "retracted": row.get("is_retracted") is True,
            }
    return result


def fetch_openalex_subjects(get, keys):
    """Fetch sorted unique crossref:<name> subjects from OpenAlex primary_topic for canonical doi:... keys."""
    from scripts.paper_ids import doi_key
    requested = []
    for key in keys:
        if not isinstance(key, str) or not key.startswith("doi:") or doi_key(key[4:]) != key:
            raise ValueError("OpenAlex requires canonical doi:... keys")
        requested.append(key)
    works = fetch_openalex_works(get, requested, include_retracted=False)
    return {key: entry["subjects"] for key, entry in works.items()}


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

