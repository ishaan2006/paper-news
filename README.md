# Paper News

A fast front page for one question: **which arXiv papers started getting attention while I was away?**

Each ranked entry shows the net change in Hugging Face Daily Papers votes over a real, stated observation interval, plus a link to the paper on arXiv. A separate New view lists the latest arXiv announcements from every archive, from `astro-ph` to `stat`, so new papers are discoverable before anyone votes on them.

| View | What it shows | Order |
|---|---|---|
| Hot | Papers with any arXiv subject that gained HF votes, HN points or Bluesky reactions | Weighted attention score over about 6 hours |
| 24h | Same eligibility, independent endpoints | Weighted attention score over about a day |
| New | Latest nonempty announcement edition of each of the 20 arXiv archives | Date descending, deterministic shuffle within a date |
| Saved | Your local bookmarks | Last saved first |

Votes measure activity on Hugging Face. They say nothing about scientific quality, acceptance, citations or peer review.

## Requirements

Python 3.12 or later, standard library only. No npm, no pip install, no build step. The site is one static `index.html` plus a generated `data.json`.

## Commands

Run from the project root.

```sh
python3 -m unittest discover -s tests -v                          # offline test suite
python3 -m scripts.update --probe                                 # live source probe, never publishes
python3 -m scripts.update --out site/data.json                    # cold build
python3 -m scripts.update --out site/data.json --allow-quiet-start  # first build while arXiv is quiet (weekends)
python3 -m scripts.update --out site/data.json --prev site/data.json   # incremental build
python3 -m scripts.update --check site/data.json                  # offline validation of an artifact
python3 -m http.server 8000 --bind 127.0.0.1 --directory site     # serve locally
```

Exit codes: 0 for a validated complete or explicitly degraded artifact, 1 for unusable data or a failed check, 2 for command misuse. `--prev` accepts a local path or an HTTPS URL and is valid only with `--out`.

### Preview without network access

```sh
mkdir -p .work/preview
cp site/index.html .work/preview/index.html
cp tests/expected.json .work/preview/data.json
python3 -m http.server 8000 --bind 127.0.0.1 --directory .work/preview
```

Open `http://127.0.0.1:8000/#hot`. The fixture is dated 11 December 2026, so the page correctly reports "Vote data delayed" on later dates.

### Historical replay

```sh
python3 -m scripts.replay --days 14 --cache .work/replay --out .work/report.json
python3 -m scripts.replay --days 14 --cache .work/replay --out .work/offline.json --offline
```

Replay pins every input by commit and SHA-256, caches each snapshot once and reproduces the same report offline. It downloads roughly 0.6 GB for 14 days. Never run it on every push.

**Current decision: Hot = 6 hours** (`HOT_HOURS = 6` in `scripts/update.py`). Measured over 29 Nov to 13 Dec 2026: 99.7% tick availability, 99.85% metadata coverage, 140 leader pairs, 100% weekday breadth and a median lead of one hour over the 24h list. See [docs/validation.md](docs/validation.md).

## Sources and limits

| Source | Use |
|---|---|
| [hysts-bot-data/daily-papers-stats](https://huggingface.co/datasets/hysts-bot-data/daily-papers-stats) | Counter history. Each commit is a snapshot of HF Daily Papers vote totals. |
| `rss.arxiv.org/rss/{archive}` for all 20 archives (`ARCHIVES` in `scripts/arxiv.py`) | New announcements and fresh metadata. One feed per archive, because combined feeds stop at 2000 items. |
| `export.arxiv.org/api/query` | Metadata for movers not in the current RSS editions, batches of 50 |
| [hysts-bot-data/daily-papers](https://huggingface.co/datasets/hysts-bot-data/daily-papers) | Optional GitHub code links, at most once per UTC day |
| [Bluesky search](https://docs.bsky.app/docs/api/app-bsky-feed-search-posts) (`api.bsky.app`, no login) | Optional ranking signal. Two calls per build: the latest 100 and top 100 posts linking to arxiv.org. Unauthenticated search serves first pages only (page 2 returns 403, date filters are rejected). Reactions (likes + reposts + quotes) are kept for 26 h in `history.bsky`, keyed by a hash of the post URI. |
| [OpenReview search](https://api2.openreview.net) | Optional venue badge, not used for ranking. Exact-title search for ranked papers, at most 20 per build, each paper re-checked once per UTC day, no retries (the search endpoint rate-limits in bursts). Listing endpoints require a bot challenge and are not used. |
| [Semantic Scholar batch API](https://api.semanticscholar.org/api-docs/) | Optional citation count, TLDR and link for ranked papers, not used for ranking. One `POST /graph/v1/paper/batch` per build for ranked papers not checked that UTC day (≤500 `ARXIV:` IDs). Works without a key on the shared public pool (frequent 429s: 6 spaced attempts). With the `S2_API_KEY` repository secret it sends `x-api-key` (3 attempts). |
| [HN Algolia search](https://hn.algolia.com/api) | Optional ranking signal. One call per build for Hacker News stories linking to arXiv in the last 7 days. Points are kept for 26 h in `history.hn` so gains are measured inside each window. |
| `huggingface.co/api/daily_papers` | Probe comparison only |

Per hourly build, including retries: 30 Hub requests, 60 arXiv requests (20 RSS feeds plus up to 25 Atom batches and retries), 20 minutes. All arXiv requests are serialized at least 3 seconds apart, per the [arXiv API terms](https://info.arxiv.org/help/api/tou.html). Retries cover timeouts, connection errors, 408, 429 and 5xx, at most two extra attempts, honoring Retry-After.

## How ranking works

**Weighted score.** Each source's gain inside the window is turned into units and summed:

```
score = Σ  weight[s] · log(1 + gain[s]) / log(1 + scale[s])
scale[s] = max(floor[s], 90th-percentile positive gain of source s in this build)
```

| Source | Gain inside the window | Weight | Floor |
|---|---|---|---|
| `hf` | HF votes gained (below) | 1.0 | 5 |
| `hn` | HN points gained by stories linking to the paper | 0.8 | 20 |
| `bsky` | Bluesky likes + reposts + quotes gained by posts linking to the paper | 0.5 | 10 |

- **Weights are static** (`WEIGHTS` in `scripts/ranking.py`) and express how much each source is trusted.
- **Scales are dynamic**: a gain equal to the source's top 10% right now is worth one unit, whatever the source's units are.
- The log keeps one viral spike from swamping everything.
- The floors stop a quiet source from making a tiny gain look like a top mover.
- Papers that rise on several sources rank above single-source papers.
- Ties fall back to HF gain, then ID.
- Every row publishes its raw `gains`, and each view publishes its `scales`, so `--check` recomputes and verifies every score.

**HN and Bluesky gains.** A story's or post's gain is its count now minus its count in the stored reading nearest the baseline. If there is no reading, a story posted after the baseline counts from zero; an older story is skipped, because its earlier points are unknown. HN failing never blocks a build: it just contributes nothing that hour.

**HF gains.**

For each view the build picks real archive revisions: the latest revision `T` (no older than 3 hours), an optional previous reading `P` up to 2 hours before `T`, and a baseline closest to 6 hours (Hot) or 24 hours (24h) before `T`, within one hour of tolerance.

A paper's gain is `total at T − count at its earliest available reading` among the baseline and the interior readings. There is no extrapolation and no summing of increments: a series 40 → 55 → 41 gains one vote. A first-ever reading is never a gain. This HF gain is the `hf` input to the score above.

**Shorter intervals.** If a paper is absent from the baseline but present at an interior reading, its gain is measured from that later reading. The page shows the actual span, for example "+7 HF votes in 1h", labeled "Shorter history".

**Failures never fake freshness.** If a comparison cannot be made, the previous view is carried with its original timestamps, rows and missing count. A fresh reading older than the published one is never used. If fewer than 90% of the baseline papers are present at `T`, that comparison is rejected.

## Coverage biases

- HN overlaps little with HF (on 13 Dec, 14 of 73 HN arXiv papers were HF-tracked), so HN mostly adds papers HF misses rather than reordering HF's list.
- HF Daily Papers attention concentrates in AI and ML. Hot and 24h include any arXiv subject, but in practice they are mostly `cs`; physics, math and biology papers rarely get HF votes. New is the full-coverage view.
- Eligibility uses any arXiv classification, including secondary listings. Subject filters match a class (`cs.LG`) or a whole archive (`math`). Current arXiv classifications are used, and they can differ from historical ones.
- Revision times approximate collection times. Individual vote timestamps are not available.

## Saved papers

Saves live only in this browser profile and origin, under `localStorage` key `paper-news:saved:v1`. Nothing is sent to a server. Saved papers remain readable after they leave the feed. If storage is blocked, saves last for the tab and the page says so.

## Release

The workflow at `.github/workflows/paper-news.yml` runs the offline tests on pull requests and pushes, and an hourly build at minute 17. **Publishing is off** until the repository variable `PAPER_NEWS_PUBLISH` is set to the literal `true`. With it unset, every run is a cold shadow build that validates without deploying.

To release (owner authorization required):

1. Settings → Pages → Build and deployment → Source: GitHub Actions. Confirm the `github-pages` environment permits `main`.
2. Set the Actions variable `PAPER_NEWS_PUBLISH=true` and dispatch the workflow manually from `main`. A first 404 on the previous `data.json` is allowed.
3. Check the home page, `./data.json` and `#new+cs.CL`. Confirm the next scheduled run reads the previous data.

### Recovery

- **Bad deployment:** unset `PAPER_NEWS_PUBLISH` first. Revert to the last good revision through a reviewed change and rerun the tests.
- **Corrupt or incompatible public JSON:** run one reviewed cold build without `--prev`, validate, then restore normal previous-data reads.
- **Stale page:** check the last successful workflow run, its selected SHAs and source statuses. For a delayed schedule, dispatch once manually. For rate limits, wait for the reset. For malformed input, keep the previous deployment, save a minimal sanitized failing response under `tests/` and fix the parser.
- **Archive permanently unavailable:** follow section 8.3 of the architecture. Never switch modes because of a single failed refresh.

## Documents

- [Architecture and specification](docs/paper-news-architecture.md)
- [Research notes](docs/paper-news/research.md)
- [Validation evidence](docs/validation.md)

## License and attribution

MIT, see [LICENSE](LICENSE). Retains the notice of the Repo News code it adapts. Vote data comes from the [hysts-bot-data](https://huggingface.co/hysts-bot-data) Hugging Face datasets. Paper metadata comes from [arXiv](https://arxiv.org/); thank you to arXiv for use of its open access interoperability. Paper News links to arXiv for every paper and does not host PDFs. No endorsement by Hugging Face or arXiv is implied.
