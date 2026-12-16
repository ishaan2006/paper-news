"""Optional, isolated Europe PMC daily preprint pilot (not used by production)."""
from __future__ import annotations

import json
import logging
import re
import urllib.parse
from datetime import date, datetime, timedelta, timezone

LOG = logging.getLogger(__name__)
API = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
SERVERS = frozenset({"preprints.org", "research square"})
PAGE_SIZE = 25
PAGE_LIMIT = 20


def _json(body):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("duplicate Europe PMC JSON key")
            result[key] = value
        return result

    try:
        return json.loads(body.decode("utf-8", "strict"), object_pairs_hook=pairs,
                          parse_constant=lambda value: (_ for _ in ()).throw(ValueError("invalid JSON number")))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("invalid Europe PMC JSON") from exc


def _page(get, day, cursor):
    params = {"query": f"SRC:PPR AND FIRST_PDATE:{day}", "format": "json",
              "resultType": "core", "pageSize": str(PAGE_SIZE), "cursorMark": cursor}
    url = API + "?" + urllib.parse.urlencode(params)
    status, _headers, body = get(url)
    if status != 200:
        raise OSError(f"Europe PMC returned HTTP {status}")
    page = _json(body)
    if (not isinstance(page, dict) or not isinstance(page.get("hitCount"), int)
            or isinstance(page["hitCount"], bool) or page["hitCount"] < 0):
        raise ValueError("invalid Europe PMC hit count")
    rows = page.get("resultList", {}).get("result") if isinstance(page.get("resultList"), dict) else None
    if not isinstance(rows, list) or len(rows) > PAGE_SIZE or page["hitCount"] < len(rows):
        raise ValueError("invalid Europe PMC results page")
    next_cursor = page.get("nextCursorMark")
    if ((next_cursor is not None and
         (not isinstance(next_cursor, str) or not next_cursor or len(next_cursor) > 1024)) or
            (next_cursor is None and rows)):
        raise ValueError("invalid Europe PMC next cursor")
    return page["hitCount"], rows, next_cursor


def fetch_day(get, day, previous=None):
    """Read a complete day for the allowlist, carrying a prior complete day on failure.

    A repeated cursor/page or request/validation error never replaces a complete prior day.
    """
    try:
        if not isinstance(day, str) or date.fromisoformat(day).isoformat() != day:
            raise ValueError
    except ValueError as exc:
        raise ValueError("day must be YYYY-MM-DD") from exc
    cursor, visited, page_fingerprints, records = "*", set(), set(), []
    total, consumed = None, 0
    try:
        for _ in range(PAGE_LIMIT):
            if cursor in visited:
                raise ValueError("repeated Europe PMC cursor")
            visited.add(cursor)
            page_total, rows, next_cursor = _page(get, day, cursor)
            if total is not None and page_total != total:
                raise ValueError("Europe PMC hit count changed during traversal")
            total = page_total
            consumed += len(rows)
            fingerprint = tuple(row.get("id") if isinstance(row, dict) else None for row in rows)
            if fingerprint in page_fingerprints:
                raise ValueError("repeated Europe PMC result page")
            page_fingerprints.add(fingerprint)
            for row in rows:
                if not isinstance(row, dict) or row.get("source") != "PPR":
                    raise ValueError("invalid Europe PMC preprint row")
                details = row.get("bookOrReportDetails")
                server = details.get("publisher") if isinstance(details, dict) else None
                if isinstance(server, str) and server.strip().casefold() in SERVERS:
                    records.append({key: row.get(key) for key in
                                    ("id", "doi", "firstPublicationDate", "firstIndexDate")}
                                   | {"server": server.strip()})
            if next_cursor is None:
                if consumed < total:
                    raise ValueError("Europe PMC ended before hit count")
                break
            if next_cursor == cursor:
                if consumed < total:
                    raise ValueError("Europe PMC cursor ended before hit count")
                break
            cursor = next_cursor
        else:
            raise ValueError("Europe PMC page limit reached")
        return {"date": day, "complete": True, "hit_count": total or 0, "papers": records}
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        if isinstance(previous, dict) and previous.get("date") == day and previous.get("complete") is True:
            return previous
        return {"date": day, "complete": False, "hit_count": None, "papers": [],
                "error": f"{type(exc).__name__}: {exc}"[:200]}


def coverage(day):
    """Report allowlist coverage, DOI coverage, duplicate DOI rate and indexing lag."""
    if not isinstance(day, dict) or day.get("complete") is not True:
        raise ValueError("coverage requires a complete day")
    papers = day.get("papers")
    total = day.get("hit_count")
    if (not isinstance(papers, list) or
            not isinstance(total, int) or isinstance(total, bool) or total < 0 or
            any(not isinstance(row, dict) for row in papers)):
        raise ValueError("invalid complete-day papers")
    allowlisted = len(papers)
    dois = [row.get("doi", "").strip().lower() for row in papers
            if isinstance(row.get("doi"), str) and row["doi"].strip()]
    unique_dois = set(dois)
    lags = []
    for row in papers:
        try:
            lags.append((date.fromisoformat(row["firstIndexDate"]) -
                         date.fromisoformat(row["firstPublicationDate"])).days)
        except (KeyError, TypeError, ValueError):
            continue
    return {"hit_count": total, "allowlisted": allowlisted,
            "allowlist_coverage": allowlisted / total if total else None,
            "doi_coverage": len(dois) / allowlisted if allowlisted else None,
            "unique_dois": len(unique_dois),
            "duplicate_doi_rate": (len(dois) - len(unique_dois)) / len(dois) if dois else None,
            "lag_days": sorted(lags)}


def _safe_https(url):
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


def _epmc_authors(row):
    author_list = row.get("authorList")
    authors = author_list.get("author") if isinstance(author_list, dict) else None
    names = []
    if isinstance(authors, list):
        for author in authors:
            if not isinstance(author, dict):
                continue
            full = author.get("fullName") or author.get("collectiveName")
            if isinstance(full, str) and full.strip():
                names.append(" ".join(full.split()))
                continue
            first = author.get("firstName") or ""
            last = author.get("lastName") or ""
            combined = " ".join(" ".join(str(x).split()) for x in (first, last)).strip()
            if combined:
                names.append(combined)
    if names:
        return ", ".join(names)
    raw = row.get("authorString")
    if isinstance(raw, str) and raw.strip():
        return " ".join(raw.split()).rstrip(".")
    return ""


def _epmc_urls(row, key):
    ft_list = row.get("fullTextUrlList")
    entries = ft_list.get("fullTextUrl") if isinstance(ft_list, dict) else None
    page, pdf = None, None
    if isinstance(entries, list):
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            url = _safe_https(entry.get("url"))
            if not url:
                continue
            style = str(entry.get("documentStyle") or "").strip().lower()
            if style == "pdf" and pdf is None:
                pdf = url
            elif style in ("html", "abs") and page is None:
                page = url
    if page is None:
        pid = row.get("id")
        if isinstance(pid, str) and re.fullmatch(r"PPR[0-9]+", pid.strip()):
            page = f"https://europepmc.org/article/PPR/{pid.strip()}"
        else:
            page = "https://doi.org/" + urllib.parse.quote(key[4:], safe="/():;._-')")
    return page, pdf


def _epmc_subjects(row):
    subjects = set()
    kw_list = row.get("keywordList")
    keywords = kw_list.get("keyword") if isinstance(kw_list, dict) else None
    if isinstance(keywords, list):
        for kw in keywords:
            if isinstance(kw, str):
                cleaned = " ".join(kw.split())
                if cleaned:
                    subjects.add("europepmc:" + cleaned)
    mesh_list = row.get("meshHeadingList")
    headings = mesh_list.get("meshHeading") if isinstance(mesh_list, dict) else None
    if isinstance(headings, list):
        for heading in headings:
            if isinstance(heading, dict) and isinstance(heading.get("descriptorName"), str):
                cleaned = " ".join(heading["descriptorName"].split())
                if cleaned:
                    subjects.add("europepmc:" + cleaned)
    for field in ("subject", "subjects"):
        extra = row.get(field)
        if isinstance(extra, str):
            extra = [extra]
        if isinstance(extra, list):
            for item in extra:
                if isinstance(item, str):
                    cleaned = " ".join(item.split())
                    if cleaned:
                        subjects.add("europepmc:" + cleaned)
    return sorted(subjects)


def fetch_epmc_feed(get, day_str, now, *, max_pages=5, max_items=150, lookback_days=2):
    """Fetch Europe PMC Research Square & Preprints.org preprints for day_str."""
    from scripts.paper_ids import abstract_snippet, doi_key, paper_fields
    from scripts.sources import abstract_code
    try:
        if not isinstance(day_str, str) or date.fromisoformat(day_str).isoformat() != day_str:
            raise ValueError
        parsed_day = date.fromisoformat(day_str)
    except ValueError as exc:
        raise ValueError("day must be YYYY-MM-DD") from exc
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    if max_pages < 1 or max_items < 1:
        raise ValueError("max_pages and max_items must be positive")
    if isinstance(lookback_days, bool) or not isinstance(lookback_days, int) or lookback_days < 0:
        raise ValueError("lookback_days must be a non-negative integer")

    today = now.astimezone(timezone.utc).date()
    stamp = now.astimezone(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")
    if lookback_days > 0:
        start_day = (parsed_day - timedelta(days=lookback_days)).isoformat()
        date_filter = f"FIRST_PDATE:[{start_day} TO {day_str}]"
    else:
        date_filter = f"FIRST_PDATE:{day_str}"
    query = (f'SRC:PPR AND {date_filter} '
             'AND (PUBLISHER:"Research Square" OR PUBLISHER:"Preprints.org")')
    cursor, visited, page_fingerprints = "*", set(), set()
    total, consumed, complete, capped = None, 0, False, False
    items, dates, metadata = {}, {}, {}

    try:
        for _ in range(max_pages):
            if cursor in visited:
                raise ValueError("repeated Europe PMC cursor")
            visited.add(cursor)
            params = {
                "query": query,
                "format": "json",
                "resultType": "core",
                "pageSize": "100",
                "cursorMark": cursor,
            }
            url = API + "?" + urllib.parse.urlencode(params)
            status, _headers, body = get(url)
            if status != 200:
                raise OSError(f"Europe PMC returned HTTP {status}")
            page = _json(body)
            page_total = page.get("hitCount") if isinstance(page, dict) else None
            if not isinstance(page_total, int) or isinstance(page_total, bool) or page_total < 0:
                raise ValueError("invalid Europe PMC hit count")
            if total is not None and page_total != total:
                raise ValueError("Europe PMC hit count changed during traversal")
            total = page_total
            rows = page.get("resultList", {}).get("result") if isinstance(page.get("resultList"), dict) else None
            if not isinstance(rows, list) or len(rows) > 100:
                raise ValueError("invalid Europe PMC results page")
            next_cursor = page.get("nextCursorMark")
            if next_cursor is not None and (not isinstance(next_cursor, str) or not next_cursor or len(next_cursor) > 1024):
                raise ValueError("invalid Europe PMC next cursor")
            if rows:
                fingerprint = tuple(row.get("id") if isinstance(row, dict) else None for row in rows)
                if fingerprint in page_fingerprints:
                    raise ValueError("repeated Europe PMC result page")
                page_fingerprints.add(fingerprint)
            for row in rows:
                consumed += 1
                if not isinstance(row, dict) or row.get("source") != "PPR":
                    continue
                details = row.get("bookOrReportDetails")
                publisher = details.get("publisher") if isinstance(details, dict) else None
                if not isinstance(publisher, str) or publisher.strip().casefold() not in SERVERS:
                    continue
                key = doi_key(row.get("doi"))
                if not key or not key.startswith("doi:") or key in metadata:
                    continue
                title_raw = row.get("title")
                title = " ".join(title_raw.split()) if isinstance(title_raw, str) else ""
                if not title or len(title) > 1000:
                    continue
                raw_pub = row.get("firstPublicationDate")
                if isinstance(raw_pub, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw_pub):
                    try:
                        pub_day = date.fromisoformat(raw_pub)
                    except ValueError:
                        continue
                elif raw_pub is None:
                    pub_day = parsed_day
                else:
                    continue
                if len(metadata) >= max_items:
                    capped = True
                    break
                venue = " ".join(publisher.split())[:200]
                page_url, pdf_url = _epmc_urls(row, key)
                subjects = _epmc_subjects(row)
                day_iso = pub_day.isoformat()
                submitted_at = f"{day_iso}T00:00:00Z" if pub_day <= today else None
                items[key] = "new"
                dates[key] = day_iso
                meta = {
                    "title": title,
                    "authors": _epmc_authors(row),
                    "subjects": subjects,
                    "version": None,
                    "submitted_at": submitted_at,
                    "checked_at": stamp,
                    "code": abstract_code(row.get("abstractText")),
                    "source": "europepmc",
                    "page": page_url,
                    "pdf": pdf_url,
                    "fields": paper_fields(subjects),
                    "venue": venue,
                    "retracted": False,
                }
                snippet = abstract_snippet(row.get("abstractText"))
                if snippet is not None:
                    meta["abstract"] = snippet
                metadata[key] = meta
                if len(metadata) >= max_items and consumed < total:
                    capped = True
                    break
            if capped:
                # A bounded daily slice is a usable, complete feed as long as it has items.
                complete = bool(items)
                break
            if not rows or next_cursor is None or next_cursor == cursor:
                complete = consumed >= (total or 0)
                break
            cursor = next_cursor
        else:
            complete = False
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        LOG.warning("Europe PMC feed failed day=%s error=%s", day_str, exc)
        complete = False

    return complete, items, dates, metadata
