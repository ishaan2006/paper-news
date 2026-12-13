# Paper News validation

Recorded 13 December 2026 (UTC), local machine, macOS 26 (Darwin 25.5.0). Evidence files live under `.work/`, which is ignored and stays local. Nothing here is assumed: every PASS links its output.

## Release table

| Check | Status | Evidence |
|---|---|---|
| Offline | **PASS** | 50/50 tests on Python 3.12.16 and 3.15.2, including the unchanged supplied contract (`test_fixture`, `test_build`) and the S, R, U and E matrix. Coordinator rerun after the last code change, plus independent run: `.work/integration/unittest-3.12-final.log`, `.work/integration/report.md` |
| Probe | **PASS** | `python3 -m scripts.probe`, 2026-12-13T06:34:42Z to 06:34:54Z, exit 0, `ok: true`. `.work/probe/stdout.json`, `.work/probe/command.txt` |
| Replay | **PASS** | 14 days, 2026-11-29T00:00Z to 2026-12-13T00:00Z. Decision **6h**, provisional on the retrospective-classification limitation. `.work/report.json`, offline reproduction `.work/offline.json` (JSON-equal), manifest `.work/replay/manifest.json` |
| UI | **PASS except one BLOCKED item** | Section 9.2 cases 1–5 and 7 pass, case 6 passes except true browser zoom at 200%. Orca Chromium 156 (Electron 45.6.1) at 1440×900, 390×844, 320×640. `.work/browser/report.md` and screenshots |
| Operations | **BLOCKED** | No hosted runner: no Git remote exists and creating one needs owner authorization. 48-hour shadow observation not started. See "Outstanding" |
| Payload | **PASS** | Live local artifact 2026-12-13T06:56Z: 56,691 bytes, 16,864 bytes gzip (target ≤1 MiB gzip) |
| Publication | **PASS (first release)** | Owner-authorized 2026-12-13. https://ishaan2006.github.io/paper-news/ from commit a65ce57, run 49081303814 (test + refresh success). Verified 07:21Z: page 200, data.json generated 2026-12-13T07:21:08Z, Hot/24h ok as of 06:50:42Z, New quiet. Subsequent scheduled refresh still to confirm |

## Probe (section 8.1)

Run at 2026-12-13T06:34:42Z, duration 11.5 s, no failures.

| Area | Result |
|---|---|
| Archive selection | T 2026-12-13T05:50:35Z, P 04:50:42Z (59m 53s earlier), Hot baseline 2026-12-12T23:50:41Z (5h 59m 54s), 24h baseline 2026-12-12T05:50:39Z (23h 59m 56s) |
| Freshness | T was 44 min old at probe start (limit 3 h) |
| Snapshots | 4 pinned SHAs, about 1.70 MB each, 21,322 unique IDs each, 100% overlap, no missing counters |
| Movement | Hot 26 positive changes, 0 decreases. 24h 103 positive, 3 decreases. P 5 positive. No first observations |
| arXiv RSS | `cs` and `stat.ML` both valid and **quiet** (Sunday, no announcement) |
| arXiv Atom | 2 of 2 requested IDs returned and verified with titles and in-scope subjects |
| Daily Papers comparison | 50 records, 10 shared IDs compared: 8 equal, 2 differ by one vote (clock difference, expected) |
| Code table | 21,322 records, 11,300 valid GitHub links (53.0%). Old-paper count change check: 0 changes, **inconclusive** by design |

## Replay (section 8.2)

`python3 -m scripts.replay --days 14 --cache .work/replay --out .work/report.json`, then the same with `--offline`. 336 scheduled ticks, 335 fresh, 1 missing, 2 delayed updates. Cache 579 MB.

| Window | Availability | Weekday breadth | Weekend breadth | Median lead | Pairs | Missed leaders | Turnover | Short readings |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 3h | 99.4% | 100% | 80% | +1.0 h | 140 | 2 | 0.63 | 5.0% |
| **6h** | 99.7% | 100% | 100% | +1.0 h | 140 | 2 | 0.73 | 6.7% |
| 12h | 99.7% | 100% | 100% | +1.0 h | 140 | 5 | 0.80 | 7.9% |
| 24h | 99.7% | 100% | 100% | reference | 0 | 0 | 0.84 | 21.8% |
| total | 99.7% | 100% | 100% | n/a | 0 | 0 | 1.00 | 0% |

Metadata coverage 1,371 of 1,373 positive-mover IDs (99.85%).

**Decision: keep `HOT_HOURS = 6`** (report date 2026-12-13). All gates met: availability ≥90%, metadata ≥95%, ≥30 leader pairs, 6h weekday breadth ≥80% and positive median lead. 6h is checked before 12h, so it wins. 6h is the existing default, so no code or fixture changed. Limitation: current arXiv classifications were applied to historical papers.

## Browser (section 9.2)

| Case | Result |
|---|---|
| 1 Hot order and vote history | PASS. Index & Search, Newly Tracked, Earlier Peak. Row 2 history reads 80 then 87 over 1 h. One Code link |
| 2 24h, New, literal text | PASS. Earlier Peak first at +72. New: Across Fields, `Untallied <paper>` as literal text, Index & Search |
| 3 Filter, save, feed turnover | PASS |
| 4 Hash recovery, history, paging | PASS. Bad escape, unknown view and page 99 normalize. Page 2 starts at 31 |
| 5 Storage and request failures | PASS |
| 6 Keyboard, focus, zoom | PASS for keyboard, focus, button names, `aria-current`, heading focus, long authors at 320 px. **BLOCKED** for true 200% browser zoom: the automation runner cannot send the zoom shortcut. CSS zoom emulation showed no overflow, but it is not equivalent |
| 7 Freshness and offline | PASS. Same-origin `data.json` only, no console errors |

No overflow at any width (`scrollWidth == innerWidth`). Coordinator scan: no `innerHTML`, no remote scripts, fonts or styles in `site/index.html`.

## Live build (section 6)

2026-12-13T06:49:43Z, `python3 -m scripts.update --out <scratch>` exited **1** as required. Both ranked comparisons computed (Hot 26 candidates, 24h 103), but a cold start needs at least one nonempty New edition and both arXiv feeds were quiet on Sunday. Nothing was written. The build summary log records SHAs, statuses, 15 source calls, 0 retries, 14.0 s elapsed. `.work/live/` and the worker log.

## Local live two-cycle build

2026-12-13T06:56:13Z `--out site/data.json --local` (since renamed `--allow-quiet-start`) exit 0, then 06:56:30Z `--out site/data.json --prev site/data.json` exit 0, `--check` valid both times. Hot `ok` 24 rows, 24h `ok` 100 rows, as of 06:50:42Z, missing 0, 100 papers. New is quiet on both feeds with null date until the next announcement. `--local` only relaxes the first-boot nonempty-New rule; the release workflow never passes it. Logs: `.work/live/local1.stderr`, `.work/live/cycle2.stderr`. Headless Chrome render: `.work/live/hot-live.png`.

## Outstanding

1. **Release-mode cold build** (no `--allow-quiet-start`). After the next arXiv announcement (Sunday 20:00 New York, 01:00 UTC Monday 14 Dec), run:
   ```sh
   python3 -m scripts.update --out site/data.json
   python3 -m scripts.update --out site/data.json --prev site/data.json
   python3 -m scripts.update --check site/data.json
   gzip -c site/data.json | wc -c; wc -c site/data.json
   ```
   Record both exit codes, the second build's statuses and both sizes here. Target ≤1 MiB gzip.
2. **True 200% zoom.** In any desktop browser, open the preview at 1440 px wide, press Cmd/Ctrl + `=` until 200%, check every view for horizontal scroll and readable text.
3. **48-hour shadow observation.** Needs a GitHub repository (owner authorization). Push with `PAPER_NEWS_PUBLISH` unset, let the hourly workflow run 48 hours over two announcement days, then record the share of comparable slots with valid readings (target ≥90%), unhandled exceptions (0) and timestamp advancement.
4. **Scheduled refresh after release.** Confirm the next hourly run reads the public data.json via `--prev`, deploys, and that New fills after Monday's announcement.

## All-archive scope (schema 2)

2026-12-13. New reads one RSS feed for each of the 20 arXiv archives (`ARCHIVES` in `scripts/arxiv.py`). Hot and 24h accept any arXiv subject. The artifact schema is now 2, and a schema-1 previous artifact is dropped with a warning so the next build starts cold.

- Live build at about 07:50Z: exit 0, `--check` valid, 20 RSS calls (all quiet on Sunday), 2 Atom batches, 65 s. Hot `ok` 24 rows, 24h `ok` 100 rows, 58,274 B / 16,975 B gzip.
- Upgrade build with `--prev https://ishaan2006.github.io/paper-news/data.json` (schema 1): logged the retired schema, started cold, exit 0, valid.
- Volume check from Friday 11 Dec listings: `cs` had 830 new, 93 cross and 458 replacements (1,381 RSS items, under the 2,000-item guard). Estimate for a full weekday across all archives: about 2,000 to 2,500 New papers, roughly 0.8 MB raw and 0.3 MB gzip. That is within the 1 MiB gzip target, but it still needs measuring on the first weekday edition.

## Weighted ranking (schema 4)

2026-12-13. Hot and 24h are now sorted by a weighted multi-source score (HF 1.0, HN 0.8; dynamic p90 scales with floors HF 5, HN 20). The design is in the README, under "How ranking works".

- Offline: 57/57 on Python 3.15 and 3.12. Contract fixture orders: Hot A, H, E, C, B; 24h A, B, H, E, C. Both match a hand calculation, and E ranks only through HN.
- Live, cold from schema 3: exit 0, valid. Hot 27 rows (3 with HN gains), scales HF 5 (Sunday p90 below floor), HN 31. 24h 110 rows (10 with HN gains). 70,319 B / 19,214 B gzip.
- Second live build from the first: exit 0, `history.hn` holds 2 readings.

## Bluesky and OpenReview (schema 5)

2026-12-13. Bluesky joined the score (weight 0.5, floor 10), and OpenReview venue badges were added.

- Offline: 61/61.
  - Contract orders: Hot A, H, C, E, B; 24h A, H, B, C, E.
  - B's old high-engagement Bluesky post adds nothing on a cold start, and the zero-engagement bot post gets no link.
- Live, cold from schema 4: exit 0, valid, 157 s, 97,215 B / 27,730 B gzip.
  - Hot 30 rows (HN 3, Bluesky 1); 24h 139 rows (HN 10, Bluesky 30).
  - History: 193 Bluesky posts, 74 HN stories. OpenReview: 40 checked, 1 matched.

## Semantic Scholar (schema 6)

2026-12-13. Ranked papers get a citation count, a TLDR and a Semantic Scholar link from one batch POST per build. Each paper is re-checked once per UTC day. The source is optional and not used for ranking. A schema-5 previous artifact is upgraded in place, so the HN and Bluesky history is kept.

- Keyless availability sampled at 08:11Z: 2 of 6 batch calls and 1 of 6 single-paper calls returned 200; the rest were 429.
- Offline: 64/64 on Python 3.15 and 3.12.
- Live, upgraded from schema 5: exit 0, valid, 76 s. 138 papers checked, 138 found, 124 with a TLDR. History kept (2 readings each). 157,164 B / 47,342 B gzip: the TLDRs add about 20 KB gzip.

## Date-filtered Europe PMC and OSF follow-up (2026-12-13)

The isolated cursor pilot is in `scripts/europe_pmc_pilot.py`; it is not called by the production build. It queries `SRC:PPR AND FIRST_PDATE:<day>`, requests core records in 25-row pages (maximum 20 pages per day), and accepts only the explicit `Research Square` and `Preprints.org` publisher allowlist. Repeated cursors/pages, failed requests, malformed results and capped traversals do not replace a prior complete date; the caller supplies that prior date, and a first incomplete date is marked incomplete. Europe PMC's terminal empty page can omit `nextCursorMark`; the pilot accepts that form only after the reported `hitCount` has been consumed.

For `FIRST_PDATE:2026-12-12`, the traversal completed with 95 total preprint hits in five requests (four data pages and an empty terminal page). Eight records matched the allowlist, all from Research Square; Preprints.org had zero. Allowlist coverage is matching records divided by all 95 `SRC:PPR` hits (**8.4%**). All 8 matched records had a DOI, and all 8 normalized lowercase DOI values were distinct. Duplicate DOI rate is `(DOI-bearing rows − distinct lowercase DOIs) / DOI-bearing rows`, so this sample is **0/8 (0%)**. Indexing lag is `firstIndexDate − firstPublicationDate` in calendar days: eight of eight lag readings were 1 day (median 1, nearest-rank p90 1). The API transferred 324,843 response bytes for all 95 records; the pilot's compact eight-record selection (ID, DOI, server and dates) is 1,200 bytes raw / 213 bytes gzip. These are source/selector measurements, not a projected full public-paper payload. Evidence: `.work/expansion/europe-pmc-day.json`.

The earlier 10 December probe recorded in the [expansion plan](paper-news/expansion-plan.md) had 1,171 total hits; its first 1,000 contained 494 Research Square and 158 Preprints.org records. The contrast with 8 allowlisted records on 12 December shows that a single-date sample is not a daily-volume estimate. The current deployed schema-6 artifact has no DOI-key papers, so its overlap with this DOI sample cannot establish cross-source duplicate rates. Keep this source disabled pending a multi-day traversal, overlap against a populated DOI-aware build, and a full schema-7 payload measurement.

OSF was sampled over 7–13 December with 100-record pages and server-provided next links. The OSF v2 PsyArXiv-provider query returned zero rows for that interval. PsyArXiv's public catalog API returned 166 records in two pages; all 166 had distinct DOIs (100% DOI coverage, 0% duplicate rate among DOI-bearing rows), with 537,381 response bytes. SocArXiv through OSF v2 returned 110 records in two pages; 10 had DOI values, all distinct (9.1% DOI coverage, 0% duplicate rate among DOI-bearing rows), with 564,977 response bytes. DOI coverage is DOI-bearing rows divided by returned rows; the duplicate rate uses the formula above. Neither listing provides a comparable Europe PMC indexing date, so indexing lag was not measured. Evidence: `.work/expansion/osf-2026-12-13.json`. This is useful discovery evidence, not enough history or payload/overlap measurement to enable either feed.

The authentic public artifact available during this run was the Sunday snapshot generated `2026-12-13T08:15:43Z`: schema 6, 138 papers, New quiet, 157,164 bytes raw / 47,342 bytes gzip (SHA-256 `f5f95bf3e9646c38634099467230acb204a56e854ba08e9716c33f3161240de3`). The downloaded copy is `.work/expansion/published-schema6-2026-12-13.json`. No prior published weekday artifact was found in local Git history or the reachable current public artifact. A historical populated weekday edition was later reconstructed from replay snapshots and live Atom/rxiv data; measurements are recorded under “Additional feed pilot” below.

Offline pilot tests: `python3 -m unittest tests.test_europe_pmc_pilot -v` — **4/4 passed**. Focused neighboring provider tests: `python3 -m unittest tests.test_paper_ids tests.test_sources tests.test_preprints -v` — **26/26 passed**. The tests exercise allowlisting, bounded cursors, duplicate/repeated cursor handling, complete-date carry, API failure, and the terminal empty-page shape. Any production integration must be agreed with the pipeline owner after the missing longitudinal and overlap evidence is collected.

## Multi-source expansion (schema 7)

2026-12-13. Added paired public/state schema-7 persistence (`data.json` + `state.json` sharing a `generation` ID), bioRxiv and medRxiv New feeds, DOI-linked Hacker News and Bluesky attention across 8 domains, Crossref resolution, alias consolidation, field filters across all 4 views, and the isolated Europe PMC pilot (`scripts/europe_pmc_pilot.py`). Evidence files live under `.work/expansion/`.

### Offline suite and paired-state safety

- **Full suite:** `python3 -m unittest discover -s tests -v` — **98/98 passed** in 0.358 s on Python 3.15, covering `validate`, `validate_public`, `validate_state`, `validate_pair`, schema-5/6 -> schema-7 upgrades, second-file `os.replace` rollback, generation-mismatch rejection (`--check --state`), missing/mismatched state carry without fabricated gains, DOI/field/rxiv adapters, and static UI checks (`tests/test_ui.py`).
- **Schema-6 migration parity:** Upgraded the live deployed schema-6 artifact (`https://ishaan2006.github.io/paper-news/data.json`, generated `2026-12-13T08:15:43Z`, 138 papers; saved at `.work/expansion/live/prev-s6.json`) via `upgrade_legacy`: preserved all 138 papers, HN/Bluesky histories, and view row order (`hot`: 30, `24h`: 138, `new`: 0). Note: local `site/data.json` in the checkout was `schema: 1` (not modified).

### Live two-cycle build and browser acceptance (`.work/expansion/live/`)

| Check | Result | Measured details |
|---|---|---|
| Live Build 1 (from schema-6 `prev-s6.json`) | **PASS** (exit 0, `--check` `valid`) | 175.115 s; 252 papers (`arxiv` 128, `biorxiv` 107, `crossref` 16, `medrxiv` 1); `biorxiv` ok, 20 arXiv + `medrxiv` quiet; 1 alias, 1 `alias_evidence`; 252,671 B raw / 64,693 B gzip; 179 `rxiv`, 30 `crossref`, 20 `openreview`, 16 `bsky`, 8 `hn`, 20 `rss_*`, 5 `commit_listing`, 4 `archive_snapshot` calls |
| Live Build 2 (from Build 1 pair) | **PASS** (exit 0, `--check` `valid`) | 187.842 s; 255 papers (`arxiv` 129, `biorxiv` 107, `crossref` 18, `medrxiv` 1); `hot` 50 rows, `24h` 157 rows, `new` 104 rows; 2 aliases, 3 `alias_evidence`; histories grew 3 -> 4 entries; 257,259 B raw / 66,268 B gzip |
| Tampered generation check | **PASS** (exit 1) | `python3 -m scripts.update --check` rejected mismatched `generation` (`public and state generation IDs do not match`) |
| Missing/mismatched state carry | **PASS** | `_read_previous` cleared `history` and `alias_evidence` to `0`, preventing pre-base story gains (`{}`) while retaining post-base gains |
| Browser acceptance (Playwright) | **PASS** (1280x800 & 390x844) | Verified `#hot` (30 rows), `#24h` (30 rows: 28 arXiv, 1 bioRxiv, 1 Journal; publisher/DOI/PDF links), `#new` (30 bioRxiv rows), `#saved` add/reload/remove, `field:` filters, 0 horizontal overflow, 0 app JS errors (1 browser 404 for `/favicon.ico`) |

### Additional feed pilot (`scripts/europe_pmc_pilot.py`) and weekday payload

Definitions: `allowlist` = `{"preprints.org", "research square"}`; `allowlist_coverage = allowlisted / hits` (or consumed hits when capped at `pageSize=25`, `pageLimit=20` = 500 hits/day); `doi_coverage = non_empty_doi / allowlisted`; `duplicate_doi_rate = (doi_count - unique_dois) / doi_count`; `indexing_lag_days = firstIndexDate - firstPublicationDate` (`p90` nearest-rank). Evidence: `.work/expansion/pilot-results.json`.

- **Europe PMC strict pilot (`2026-12-07`..`2026-12-13`):** Strict `fetch_day` returned `complete: False` on all 7 days (77 calls, 6,273,150 B): Mon–Fri exceeded the 500-hit (`25*20`) daily cap (762, 1208, 897, 1171, 817 hits, with transient HTTP errors on 12-07 p4 and 12-08 p7), while Sat 12-12 (95 hits) and Sun 12-13 (0 hits) failed because live Europe PMC omits `nextCursorMark` on empty/final pages instead of echoing the prior cursor.
- **Europe PMC bounded 20-page sample (stopping when `nextCursorMark` is omitted):** 105 calls / 8,915,166 B, 2,595 of 4,950 hits consumed.
  - Complete weekend (`2026-12-12`..`2026-12-13`): 95 hits, 8 allowlisted (`Research Square` 8, `Preprints.org` 0), allowlist coverage **8.42%**, DOI coverage **100%**, duplicate DOI rate **0.0%**, lag min/median/p90/max = **1 / 1.0 / 1 / 1 days**.
  - All 7 days sampled (2,595 hits): 1,567 allowlisted (**60.39%**; `Research Square` 1,180 / 45.47%, `Preprints.org` 387 / 14.91%), DOI coverage **100%**, duplicate DOI rate **0.0%** (within-day and cross-day, 0 overlap between servers), lag min/median/p90/max = **0 / 1 / 2 / 2 days** (`Research Square` 0/1.0/1/1, `Preprints.org` 1/1/2/2). Remains isolated (not enabled in production) due to >500-hit weekday volume under the 20-page cap and end-of-cursor handling.
- **OSF sample (`https://api.osf.io/v2/preprints/?page[size]=25`):** HTTP 200, 122,554 B, 207,640 total records; all 25 sampled items were `socarxiv` (dated 2026-12-11..12-12) with 25/25 (100%) `links.preprint_doi`, 3/25 (12%) `attributes.doi`, and 0 overlap with Europe PMC sampled DOIs.
- **Populated weekday payload (`2026-12-11`, `.work/replay/` + live Atom/rxiv):**
  - Schema-7 arXiv-only (2,060 papers: 94 Hot, 337 24h, 1,713 New): **1,195,527 B** raw / **253,647 B** gzip (state **162,962 B** / **6,515 B** gzip).
  - Schema-7 with bioRxiv (228 v1) + medRxiv (44 v1) (2,332 papers, 1,985 New): **1,410,855 B** raw / **295,255 B** gzip (state **189,978 B** / **7,895 B** gzip) — well under the 1 MiB gzip limit and just under the 300 KB (307,200 B) threshold to evaluate lazy-loading New.

### Open risks and follow-ups

- **Europe PMC production gate:** `scripts/europe_pmc_pilot.py` accepts an omitted terminal cursor only after consuming the reported hit count; it remains isolated because weekday volume exceeded the 500-hit daily cap. Any production integration needs a larger or date-sharded budget, a complete-cursor carry check, and owner review.
- **S2-discovered aliases:** `_semantic_scholar` appends `alias_evidence` after `_aliases` runs, so newly discovered S2 pairs consolidate on the next hourly build (observed growing from 1 alias in Build 1 to 2 in Build 2).
- **UI polish & optional follow-ups:** Serving `site/index.html` without `/favicon.ico` logs one 404 console error; the top-nav `Saved (N)` count updates on view switch/reload rather than immediately on Save click. A week-of-history field-balance review (comparing field representation across Hot/24h/New) remains deferred until a week of live schema-7 history accumulates.

## Final live release verification (2026-12-13)

This section records the pre-fix release check; the post-fix follow-up at the end of this document is the current release check. Earlier fixture results and UI screenshots above remain historical evidence.

### Live paired builds

The published `data.json` was still the deployed schema-6 snapshot generated `2026-12-13T08:15:43Z` (138 papers, SHA-256 `f5f95bf3e9646c38634099467230acb204a56e854ba08e9716c33f3161240de3`). The published `state.json` returned HTTP 404, so build 1 started with the real public artifact and its inline schema-6 history. Both outputs were written under `.work/expansion/final/`. A scratch request recorder wrapped the current `scripts.update.main` entry point to retain logical request URLs; it made no changes to the build behavior.

| Build | Result and generation | Elapsed | Public raw / gzip | State raw / gzip |
|---|---|---:|---:|---:|
| 1, previous = deployed schema 6 | exit 0; pair validated; generation `e01e81699d17ea3afec873cccbc3b9d3` | 101.3 s | 260,832 / 67,566 B | 49,422 / 11,625 B |
| 2, previous = both build-1 files | exit 0; pair validated; generation `5e76194e37b18ebb611d82710de4e770` | 108.3 s | 280,885 / 73,138 B | 67,400 / 12,269 B |

Both public gzip sizes are below the 1 MiB target and each build is below the proposed five-minute typical-refresh target. The two pairs passed `python3 -m scripts.update --check <data.json> --state <state.json>`; public/state generation and `generated_at` matched in each pair. No schema-7 state was published during this check.

Logical requests by provider (POST included in the total):

| Provider | Build 1 | Build 2 |
|---|---:|---:|
| Hugging Face snapshots and code listings | 9 | 9 |
| arXiv RSS / Atom | 20 / 1 | 20 / 0 |
| bioRxiv paging / DOI detail | 7 / 0 | 4 / 0 |
| medRxiv paging / DOI detail | 2 / 0 | 1 / 0 |
| Hacker News / Bluesky | 8 / 16 | 8 / 16 |
| Crossref | 30 | 30 |
| OpenReview / Semantic Scholar batch | 20 / 1 | 20 / 1 |
| **Total** | **114** | **109** |

The two preprint servers stayed below the 20-request per-server allowance in both builds. All bioRxiv and medRxiv calls were date-range paging calls; no DOI detail calls occurred. The 20 arXiv RSS feeds were all quiet. bioRxiv was `ok` for 12 December and contributed 104 New rows in each build (107 bioRxiv paper records including metadata/revisions); medRxiv was `quiet`, with zero New rows (one medRxiv paper remained in the ranked artifact). The paper source counts were build 1: arXiv 125, bioRxiv 107, medRxiv 1, Crossref 26 (259 total); build 2: arXiv 125, bioRxiv 107, medRxiv 1, Crossref 45 (278 total).

| Build | Hot rows by source; status | 24h rows by source; status | New rows by source |
|---|---|---|---|
| 1 | 50: arXiv 24, bioRxiv 18, Crossref 8; **ok** | 173: arXiv 125, bioRxiv 21, medRxiv 1, Crossref 26; **ok** | 104 bioRxiv |
| 2 | 62: arXiv 24, bioRxiv 18, Crossref 20; **partial**, 6 missing | 192: arXiv 125, bioRxiv 21, medRxiv 1, Crossref 45; **partial**, 6 missing | 104 bioRxiv |

DOI papers with recorded gains were present in both ranked windows: build 1 had 26/26 DOI rows in Hot and 48/48 in 24h with gains; build 2 had 38/38 and 67/67. For example, `doi:10.1038/s41586-026-11389-4` recorded `bsky: 17` in Hot, and `doi:10.64898/2026.12.10.772848` recorded `bsky: 94` in 24h. Build 1 logged two optional Crossref HTTP 404s and kept both ranked views `ok`; build 2 logged three such 404s and published successfully with six missing rows in each ranked window (`partial`). To reproduce the second request capture, run:

```sh
PYTHONPATH=. python3 .work/expansion/final/run_instrumented.py --out .work/expansion/final/build2/data.json --state-out .work/expansion/final/build2/state.json --prev .work/expansion/final/build1/data.json --prev-state .work/expansion/final/build1/state.json
```

This was a degraded but valid pair. The six missing rows were AACR journal articles whose Crossref records asserted `has-preprint` to Figshare DOIs (`10.1158/….c.NNNN`, HTTP 404 at Crossref). The first bad target, `doi:10.1158/0008-5472.c.8775287`, resolves to posted content titled “Data from Regression-Associated Macrophages…”; the source relation alone did not establish that it was a renderable preprint identity. The pre-fix build persisted the suggested DOI edge and recomputed aliases after resolution, moving the rank key away from the available journal metadata. The post-fix code accepts Crossref relation evidence only when a local arXiv/bioRxiv/medRxiv record confirms an endpoint; the new paired-build regression covers rejection first and acceptance after confirmation.

The HN and Bluesky logical-request counts (8 and 16) match the proposed eight-domain budget; Crossref made 30 requests, the proposed candidate limit; OpenReview used its 20-check allowance and Semantic Scholar one batch. Neither build reached the bioRxiv/medRxiv page cap. No unexpected hosted writes or deployment occurred: the deployed artifact was fetched read-only, source lookups were public requests (including Semantic Scholar's read-only batch POST), and all build output stayed in `.work/`.

### Browser and offline checks

The actual current `site/index.html` was served with build 2 `data.json` and `state.json` on loopback, then checked in Chromium 158 (Playwright) at 1440×900 and 390×844. Served HTML SHA-256: `fe17069bc9770229deaed7595199977a6a827edf16ad0d5caab58676860046d4`; served public JSON SHA-256: `3b81c596f4105570a38d00a118e9a1ee5b501cabea240424aaa58eb9044a7d92`.

- Hot, 24h, New, and Saved rendered; New showed `bioRxiv ok · 12 Dec 2026` and `medRxiv quiet · no edition`.
- Saved add, full-page reload, and remove worked. `field:biology` returned New rows; legacy `cs.AI` returned 10 Hot rows.
- The rendered bioRxiv item had its source landing-page link, optional PDF link, and `Announced 12 Dec 2026` date. arXiv landing-page/PDF links also rendered in Hot and 24h.
- Horizontal overflow was absent at both viewport sizes (phone `scrollWidth - innerWidth = -7 px`; desktop also had no overflow). No application JavaScript errors appeared. The current page does request a missing `/favicon.ico` (one 404 console error).
- With the same current HTML on a second loopback origin and no `data.json`, the browser showed “Could not load papers” and a Retry button, with no horizontal overflow.
- `python3 -m unittest discover -s tests -v`: **105/105 passed**. `git diff --check`: **passed**.

The live browser artifacts are `.work/expansion/final/desktop-hot.png` and `.work/expansion/final/phone-new.png`. A real 200% browser-zoom check was not part of this run; the prior zoom limitation in the historical UI section still applies.

### Reconciliation of pilot measures and limits

The OSF samples measure different endpoints and different DOI fields. The 7–13 December OSF v2 PsyArXiv-provider query returned zero rows, while the separate PsyArXiv catalog API returned 166 records with distinct preprint DOI values; those are not the same catalog query. In the 25-item SocArXiv sample from OSF v2, all 25 had `links.preprint_doi` (the OSF-assigned preprint DOI), but only 3 had `attributes.doi` (the optional published journal DOI). That is 100% preprint-DOI availability and 12% published-journal-DOI coverage. Do not report the preprint DOI field as published DOI coverage. The earlier 47-record OSF probe in the expansion plan is another single-query sample, not a daily-volume estimate.

The Europe PMC figures also use different cuts. The earlier 10 December probe's first 1,000 results had 494 Research Square and 158 Preprints.org records; the later seven-day bounded traversal consumed 2,595 of 4,950 reported hits and found 1,567 allowlisted records (60.39% of the consumed sample). That 60.39% denominator is the traversed sample, not every hit reported by the API. The 20-page cap is per server/date traversal, while the plan's 20-page-per-server allowance is per hourly build; it does not establish that a full weekday Europe PMC traversal fits that cap.

Some earlier schema-7 live figures above report a single aggregate `rxiv` call count (179); that historical aggregate is not a per-server budget measurement and includes other build runs. The final live checks above use captured URLs and separate bioRxiv and medRxiv paging from detail requests. Likewise, the old browser report and static/fixture results are not substitutes for the current loopback browser check recorded here.

## Post-fix Crossref identity verification (2026-12-13)

The six erroneous aliases in the preserved pre-fix artifact `.work/expansion/final/build2/data.json` were:

```text
doi:10.1158/0008-5472.can-25-5751 -> doi:10.1158/0008-5472.c.8775287
doi:10.1158/1535-7163.mct-25-0969 -> doi:10.1158/1535-7163.c.8633108
doi:10.1158/2767-9764.crc-25-0796 -> doi:10.1158/2767-9764.c.8590913
doi:10.1158/2767-9764.crc-26-0477 -> doi:10.1158/2767-9764.c.8767718
doi:10.1158/2767-9764.crc-26-0488 -> doi:10.1158/2767-9764.c.8723409
doi:10.1158/2767-9764.crc-26-0498 -> doi:10.1158/2767-9764.c.8897840
```

The preserved state showed these as oriented Crossref relation edges, with no local paper records for either endpoint. This meant the outgoing edge made an unsupported related DOI canonical while the journal article's metadata stayed under its own DOI. `_confirmed_alias_evidence` now filters new Crossref relations against locally available provider identity records before `_aliases` sees them; `_aliases` also discards stale persisted edges unless their preprint endpoint is a recognized arXiv ID/provider DOI or a cached bioRxiv/medRxiv paper. Confirmed pairs remain in private build state, so a real preprint stays canonical when the feed is offline. Unsupported `10.1158/...c...` targets remain unresolved suggestions and cannot remove a known journal paper or its gains.

The targeted regression runs two builds: Crossref first reports an unsupported `has-preprint` DOI which returns no paper, then a later bioRxiv feed confirms a preprint identity. The first build keeps the journal DOI, ranking row, and normal HN scale; the second builds a direct journal-to-preprint alias with metadata and gains on the preprint key, and an offline alias reconstruction retains that mapping. The fixture also checks arXiv output in both builds.

### Live paired build after the fix

Both builds used the preserved deployed schema-6 input `.work/expansion/final/deployed-data.json` and current live sources; build 2 used build 1's public and state files. Each completed with exit 0 and passed `python3 -m scripts.update --check` against its exact public/state pair.

| Build | Generation | Elapsed / requests | Papers by source | Hot / 24h / New | Public raw / gzip; state raw / gzip |
|---|---|---|---|---|---|
| 1 | `523e528795ac38503f02653c8157a66a` | 102.397 s / 115 | 125 arXiv, 107 bioRxiv, 1 medRxiv, 26 Crossref (259) | 51 ok / 173 ok, both missing 0 / 104 | 261,760 / 67,658 B; 49,414 / 11,614 B |
| 2 | `8d398bc9e9d85b723280b0efe202e38d` | 100.804 s / 110 | 125 arXiv, 107 bioRxiv, 1 medRxiv, 51 Crossref (284) | 68 ok / 198 ok, both missing 0 / 104 | 289,463 / 75,424 B; 67,611 / 12,201 B |

Both builds read four 21,322-row Hugging Face snapshots, had 20 quiet arXiv RSS feeds, bioRxiv `ok` for 12 Dec with 104 New rows, and medRxiv quiet. Requests by provider were build 1 / build 2: Crossref 30/30, arXiv RSS and Atom 20+1/20+1, bioRxiv 10/6, medRxiv 0/0, HN 8/8, Bluesky 16/16, Hugging Face 9/9, OpenReview 20/20, and Semantic Scholar 1/1. Crossref returned 2 optional 404s in build 1 and 3 in build 2; views stayed `ok` with no missing rows in both. Public aliases were 0 in build 1 and 1 (the existing verified arXiv identity) in build 2; none of the six unsupported AACR DOI suggestions was made canonical. Both pairs were below the 1 MiB public gzip limit.

Exact commands:

```sh
PYTHONPATH=. python3 .work/expansion/final/run_instrumented.py --out .work/expansion/followup/build1/data.json --state-out .work/expansion/followup/build1/state.json --prev .work/expansion/final/deployed-data.json --allow-quiet-start
PYTHONPATH=. python3 .work/expansion/final/run_instrumented.py --out .work/expansion/followup/build2/data.json --state-out .work/expansion/followup/build2/state.json --prev .work/expansion/followup/build1/data.json --prev-state .work/expansion/followup/build1/state.json
python3 -m scripts.update --check .work/expansion/followup/build1/data.json --state .work/expansion/followup/build1/state.json
python3 -m scripts.update --check .work/expansion/followup/build2/data.json --state .work/expansion/followup/build2/state.json
```

### Current UI and offline suite

Served the current `site/index.html` with build-2 `data.json` and `state.json` on loopback in Chrome. Hot rendered its 30-row first page; 24h rendered 30 rows; New rendered 30 rows and reported bioRxiv `ok` for 12 Dec and medRxiv quiet. To check Saved compatibility, inserted a valid local Saved record under the historical journal key `doi:10.1103/physreve.82.031106`, reloaded, and observed the current UI resolve it to canonical arXiv `1006.4388` and render “Making Classical Ground State Spin Computing Fault-Tolerant”. One console 404 was the absent `/favicon.ico`; the app rendered the views and no data-load errors appeared.

- Focused: `python3 -m unittest tests.test_expansion_build -q` — **14/14 passed**.
- Full: `python3 -m unittest discover -s tests -v` — **110/110 passed**.
- Pair checks: both `python3 -m scripts.update --check ... --state ...` commands above returned `valid`.
- Whitespace: `git diff --check` — **passed**.

No transient partial view remained in the post-fix pair. The browser-only 404 for `/favicon.ico` is unrelated to the build and ranking data.
