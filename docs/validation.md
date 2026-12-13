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
