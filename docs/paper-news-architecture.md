# Paper News · implementation specification

**Version 1 · 12 December 2026 · AI and computer science**

Build a fast public front page for people asking **“Which papers started getting attention while I was away?”** Each ranked entry must show the net change a reader can verify, the actual observation interval and a link to the paper. Preserve the compact experience of Repo News. Make new CS papers discoverable even if nobody has voted for them.

## 0. Instructions to the implementing agent

Work in a fresh project named `paper-news`. This document defines the product and implementation. Sections 1–7 are the production contract. Sections 8–11 describe how to evaluate, test and release it. The [research notes](paper-news/research.md) explain the evidence and limitations. The companion files below define the offline contract and the release workflow. Keep the entire `docs` directory together. All examples use invented data unless explicitly attributed.

**Deliver a working local site, reproducible updater, offline tests, historical evaluation, CI and release instructions.** Work through the numbered build tickets in section 11. Implement and verify everything possible offline if a provider is unreachable. Record blocked live checks in `docs/validation.md`. Never substitute the example dataset for a public release. Creating a remote, changing repository settings and deploying require the owner's authorization.

| Read or copy | Purpose |
|---|---|
| [test_contract.py](paper-news/test_contract.py) → `tests/test_contract.py` | Fixed clock, fake HTTP, two builds, exact output and outage assertions. Copy unchanged. |
| [expected.json](paper-news/expected.json) → `tests/expected.json` | Complete example with every required field. Also doubles as the UI preview. |
| [paper-news.yml](paper-news/paper-news.yml) → `.github/workflows/paper-news.yml` | Runs offline tests and performs shadow builds. Publication is disabled by default. |
| [Research and source review](paper-news/research.md) | Datasets, competing products, studies, source implementations and attribution. |

**Decision order.** The v1 schema and invariants below govern all inputs. The fixture fixes the expected result for one particular input. The six-hour default is configurable only by changing one source constant after replay. Source schema drift belongs in the source parser. Do not silently rewrite an expected value to make a failing test pass.

### Navigation

[1. Scope](#1-scope) · [2. Project](#2-project) · [3. Data](#3-data) · [4. Sources](#4-sources) · [5. Ranking](#5-ranking) · [6. Builds](#6-builds) · [7. Interface](#7-interface) · [8. Evaluation](#8-evaluation) · [9. Tests](#9-tests) · [10. Release](#10-release) · [11. Tickets](#11-tickets)

## 1. Scope

| View | Membership | Default order | Reader question |
|---|---|---|---|
| Hot | Papers tracked by HF Daily Papers, with an in-scope arXiv subject and a positive observed change | Most net HF votes gained over about 6 hours | What is moving right now? |
| 24h | Same eligibility, independent endpoints | Most net HF votes gained over about a day | What did I miss overnight? |
| New | Latest nonempty CS and stat.ML announcement editions from arXiv | Date descending, deterministic shuffle within date | What just appeared in my field? |
| Saved | Local bookmarks, including papers no longer in the feed | Last saved first | What do I want to read later? |

Subject filters work in all four views. A paper may belong to several subjects. Use **any** matching `cs.XX` or `stat.ML` subject for eligibility, including secondary listings. Label coverage openly. HF attention is concentrated in AI and ML. Votes measure activity on that platform. No scientific quality, acceptance, citation or peer-review claim follows.

Keep the v1 boundary small. No user registration, public votes, comments service, full-text indexing, PDF hosting, LLM summaries, recommendation engine, trending topic generation, citation ranking or star-based weighting. Code is an optional link. Save is private to the browser profile and origin. The four views, subject filtering, source dates, direct links and a working mobile layout are required.

## 2. Project

### 2.1 Files and ownership

```text
paper-news/
  .github/workflows/paper-news.yml
  .gitignore
  LICENSE
  README.md
  docs/
    paper-news-architecture.md
    paper-news/                    supplied handoff files
    validation.md                  measured results and outstanding live checks
  scripts/
    __init__.py                    empty
    sources.py                     transport, revision discovery, JSON and XML parsers
    ranking.py                     time selection, deltas, ties, New ordering
    update.py                      build orchestration, merging, validation, CLI
    replay.py                      historical evaluation using production ranking functions
  site/
    index.html                     inline CSS and vanilla JS
    data.json                      generated and ignored
  tests/
    test_contract.py               supplied, unchanged
    expected.json                  supplied, unchanged
    test_sources.py
    test_ranking.py
    test_update.py
    test_replay.py
```

Use Python 3.12 standard library, GitHub Actions and GitHub Pages. No npm or pip install in the application build. Ignore `__pycache__/`, `*.pyc`, `.work/`, `site/data.json` and `site/*.tmp`. Use `.work/` for local replay caches, preview and reports. Publish only the contents of `site/`. Keep the original MIT notice for reused Repo News code. External projects inform the design. No external implementation needs to be vendored.

When starting next to Repo News, use a new empty directory outside the served `site/` and outside any existing project if available. If only the old workspace is writable, use a new `paper-news/` subdirectory and leave all old project files intact. Never replace an existing directory. If using the ZIP, extract it in a fresh directory, then use its `paper-news/` directory as the new root. Otherwise copy this plan and its companion folder under `docs/` and the MIT license at the root. Run all commands below from that new root.

| Repo News code to consult if present | Adaptation |
|---|---|
| `scripts/update.py`, `iso`, `parse`, `http`, `load_prev` | Keep UTC helpers and injectable HTTP. Replace the GitHub quota logic, concurrency and silent previous-data failure with sections 4 and 6. |
| `site/index.html`, `readHash`, `writeHash`, `render`, `store` | Keep the dense list and hash-based navigation. Use DOM text nodes, native buttons and view-specific rows. Remove the click-to-reveal workflow button. |
| `tests/test_update.py` | Retain fake HTTP and two consecutive invocations. Inject clock and transport explicitly. |
| `.github/workflows` | Replace the old workflows in the new project with the supplied single workflow. Omit Claude, tokens, star history and manual long windows. |

### 2.2 Runtime

```mermaid
flowchart TD
    A["Hourly build · previous validated data"] --> B["Resolve HF revisions at T, previous, Hot and 24h"]
    B --> C["Compute signed differences by ID"]
    A --> D["Read CS and stat.ML RSS independently"]
    C --> E["Resolve movers using RSS, cache, then Atom"]
    D --> E
    E --> F["Apply subjects and sort each list"]
    D --> G["Merge latest New editions"]
    F --> H["Join optional code links and prune metadata"]
    G --> H
    H --> I{"Contract valid?"}
    I -->|yes| J["Replace local data.json and deploy site together"]
    I -->|no| K["Fail job and retain previous deployment"]
    J --> L["Browser · filter, paginate and save locally"]
```

No process stays running. No writes to the default branch. The prior public JSON is the cache and the last good display state. The archive provides the counter history. Browser storage holds only user saves. The browser fetches one same-origin JSON document at startup and on refresh. It contacts external providers only when readers follow links.

### 2.3 Required entry points

```python
# scripts/update.py
build(*, now, previous, get, hot_hours=6) -> dict
validate(doc) -> None
# scripts/sources.py
get(url) -> tuple[int, dict[str, str], bytes]
commits(get, cutoff, oldest) -> list[tuple[datetime, str]]
counters(body) -> dict[str, int]
parse_rss(body, source, now) -> tuple[dict, dict]  # edition and metadata by ID
parse_atom(body, requested_ids, now) -> dict       # metadata by ID
# scripts/ranking.py
select(times, cutoff, hot_hours) -> dict          # T, P, Bhot, Bday, nullable
rank(samples, end, base, interior) -> list[dict]
new_rows(feeds) -> list[dict]
```

Signatures above are interface notation. Use timezone-aware UTC datetimes internally. `samples` maps datetimes to dictionaries of canonical ID → count. `cutoff` is the observation ceiling. `previous` is a validated dict or None. `get` takes **one URL string**, wraps all retries and returns lower-case header names. Inject `fake_get` directly in tests. No clock reads, network calls outside `get`, disk writes, sleeps, environment reads or input mutation inside the ranking functions. `build` can log to stderr and use `get`. Importing modules does nothing.

```sh
python3 -m unittest discover -s tests -v
python3 -m scripts.update --probe
python3 -m scripts.update --out site/data.json
python3 -m scripts.update --out site/data.json --prev site/data.json
python3 -m scripts.update --check site/data.json
python3 -m http.server 8000 --bind 127.0.0.1 --directory site
```

After assembling the handoff in the empty new project root, run these commands once. The last command checks only the supplied data. The full suite requires the future implementation.

```sh
mkdir -p .github/workflows tests scripts site .work
cp docs/paper-news/expected.json docs/paper-news/test_contract.py tests/
cp docs/paper-news/paper-news.yml .github/workflows/paper-news.yml
touch scripts/__init__.py
python3 tests/test_contract.py Contract.test_fixture
```

Use argparse with one of `--probe`, `--check FILE` or `--out FILE` required. `--prev PATH_OR_HTTPS_URL` is valid only with `--out`. Capture UTC `now` once at run start, truncate to seconds. Exit 0 for a validated complete or explicitly degraded artifact, 1 for unusable data or failed checks, 2 for CLI misuse. `--check` is offline. `--probe` never publishes. See section 8.

## 3. Data

The [complete JSON example](paper-news/expected.json) is the machine-readable contract. Key order and whitespace are immaterial. All listed keys must exist, including nullable fields. Use JSON strings for IDs, never decimal numbers. Do not store an HTML fragment, an arbitrary external URL or a computed score in the title.

### 3.1 Document and paper records

| Field | Type and invariant |
|---|---|
| `schema` | Integer 1. Reject unknown major versions. |
| `generated_at` | Build start UTC, `YYYY-MM-DDTHH:MM:SSZ`. Distinct from every source date. |
| `source` | Literal `archive`. Section 8 defines the separate contingency if archive access fails. |
| `hot_hours` | Integer 6 or 12. Value 24 hides the duplicate Hot tab and aliases Hot to 24h. |
| `code_checked_at` | UTC time of last successful optional code lookup or null. |
| `papers` | Object keyed by canonical ID. Keys equal the union of IDs in all published rows. |
| `views` | Exactly `hot`, `24h` and `new`. Saved never enters the public artifact. |
| `papers[id].title` | Nonempty plain text, collapsed whitespace. |
| `authors` | Plain display string. Atom author names joined by comma and space. Keep RSS creator text as a unit since it can contain affiliations and commas. Empty string allowed. |
| `subjects` | Sorted unique array of eligible subject strings. Require at least one. Retain all matching classifications. |
| `version` | Positive integer or null if absent. |
| `submitted_at` | UTC Atom published time or null. Never derive it from the listing date or ID. |
| `checked_at` | UTC time of successful arXiv metadata lookup. Cache use alone cannot advance it. |
| `code` | Canonical HTTPS GitHub repository link or null. |

### 3.2 Ranked view

Both views have `{status, as_of, baseline, missing, rows}`. `as_of` and `baseline` are the actual UTC endpoints selected for that view. `missing` counts positive candidates whose subject or metadata could not be resolved. Exclude confirmed out-of-scope papers from this count.

- `ok` means valid endpoints and all candidates resolved. Zero movers is valid.
- `partial` means at least one candidate was resolved and at least one is missing. Display the count.
- `carried` means reuse the prior view’s endpoints, missing count and exact ordered rows after a failure. Repeated failures never advance timestamps.
- `unavailable` means no usable comparison and no compatible previous view. Both endpoints are null, missing is zero and rows is empty.
- Each row is `{id, from, before, total}`. Both counts are integers from 0 through 9,007,199,254,740,991. Booleans are invalid. Require `baseline ≤ from < as_of` and `total > before`. A later `from` indicates partial observation. Store counts on rows because Hot and 24h may refer to different end readings after a failure.

### 3.3 New view

`views.new.feeds` contains exactly `cs` and `stat.ML`. Each value is `{status, date, checked_at, items}`. `items` maps ID → `new` or `cross`. Persist both source memberships, even when they overlap. This lets one edition advance independently from the other.

| Status | Date and contents |
|---|---|
| `ok` | Accepted nonempty edition. Store its Eastern date as `YYYY-MM-DD`, its items and the current check time. |
| `quiet` | Valid feed with no new or cross entries. Keep last nonempty date/items, advance checked_at. On first quiet result use null date and empty items. |
| `carried` | Failed fetch, malformed feed or regressed edition. Keep prior good date, check time and items. |
| `unavailable` | No successful check. Null date and check time, empty items. |

`views.new.rows` is a sorted deduplicated array of `{id, date, kind}`. Recompute it from both membership maps every run. Never apply a vote predicate to New.

### 3.4 Identity rules

1. Remove one recognized wrapper from the start of an ID, either `oai:arXiv.org:`, `arXiv:`, or an arxiv.org HTTP(S) abstract URL with path `/abs/<id>`. For a URL require a recognized host and reject credentials, port, query, fragment and extra segments.
2. Accept modern IDs with full match `([0-9]{2}(?:0[1-9]|1[0-2])[.][0-9]{4,5})(?:v([1-9][0-9]*))?`. The first capture is the key. Parse the second as an integer if present. Keep leading zeroes in the key. Restrict v1 to modern IDs. Log and ignore legacy slash IDs, which cannot be current first submissions.
3. Only allow classification tokens matching `cs[.][A-Z]{2}` or `stat[.]ML` in full. Code and case must match across HTML, Python and fixture. Use ASCII lexicographic ordering.
4. Collapse whitespace with `" ".join(value.split())`. Decode XML entities once via ElementTree. No additional HTML decoding. Never match on title, author, DOI or GitHub repository. Duplicate normalized counters with conflicting totals invalidate the snapshot.

## 4. Sources

### 4.1 Request contract

All requests are GET. `{sha}` is a full 40-character lowercase hexadecimal commit ID. Build query strings with `urllib.parse.urlencode`. The following addresses are literal templates.

| Role | Request | Frequency and failure boundary |
|---|---|---|
| History | `https://huggingface.co/api/datasets/hysts-bot-data/daily-papers-stats/commits/main` | Each run. Failure affects rankings only. |
| Counter snapshot | `https://huggingface.co/datasets/hysts-bot-data/daily-papers-stats/resolve/{sha}/data.json` | Once per distinct selected SHA per run. |
| New CS | `https://rss.arxiv.org/rss/cs` | Per edition, independently cached. |
| New ML | `https://rss.arxiv.org/rss/stat.ML` | Same policy, separate state. |
| Metadata | `https://export.arxiv.org/api/query?id_list={comma_separated_ids}&max_results={batch_size}` | Only for positive movers without usable metadata. |
| Code | `https://huggingface.co/datasets/hysts-bot-data/daily-papers/resolve/main/data.json` | At most once per UTC calendar day after a success. Optional. |
| Direct comparison | `https://huggingface.co/api/daily_papers?date=YYYY-MM-DD&p=0&limit=50` | Probe and contingency only. The date selects listings. |

Use urllib with the default TLS verification, `User-Agent: PaperNews/1.0`, `Accept-Encoding: identity` and a 30-second timeout. Read at most limit + 1 bytes then reject overflow. Limits are 4 MiB for commit pages, 16 MiB for counters and prior JSON, 32 MiB for XML or direct API responses and 128 MiB for the optional code table. Require HTTPS for outgoing redirects, at most five hops. Let Hub file downloads follow HTTPS CDN redirects. Never forward credentials. Avoid logging signed CDN query strings or response bodies. Use strict UTF-8 for JSON. Reject malformed JSON, duplicate object keys, NaN and Infinity. For XML reject DTD and ENTITY declarations and use ElementTree on UTF-8 input.

Use one transport instance. Serialize **all** arXiv requests, including retries and redirects, and enforce ≥3 seconds between request starts across both hosts using a monotonic clock. Respect [arXiv terms](https://info.arxiv.org/help/api/tou.html). Use descriptive metadata only. Link people back to arXiv for the paper.

Retry timeout, connection errors, 408, 429, 500, 502, 503 and 504 up to two additional attempts. Wait 2 then 8 seconds unless a longer valid Retry-After delay or [Hub reset interval](https://huggingface.co/docs/hub/en/rate-limits) applies. If told to wait over 120 seconds, abandon that source this run. Other 4xx fail immediately. Apply the arXiv spacing even after a failed network attempt. After exhaustion return the final status or 0 for transport failure. Treat any final non-200 as a source failure except the first missing prior artifact in section 6.

Hourly ceilings including retries are 30 Hub requests, 45 arXiv requests and 20 minutes total. Reserve time for validation and writing. Fetch RSS before Atom, and optional code last. On budget exhaustion treat pending inputs as unavailable. Never return a partial HTTP body as success. These are local engineering budgets. They may be tightened after measuring the first builds.

### 4.2 Counter history

The [archive card](https://huggingface.co/datasets/hysts-bot-data/daily-papers-stats) describes a current counter table with earlier states in its commit history. Use the [Hub client’s commit fields](https://github.com/huggingface/huggingface_hub/blob/main/src/huggingface_hub/hf_api.py) and [next-link pagination](https://github.com/huggingface/huggingface_hub/blob/main/src/huggingface_hub/utils/_pagination.py).

1. Parse an array of `{id,date,title,...}`. Normalize ISO timestamps with timezone to UTC, second precision. Skip commits newer than the build cutoff. Keep titles containing `data.json` as a file token. Reject entries lacking a valid date or SHA. Log skipped titles. If the uploader changes its title format, the probe must fail visibly rather than treating repository housekeeping commits as measurements.
2. Follow the response `link` header’s `rel="next"` target, resolving relative URLs against the current page. Require same scheme, exact hostname and exact commits path. Reject cycles. Stop after passing the requested oldest time, no next link or 5 pages in live builds. For live builds request back to `now − 30h`. Sort by timestamp descending. Deduplicate SHA and retain the first API occurrence for a tied second. Do not use page offsets or fetch all historical commits every hour.
3. Select the times in section 5 before downloading. Fetch at most four unique pinned snapshots. Require a nonempty JSON array of objects with `arxiv_id` and `upvotes`. Ignore comments and extra fields. Validate counts using section 3. A missing field, invalid current ID or conflicting duplicate invalidates the file. Ignore repeated identical rows. Count skipped legacy IDs. Require at least one usable entry.
4. Detect truncation per comparison. If fewer than 90% of baseline IDs are present at T, invalidate that comparison. For the optional previous observation compare its keys to T the same way and discard it if the check fails. Log the fractions. Never fill absent counters with zero. A fall in actual counters is valid.
5. Failed latest snapshot affects both windows. Failed Hot or daily baseline affects only views requiring that baseline. A failed P removes a possible short comparison. Do not substitute a random adjacent commit after download or parse failure. The next hourly run will try again. Record all chosen SHAs and actual UTC times in logs.

The raw archive download is an outstanding live check. If the actual encoding differs, capture one small sanitized example, add a parser test and normalize it to the same ID → count mapping. Do not change the scoring contract to fit an unknown response.

### 4.3 arXiv feeds

Follow the [RSS format](https://info.arxiv.org/help/rss_specifications.html) and [arXiv feed implementation](https://github.com/arXiv/arxiv-feed/tree/develop/feed/serializers). Use `ZoneInfo("America/New_York")` for edition dates, including daylight saving. Use `email.utils.parsedate_to_datetime` for RSS dates.

- Fetch on cold start. For each source reuse a previous `ok` edition when its date equals today in New York. After a successful quiet or still-old response, retry when the Eastern date changes or six hours pass since its last check. Retry a failed source next run. A reused edition retains its checked_at.
- Require RSS with a channel and valid channel pubDate. Read channel/item elements, title, guid, link, repeated category elements and creator. Namespace bindings are `arxiv = http://arxiv.org/schemas/atom` and `dc = http://purl.org/dc/elements/1.1/`. Use GUID as primary ID and link as fallback. If both exist they must have the same canonical ID. Use the announced day from channel pubDate. Check item pubDate against it when present.
- Read `arxiv:announce_type`. Accept `new` and `cross` as New membership. `replace`, `replace-cross` and `absonly` can refresh metadata for an already referenced paper, never create New membership. No inference from a title. Reject unknown types, invalid ID, empty title, missing in-scope classification on a new/cross item or contradictory dates. Handle a legacy ID by skipping only that item.
- At 2,000 or more raw items flag possible truncation and retain the previous edition pending investigation. This conservative alert is based on the [multi-category feed limit](https://info.arxiv.org/help/rss.html). A future date or date earlier than the previous nonempty edition also fails that feed. An empty valid edition is quiet. Do not use the runner date as a synthetic edition.
- Merge current RSS metadata by canonical ID. For matching versions union eligible subjects, prefer the CS title and creator on conflicts, then fill any missing creator from ML. Keep the higher numeric version if versions differ. On a duplicate within the same source, `new` wins over `cross`. Keep each source’s full membership even for duplicates across sources.

### 4.4 Metadata resolution and code

Form the union of positive candidate IDs before filtering by subject. Do not look up every paper in the counter table. For each ID, use fresh RSS metadata first, then previous metadata with `now − checked_at < 7 days`. Resolve remaining sorted IDs in batches of 50 with the [Atom API](https://info.arxiv.org/help/api/user-manual.html). If a metadata request would exceed 1,800 URL characters, split the batch in half until it fits. Restrict this step to 25 logical batches per build. Process candidates by ascending best rank in either list, then ID, before applying that ceiling. Sort the IDs within each request. With the supplied fixture the only Atom batch must contain 2612.00002, 2612.00003 and 2612.00008. Both RSS feeds already resolve 2612.00001.

- Parse namespace `http://www.w3.org/2005/Atom`. Read entry/id, title, author/name in order, category/@term and published. Ignore updated for first submission. Parse responses by ID even when returned in reverse order. Reject an error entry, malformed root or unexpected ID. A well-formed response omitting requested IDs leaves just those IDs unresolved. Preserve the distinction between an entry with valid subjects wholly outside scope and one with no classification.
- A valid non-CS entry is resolved and excluded. A missing entry, invalid required metadata, a failed batch or an exhausted budget is unresolved. With an expired cached record, preserve it for prior rows or current New membership. Do not let expired metadata qualify a new mover after lookup failure.
- For published records retain the most recent known version, with null below any known version. Never clear a previously verified first submission when refreshing from RSS. Fresh metadata replaces old subjects except when updating from a lower version, which cannot replace richer newer metadata. Preserve the previous check time for a record reused without a successful refresh. Keep existing records available until after carryover decisions. If a metadata update would remove eligibility from an item still required by a carried view, preserve its prior record until that view can refresh.
- Fetch code if never checked or the previous successful UTC date differs from today. Require a nonempty array of `{arxiv_id,github,...}`. Match canonical IDs to published papers only. Use `github`, skip missing and conflicting links. Full-match the canonicalized URL against `https://github[.]com/[A-Za-z0-9-]+/[A-Za-z0-9_.-]+` after removing a single trailing slash. Reject `.` and `..` path components, userinfo, ports, query strings, fragments, encoded separators and host lookalikes. Repeat validation in JavaScript.
- On a valid lookup replace links with the validated map, using null for absent IDs. Advance code_checked_at. On failure reuse validated prior links for surviving IDs, leave the timestamp unchanged and use null for newcomers. A newly appearing paper may wait until the next UTC day for code. Never fail a view because of this optional lookup.

## 5. Ranking

### 5.1 Pick observation times

Let `T` be the most recent accepted revision at or before the cutoff. A live T older than three hours is unusable for a new comparison. `P` is the newest strictly earlier observation no more than two hours before T. References are revision times, an approximation to collection times. They do not reveal individual vote timestamps.

For each target H in `{hot_hours, 24}`, take the earlier-than-T revision minimizing `(abs((T − t) − H hours), t)`. Accept at most 3,600 seconds absolute error inclusive. The earlier timestamp wins equal distance. Choose relative to T even if the workflow ran late. Missing target baseline means comparison unavailable, even if P exists.

### 5.2 Compute movement

The following is executable reference logic for normalized, validated inputs. Keep this function shared by live builds and replay. `interior` contains P and any valid selected shorter baseline strictly inside the comparison. Pass only the observations selected for that experiment, never the entire replay history.

```python
def rank(samples, end, base, interior):
    times = [base] + sorted({t for t in interior if t is not None and base < t < end})
    rows = []
    for key, total in samples[end].items():
        start = next((t for t in times if key in samples[t]), None)
        if start is None:
            continue
        before = samples[start][key]
        if total > before:
            rows.append({"id": key, "from": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                         "before": before, "total": total})
    return sorted(rows, key=lambda r: (r["before"] - r["total"], r["from"], r["id"]))
```

With common T, earlier start means longer measured span. Remove unresolved and excluded candidates without changing order. No per-hour extrapolation. Never count a first observation as a gain. A series 40 → 55 → 41 gains one vote. A single reading of 500 establishes no change. Display the actual interval even for a full baseline near its tolerance boundary.

| Synthetic ID suffix | 24h | 6h | 1h | T | Hot | 24h result |
|---|---:|---:|---:|---:|---|---|
| 00001 | 20 | 23 | 36 | 41 | +18 | +21 |
| 00002 | 100 | 170 | 171 | 172 | +2 | +72 |
| 00003 | absent | absent | 80 | 87 | +7 in 1h | +7 in 1h |
| 00004 | 40 | 45 | 37 | 39 | excluded | excluded |
| 00007 | absent | absent | absent | 500 | excluded | excluded |
| 00008 | 10 | 40 | 55 | 60 | excluded, math.NT | excluded, math.NT |

For the supplied case, Hot must order **1, 3, 2** and 24h **2, 1, 3**. Total votes do not break ties. The 6h and 24h lists can each include the same short-span observation for a new ID.

### 5.3 New ordering

For each ID in the two feed membership maps choose the most recent date. On the same date prefer `new` over `cross`. Order with the key below. Use SHA-256, never Python’s randomized built-in hash. Same data must give the same order across processes and browsers.

```python
def new_key(row):
    day = row["date"]
    token = (day + "|" + row["id"]).encode("ascii")
    return (-int(day.replace("-", "")), hashlib.sha256(token).digest(), row["id"])
```

Fixture order is **6, 5, 1**. IDs 5 and 6 have no measured HF count. A replacement of 4 never enters New. An item appearing in both feeds once still renders a single row.

## 6. Builds

### 6.1 Pipeline in execution order

1. Parse CLI, capture build time, load previous file before opening output. With no `--prev` use a cold start. An explicit missing local file, invalid previous document or failed remote read other than 404 is a fatal error. On HTTP 404 permit a cold rebuild only if all required outputs validate as newly computed. Append a cache-busting UTC epoch query to the configured previous URL. Never use a URL taken from the previous JSON.
2. Validate previous schema, IDs, timestamps, links and cross-references. Do not accept future generated_at. If window duration changes, refuse to carry the old Hot result into a differently labeled window. A valid old 24h may still be reused.
3. Get both RSS editions independently. Load and validate selected HF snapshots. Compute both provisional ranks. Merge RSS metadata, resolve candidates, and decide each view separately.
4. Build New from the final accepted or retained feeds. Form the exact union of IDs from the final lists. For a carried row prefer its prior metadata when new information is unusable. Merge verified updates for shared IDs. Remove unreferenced papers. Refresh optional code links.
5. Produce the document, validate it and write compact UTF-8 JSON with sorted keys, `allow_nan=False` and one final newline. Use a temporary file next to the destination and `os.replace` only after validation, closing and rereading. Remove abandoned temporary files. On failure leave the prior local file and live deployment intact.
6. Log build time, view statuses, endpoints and SHAs, raw counts, candidates, absent counters, negative deltas, short spans, excluded and missing IDs by count, source calls and retry counts, feed dates, cache hits, output bytes, gzip bytes and elapsed seconds. Log a one-line summary even after expected failures. No tokens or raw response bodies in logs.

### 6.2 Isolation and publication decisions

Apply these rules independently to Hot and 24h. Test failures by injecting return codes and malformed documents at the `get` boundary.

| Condition | Required action |
|---|---|
| Missing or stale T, failed commit listing, invalid T | Carry both ranked views. Still process New. |
| Missing or invalid baseline or baseline retention below 90% | Carry just that comparison. |
| Fresh endpoint older than a compatible prior as_of | Carry that view. Never roll back a source clock. |
| Valid comparison with no positive candidates | Publish `ok` with empty rows, missing zero. |
| Every positive candidate unresolved | Carry instead of publishing an apparent empty list. |
| Some resolved, some unresolved | Publish `partial` with surviving rows and missing count. A known out-of-scope ID counts as resolved. |
| Previously working view has no compatible value to carry | Mark unavailable. A prior carried value with real endpoints is compatible if duration and source match. |
| One RSS source fails | Retain that feed only. Rebuild the merged order from the two actual edition dates. |
| Optional code missing | Preserve prior safe links and omit missing links. |
| All required sources fail with no successful current comparison, valid RSS response or still-current cached edition | Exit 1 without a deployment. The live browser must still notice stale dates. |

In default archive mode a first release needs both ranked comparisons with real endpoints and at least one nonempty New edition. For a cold start require a successful check of both feeds, with quiet allowed on one. If both feeds are quiet at first boot, rerun on the next announcement day. Never create fake rows. When a previous deployment exists, a genuinely successful refresh of one component may publish alongside carried components. A carried view preserves its observed time, rows and missing count exactly. A valid empty view is distinct from an unavailable one.

### 6.3 Output assertions

Run these before every write and in `--check`. Reject unknown schema, types, timestamp formats, duplicate IDs within a list, absent or orphan metadata, nonpositive vote gains, invalid links, empty subjects, impossible dates, inconsistent status/null combinations or a noncanonical sort. For each ranked view with endpoints check nominal tolerance and `as_of ≤ generated_at`. Reconstruct New from feed membership maps and compare the entire sequence. Ensure every item key resolves. Validate cache dates against generated_at. Never mutate the previous dictionary during validation or fallback.

Target ≤1 MiB gzip for the public JSON. Warn when exceeded and record measurements in validation.md. Hard limit 16 MiB uncompressed to match prior-artifact reading. Fail cleanly above it. Do not silently remove small subjects or trim the input before ranking. Splitting New into its own lazy artifact would require a deliberate schema change after measuring payloads.

## 7. Interface

### 7.1 Layout and text

Retain the recognizable compact Repo News layout. Use a single document with `lang="en"`, viewport metadata and the title `Paper News · Hot` updated for active view and subject. No remote fonts, analytics, icons, CSS libraries or build stage. This is the desktop reading order with illustrative fictional rows.

```text
 P  Paper News    Hot   24h   New   Saved (2)          HF votes as of 11 Dec 16:10 UTC
    All   AI   Learning   Language   Vision   Systems   [More subjects ▾]
    Ranked by net Hugging Face votes in about 6h. Shorter readings show their span.

 1. Index & Search                                                         [Save]
    Ada Reed, Sam Xu · cs.IR · stat.ML
    +18 HF votes in 6h · 41 total · PDF · Code · Discussion

 2. Newly Tracked                                                          [Saved]
    Cal Liu · cs.DC · First submitted 4 Dec 2026
    +7 HF votes in 1h · 87 total · Shorter history · PDF · Discussion

    More
    About   How ranking works   arXiv   Hugging Face
```

- Body white. Center a warm off-white `#f6f6ef` reading column at 92% width capped at 1,120 px. Use `Verdana, Geneva, sans-serif`, dark `#20201e` titles, `#55554e` secondary text and `#913600` gain text. Orange `#ff6600` header with black text and a bordered P monogram linking home. Underline active links, add `aria-current="page"`, keep a visible focus outline. Use normal text contrast at least 4.5:1.
- Use a semantic header, two labeled nav regions, main, status region, ordered list and footer. Use CSS grid per list item with rank, flexible content and Save. Desktop title 15px/1.4, supporting text 13px/1.5, 12px vertical row spacing. Mobile ≤720px uses full width, 16px titles, wrapping nav, timestamp on its own line, Save below title if necessary and touch controls at least 44px high. Use `min-width:0` and `overflow-wrap:anywhere`. At 320px the document must have no horizontal scroll.
- Display titles in full and preserve mathematical text literally. If creator text exceeds 120 characters, display the first 117 and an ellipsis plus a native Show authors button revealing full text. Never split the RSS line into individual people. Omit an unknown creator or date. Subject tokens are links to that subject on the current view.
- Title → `https://arxiv.org/abs/{id}`. PDF → `https://arxiv.org/pdf/{id}`. Code uses the safe stored URL. Discussion → `https://huggingface.co/papers/{id}` only when present in a ranked list or a saved record with a known discussion. Do not invent discussion links for New-only papers. Use normal same-tab anchors. Avoid links nested inside buttons.
- Hot and 24h use counts from the active view alone. Show `+{total-before} HF votes in {span} · {total} total`. Format integers with English grouping, singular vote at one. Span is elapsed seconds floored to whole minutes, `<1m` below 60 seconds. Use `6h`, `5h 42m` or `43m`. For `from > baseline` append “Shorter history”. A native details element labeled “Vote history” gives the before and total readings with exact UTC times. Never call it votes per hour.
- New displays `Announced 11 Dec 2026` and `Cross-listed` when appropriate, regardless of ranking membership. Saved displays the local save date and paper links. Neither displays a current gain. Use a `time` element with machine-readable datetime. Render RSS dates as calendar dates, avoiding a timezone shift.
- Footer uses native details for About and How ranking works. State “Hot measures changes in Hugging Face votes. It favors papers seen by that community. New includes arXiv computer science and statistical machine learning announcements. Inclusion does not imply peer review.” Explain endpoint subtraction, skipped first readings, partial spans, the current target interval, data delays and local saves. Link to the [archive](https://huggingface.co/datasets/hysts-bot-data/daily-papers-stats), [Daily Papers](https://huggingface.co/papers/trending) and [arXiv](https://arxiv.org/). Do not imply endorsement.

### 7.2 URL state and event rules

```text
#hot                  default, also selected for empty hash
#24h+cs.LG            daily view, Learning
#new+stat.ML          latest statistical ML announcements
#saved+cs.DC          local saves filtered to distributed computing
#new+cs.CL+p2         second page of language papers
```

Parse `location.hash.slice(1)` by splitting on literal plus. Decode each component with try/catch for bad percent escapes. First component must be a known view, else use Hot. Accept at most the first valid subject and one page matching `p[1-9][0-9]{0,5}`. Ignore unknown components. Omit All and page 1 in canonical form. Preserve a valid subject absent from this edition. Normalize with history.replaceState after recovery or page clamping. User navigation updates the hash so Back works. Re-render on hashchange. Never interpolate raw hash text into HTML. If hot_hours is 24, use 24h for an empty or Hot hash and show only 24h, New and Saved.

| Control | Exact action |
|---|---|
| Brand | Reset to default view, All, page 1. |
| View link | Preserve subject, reset page 1. |
| All, AI, Learning, Language, Vision, Systems | Use no subject, cs.AI, cs.LG, cs.CL, cs.CV and cs.DC respectively. Use “Distributed systems” as the accessible label for Systems. |
| More subjects | Native labeled select generated from the union of current subjects, saved subjects and active subject. Sort codes alphabetically. Display exact codes. |
| More / Previous | Filter the full ordered view before slicing 30 rows. Use global filtered ranks starting at 31 on page two. Omit unavailable links. Move focus to the results heading on navigation. |
| Save | Native button with aria-pressed. Toggle the bookmark, update count and status without jumping. In Saved, remove immediately and focus the next button or heading. |
| Browser refresh | Restore view, filter and page from hash, and bookmarks from storage. Clamp to the last available page after removals. |

### 7.3 Saved storage

Key `paper-news:saved:v1`. Store a JSON array of `{id,saved_at,title,authors,subjects,submitted_at,code,discussion}`. Discussion is a boolean. Derive arXiv URLs from ID. Use current UTC ISO save time. Deduplicate by ID keeping the newest. Sort descending saved_at then ascending ID. Prefer current metadata in the UI while available. Keep the saved copy for offline feed turnover. Do not persist scores or the full feed.

Validate storage as untrusted input, just like fetched JSON. Ignore invalid entries individually, handle non-array or parse failure with a visible warning and avoid overwriting corrupted storage automatically. On a blocked or failed write, retain in-memory changes and say “Saved for this tab only. Browser storage is unavailable.” Handle the storage event from other tabs. The Saved route must render bookmarks even when the initial network request fails. Do not send saved IDs to a server.

### 7.4 Loading, errors and freshness

Load `./data.json` relative to the page using `fetch` with `cache: "no-store"` and a 15-second AbortController timeout. Do not use a leading slash on project Pages. Check HTTP status, schema, required types, known view statuses, valid row references, dates, subject strings, IDs and link allowlist before replacing in-memory data. Use `textContent`, `createElement`, safe attributes and event listeners. No source string goes into innerHTML. Never fetch a URL supplied by a paper record automatically.

Refresh every ten minutes while visible and when focus returns after ten minutes. Do not overlap requests. Keep active filters and page. Ignore older generated_at. If new data arrives while the reader is below the first screen, keep the current list stable and show a native “Show updated papers” button. Otherwise replace in place. Recalculate freshness every minute independent of fetch success. Announce status changes politely, without rereading the entire list.

| State | Required reader behavior |
|---|---|
| First load | Show “Loading papers…” while keeping navigation and Saved usable. |
| First fetch invalid or down | “Could not load papers.” Offer Retry and Saved. Do not display an empty ranking as a successful response. |
| Later refresh fails | Keep the last valid document and show “Refresh failed. Showing the last successful update.” |
| Ranking available | Display the active view’s as_of in UTC. For partial or carried rows also show missing count when positive. |
| Carried or older than 3 hours | Show the actual date and “Vote data delayed.” Never substitute generated_at. |
| Unavailable | “No reliable vote comparison yet.” Link to New with the selected subject. |
| Fresh view with zero matches | “No measured gains for this filter.” Link to corresponding New and Clear filter. |
| New | Show both source dates when different. For quiet show “Latest nonempty announcement.” For failed source identify it. Flag an edition after 96 hours without a newer date. |
| Saved empty | “Save a paper to read it here. Saves stay in this browser.” Link to Hot. |
| Empty New or Saved filter | Offer Clear filter without changing the active view. |

### 7.5 UI preview before network access

```sh
mkdir -p .work/preview
cp site/index.html .work/preview/index.html
cp tests/expected.json .work/preview/data.json
python3 -m http.server 8000 --bind 127.0.0.1 --directory .work/preview
```

Visit `http://127.0.0.1:8000/#hot`. The fixed historical fixture will trigger the stale notice on later dates. This is correct. For fresh-state checks set the test browser clock to 11 December 2026, 16:17 UTC. Do not add a fake clock URL parameter to production.

## 8. Evaluation

### 8.1 Live source probe

`python3 -m scripts.update --probe` runs without secrets. Emit JSON to stdout, diagnostics to stderr. Call the same source parsers and selectors as production, with Hot at 6 hours. Do not read a previous artifact, create site files or update the ranking constant.

1. Capture UTC start. Retrieve the latest four required observations via the commits and resolve endpoints. Report selected dates, file sizes, unique ID counts, overlap fractions, collection lag, positive changes, decreases, first observations and missing counters. Fail the archive probe if P, either baseline or T is missing, malformed, outside tolerance or lacks sane overlap.
2. Inspect both RSS sources, reporting channel dates and counts by action. A valid quiet feed passes parser checks. If RSS is quiet, still check Atom with two canonical candidate IDs. Verify IDs, titles and recognized subjects on at least one current in-scope record. If none are found inspect up to 50 positive candidates, then report an inconclusive probe rather than count it as verified.
3. Read the current [Daily Papers endpoint](https://huggingface.co/api/daily_papers). In each envelope take `paper.id` and `paper.upvotes`, using top-level equivalents only when absent. Zero is valid. For up to ten matching IDs in lexical order report both counts, timestamps and difference. They need not match as clocks differ. No shared IDs warrants investigation. Do not add these readings to the archive history.
4. Check the companion metadata table and report valid code-link coverage. A missing optional code table produces a warning. Inspect counters for older papers using the listing date in that table. Report number of records listed more than 30 days earlier with changed counts. Zero changes is inconclusive and does not prove that all old records are refreshed.
5. Record outcomes and exact timestamps in `docs/validation.md`. If the probe fails, keep offline implementation moving. Retry once on the next available hosted runner. A local DNS error alone is insufficient reason to redesign the source adapter.

### 8.2 Reproducible historical replay

```sh
python3 -m scripts.replay --days 14 --cache .work/replay --out .work/report.json
python3 -m scripts.replay --days 14 --cache .work/replay --out .work/offline.json --offline
```

The first command sets `end` to midnight UTC at the start of the current day and `start = end − 14 days`. Allow `--end YYYY-MM-DD` to reproduce a known interval. When offline use the cached manifest’s end if omitted. Replay `[start,end)` at minute 17 of each UTC hour. Include 30 hours of warm-up before start. Store a manifest of commit IDs, UTC times, chosen interval and SHA-256 file digests. Pin inputs once and cache each distinct snapshot once under its SHA. Skip unchanged cached files only when their digests match. Offline mode forbids HTTP, rejects missing required files and writes the same report from the same manifest.

Replay is an explicit local research command. Exempt it from the hourly job’s total request and page ceilings. Retain serial access, bounded individual retries, rate-limit handling and disk caching. Limit to 500 snapshot downloads, 30 commit pages and 100 Atom batches for 14 days. Resume using existing validated files after interruption. Never run replay on every push. At the observed 1.7 MB per snapshot, allow roughly 0.65 GB plus metadata and temporary files for about 366 hourly observations. Retain only the needed 30-hour counter range in memory.

- At each tick, exclude later revisions **before** selecting T. Compare 3h, 6h and 12h candidates with 24h and lifetime total. Use only T, P, that candidate’s baseline and 24h, matching production. For the common 24h benchmark use T, P, 6h and 24h. Rank total by T descending then ID. Deduplicate identical T in time-to-discovery and turnover metrics. Count repeated T as delayed updates in availability reporting.
- First run counter-only on the HF universe as a diagnostic. For the launch comparison, resolve the union of IDs with a positive gain in any evaluated window plus the total leaderboard candidates. For totals, scan descending until ten eligible records per tick or the metadata budget is exhausted. Cache those classifications. Compare signals over the same resolved in-scope universe with available observations. Never turn a missing reading into a zero. Mark the decision provisional if metadata coverage is below 95% of the union of positive movers.
- Use only counter values known by that time. Current arXiv classifications used retrospectively can differ from historical ones. Disclose that limitation. When necessary run the counter-only report separately. Use no future vote totals to set a past order.
- For each UTC day, take the top ten positive 24h movers at the day’s last fresh comparable tick as the daily leaders. Require a tick in the final two hours. For each leader and candidate window record first top-ten appearance during the same day, assigning next midnight if absent. Subtract the candidate’s time from its first 24h top-ten time. Positive lead means earlier detection. The leader set is a diagnostic target, not a scientific quality label.

| Output metric | Calculation |
|---|---|
| Availability | Fresh comparable ticks divided by scheduled ticks. Fresh requires age ≤3h, usable baselines and valid overlap. Report missing ticks as counts. |
| Breadth | Fraction of fresh ticks with ≥10 eligible movers, separately for UTC weekdays and weekends. |
| Turnover | Mean size of intersection of consecutive top tens divided by 10 for adjacent distinct fresh readings with ten rows each. Also report sample size. |
| Short readings | Count of displayed top-ten rows with from later than baseline divided by displayed top-ten rows. |
| Coverage | Distinct IDs and count by subject among top-ten rows, counting a multi-subject row in each subject. |
| Lead time | Median paired hours earlier for daily leaders, number of pairs and count of leaders missed by each window. |

Use null for metrics without observations. Report `{start,end,ticks,availability,metadata_coverage,windows,decision,reasons}` with windows keyed by `3h`, `6h`, `12h`, `24h` and `total`. Include all metric fields, sample sizes and five example IDs showing the largest positive leads plus five short-lived top-ten entries. A short-lived entry appears at one distinct T and neither adjacent one. Use ID order for ties.

**Decision rule.** Require at least 90% tick availability, 95% metadata coverage and 30 leader pairs for each candidate under consideration. Otherwise the result is inconclusive. Keep 6h during development and hold public launch pending evidence. Among 6h then 12h take the first with weekday breadth ≥80% and positive median lead. If neither passes with sufficient data, use 24h alone. 3h and lifetime totals are diagnostics. Commit the chosen `HOT_HOURS` constant in update.py with the report date in validation.md. When 24 is chosen, compute the daily list once and duplicate its view data under Hot for schema compatibility. Hiding Hot is solely a UI choice.

These numbers are release targets selected for this product, not measured facts. The offline fixture must continue to pass with `hot_hours=6` regardless of the live choice.

### 8.3 Contingency for a permanently unavailable archive

This is a conditional implementation ticket. Do not activate a fallback because of an individual failed refresh. If the pinned archive fails from two network-capable environments on separate days while the direct HF API works, record the evidence. Use the following restricted-coverage mode only for that case.

1. Set a committed source constant to `poll`. Handle it as a separate series. Never subtract observations taken by different providers. On a provider change start empty, invalidate prior ranked views and retain valid RSS and metadata caches only. Show “Tracking recent HF Daily Papers listings only.” Give this mode a schema 2 with all schema 1 fields plus `observations` and source `poll`. Update both validators. Retain schema 1 support for archive builds.
2. Once hourly fetch the current UTC date and previous six dates by `date` using the direct API template. Start at p=0, fetch until fewer than 50 entries, max five pages per date. Fail on a repeated full page, cap reached with more possible rows or malformed response. Budget this mode at 45 Hub requests including retries. Deduplicate by canonical ID. On conflicting counters skip that ID for this reading. Use actual observation time after acquisition. If an entire sweep fails or contains no observations do not append anything.
3. Persist `observations` as ascending `[{at,counts}]` where counts maps ID to integer. Keep the newest successful sweep per UTC hour from the last 26 hours. Load it from the same validated prior artifact. Store only public aggregate counts. Use the same selectors on this series. In this mode only, stamp generated_at at the end of acquisition so it cannot precede the observation. Until a full comparison exists show “Collecting vote history” and New. Require two valid RSS checks with at least one nonempty feed for the first local artifact. That mode alone permits unavailable rankings during warm-up.
4. Run a persistent local hourly loop using the previous local file between builds. Archive one local copy per hour for evaluation. After 14 complete days, replay those copies with the same thresholds. Do not compare this smaller population to full-archive results. For first public deployment start fresh with New and the warm-up message. Future scheduled runs read the previous public data.json. If history is lost restart collection visibly. Avoid deploying a shadow run with no previous file as a live update.

If direct access is also unavailable, finish all offline work and report the exact failed endpoint, status, last successful time and unverified capabilities. No scraping or invented popularity estimates.

## 9. Tests

Use `unittest`. Run `python3 -m unittest discover -s tests -v` from the new project root. No real HTTP, sleep or reliance on wall-clock time in unit tests. Inject the clock and fake transport. Tests must fail on an unexpected URL. Assert the full output of the supplied fixture, including metadata, sorted rows, absence of extraneous papers and source timestamps. The supplied `test_build` is intentionally an implementation target. It cannot pass until scripts.update.build exists.

### 9.1 Required regression matrix

| ID | Setup | Expected assertion |
|---|---|---|
| S01 | Versioned GUID, matching abstract link, ID with leading zeroes | Single canonical key. Highest version wins numerically, v10 beats v2. |
| S02 | Conflicting GUID/link, invalid month, uppercase extra suffix, malformed XML or DTD | Reject affected input. No invented record. |
| S03 | Two history pages, repeated next URL, hostile next host, newer-than-cutoff commit | Read valid second page. Reject cycle or external target. No future data used. |
| S04 | Missing, negative, boolean, string or fractional upvotes, duplicate conflicting ID | Invalidate snapshot. Explicit integer zero survives. |
| S05 | Fake 429, Retry-After 10, then 200. Also test 403 | Wait at least 10 seconds on simulated clock. No retry for 403. |
| S06 | Two RSS calls followed by Atom retry | All arXiv starts at least three seconds apart. |
| S07 | New, cross, replace, replace-cross and absonly in both feeds | Membership only for new and cross, stable order and merged subject flags. |
| S08 | Reverse Atom order, extra entry, missing entry and out-of-scope subjects | Match by ID. Reject extra ID. Missing produces partial. Confirmed math-only record excluded. |
| S09 | GitHub links with lookalike hosts, userinfo, query or fragments | All rejected. Canonical HTTPS owner/repository with trailing slash normalizes. |
| R01 | Baseline exactly 5h and 7h before T for Hot | Both allowed. Choose 7h on equal error. 4h59m59s and 7h00m01s alone fail. |
| R02 | 100 → 50 → 101, flat counter, first reading, missing at T | Only +1 appears. No sum of positive increments. |
| R03 | Same gain across 1h and 6h, two tied 6h IDs | Longer span first, then ascending ID. |
| R04 | 24h absent for one ID, 6h present, P present | Use 6h for that ID. Missing whole baseline causes view fallback. |
| R05 | P exactly two hours old then one second older | Accept first P, reject second. |
| R06 | Two different edition dates with shared ID | Most recent date wins. On same date prefer new. Repeat in another Python process with identical order. |
| U01 | Supplied successful cycle then commit API failure | Both ranks carried byte-for-byte except status. No time advancement or input mutation. |
| U02 | Hot baseline fails while 24h and RSS succeed | Only Hot carried. Current 24h rows valid and independently timestamped. |
| U03 | Ten baseline IDs with nine retained, then eight | 90% passes, 80% fails. |
| U04 | One quiet weekend feed, second malformed | First quiet with last edition. Second carried with unchanged checked_at. |
| U05 | All positive candidates unresolved then all confirmed out of scope | Carry first, publish honest empty result second. |
| U06 | Missing code provider and valid cache | Keep known code links. No effect on gains. |
| U07 | Corrupt previous JSON, invalid output row, interrupted write | Nonzero exit. Prior bytes unchanged. No temporary file left. |
| U08 | Unknown schema, orphan record, unsorted view, future timestamp, malicious code URL | Each fails --check independently. |
| U09 | 35 eligible papers with only rank 35 in cs.PL | Filtering shows that paper at filtered rank 1. No pre-filter pruning. |
| E01 | Add a huge future observation after cutoff | Rankings at earlier cutoffs unchanged. |
| E02 | Simulated 80% breadth and positive median lead, then 79% | First accepted if coverage passes, second tries 12h. Zero lead never passes. |
| E03 | No pairs, repeated timestamps, no weekend ticks | Null metrics with counts, inconclusive decision. No zero division. |
| E04 | Same cached inputs replayed offline twice | Identical report, no network and no hidden clock dependency. |

### 9.2 Browser acceptance

Serve the fixture using section 7.5. Use an available browser automation runner or inspect in a browser and save outcomes in validation.md. Test 1440×900, 390×844 and 320×640. Use the same origin and port while checking storage. When modifying a copy of the fixture for a UI case, update the membership maps, metadata and ordered rows together.

1. Hot shows Index & Search, Newly Tracked and Earlier Peak in that order. Inspect Vote history on the second row. It reads 80 then 87 in one hour. Only the first row gets Code.
2. 24h moves Earlier Peak to #1 with +72. New shows Across Fields, `Untallied <paper>` and Index & Search in order. The angle brackets appear as literal text. No duplicate Index & Search or missing-vote penalty.
3. Open `#new+cs.PL` directly and reload. Only `Untallied <paper>` appears. Save it, switch to Saved, remove its remote entry in a separate valid fixture and reload. It remains readable. Unsave it and confirm the empty message. Restore the fixture.
4. Exercise an invalid percent escape, unknown hash, page 99, Back/Forward, and a 35-row fixture. Confirm page two starts at 31. Changing a subject resets to page one.
5. Block localStorage writes. Confirm a warning and in-memory save. Fail the JSON request, then recover. Verify no unvalidated content renders, Saved remains usable and a later failure preserves prior data.
6. Navigate solely using Tab, Shift+Tab, Enter and Space. Check visible focus, correct button names, active view indication, page-change focus, keyboard save, text at 200% zoom and no horizontal overflow. Check long titles and author lists.
7. Simulate stale clocks, carried lists, a quiet edition, no matches and offline refresh. Assert the displayed dates come from the active view. Check no external provider call occurs on page load and no browser console error occurs.

## 10. Release

### 10.1 Workflow and runbook

The [workflow template](paper-news/paper-news.yml) is inert under docs. Install only in the new project. Use the default `main` branch and a standard GitHub project Pages URL. For a custom domain change the workflow’s PUBLIC_URL to the actual HTTPS base with a trailing slash. Review [GitHub's Pages workflow guide](https://docs.github.com/en/pages/getting-started-with-github-pages/using-custom-workflows-with-github-pages) and [scheduled workflow behavior](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule).

- PRs run offline tests with read-only contents access. The refresh job never runs on pull requests. Pushes to main, manual dispatch from main and hourly runs at UTC minute 17 require successful tests. Keep build-through-deploy in one concurrency group. No manual API keys. Limit publishing to the protected github-pages environment.
- Leave repository variable `PAPER_NEWS_PUBLISH` unset during validation. The workflow performs a cold build on each run without deploying. Run a separate local two-cycle test with `--prev`. The shadow workflow does not persist history. For 48-hour shadow validation choose a period covering two active announcement days. Record quiet first-boot cases separately. Do not interpret a delayed Actions trigger as a precise hourly measurement.
- For an authorized release, set Settings → Pages → Build and deployment → Source to GitHub Actions. Confirm the environment permits main. Set the repository Actions variable `PAPER_NEWS_PUBLISH` to literal `true` and manually dispatch from main. A first 404 on the canonical data URL is allowed under section 6. Production reads the deployed artifact on subsequent refreshes.
- Check the published home page, `./data.json` and `#new+cs.CL`. Compare generated_at and one ranked row with the job output. Confirm the next scheduled run uses previous data and saved papers survive. Record deployment URL, commit ID and UTC verification time.
- The workflow deploys only `site/`. Before enabling publication inspect its file list. It must contain index.html and generated data.json only. Never stage .work, tests, raw snapshots, fixtures or local configuration under site.
- If a deployment is bad, disable the variable first to stop further releases. Record the deployed run and reason. Restore the last known good source revision through a normal reviewed revert and rerun its tests. If the previous public JSON is corrupt or has an incompatible schema, use a reviewed single cold build without `--prev`. Validate required sources before re-enabling deployment. Restore normal previous-data reads immediately afterward. Do not bypass validation to recover.
- If the live page is stale, inspect last successful workflow time, the job’s selected SHAs, API statuses and source timestamps. For delayed schedules manually dispatch once. For rate limits wait for reset. For malformed input retain the previous deployment, save a minimal sanitized failing response under tests and fix the parser. For persistent archive failure follow section 8.3. Local bookmarks stay on the original origin.

### 10.2 Required documentation and launch evidence

README must document the product, screenshot or local preview instructions, minimum Python, exact commands from section 2, sources and limits, rank math, shorter intervals, coverage biases, local save behavior, release variable and recovery steps. Include the inherited license and upstream attributions. In `docs/validation.md` use this table. Mark each item PASS, FAIL or BLOCKED and link the log, report, screenshot or command output. Never fill in assumed results.

| Check | Release criterion |
|---|---|
| Offline | Supplied contract and all regression cases pass on Python 3.12. |
| Probe | Required live source checks pass with actual UTC times and provider coverage recorded. |
| Replay | 14-day report, data coverage, chosen constant and reasons recorded. |
| UI | Each section 9.2 check passes. Record widths and browser versions. |
| Operations | 48 hours of shadow observation. At least 90% of comparable scheduled slots produce valid readings, no unhandled exception and no silent timestamp advancement. |
| Payload | Report compressed and uncompressed sizes and address warnings. |
| Publication | Owner authorization, expected project URL, successful release and subsequent scheduled refresh. Only claim this after it happens. |

## 11. Tickets

Execute in order. A live-source outage blocks live claims only. Use the fixture to complete later independent work. Keep the launch variable disabled until the pre-publication criteria pass.

| Ticket | Deliverable | Stop condition for this ticket |
|---|---|---|
| 01 · Scaffold | Project tree, supplied files, license, ignored generated outputs | `python3 tests/test_contract.py Contract.test_fixture` passes. Full build test initially fails because the updater is absent. |
| 02 · Pure logic | IDs, time selector, rank, New deduplication and sort | R01–R06 and identity cases pass. No network required. |
| 03 · Providers | HTTP transport, commits, counters, RSS, Atom, optional code, probe | S01–S09 pass. Run live probe, record any external failure. |
| 04 · Assembly | Full build, schema validator, CLI, caching and atomic publishing | Both supplied tests and U01–U09 pass. Check two local runs with the same output path. |
| 05 · Browser | Static HTML, all routes, saves and failure UI | Section 9.2 passes against fixture. Can proceed independently of replay. |
| 06 · Evaluation | Replay and validation report | E01–E04 pass. Measure and commit the selected window when evidence is available. |
| 07 · Integration | Workflow, README and validation table | Run all tests, live checks and shadow observation. Report any outstanding gate with the exact reason. |
| 08 · Authorized release | Pages and production smoke checks | Live URL works, data is fresh and a second scheduled build succeeds. |

**Completion report to the owner.** Include the working directory, local preview command, tests passed, measured source freshness, replay decision, remaining constraints and actual deployment state. Distinguish offline success from live verification. A mock-only implementation must never be presented as a live paper discovery service.

