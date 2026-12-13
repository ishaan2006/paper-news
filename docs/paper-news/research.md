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
