<div align="center">

<img src="site/logo.svg" alt="Paper News algorithmic logo" width="120" height="120">

# Paper News

**A fast, zero-dependency front page for research papers gaining real attention while you were away.**

[![CI](https://img.shields.io/github/actions/workflow/status/ishaan2006/paper-news/paper-news.yml?style=flat-square&logo=github&label=CI%20%26%20Refresh&color=ff6600)](https://github.com/ishaan2006/paper-news/actions/workflows/paper-news.yml)
[![Live Site](https://img.shields.io/badge/Live-ishaan2006.github.io%2Fpaper--news-171717?style=flat-square)](https://ishaan2006.github.io/paper-news/)
[![Python](https://img.shields.io/badge/Python-3.12%2B%20%C2%B7%20Stdlib%20Only-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-5c5c56?style=flat-square)](LICENSE)

<h4>
  <a href="https://ishaan2006.github.io/paper-news/">Live Site</a> ·
  <a href="#preview">Preview</a> ·
  <a href="#views--field-filters">Views</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#how-ranking-works">Scoring</a> ·
  <a href="#quickstart">Quickstart</a> ·
  <a href="#sources--budgets">Sources</a> ·
  <a href="#documents">Documents</a>
</h4>

</div>

---

Paper News tracks measured net gains—not raw lifetime totals—across **arXiv**, **bioRxiv**, **medRxiv**, **OSF Preprints**, **PubMed**, **SSRN**, **Europe PMC**, and **DOI-linked journal papers** using Hugging Face Daily Papers votes, Hacker News points, Lobste.rs points, and Bluesky reactions, enriched with OpenReview venue badges, Semantic Scholar citations/TLDRs, OpenAlex broad-field topics and author IDs, and a retraction-integrity badge.

[Home](https://ishaan2006.github.io/paper-news/#home) mixes personal recommendations, essentials, rising papers, hidden gems and interdisciplinary work in a numbered list. Customize lets you set a default page, adjust density, display HF vote snapshots and optionally reduce repeats using locally stored title clicks. [Discover](https://ishaan2006.github.io/paper-news/#discover) provides topic controls and detailed ranking options. Use **Why this paper?** for score inputs and related research. For you and Catch up use local browser storage. Open [Hot](https://ishaan2006.github.io/paper-news/#hot) for the original attention ranking. [Design and promotion criteria](docs/research-discovery.md)

Subscribe to [Discover](https://ishaan2006.github.io/paper-news/discover.xml), [Quant](https://ishaan2006.github.io/paper-news/quant.xml) or [Interp](https://ishaan2006.github.io/paper-news/interp.xml).

Use Published to show works with a dated publication record from Crossref or OpenAlex. This does not certify peer review. Preprints includes preprint-server records without a confirmed publication. All papers includes records of uncertain status. The selection stays in this browser.

The refresh job sets `PN_CACHE_DIR=.upstream` outside the public site. GitHub Actions restores compressed commit-specific vote snapshots (366 days) and exact research-link queries (6 hours). The job trims the cache to 64 MiB. Live feed counters and retraction checks still refresh independently. Leave the variable unset to bypass this cache locally.

After a refresh, run `python3 -m scripts.discovery site/data.json`, then `python3 -m scripts.graph site/data.json` for optional links. Keep candidates.json and pilots.json outside the published site. The workflow caches rolling candidates and stores daily observation archives in Actions for 35 days. Public repository artifacts contain public research observations only.

For a blind comparison, download and unpack daily observations into a shared directory. Run `python3 -m scripts.benchmark observations --export blind.jsonl`, assign grades 0–3 per the design, and run `python3 -m scripts.benchmark observations --grades blind.jsonl`. Missing judgments leave the evaluation pending. Historical coverage depends on cache retention and provider availability.

- **Zero dependencies:** Python 3.12+ standard library only—no `pip install`, no `npm`, no build step.
- **Static & self-contained:** One static [`site/index.html`](site/index.html) client reading a validated public `data.json`, paired with a companion `state.json` and an RSS 2.0 `feed.xml` for Hot and New.
- **Reader-friendly:** Client-side search, collapsible abstract snippets on papers without a TLDR, system dark mode, `j`/`k`/`s`/`m`/`/`/`?` keyboard shortcuts, Open Graph link previews, and BibTeX/link export for saved papers.
- **Fail-safe freshness:** Missing or stale endpoints never fabricate gains or replace newer timestamps; failed feeds carry cleanly.

---

## Preview

<table>
  <tr>
    <td width="68%" valign="top">
      <img src="docs/assets/preview-desktop.png" alt="Paper News desktop view showing compact ranked tabs, field and topic filters, search, and research papers" width="100%">
    </td>
    <td width="32%" valign="top">
      <img src="docs/assets/preview-mobile.png" alt="Paper News mobile view at 390px width showing compact navigation and horizontally usable filter controls" width="100%">
    </td>
  </tr>
  <tr>
    <td align="center"><sub><strong>Desktop (1280px)</strong> · Ranked tabs, field and topic filters, search, TLDRs</sub></td>
    <td align="center"><sub><strong>Mobile (390px)</strong> · Responsive zero-overflow layout</sub></td>
  </tr>
</table>

---

## Views & Field Filters

| View | What it shows | Order |
|---|---|---|
| **Hot** | Papers with measured HF vote, HN point, Lobste.rs point, or Bluesky reaction gains (arXiv & DOI) | Weighted multi-source score (~6h window) |
| **24h** | Same sources, independently measured over a full day | Weighted multi-source score (24h window) |
| **Week** | Top movers measured over 7 days from rolling archive and story history | Weighted multi-source score (7-day window) |
| **Month** | Top movers measured over a 30-day archive baseline | HF vote gains (30-day window) |
| **3 Months** | Top movers measured over a 90-day archive baseline | HF vote gains (90-day window) |
| **6 Months** | Top movers measured over a 180-day archive baseline | HF vote gains (180-day window) |
| **Year** | Top movers measured over a 365-day archive baseline | HF vote gains (365-day window) |
| **New** | Announcements from all 20 arXiv archives + first postings from bioRxiv, medRxiv, OSF Preprints, PubMed, and Europe PMC (Research Square &amp; Preprints.org) + recent SSRN DOI registrations | Date descending, deterministic shuffle within a date |
| **Quant** | Quantitative finance plus related forecasting, econometrics, probability and optimization papers from ranked views and New | Finance first, then methods, deduplicated by paper |
| **Interp & Neuro** | ML interpretability and neurobiology papers aggregated across ranked views and New | Ranked views → New (deduplicated) |
| **Saved** | Browser-local bookmarks with full offline metadata, link snapshots &amp; BibTeX/link export | Last saved first |
| **Following** | Papers by authors you follow (browser-local) | Newest first |

- **Fields:** `All`, `Computing`, `Math & statistics`, `Physics`, `Biology`, `Medicine`, `Economics`, and `Engineering` across all ranked and announcement views.
- **CS & Tech:** `CS` (`cs.*`), `AI` (`cs.AI`), `ML` (`cs.LG`), `Cyber` (`cs.CR`), `NLP` (`cs.CL`), `Vision` (`cs.CV`), `Robotics` (`cs.RO`), `Software` (`cs.SE`), `Systems` (`cs.DC`), `Agents` (`cs.MA`), and `Graphics` (`cs.GR`).
- **Focus:** `ML Interp` · `Neurobio` (`focus:interp`, `focus:neuro`) topic filters across any view.
- **More:** `Math`, `Stats`, `Quantum`, `Astro`, `Bio`, plus a full subject & server-category dropdown.
- **Search & Shortcuts:** Instant browser search across titles, authors, abstracts, TLDRs, venues, and subjects (`/` to focus, `j`/`k` to move, `s` to save, `m` to toggle `More`, `o` to open, `?` for help), plus an RSS feed at [`feed.xml`](https://ishaan2006.github.io/paper-news/feed.xml).
- **Authors & institutions:** Every author name links to an author page (`#author+a:<name>[+aid:<OpenAlex ID>]`) listing their papers on Paper News, with co-authors, a best-rank summary, a Follow button, links to arXiv, dblp, Semantic Scholar, Google Scholar, OpenAlex and ORCID, and OpenAlex works/citation/h-index stats fetched on demand from that page only. The `+N` next to a name counts that author's other papers here. Institution pages (`#inst+i:<name>`) list papers with an author at that institution.

> [!NOTE]
> Signals measure activity on Hugging Face, Hacker News, Lobste.rs, and Bluesky—they say nothing about scientific quality, acceptance, or peer review. OpenAlex retraction flags are shown as an integrity signal, not a verdict.

---

## Architecture

Each hourly build gathers independent feeds and attention readings, paginates the Hugging Face snapshot history back to one year, consolidates verified identities, scores every available window, and atomically writes a generation-matched public/state pair (`data.json` + `state.json`) alongside `feed.xml`.

```mermaid
%%{init: {
  'theme': 'base',
  'themeVariables': {
    'primaryColor': '#181816',
    'primaryTextColor': '#f6f6ef',
    'primaryBorderColor': '#ff6600',
    'lineColor': '#8f4409',
    'secondaryColor': '#f6f6ef',
    'secondaryTextColor': '#181816',
    'tertiaryColor': '#fff0e4',
    'fontFamily': 'system-ui, -apple-system, sans-serif',
    'fontSize': '13px'
  },
  'flowchart': { 'curve': 'linear' }
}}%%
flowchart LR
    subgraph Feeds["Discovery & Attention"]
        A[arXiv RSS & Atom]
        B[bioRxiv, medRxiv, OSF, PubMed, SSRN, Europe PMC]
        C[HF Daily Papers]
        D[HN Algolia, Lobste.rs & Bluesky]
    end
    subgraph Context["Metadata & Identity"]
        E[Crossref & OpenAlex]
        F[OpenReview & Semantic Scholar]
    end
    Prev[(Previous data.json + state.json)] --> U[scripts.update]
    Feeds --> U
    Context --> U
    U -->|Atomic pair check| Pub[site/data.json]
    U -->|Matching generation| St[site/state.json]
    Pub --> UI[site/index.html]
```

---

## How Ranking Works

Hot, 24h, and Week combine source gains measured within their windows, normalized relative to each source's 90th-percentile mover:

```text
score    = Σ  weight[s] · log(1 + gain[s]) / log(1 + scale[s])
scale[s] = max(floor[s], 90th-percentile positive gain of source s in this build)
```

| Source | Gain measured inside window | Weight | Floor |
|---|---|---:|---:|
| **`hf`** | Net HF Daily Papers votes gained | `1.0` | `5` |
| **`hn`** | Net HN points gained by stories linking to the paper | `0.8` | `20` |
| **`lobsters`** | Net Lobste.rs points gained by stories linking to the paper | `0.6` | `10` |
| **`bsky`** | Net Bluesky likes + reposts + quotes gained by posts linking to the paper | `0.5` | `10` |

<p align="center">
  <img src="docs/assets/scoring-curve.svg" alt="Weighted log1p attention score curves for Hugging Face, Hacker News, Lobste.rs, and Bluesky" width="760">
</p>

- **Log-scaled & multi-source:** A single viral spike cannot swamp everything, and papers rising across multiple communities outrank single-source spikes.
- **Self-verifying:** Every ranked row publishes its raw `gains`, and each view publishes its `scales`, so `--check` recomputes and verifies every score.
- **Long-range views:** Month, 3 Months, 6 Months, and Year use HF vote gains only. HF has archive snapshots across the full year. HN, Lobste.rs, and Bluesky keep 178 hours of sampled counters. The companion state also records positive changes by UTC observation day for up to 366 days (10 MiB budget). These daily changes do not measure net gains and do not affect scores.

<details>
<summary><strong>Deep dive: HF intervals, HN/Lobste.rs/Bluesky baselines, paper identity &amp; coverage biases</strong></summary>

- **HF gains & longer intervals:** Each build selects real archive revisions (`T` within 3h, optional interior `P` within 2h of `T`, and baselines near 6h / 24h / 7d / 30d / 90d / 180d / 365d). Gain is `total(T) - count(earliest reading)`. Longer baselines are selected only when a matching archive snapshot and at least 90% of its paper IDs remain available at `T`.
- **HN, Lobste.rs and Bluesky gains:** For Hot, 24h, and Week, a story or post's gain is `current - stored reading nearest baseline`. If absent from the baseline reading, only stories/posts created strictly *after* the baseline count from zero; older posts are skipped so pre-window popularity never leaks in. These sources are excluded from Month–Year because their stored readings do not span those baselines.
- **Paper identity & aliases:** arXiv papers keep bare IDs (`2612.00001`); other works use `doi:<lowercase DOI>` (with `10.48550/arXiv.*` mapped back to bare arXiv IDs). Identities are merged only on explicit source assertions (bioRxiv/medRxiv `published` DOI, Crossref preprint relations, or Semantic Scholar external IDs) and grouped *before* computing gains and scales.
- **Coverage biases:** HF Daily Papers concentrates in AI/ML (`cs`); HN overlaps little with HF (14 of 73 HN arXiv links on 13 Dec were HF-tracked) and surfaces broader technical/physics/bio links; Lobste.rs adds computing, security, science and AI discussion; Bluesky adds broad preprint and journal discovery. New covers arXiv plus six preprint/journal feeds, not every server.
- **Integrity badge:** OpenAlex retraction flags exclude papers and confirmed aliases from ranked lists. New retains the warning. Previously observed flags persist through lookup failures.
- **Saved papers:** Stored locally under `localStorage` key `paper-news:saved:v1` with a full paper snapshot so bookmarks still render when offline or after leaving the feed. Nothing leaves the browser.
- **Authors:** Papers carry an optional `people` field (`ids` aligned 1:1 with the comma-split `authors` string, capped at 50; `orcid`; up to 5 `institutions`) from OpenAlex `authorships`. Matching is by normalized name, then surname and first initial within two positions. Unresolved papers (OpenAlex lags new arXiv papers by about a week) retry in a rotating window of 500 per build and fall back to exact-name matching on the site. Followed authors live under `localStorage` key `paper-news:following:v1`.

</details>

---

## Quickstart

Run any command from the repository root (Python 3.12+):

```sh
# 1. Run the offline test suite
python3 -m unittest discover -s tests -v

# 2. Run a live source probe (reads endpoints, never publishes)
python3 -m scripts.update --probe

# 3. Build a validated public/state pair locally
python3 -m scripts.update --out site/data.json --state-out site/state.json --allow-quiet-start
python3 -m scripts.update --check site/data.json --state site/state.json

# 4. Serve locally
python3 -m http.server 8000 --bind 127.0.0.1 --directory site
```

<details>
<summary><strong>Offline UI preview &amp; 14-day historical replay commands</strong></summary>

#### Preview without network access

Splits the internal test fixture into a valid public/state pair and serves it locally:

```sh
mkdir -p .work/preview
cp site/index.html site/logo.svg .work/preview/
python3 - <<'PY'
import json
from pathlib import Path
from scripts.update import split_artifact
from scripts.validation import validate_pair

internal = json.loads(Path("tests/expected.json").read_text(encoding="utf-8"))
public, state = split_artifact(internal)
validate_pair(public, state)
Path(".work/preview/data.json").write_text(json.dumps(public, ensure_ascii=False) + "\n", encoding="utf-8")
Path(".work/preview/state.json").write_text(json.dumps(state, ensure_ascii=False) + "\n", encoding="utf-8")
PY
python3 -m scripts.update --check .work/preview/data.json --state .work/preview/state.json
python3 -m http.server 8000 --bind 127.0.0.1 --directory .work/preview
```

Open `http://127.0.0.1:8000/#hot`. Exit codes: `0` for valid/degraded pair, `1` for invalid data or failed check, `2` for CLI misuse.

#### Historical replay (`HOT_HOURS = 6`)

```sh
python3 -m scripts.replay --days 14 --cache .work/replay --out .work/report.json
python3 -m scripts.replay --days 14 --cache .work/replay --out .work/offline.json --offline
```

Measured 29 Nov – 13 Dec 2026: **99.7%** tick availability, **99.85%** metadata coverage, **140** leader pairs, **100%** weekday breadth, and a median **+1h** lead over 24h. See [docs/validation.md](docs/validation.md).

</details>

---

## Sources & Budgets

| Source | Role | Per-build budget |
|---|---|---|
| [HF Daily Papers Stats](https://huggingface.co/datasets/hysts-bot-data/daily-papers-stats) | Counter history commits (`T`, `P`, Hot, 24h, Week, Month, 3 Months, 6 Months, Year) | ≤ 350 Hub calls |
| `rss.arxiv.org/rss/{archive}` | New announcements across all 20 archives | 20 feeds (serialized ≥ 3s apart) |
| `arxiv.org/src/` | Resolve likely custom TeX commands in titles, abstracts and summaries. Only simple, unambiguous, argument-free definitions are used. Results are cached per paper version. | ≤ 5 archives per refresh within the arXiv budget, 8 MiB each |
| `export.arxiv.org/api/query` | Missing metadata for arXiv movers | ≤ 25 Atom batches (≤ 60 total arXiv calls) |
| [bioRxiv / medRxiv API](https://api.biorxiv.org/) | First postings (`New`) & preprint DOI metadata | ≤ 20 calls per server |
| [OSF Preprints API](https://api.osf.io/v2/preprints/) | First postings (`New`) from PsyArXiv, SocArXiv and EdArXiv | 3 provider queries (≤ 25 each) |
| SSRN via Crossref | `New` by DOI registration date | Today and yesterday UTC, refreshed each build (up to 6 pages of 500 registrations) |
| [PubMed E-utilities](https://www.ncbi.nlm.nih.gov/books/NBK25497/) | `New` preprints and flagship journal articles | 1 esearch + 1 esummary (≤ 100 IDs) |
| [Europe PMC REST](https://europepmc.org/RestfulWebService) | `New` Research Square &amp; Preprints.org preprints | ≤ 3 cursor pages (≤ 150 items) per day |
| [HN Algolia](https://hn.algolia.com/api), [Lobste.rs](https://lobste.rs/) & [Bluesky Search](https://docs.bsky.app/docs/api/app-bsky-feed-search-posts) | Attention gains across supported paper/publisher domains | 12 HN + 6 Lobste.rs + 24 Bluesky searches, with up to 2 extra latest pages per domain when available |
| [Crossref](https://www.crossref.org/documentation/retrieve-metadata/rest-api/) & [OpenAlex](https://docs.openalex.org/) | Journal metadata, preprint links, field topics, abstract snippets, author IDs, fallback citation counts and retraction flags | ≤ 30 Crossref DOIs + OpenAlex batches of 50. Metrics cover ranked papers, DOIs and up to 500 rotating New arXiv papers |
| [OpenReview](https://api2.openreview.net) & [Semantic Scholar](https://api.semanticscholar.org/api-docs/) | Venue badges, citations & TLDRs (non-ranking) | ≤ 20 OpenReview + 1 S2 batch (≤ 500 IDs, uses `S2_API_KEY`). Both interleave ranked and New-only candidates 4 to 1 when available |
| [HF Daily Papers Code](https://huggingface.co/datasets/hysts-bot-data/daily-papers) | Optional validated GitHub repository links | Once per UTC day |

---

## Release & Operations

The workflow at [`.github/workflows/paper-news.yml`](.github/workflows/paper-news.yml) runs offline tests on pushes/PRs and an hourly refresh at `:17 UTC`, deploying `site/` as one GitHub Pages artifact when `PAPER_NEWS_PUBLISH=true`.

<details>
<summary><strong>Release checklist &amp; recovery procedures</strong></summary>

#### Release
1. **Settings → Pages → Build and deployment → Source:** `GitHub Actions` (confirm `github-pages` environment permits `main`).
2. Set repository variable `PAPER_NEWS_PUBLISH=true` (and optional secret `S2_API_KEY` for Semantic Scholar) and dispatch the workflow from `main`.
3. Verify `./data.json`, `./state.json` (matching `generation` and `generated_at`), and `#new+field%3Abiology`.

#### Recovery
- **Bad deployment:** Unset `PAPER_NEWS_PUBLISH`, revert via a reviewed commit, and rerun tests.
- **Corrupt/incompatible pair:** Run one cold build without `--prev` / `--prev-state`, validate with `--check site/data.json --state site/state.json`, then restore paired `--prev` reads.
- **Stale page:** Check the latest workflow run's selected SHAs and source statuses; dispatch manually if cron slipped, or save failing sanitized payloads under `tests/` before fixing a parser.

</details>

---

## Documents

- [Architecture & Specification](docs/paper-news-architecture.md)
- [Multi-Source Expansion Plan](docs/paper-news/expansion-plan.md)
- [Validation Evidence & Measurements](docs/validation.md)
- [Research Notes](docs/paper-news/research.md)

## License & Attribution

[MIT](LICENSE) · Retains the notice of the Repo News code it adapts. Vote data comes from [hysts-bot-data](https://huggingface.co/hysts-bot-data). Paper metadata comes from [arXiv](https://arxiv.org/) (thank you to arXiv for use of its open access interoperability), bioRxiv, medRxiv, OSF, PubMed, SSRN, Europe PMC, Crossref, OpenAlex, OpenReview, and Semantic Scholar. Paper News links to original sources and never hosts PDFs.
