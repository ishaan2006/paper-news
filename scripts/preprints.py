"""bioRxiv and medRxiv detail API adapters."""
from __future__ import annotations

import datetime as dt
import json
import re
from urllib.parse import quote

from scripts.sources import abstract_code

API = "https://api.biorxiv.org"
SERVERS = {"biorxiv", "medrxiv"}
PAGE_SIZE = 30
PAGE_LIMIT = 20
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}\Z")


def _helpers():
    # Shared identity and category mapping live with the identity implementation.
    from scripts.paper_ids import abstract_snippet, doi_key, paper_fields
    return doi_key, paper_fields, abstract_snippet


def _json(body):
    if isinstance(body, bytes):
        body = body.decode("utf-8", "strict")
    if not isinstance(body, str):
        raise ValueError("rxiv response must be UTF-8 JSON")

    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = value
        return result

    try:
        return json.loads(body, object_pairs_hook=pairs,
                          parse_constant=lambda value: (_ for _ in ()).throw(ValueError("invalid JSON number")))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("invalid rxiv JSON") from exc


def _day(value):
    if not isinstance(value, str) or not _DAY.fullmatch(value):
        raise ValueError("invalid rxiv date")
    try:
        return dt.date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("invalid rxiv date") from exc


def _now_day(now):
    if not isinstance(now, dt.datetime) or now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    return now.astimezone(dt.timezone.utc).date()


def _request_json(get, url):
    status, _headers, body = get(url)
    if status != 200:
        raise OSError(f"rxiv API returned HTTP {status}")
    return _json(body)


def _int_field(value, where):
    if isinstance(value, bool):
        raise ValueError(where)
    if isinstance(value, int):
        return value
    if isinstance(value, str) and re.fullmatch(r"[0-9]+", value.strip()):
        return int(value.strip())
    raise ValueError(where)


def _page(payload, server, cursor, total=None):
    if not isinstance(payload, dict) or not isinstance(payload.get("messages"), list) or len(payload["messages"]) != 1:
        raise ValueError("malformed rxiv messages")
    message = payload["messages"][0]
    rows = payload.get("collection")
    if not isinstance(message, dict) or not isinstance(rows, list):
        raise ValueError("malformed rxiv page")
    status = message.get("status")
    if status == "no posts found" and not rows and cursor == 0 and total is None:
        return 0, []
    if status != "ok":
        raise ValueError("rxiv page status is not ok")
    if "total" in message:
        count = _int_field(message["total"], "invalid rxiv total count")
        if "count" in message and _int_field(message["count"], "invalid rxiv page count") != len(rows):
            raise ValueError("invalid rxiv page count")
    else:
        count = message.get("count")
        if not isinstance(count, int) or isinstance(count, bool) or count < 0:
            raise ValueError("invalid rxiv total count")
    if "cursor" in message and _int_field(message["cursor"], "rxiv cursor mismatch") != cursor:
        raise ValueError("rxiv cursor mismatch")
    if total is not None and count != total:
        raise ValueError("rxiv total count changed during pagination")
    if len(rows) > PAGE_SIZE or len(rows) > count - cursor:
        raise ValueError("invalid rxiv page length")
    if count and not rows:
        raise ValueError("incomplete rxiv page")
    if cursor + len(rows) < count and len(rows) != PAGE_SIZE:
        raise ValueError("short rxiv page before total count")
    return count, rows


def _clean_record(row, server, doi_key):
    if not isinstance(row, dict):
        raise ValueError("rxiv record must be an object")
    if not isinstance(row.get("server"), str) or row["server"].strip().lower() != server:
        raise ValueError("rxiv record has wrong server")
    raw_doi = row.get("doi")
    if not isinstance(raw_doi, str):
        raise ValueError("rxiv DOI required")
    key = doi_key(raw_doi)
    if not isinstance(key, str) or not (key.startswith("doi:") or re.fullmatch(r"\d{4}\.\d{4,5}", key)):
        raise ValueError("invalid rxiv DOI key")
    version = row.get("version")
    if isinstance(version, str) and re.fullmatch(r"[1-9][0-9]*", version):
        version = int(version)
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise ValueError("invalid rxiv version")
    date = _day(row.get("date"))
    if not isinstance(row.get("type"), str) or not row["type"].strip():
        raise ValueError("invalid rxiv record type")
    title, authors, category = row.get("title"), row.get("authors"), row.get("category")
    if not isinstance(authors, str) or not all(isinstance(value, str) and " ".join(value.split()) for value in (title, category)):
        raise ValueError("incomplete rxiv metadata")
    return key, version, date, row


def _metadata(row, server, key, version, now, doi_key, paper_fields, abstract_snippet=None):
    if abstract_snippet is None:
        from scripts.paper_ids import abstract_snippet
    base_doi = row["doi"].strip().lower()
    page = f"https://www.{server}.org/content/{quote(base_doi, safe='/.')}v{version}"
    pdf = page + ".full.pdf"
    category = " ".join(row["category"].split())
    title = " ".join(row["title"].split())
    authors = " ".join(row["authors"].split())
    published = row.get("published")
    journal_key = None
    if isinstance(published, str) and published.strip():
        try:
            journal_key = doi_key(published.strip())
        except ValueError:
            journal_key = None
        if not isinstance(journal_key, str) or not journal_key.startswith("doi:"):
            journal_key = None
    stamp = now.astimezone(dt.timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")
    metadata = {
        "title": title, "authors": authors, "subjects": [f"{server}:{category.lower().replace(' ', '-')}"],
        "version": version, "submitted_at": _day(row["date"]).isoformat(),
        "checked_at": stamp, "code": abstract_code(row.get("abstract")), "hn": None, "bsky": None,
        "openreview": None, "s2": None, "source": server, "page": page, "pdf": pdf,
        "fields": paper_fields([f"{server}:{category}"]), "venue": None,
    }
    snippet = abstract_snippet(row.get("abstract"))
    if snippet is not None:
        metadata["abstract"] = snippet
    return metadata, [(key, journal_key)] if journal_key else []


def fetch_rxiv(get, server, now, *, today_only=False):
    """Fetch one or two full UTC dates. Incomplete pagination raises."""
    if server not in SERVERS:
        raise ValueError("unknown rxiv server")
    today = _now_day(now)
    start = today if today_only else today - dt.timedelta(days=1)
    end = today
    doi_key, paper_fields, abstract_snippet = _helpers()
    rows, fingerprints, cursor, total = [], set(), 0, None
    for _ in range(PAGE_LIMIT):
        url = f"{API}/details/{server}/{start.isoformat()}/{end.isoformat()}/{cursor}"
        page_total, page_rows = _page(_request_json(get, url), server, cursor, total)
        total = page_total
        fingerprint = tuple((row.get("doi"), row.get("version"), row.get("date"), row.get("type"))
                            if isinstance(row, dict) else repr(row) for row in page_rows)
        if fingerprint in fingerprints:
            raise ValueError("repeated rxiv page")
        fingerprints.add(fingerprint)
        rows.extend(page_rows)
        cursor += len(page_rows)
        if cursor == total:
            break
    else:
        raise ValueError("rxiv page limit reached before completion")
    if cursor != total:
        raise ValueError("incomplete rxiv pagination")

    latest, first_dates = {}, {}
    for row in rows:
        key, version, date, clean = _clean_record(row, server, doi_key)
        if date < start or date > end:
            raise ValueError("rxiv record date outside requested range")
        old = latest.get(key)
        if old is None or version > old[0]:
            latest[key] = (version, clean)
        if version == 1:
            first_dates[key] = min(date, first_dates.get(key, date))
    papers, evidence = {}, []
    for key, (version, row) in latest.items():
        papers[key], links = _metadata(row, server, key, version, now, doi_key, paper_fields, abstract_snippet)
        if key in first_dates:
            papers[key]["submitted_at"] = first_dates[key].isoformat()
        evidence.extend(links)
    newest = max(first_dates.values()).isoformat() if first_dates else None
    edition = {"status": "ok" if first_dates else "quiet", "date": newest,
               "items": {key: "new" for key in first_dates},
               "dates": {key: value.isoformat() for key, value in first_dates.items()}}
    return edition, papers, evidence


def lookup_rxiv(get, server, key, now):
    """Resolve one preprint by known server and canonical DOI key."""
    if server not in SERVERS:
        raise ValueError("unknown rxiv server")
    if not isinstance(now, dt.datetime) or now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    doi_key, paper_fields, abstract_snippet = _helpers()
    canonical = doi_key(key)
    if not isinstance(canonical, str) or not canonical.startswith("doi:"):
        raise ValueError("invalid DOI key")
    raw_doi = canonical[len("doi:"):]
    url = f"{API}/details/{server}/{quote(raw_doi, safe='/.')}/na"
    payload = _request_json(get, url)
    if not isinstance(payload, dict) or not isinstance(payload.get("collection"), list):
        raise ValueError("malformed rxiv detail response")
    matches = [_clean_record(row, server, doi_key) for row in payload["collection"]]
    matches = [match for match in matches if match[0] == canonical]
    if not matches:
        return None, []
    version, row = max(((version, row) for _key, version, _date, row in matches), key=lambda item: item[0])
    metadata, evidence = _metadata(row, server, canonical, version, now, doi_key, paper_fields, abstract_snippet)
    first_dates = [date for _key, record_version, date, _row in matches if record_version == 1]
    if first_dates:
        metadata["submitted_at"] = min(first_dates).isoformat()
    return metadata, evidence
