# Paper News research notes

12 December 2026. The [build specification](../paper-news-architecture.md) owns implementation decisions.

## What the research changed

### An archive makes recent gains practical

[Hugging Face Daily Papers](https://huggingface.co/papers/trending) already has a trending view. The [live API](https://huggingface.co/api/daily_papers) and [client implementation](https://github.com/huggingface/huggingface_hub/blob/main/src/huggingface_hub/hf_api.py) expose a current vote count, paper ID, and optional project information. A date selects a list of papers. Fetching yesterday’s list today does **not** establish how many votes each had yesterday.

The useful discovery is [hysts-bot-data/daily-papers-stats](https://huggingface.co/datasets/hysts-bot-data/daily-papers-stats). This independent CC0 dataset records cumulative votes and comments by arXiv ID. Its maintainer reports roughly hourly revisions since March 2024, with gaps. At review time the viewer showed around 21,000 rows in a 1.7 MB file. Four snapshots would cost roughly 7 MB per build before caching. That buys a comparison across the whole tracked set, including older papers that suddenly attract interest.

[Paper Pulse](https://huggingface.co/datasets/tardellirs/paper-pulse-data) turns those revisions into time series. Two examples from its dataset viewer show why the choice of metric matters.

| Paper | End of listing day | End of next day | Net change |
|---|---:|---:|---:|
| [CADEvolve](https://arxiv.org/abs/2602.16317) | 19 | 24 | +5 |
| [LIMO](https://arxiv.org/abs/2502.03387) | 18 | 33 | +15 |

These are different listing dates, compared at the same stage of each paper’s history. They illustrate the calculation. They do not validate a six-hour window. The same dataset shows [S-Space](https://arxiv.org/abs/2610.13527) going from 294 votes on day three to 270 on day seven. Preserve decreases and compute the signed difference between endpoints. Adding only positive increments would overstate attention.

### Projects worth borrowing from

| Project | What to take into Paper News |
|---|---|
| [amarcu/ai-paper-digest](https://github.com/amarcu/ai-paper-digest) | Its broad arXiv intake and smaller HF highlights solve different reader needs. Keep both paths independent. |
| [Omen-bit/ai-paper-daily](https://github.com/Omen-bit/ai-paper-daily) and its [methodology](https://omen-bit.github.io/ai-paper-daily/methodology.html) | Publish how scores work and replay historical signals against simpler rankings. Leave its multi-source weights out of the first experiment. |
| [huggingface/paperswithcode](https://github.com/huggingface/paperswithcode) | Make code one click away. A paper may share a repository with many others, so its stars cannot reliably be assigned to that paper. |
| [karpathy/arxiv-sanity-lite](https://github.com/karpathy/arxiv-sanity-lite) | If readers eventually want recommendations, compare a simple abstract-based similarity model against topic filters first. |

### What the studies support

- Wu and Huberman’s [Novelty and Collective Attention](https://arxiv.org/abs/0704.1158) found that attention on Digg faded over time. Measure the relevant timescale on HF before importing Repo News’s decay exponent.
- Haque and Ginsparg’s [Positional Effects on Citation and Readership in arXiv](https://arxiv.org/abs/0907.4740) found visibility effects in physics announcements. Keep New independent of votes and use a stable shuffle within each announcement day. The study gives no estimate for today’s CS feed.
- [Effects of Research Paper Promotion via ArXiv and X](https://arxiv.org/abs/2401.11116) reports differences in reach associated with promotion in CS and physics. Label the signal as **attention on Hugging Face**. Avoid claims about rigor, peer review or future impact.

## Source checks

- The [Hub client](https://github.com/huggingface/huggingface_hub/blob/main/src/huggingface_hub/hf_api.py) reads commit id, date and title. Its [pagination implementation](https://github.com/huggingface/huggingface_hub/blob/main/src/huggingface_hub/utils/_pagination.py) follows the next link. The [download guide](https://huggingface.co/docs/huggingface_hub/en/guides/download) shows how to pin a complete commit hash. See the [statistics file](https://huggingface.co/datasets/hysts-bot-data/daily-papers-stats/blob/main/data.json), [metadata table](https://huggingface.co/datasets/hysts-bot-data/daily-papers) and [rate limit documentation](https://huggingface.co/docs/hub/en/rate-limits).
- The [arXiv serializer](https://github.com/arXiv/arxiv-feed/blob/develop/feed/serializers/serializer.py) emits the versioned GUID. Its [extensions](https://github.com/arXiv/arxiv-feed/blob/develop/feed/serializers/extensions.py) define the announcement namespace and creator string. Check the [feed guidance](https://info.arxiv.org/help/rss.html), [RSS fields](https://info.arxiv.org/help/rss_specifications.html), [Atom manual](https://info.arxiv.org/help/api/user-manual.html) and [terms](https://info.arxiv.org/help/api/tou.html).
- GitHub documents [custom Pages deployments](https://docs.github.com/en/pages/getting-started-with-github-pages/using-custom-workflows-with-github-pages) and [schedule delays](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule).
- The [Paper Pulse data files](https://huggingface.co/datasets/tardellirs/paper-pulse-data/tree/main) provide an independent sanity check. Its hourly slice is restricted to recently featured papers. It cannot validate older resurgences. Attribute Paper Pulse if using its derived series and observe the dataset card’s license. Production uses upstream observations.
- For a later CS coverage experiment, sample [Hacker News story search](https://hn.algolia.com/api) for two weeks, validate direct arXiv URLs and count incremental papers by subject. Only propose a separate discussion feed after reporting the overlap. Combining HN points and HF votes would obscure the units.

Reviewed public documentation, source excerpts, dataset previews and an HF API response. The environment could not fetch pinned historical files or the production RSS feeds directly. No results from a historical replay, real deployment or load test are claimed.

## Additional data sources (checked 2026-12-13)

Question: which sources beyond HF Daily Papers and arXiv are worth adding? Each candidate below was checked against its documentation and, where marked, called live on 2026-12-13. Principle: keep units separate. A discussion signal is shown beside a paper and never mixed into the vote score.

| Rank | Source | Signal | Access | Measured or documented | Verdict |
|---|---|---|---|---|---|
| 1 | [Hacker News Algolia API](https://hn.algolia.com/api) | Points and comments on stories linking to arXiv | Free, no key, about 10,000 requests/hour per IP | Live: 75 arXiv stories in 7 days, 4 with ≥20 points (top: 223, 195, 179). One `search_by_date` call with `numericFilters=created_at_i>…` covers a week. | **Adopted.** Shown as an "HN" link on matching papers. |
| 2 | Bluesky `app.bsky.feed.searchPosts` with `q=domain:arxiv.org` | Share counts, likes, reposts | Free without auth on `api.bsky.app` only; `public.api.bsky.app` returned 403 | Live: 100 posts in about 17 h on a Saturday, 262 likes in total. Paged with a cursor. | Next candidate. The volume is small, and unauthenticated search could be locked down. [Jetstream](https://bsky.network/docs/jetstream/) needs a long-running socket, and its history replay needs auth, so it doesn't fit an hourly batch job. Background: [How is science discussed on Bluesky?](https://arxiv.org/abs/2507.18840), [Paper Skygest](https://arxiv.org/abs/2601.04253). |
| 3 | More arXiv archives | Coverage for New | Same RSS | `cs` on 11 Dec: 830 new, 93 cross, 458 replacements | **Adopted** (schema 2): one feed per archive, because [combined feeds cap at 2,000 items](https://info.arxiv.org/help/rss.html). |
| 4 | [bioRxiv / medRxiv API](https://api.biorxiv.org/) | Non-arXiv preprints | Free, no key | Live: 597 bioRxiv papers on 10–11 Dec | Possible later for New. It has no attention signal, and non-arXiv IDs would need a schema change. |
| 5 | [Semantic Scholar Graph API](https://api.semanticscholar.org/api-docs/) | Citations, TLDRs | Shared keyless pool; a free key gives 1 request/s; batch of 500 IDs | Live: keyless calls returned 429 twice | Not useful for Hot, since new papers have about 0 citations. Only for a future "this month" view, with a key stored as an Actions secret. |
| 6 | [OpenReview API v2](https://docs.openreview.net/) | Venue status, review scores | Public for open venues | Not called | Seasonal (around ICLR/NeurIPS). A possible badge later. |

Rejected:

- **Crossref Event Data**: shut down on 23 April 2026.
- **Reddit Data API**: closed to new applications since 31 Oct 2026, and the free tier ends in March 2027.
- **GitHub stars**: HF trending already ranks by 24 h star velocity (since 11 Dec 2026). Adding stars would count the same signal twice, and the spec already excludes star weighting.
- **OpenAlex**: needs an API key and charges per use, and its metadata duplicates arXiv.
- **Altmetric Details Page API**: the fetch and counts endpoints need a key, which is commercial or granted on request for non-commercial use.
- **alphaXiv**: no public API was found (a guessed endpoint returned 404). It is reachable only through its own MCP integrations.
- **X/Twitter API**: paid. Current pricing was not checked.

### HN integration as built

- One GET per build: `search_by_date?query=arxiv.org&restrictSearchableAttributes=url&tags=story&numericFilters=created_at_i>{now−7d}&hitsPerPage=1000`.
- Accepts story URLs on `arxiv.org`, `www.arxiv.org` and `export.arxiv.org` with `/abs/`, `/pdf/` or `/html/` followed by a modern ID. Other hosts, legacy IDs and stories without a URL are ignored.
- Per paper it keeps the story with the most points, ties broken by most comments, then lowest story ID.
- Only papers already in a published view get an `hn` value. HN never adds rows or changes ranking.
- On failure, each paper keeps its previous `hn` value. The source is optional and never blocks a build.
- Open questions: how much overlap there is with HF-tracked papers (measure over two weeks), and whether a separate "Discussed" view is worth a schema change.
- First overlap measurement (2026-12-13, Sunday): HN had 73 distinct arXiv papers in 7 days. 14 of them are in the HF counter table of 21,322 papers, and only 1 of the 4 stories with ≥20 points is. No paper in that day's Hot or 24h had an HN story. HN and HF mostly surface different papers, so HN links will appear mainly on New rows once the weekday all-archive edition is published. This supports showing HN as a separate signal and a possible future "Discussed" view, not as a ranking input.
- **Decision update (2026-12-13):** at the owner's request, HN now feeds the ranking through the weighted score described in the README. Units are still never added raw: each source's gain is normalized to its own p90 mover. Each row keeps the raw per-source gains, so the original "keep units separate" concern is handled by making the conversion explicit and verifiable. Bluesky would join as a third source at a lower weight once added.
- **Bluesky and OpenReview, as built (2026-12-13):**
  - Bluesky's unauthenticated search serves only first pages (page 2 returns 403, `since`/`until` are rejected). The build therefore reads the latest 100 and top 100 posts and tracks each post's reactions in a 26 h history. Announcement bots (e.g. `arxiv-cs-ai.bsky.social`) post every paper with zero engagement, so they add nothing.
  - Measured 13 Dec: 100 latest posts covered about 17 h, from 47 authors, and 27 had any engagement.
  - OpenReview listing endpoints answer anonymous calls with "Challenge verification required" (a bot check), which is not worked around. `notes/search` is open, so ranked papers are matched by exact normalized title.
  - First live run: 1 of 40 ranked papers matched (an ICLR 2026 Poster). Spot checks showed real misses: arXiv titles that differ from the submission title, and trending papers that are not on OpenReview.
  - The search endpoint returned bursty 429s at 2 s spacing, so OpenReview is never retried, stops after 3 failures and is capped at 20 lookups per build.
- **Semantic Scholar:** not built yet. It needs an API key requested at https://www.semanticscholar.org/product/api#api-key-form, stored as an Actions secret.
- **Semantic Scholar, as built (2026-12-13):** a keyless batch POST works on the shared pool, but about 1 call in 3 succeeds, so keyless calls get 6 spaced attempts. A key has been requested. Once it is stored as the `S2_API_KEY` Actions secret, the workflow sends it with no code change. The request plan matches the key application: one batch per hourly build, each ranked paper at most once per UTC day.
