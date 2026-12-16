"""RSS 2.0 feed generator for Paper News Hot and New views."""
from __future__ import annotations

from datetime import date, datetime, timezone
from email.utils import format_datetime
import html
import re
import urllib.parse
from xml.sax.saxutils import escape as xml_escape

from scripts.sources import safe_code

_ILLEGAL_XML_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_ARXIV_ID_RE = re.compile(r"[0-9]{2}(?:0[1-9]|1[0-2])\.[0-9]{4,5}\Z", re.ASCII)
_HN_ID_RE = re.compile(r"[1-9][0-9]{0,11}\Z", re.ASCII)
_LOBSTERS_ID_RE = re.compile(r"[a-z0-9]{4,16}\Z", re.ASCII)
_BSKY_POST_RE = re.compile(r"did:(?:plc:[a-z2-7]{24}|web:[a-z0-9.-]{1,253})/[a-z2-7]{13}\Z", re.ASCII)
_OPENREVIEW_FORUM_RE = re.compile(r"[A-Za-z0-9_-]{1,40}\Z", re.ASCII)

FIELD_NAMES = {
    "computing": "Computing",
    "math-stat": "Math & statistics",
    "physics": "Physics",
    "biology": "Biology",
    "medicine": "Medicine",
    "economics": "Economics",
    "engineering": "Engineering",
}

SOURCE_NAMES = {
    "arxiv": "arXiv",
    "biorxiv": "bioRxiv",
    "medrxiv": "medRxiv",
    "crossref": "Journal",
    "europepmc": "Europe PMC",
    "osf": "OSF",
    "ssrn": "SSRN",
    "pubmed": "PubMed",
}

_GAIN_UNITS = (
    ("hf", "HF", "vote", "votes"),
    ("hn", "HN", "pt", "pts"),
    ("lobsters", "Lobste.rs", "pt", "pts"),
    ("bsky", "Bluesky", "reaction", "reactions"),
)

_CHANNEL_DESCRIPTION = (
    "Research papers gaining attention right now and latest preprint announcements "
    "across arXiv, bioRxiv, medRxiv, OSF, PubMed, SSRN, and Europe PMC."
)


def _clean_text(value: object) -> str:
    if not isinstance(value, str):
        return ""
    return _ILLEGAL_XML_RE.sub("", value)


def _paper_text(value: object) -> str:
    text = re.sub(r"(?<=\d)\s*\^?(?:\{\\(?:deg|degree|circ)\}|\\(?:deg|degree|circ)\b)", "°", _clean_text(value))
    return re.sub(r"(?<=\S)---(?=\S)", "—", text)


def _xml_text(value: object) -> str:
    return xml_escape(_clean_text(value))


def _xml_attr(value: object) -> str:
    return xml_escape(_clean_text(value), {'"': "&quot;", "'": "&apos;"})


def _safe_https(value: object) -> str | None:
    if not isinstance(value, str) or not value.startswith("https://"):
        return None
    if _ILLEGAL_XML_RE.search(value) or any(ch.isspace() for ch in value):
        return None
    try:
        parts = urllib.parse.urlsplit(value)
    except ValueError:
        return None
    if parts.scheme != "https" or not parts.hostname or parts.username is not None or parts.password is not None:
        return None
    return value


def _parse_utc(stamp: object) -> datetime | None:
    if not isinstance(stamp, str) or not stamp:
        return None
    try:
        dt = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _parse_day_utc(day: object) -> datetime | None:
    if not isinstance(day, str) or not day:
        return None
    try:
        parsed = date.fromisoformat(day)
    except ValueError:
        return None
    return datetime(parsed.year, parsed.month, parsed.day, tzinfo=timezone.utc)


def _canonical(paper_id: str, aliases: dict[str, str]) -> str:
    seen: set[str] = set()
    while paper_id in aliases and paper_id not in seen:
        seen.add(paper_id)
        paper_id = aliases[paper_id]
    return paper_id


def _page_url(paper: dict, paper_id: str) -> str | None:
    url = _safe_https(paper.get("page"))
    if url is not None:
        return url
    if _ARXIV_ID_RE.fullmatch(paper_id):
        return f"https://arxiv.org/abs/{paper_id}"
    return None


def _select_items(doc: dict, hot_limit: int, new_limit: int) -> list[dict]:
    views = doc.get("views") or {}
    hot_view_rows = (views.get("hot") or {}).get("rows") or []
    if doc.get("hot_hours") == 24 or not hot_view_rows:
        source_hot = (views.get("24h") or {}).get("rows") or []
    else:
        source_hot = hot_view_rows
    hot_rows = source_hot[:max(0, hot_limit)]
    new_rows = ((views.get("new") or {}).get("rows") or [])[:max(0, new_limit)]

    aliases = doc.get("aliases") or {}
    papers = doc.get("papers") or {}
    entries: dict[str, dict] = {}

    for row in hot_rows:
        pid = _canonical(row["id"], aliases)
        if pid not in papers or pid in entries:
            continue
        entries[pid] = {"id": pid, "hot_row": row, "new_row": None, "categories": ["Hot"]}

    for row in new_rows:
        pid = _canonical(row["id"], aliases)
        if pid not in papers:
            continue
        if pid in entries:
            entry = entries[pid]
            if entry["new_row"] is None:
                entry["new_row"] = row
            if "New" not in entry["categories"]:
                entry["categories"].append("New")
        else:
            entries[pid] = {"id": pid, "hot_row": None, "new_row": row, "categories": ["New"]}

    return list(entries.values())


def _format_gains(gains: dict) -> str:
    parts: list[str] = []
    known: set[str] = set()
    for key, label, singular, plural in _GAIN_UNITS:
        known.add(key)
        value = gains.get(key)
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            parts.append(f"+{value} {label} {singular if value == 1 else plural}")
    for key, value in gains.items():
        if key not in known and isinstance(value, int) and not isinstance(value, bool) and value > 0:
            parts.append(f"+{value} {_clean_text(key)}")
    return ", ".join(parts)


def _paper_links(paper: dict) -> list[tuple[str, str]]:
    links: list[tuple[str, str]] = []
    pdf = _safe_https(paper.get("pdf"))
    if pdf:
        links.append(("PDF", pdf))
    code = safe_code(paper.get("code"))
    if code and _safe_https(code):
        links.append(("Code", code))
    hn = paper.get("hn")
    if isinstance(hn, dict) and isinstance(hn.get("id"), str) and _HN_ID_RE.fullmatch(hn["id"]):
        links.append(("HN", f"https://news.ycombinator.com/item?id={hn['id']}"))
    lobsters = paper.get("lobsters")
    if isinstance(lobsters, dict) and isinstance(lobsters.get("id"), str) and _LOBSTERS_ID_RE.fullmatch(lobsters["id"]):
        links.append(("Lobste.rs", f"https://lobste.rs/s/{lobsters['id']}"))
    bsky = paper.get("bsky")
    if isinstance(bsky, dict) and isinstance(bsky.get("post"), str) and _BSKY_POST_RE.fullmatch(bsky["post"]):
        did, rkey = bsky["post"].split("/", 1)
        links.append(("Bluesky", f"https://bsky.app/profile/{did}/post/{rkey}"))
    openreview = paper.get("openreview")
    if isinstance(openreview, dict) and isinstance(openreview.get("forum"), str) and _OPENREVIEW_FORUM_RE.fullmatch(openreview["forum"]):
        links.append(("OpenReview", f"https://openreview.net/forum?id={urllib.parse.quote(openreview['forum'], safe='')}"))
    return links


def _item_categories(base_categories: list[str], paper: dict) -> list[str]:
    categories: list[str] = []
    seen: set[str] = set()

    def add(label: str) -> None:
        cleaned = _clean_text(label).strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            categories.append(cleaned)

    for cat in base_categories:
        add(cat)
    for field in paper.get("fields") or []:
        add(FIELD_NAMES.get(field, field))
    source = paper.get("source")
    if isinstance(source, str) and source:
        add(SOURCE_NAMES.get(source, source))
    return categories


def _render_description(paper: dict, hot_row: dict | None, new_row: dict | None) -> str:
    paragraphs: list[str] = []

    authors = _paper_text(paper.get("authors"))
    source = paper.get("source")
    source_name = SOURCE_NAMES.get(source, source) if isinstance(source, str) else ""
    venue = _paper_text(paper.get("venue"))
    source_venue = f"{source_name} · {venue}" if source_name and venue else (venue or source_name)
    meta_parts = [html.escape(part, quote=True) for part in (authors, source_venue) if part]
    if meta_parts:
        paragraphs.append(f"<p>{' · '.join(meta_parts)}</p>")

    status_parts: list[str] = []
    if hot_row is not None:
        gains_text = _format_gains(hot_row.get("gains") or {})
        if gains_text:
            status_parts.append(html.escape(gains_text, quote=True))
    if new_row is not None:
        announced = _clean_text(new_row.get("date"))
        if announced:
            status_parts.append(f"Announced {html.escape(announced, quote=True)}")
    if status_parts:
        paragraphs.append(f"<p>{' · '.join(status_parts)}</p>")

    s2 = paper.get("s2")
    tldr = _paper_text(s2.get("tldr")) if isinstance(s2, dict) else ""
    abstract = _paper_text(paper.get("abstract"))
    summary = tldr or abstract
    if summary:
        paragraphs.append(f"<p>{html.escape(summary, quote=True)}</p>")

    links = _paper_links(paper)
    if links:
        anchors = " · ".join(
            f'<a href="{html.escape(url, quote=True)}">{html.escape(label, quote=True)}</a>'
            for label, url in links
        )
        paragraphs.append(f"<p>{anchors}</p>")

    return "".join(paragraphs)


def _item_pub_date(paper: dict, new_row: dict | None, generated_dt: datetime) -> str:
    dt = _parse_utc(paper.get("submitted_at"))
    if dt is None and new_row is not None:
        dt = _parse_day_utc(new_row.get("date"))
    if dt is None:
        dt = generated_dt
    return format_datetime(dt)


def render_rss(
    doc: dict,
    *,
    base_url: str = "https://ishaan2006.github.io/paper-news/",
    hot_limit: int = 40,
    new_limit: int = 40,
) -> bytes:
    """Render Hot and New views from a public or internal schema-8 doc as RSS 2.0 XML bytes."""
    generated_dt = _parse_utc(doc.get("generated_at"))
    if generated_dt is None:
        raise ValueError("generated_at must be a UTC timestamp")

    clean_base = _clean_text(base_url)
    self_url = f"{clean_base.rstrip('/')}/feed.xml" if clean_base else "feed.xml"
    last_build_date = format_datetime(generated_dt)

    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">',
        "  <channel>",
        "    <title>Paper News · Hot &amp; New</title>",
        f"    <link>{_xml_text(clean_base)}</link>",
        f'    <atom:link href="{_xml_attr(self_url)}" rel="self" type="application/rss+xml"/>',
        f"    <description>{_xml_text(_CHANNEL_DESCRIPTION)}</description>",
        "    <language>en</language>",
        f"    <lastBuildDate>{_xml_text(last_build_date)}</lastBuildDate>",
    ]

    papers = doc.get("papers") or {}
    for entry in _select_items(doc, hot_limit, new_limit):
        paper_id = entry["id"]
        paper = papers[paper_id]
        page = _page_url(paper, paper_id)
        pub_date = _item_pub_date(paper, entry["new_row"], generated_dt)
        desc_html = _render_description(paper, entry["hot_row"], entry["new_row"])

        lines.append("    <item>")
        lines.append(f"      <title>{_xml_text(_paper_text(paper.get('title')) or paper_id)}</title>")
        if page is not None:
            lines.append(f"      <link>{_xml_text(page)}</link>")
        lines.append(f'      <guid isPermaLink="false">paper-news:{_xml_text(paper_id)}</guid>')
        lines.append(f"      <pubDate>{_xml_text(pub_date)}</pubDate>")
        for category in _item_categories(entry["categories"], paper):
            lines.append(f"      <category>{_xml_text(category)}</category>")
        lines.append(f"      <description>{_xml_text(desc_html)}</description>")
        lines.append("    </item>")

    lines.extend(["  </channel>", "</rss>", ""])
    return "\n".join(lines).encode("utf-8")
