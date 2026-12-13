"""Optional, isolated Europe PMC daily preprint pilot (not used by production)."""
from __future__ import annotations

import json
import urllib.parse
from datetime import date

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
