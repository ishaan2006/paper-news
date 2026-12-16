"""arXiv identity and feed parsing."""
from __future__ import annotations

import datetime as dt
import email.utils
import re
from urllib.parse import urlencode, urlsplit
from zoneinfo import ZoneInfo
from xml.etree import ElementTree as ET

from scripts.paper_ids import abstract_snippet
from scripts.sources import abstract_code

_ARXIV = "http://arxiv.org/schemas/atom"
_DC = "http://purl.org/dc/elements/1.1/"
_ATOM = "http://www.w3.org/2005/Atom"
_ID = re.compile(r"([0-9]{2}(?:0[1-9]|1[0-2])[.][0-9]{4,5})(?:v([1-9][0-9]*))?\Z")
# Every active arXiv archive; each has its own RSS feed (combined feeds cap at 2000 items).
ARCHIVES = ("astro-ph", "cond-mat", "cs", "econ", "eess", "gr-qc", "hep-ex", "hep-lat", "hep-ph",
            "hep-th", "math", "math-ph", "nlin", "nucl-ex", "nucl-th", "physics", "q-bio", "q-fin",
            "quant-ph", "stat")
_SOURCES = set(ARCHIVES)
# An archive alone (quant-ph) or with a subject class (cs.LG, cond-mat.mes-hall, physics.optics).
SUBJECT = re.compile(r"(?:" + "|".join(map(re.escape, ARCHIVES)) + r")(?:\.[A-Za-z]+(?:-[a-z]+)?)?\Z", re.ASCII)
_EASTERN = ZoneInfo("America/New_York")


def identity(raw):
    """Return the canonical modern arXiv ID and optional version."""
    if not isinstance(raw, str):
        raise ValueError("arXiv ID must be text")
    value = raw.strip()
    if value.startswith("oai:arXiv.org:"):
        value = value[len("oai:arXiv.org:"):]
    elif value.startswith("arXiv:"):
        value = value[len("arXiv:"):]
    elif value.startswith(("http://", "https://")):
        try:
            parts = urlsplit(value)
            if (parts.scheme not in ("http", "https") or parts.hostname != "arxiv.org"
                    or parts.username is not None or parts.password is not None
                    or parts.port is not None or parts.query or parts.fragment
                    or not parts.path.startswith("/abs/") or parts.path.count("/") != 2):
                raise ValueError("invalid arXiv abstract URL")
            value = parts.path[len("/abs/"):]
        except (ValueError, UnicodeError) as exc:
            raise ValueError("invalid arXiv abstract URL") from exc
    match = _ID.fullmatch(value)
    if not match:
        raise ValueError(f"invalid modern arXiv ID: {raw!r}")
    return match.group(1), int(match.group(2)) if match.group(2) else None


def _text(value):
    return " ".join((value or "").split())


def _node_text(node):
    if node is None:
        return None
    return " ".join(node.itertext()) if len(node) else node.text


def _xml(body):
    if isinstance(body, str):
        raw = body.encode("utf-8")
    elif isinstance(body, bytes):
        raw = body
    else:
        raise ValueError("XML body must be bytes or text")
    if re.search(br"<!\s*(?:DOCTYPE|ENTITY)\b", raw, re.I):
        raise ValueError("DTD and entity declarations are not allowed")
    try:
        raw.decode("utf-8", "strict")
        return ET.fromstring(raw)
    except (UnicodeError, ET.ParseError) as exc:
        raise ValueError("malformed UTF-8 XML") from exc


def _date(value):
    try:
        parsed = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("invalid RSS date") from exc
    if parsed is None or parsed.tzinfo is None:
        raise ValueError("RSS date must include a timezone")
    return parsed.astimezone(dt.timezone.utc)


def _iso(value):
    try:
        parsed = dt.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError) as exc:
        raise ValueError("invalid Atom timestamp") from exc
    if parsed.tzinfo is None:
        raise ValueError("Atom timestamp must include a timezone")
    return parsed.astimezone(dt.timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def _legacy(raw):
    value = raw.strip() if isinstance(raw, str) else ""
    if value.startswith("oai:arXiv.org:"):
        value = value[len("oai:arXiv.org:"):]
    elif value.startswith("arXiv:"):
        value = value[len("arXiv:"):]
    value = re.sub(r"^https?://arxiv\.org/abs/", "", value)
    return bool(re.fullmatch(r"(?:[a-z-]+(?:\.[A-Z]{2})?/[0-9]{7}|[0-9]{4}/[0-9]{4,5})(?:v[1-9][0-9]*)?", value))


def _subjects(values):
    return sorted({v for v in values if SUBJECT.fullmatch(v)})


def _paper(title, authors, subjects, version, submitted_at, now, abstract=None):
    paper = {"title": _text(title), "authors": _text(authors), "subjects": subjects,
             "version": version, "submitted_at": submitted_at,
             "checked_at": now.astimezone(dt.timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ"),
             "code": abstract_code(abstract)}
    snippet = abstract_snippet(abstract)
    if snippet:
        paper["abstract"] = snippet
    return paper


def parse_rss(body, source, now):
    if source not in _SOURCES:
        raise ValueError("unknown arXiv RSS source")
    root = _xml(body)
    if root.tag != "rss":
        raise ValueError("RSS root required")
    channel = root.find("channel")
    if channel is None:
        raise ValueError("RSS channel required")
    pub = channel.findtext("pubDate")
    if not pub:
        raise ValueError("RSS channel pubDate required")
    channel_time = _date(pub)
    announced = channel_time.astimezone(_EASTERN).date()
    today = now.astimezone(_EASTERN).date()
    if announced > today:
        raise ValueError("future RSS edition")
    raw_items = channel.findall("item")
    if len(raw_items) >= 2000:
        raise ValueError("RSS feed may be truncated")
    items, papers = {}, {}
    for item in raw_items:
        kind_node = item.find(f"{{{_ARXIV}}}announce_type")
        kind = _text(kind_node.text if kind_node is not None else "")
        if kind not in {"new", "cross", "replace", "replace-cross", "absonly"}:
            raise ValueError("unknown RSS announce type")
        guid = _text(item.findtext("guid"))
        link = _text(item.findtext("link"))
        try:
            key, version = identity(guid) if guid else identity(link)
        except ValueError:
            # Legacy IDs cannot be first submissions and do not poison the feed.
            if _legacy(guid) or _legacy(link):
                continue
            raise
        if guid and link and identity(guid)[0] != identity(link)[0]:
            raise ValueError("RSS GUID and link identify different papers")
        item_pub = item.findtext("pubDate")
        if item_pub and _date(item_pub).astimezone(_EASTERN).date() != announced:
            raise ValueError("RSS item date conflicts with channel edition")
        title = _text(item.findtext("title"))
        if not title:
            raise ValueError("RSS item title required")
        subjects = _subjects([_text(n.text) for n in item.findall("category")])
        if kind in {"new", "cross"} and not subjects:
            raise ValueError("new RSS item lacks an in-scope subject")
        if kind in {"new", "cross"}:
            items[key] = "new" if items.get(key) == "new" or kind == "new" else "cross"
        creator = item.findtext(f"{{{_DC}}}creator") or ""
        abstract = _node_text(item.find("description"))
        paper = _paper(title, creator, subjects, version, None, now, abstract=abstract)
        prior = papers.get(key)
        if prior is None or (version or 0) > (prior["version"] or 0):
            papers[key] = paper
    edition = {"status": "ok" if items else "quiet",
               "date": announced.isoformat() if items else None, "items": items}
    return edition, papers


def parse_atom(body, requested_ids, now):
    requested = set(requested_ids)
    if not requested:
        raise ValueError("at least one requested arXiv ID is required")
    for key in requested:
        if identity(key) != (key, None):
            raise ValueError("requested IDs must be canonical keys")
    root = _xml(body)
    if root.tag != f"{{{_ATOM}}}feed":
        raise ValueError("Atom feed root required")
    papers = {}
    for entry in root.findall(f"{{{_ATOM}}}entry"):
        raw_id = _text(entry.findtext(f"{{{_ATOM}}}id"))
        if not raw_id:
            raise ValueError("Atom error or entry missing ID")
        key, version = identity(raw_id)
        if key not in requested:
            raise ValueError(f"unexpected Atom ID: {key}")
        title = _text(entry.findtext(f"{{{_ATOM}}}title"))
        if not title:
            continue
        names = [_text(n.text) for n in entry.findall(f"{{{_ATOM}}}author/{{{_ATOM}}}name")]
        categories = [_text(n.get("term")) for n in entry.findall(f"{{{_ATOM}}}category") if n.get("term")]
        valid_categories = [c for c in categories if SUBJECT.fullmatch(c)]
        if not valid_categories:
            continue
        published_node = entry.findtext(f"{{{_ATOM}}}published")
        submitted = _iso(published_node) if published_node else None
        abstract = _node_text(entry.find(f"{{{_ATOM}}}summary"))
        papers[key] = _paper(title, ", ".join(names), _subjects(valid_categories), version, submitted, now, abstract=abstract)
    return papers


def fetch_rss(get, source, now):
    if source not in _SOURCES:
        raise ValueError("unknown arXiv RSS source")
    status, _headers, body = get(f"https://rss.arxiv.org/rss/{source}")
    if status != 200:
        raise OSError(f"arXiv RSS returned HTTP {status}")
    return parse_rss(body, source, now)


def fetch_atom(get, ids, now):
    ids = sorted(set(ids))
    if not ids:
        raise ValueError("at least one requested arXiv ID is required")
    query = urlencode({"id_list": ",".join(ids), "max_results": len(ids)})
    status, _headers, body = get("https://export.arxiv.org/api/query?" + query)
    if status != 200:
        raise OSError(f"arXiv Atom API returned HTTP {status}")
    return parse_atom(body, ids, now)
