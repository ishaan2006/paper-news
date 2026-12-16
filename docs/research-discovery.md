# Paper News research discovery engine

Decision proposal · 16 December 2026 · No production changes

**Build Discover alongside Hot.** Hot answers “What is gaining attention?” Discover answers “Which papers deserve a closer look in my area, including work I would otherwise miss?” Preserve New as a chronological control. Keep existing links, RSS feeds, saved papers and follows working. Start with an opt-in view and make a default change only after the comparison below.

## What we know

Local live-data build at 2026-12-16 13:05:54 UTC, before the final subject and abstract fallback pass. Reproduce these counts by grouping the first 20 rows of each view by the keys of `gains`, then joining New IDs to `papers`. This is one observation, insufficient to tune weights.

| Observation | Decision |
|---|---|
| 4,619 papers, 3,928 in New, 26 healthy feeds | Start with the existing candidate pool. Measure distinct papers gained by every additional feed. |
| 15 of the Hot top 20, 17 of the 24h top 20 and 19 of the Week top 20 had only HF gains | Compare within fields and make room for strong topical matches before they receive votes. |
| 1,220 New papers lacked broad fields | Preserve unclassified candidates and report their exposure separately. The subsequent enrichment check recovered 428 SSRN classifications. |
| 976 SSRN registrations, 150 Europe PMC results | Keep registration and publication dates distinct. Check pagination, caps and unique additions before calling a feed complete. |
| 1,367 New papers had a citation count, including measured zeros. Only seven had repository links after enrichment | Show provenance. Keep these signals out of initial ranking. |
| Public JSON 4.74 MB, state 0.71 MB, both uncompressed | Keep the first experiment static. Load historical indexes and graph data only on demand. |

## Reader experience

1. **Discover** opens on a balanced list with a time range, field chips and a compact “Why this paper?” control. Allow a focused topic or a broad cross-field selection. Return to the same filters and position after reading.
2. **Topic feeds** keep Quant and Interp & Neuro accessible from the existing navigation. Reuse the same filters for New, Hot and Discover. Preserve existing hashes. Add a shareable `#discover` route for public filters. Keep private interests out of URLs.
3. **Paper detail** groups preprint, revisions and published versions. Show abstract, dates, verified author matches, scholarly citations by provider, supporting artifacts, discussion links, corrections and retraction warnings. Distinguish an abstract excerpt from a generated TLDR. Link each factual claim to its record.
4. **Explore** starts at any paper. Offer similar methods, papers it references, later work citing it and related datasets. Show the reason for each edge. Use text similarity when reference data is unavailable and label that relationship accurately.
5. **For you** is opt-in. Let readers follow topics, authors and saved searches, mark a paper useful, hide a topic or mute an author, inspect the reasons and reset preferences. Compute locally. Keep a visible path back to the global feed.
6. **Catch up** shows releases since the last visit, new versions of saved papers and new citations found for them. On first visit offer the past week. Publish static topic RSS feeds. Generate private digests in the browser from local preferences.

Example journey: select Quant → Transferable methods → time series, open a forecasting paper with no social votes, see which method matched, inspect its linked dataset, then save the search. On the next visit, show new matching papers once per work and label substantive revisions separately.

### Quant and interdisciplinary coverage

| Track | Positive evidence | False-positive checks |
|---|---|---|
| Finance | q-fin, market microstructure, portfolio construction, derivatives, execution, liquidity, risk, asset pricing | “risk” or “market” alone is insufficient |
| Transferable methods | econometrics, change points, forecasting, stochastic control, optimization, causal inference, uncertainty, sequential decisions | require a named method or a relevant subject plus a matching phrase. Exclude quantum-only and model-quantization matches |
| Market data and systems | order books, high-frequency event streams, transaction costs, backtesting, numerical methods, low-latency systems | require market context for generic systems terms |
| Interp & Neuro | mechanism studies, activation interventions, neural coding, circuits, computational neuroscience | distinguish brain studies from generic neural-network language |

Support multiple tracks per work. Show matching phrases. Test a labeled sample of direct, adjacent and misleading matches before expanding each rule set. Keep negative feedback specific to the selected track.

## Collection and evidence

Record a canonical work ID, version ID, provider ID, event time when known, first seen, fetched time, source URL, availability and measurement interval. Store UTC timestamps. Keep latest trustworthy values through outages with the original timestamp. Track complete, partial, stale, quiet and unavailable separately. A successful HTTP response alone cannot establish completeness.

| Priority | Source or capability | What to collect | Recovery when blocked |
|---|---|---|---|
| 0 | Existing 26 feeds | page counts, upstream totals, oldest and newest dates, deduplicated IDs, skipped-row reasons | checkpoint completed pages, retry overlapping intervals, preserve the last complete edition and expose truncation |
| 0 | HF, HN, Lobste.rs, Bluesky | stable item IDs, timestamped counters and unique stories per work | retain valid first pages on cursor denial, retry uncovered intervals within limits, mark gaps that cannot be reconstructed |
| 0 | OpenAlex, Semantic Scholar, Crossref, OpenReview | publication relations, citations, abstracts, public venue decisions and correction flags | prioritize missing metadata by age and field, cache successful results, preserve provider labels and defer uncertain joins |
| 1 | [RePEc metadata](https://ideas.repec.org/getdata.html) | pilot economics working papers for Quant, with handles and version links | verify redistribution conditions first. Use permitted publisher feeds or Crossref records if bulk access is unavailable |
| 1 | [DataCite](https://support.datacite.org/docs/harvesting-datacite-doi-metadata) | related DOI links to datasets and software | retain explicit author links. Unknown artifact availability stays unknown |
| 1 | [OpenAlex](https://developers.openalex.org/) | reference edges and dated snapshots of citation counts | use resolved references from existing providers. Offer text neighbors where the graph is sparse |
| 2 | [GitHub](https://docs.github.com/en/rest/activity/starring) | verified repository association, release dates and sampled star changes | keep a direct link only if association or history is uncertain. Shared libraries cannot earn credit for every paper |
| 2 | Additional research feeds | pilot one gap at a time, starting with economics working papers, then underrepresented fields identified by the audit | admit only feeds with stable IDs, permitted reuse, reliable dates and measurable unique coverage |

For each pilot run a seven-day shadow collection. Report unique eligible works, overlap, freshness, unresolved IDs, errors, requests, bytes and incremental cost. Require manual review of 50 random matches or all if fewer. Reject a ranking signal that adds coverage only by duplicating another provider. Do not add paid infrastructure to the critical path. Public material only, respect access controls and terms.

**Identity.** Normalize arXiv IDs, DOIs, SSRN IDs and provider handles. Merge on authoritative relations. Treat title, author and year similarity as candidates for review. Preserve conflicting records and make merges reversible. Deduplicate the same post across domains, aliases and cards. A preprint and its journal version share one result with distinct dates. A correction or commentary stays a separate linked record.

**History.** Continue collecting exact short-window counters. Store observations and provider coverage by UTC day in compressed, date-partitioned archives outside the public app payload. Keep a manifest with hashes and schema versions. Retain only permitted aggregate data and identifiers. Reconcile counter decreases and disappearing items. The current positive-only daily totals cannot reproduce net gains. Use the HF-only Month–Year views until each additional source has paired comparable endpoints for that window. Replay permitted historical snapshots where available. Start the clock at the first reliable observation everywhere else.

## Ranking experiment

Preserve the current weighted log score and per-window scales in `scripts/ranking.py` as control A. Run B on exactly the same cutoff and eligible candidates. Run C with the same B score and diversity pass disabled to isolate its effect. Keep chronological New as a separate baseline.

### Candidate selection

Union the full refreshed feed editions, eligible attention movers and recent indexed records for the chosen window **before** global top-k truncation. Begin with 7 days and retain 30 days as the index grows. Date by first public release when known. Label and use registration or observation time as a fallback. Do not reset freshness on each revision. Exclude retracted works and confirmed aliases from recommendations. Preserve access to warnings in New, Saved and direct links. Treat unknown retraction status as unknown.

Apply hard filters first. For multi-field papers select the field matching the reader's filter, otherwise the primary provider field, otherwise a deterministic fallback. Use an explicit unknown cohort. Avoid giving a paper extra votes for having more tags.

### Initial equation to test

All components are in [0,1]. These are starting hypotheses. Freeze them before the held-out replay.

```text
g = max(0, end_count - baseline_count)
x = min(1, log1p(g) / log1p(max(provider_floor, cohort_p90)))
r = min(1, measured_hours / window_hours)
a = x * sqrt(r)
attention = 1 - product(1 - provider_weight * a)
breadth = min(1, max(0, independent_positive_sources - 1) / 2)
freshness = 2 ** (-age_days / 7)
global = .65 * attention + .15 * breadth + .20 * freshness
focused = .55 * global + .45 * relevance
```

- Start with existing HF/HN/Lobste.rs/Bluesky weights 1/.8/.6/.5 and floors 5/20/10/10. Compute the 90th percentile of positive gains by source, window, field and age band (under 2 days, 2–7 days, older). Below 30 positive observations pool age bands, then fields. Publish the selected scale and cohort size.
- Measure each story once and aggregate signed deltas within a provider before clamping. Require a measured baseline or creation inside the window with a known starting count. Missing observations supply no evidence and remain null. For mixed spans use a positive-gain-weighted mean of the individual reliability factors. Never extrapolate a short burst to a full day.
- Count independent communities once. Collapse known mirrored activity before estimating breadth. Test removing breadth because attention already rewards multiple sources. If a whole provider fails, flag the affected run and compare to a control with the same availability.
- Relevance starts with the best matching signal. Assign an exact followed author ID or explicit topic phrase 1.0, a curated adjacent method .8, a broad field .5 and no match 0. For saved-paper similarity use cosine similarity of TF-IDF title and abstract vectors computed on the cutoff corpus. Use the larger of similarity and rule match. Avoid author boosts on ambiguous names. No private preferences means global scoring.
- Example: a one-day-old paper with a full-window HF gain of 5 at scale 5 and no second source gets .8311 globally. A one-day-old paper with no attention and an exact topic match gets .5496 in focused discovery. It can outrank that HF paper when the latter has no topic match (.4571). Show the inputs in a score breakdown.
- Tie order uses score rounded to six decimals, then first release descending, then canonical ID. Show the selection reason separately from the score.

### Construct the first page

For an unfiltered page of 20, start with at most six papers per primary field and two per verified lead author. Reserve positions 5, 10, 15 and 20 for previously unshown papers with little measured attention. In focused views require relevance of at least .8 for reserved slots. Exclude papers with unknown coverage from the low-attention pool and allow them in ordinary results. In global views rotate across underexposed fields using a stable UTC-day seed. Skip a reserved slot when no eligible candidate exists. Relax field and author caps in that order to fill a sparse page. Never relax explicit exclusions, topic filters or retraction rules. Apply the same deterministic order before pagination.

**Later experiments.** Test provider-specific citation velocity only after at least two comparable snapshots over 30 days, with field and age normalization. Never subtract one provider's total from another's. Compare against the base score with at most 10% citation contribution. Test verified software adoption separately with at most 5%. Keep author prestige, journal impact factor, institution, raw star totals and private review scores out of the formula. Attention, relevance and reproducibility are different claims.

## Delivery sequence

| Milestone | Work and code locations | Exit condition |
|---|---|---|
| 1. Baseline and archive | Extend `scripts/update.py`, `sources.py`, `validation.py` and the workflow with per-feed diagnostics, dated snapshots and coverage manifests | Rehydrate a matching pair, detect a silently truncated feed, replay an outage and recover without losing the last good generation |
| 2. Candidate index | Extend `paper_ids.py`, `preprints.py` and `arxiv.py` with version provenance, field fallback and full candidate export | Known alias pairs collapse once, conflicts remain separate, filters work before caps and every displayed date has a source |
| 3. Offline experiment | Extend `ranking.py` and `replay.py` with A/B/C runs, fixed fixtures, per-field comparisons and reason codes | Independent recomputation matches each score. Same inputs produce byte-identical ordering. No future observations enter a run |
| 4. Opt-in Discover | Update `site/index.html`, `feed.py` and UI fixtures. Ship explanation, topic tracks, search, filters and mobile navigation | Existing hashes, offline saves, keyboard navigation and RSS validate. Discover failure leaves the rest of the app usable |
| 5. Related work and personal discovery | Build lazy reference and text indexes, local interests, mute controls, saved searches and catch-up | Each edge is labeled, private choices stay on-device, clearing preferences restores global order |
| 6. Source pilots and longer windows | Run the provider pilots independently and compare coverage, runtime and ranking changes | Promote each provider separately. Enable longer windows only when coverage and the relevance tests pass |
| 7. Release decision | Publish a comparison report, retain previous artifacts and enable one view at a time | Pass the gates below. Record reasons for keeping or reverting each change |

Start milestones 1 and 2 immediately after implementation approval. The first usable preview needs only milestones 1–4. Collect longitudinal evidence while building the interface. Do not delay the preview for year-long data.

### Data contract and operations

- Keep the current schema-8 pair readable. Put experimental rows in a versioned, generation-matched sidecar with ID, source deltas, spans, scales, availability, field, age basis, score components, selection reason and model version. Validate IDs and reject nonfinite numbers. Ignore a mismatched sidecar and fall back to the stable views.
- Keep full histories in the build archive. Publish only bounded summaries. Set an initial extra compressed download budget of 500 KiB for Discover, loaded on demand. Shard by date and field when exceeded. Measure real transferred bytes on mobile.
- Keep the scheduled refresh inside the existing 25-minute job timeout. Target p95 under 15 minutes. Give enrichment a separate deadline, cache by provider and ID, honor retry delays, and move graph construction to a daily job if necessary. Only one workflow publishes Pages. Use a unique artifact per run attempt and validate before switching generations.
- Report per-source completeness, freshness, historical coverage, alias conflicts, dead links, score drift, generation size and runtime in the job summary. A missing optional provider degrades its feature. An invalid core pair stops publication. Restore the most recent validated generation and disable Discover independently on regression.

## How we decide if it works

1. **Build a fair benchmark.** Freeze daily cutoffs across at least 28 days, including weekends. Use the first 14 for tuning and the last 14 once for final evaluation. Begin with available historical HF data and synthetic failure fixtures. Label incomplete cross-source periods explicitly and wait for real observations before claiming improvement.
2. **Judge usefulness blind.** Pool and deduplicate top results from each variant for global, Quant, Interp, Neuro, biology and an underrepresented field. Hide ranks and source popularity. Grade 0 irrelevant, 1 adjacent, 2 useful, 3 worth reading now. Start with 300 distinct paper-query judgments and double-review 20%. Expand until each reported comparison has complete judged top tens. Keep unjudged results unknown.
3. **Measure relevance and discovery.** Primary metric is nDCG@10, which rewards ranking more useful papers earlier. Also report precision@10 for grades 2–3, useful low-attention finds per 20, unique fields, top-source share, duplicates, list churn and time to first useful paper. Define low attention before testing as zero measured gain or the lowest positive quartile within field. Report missing measurements separately.
4. **Proposed promotion gates.** Require at least 5% relative improvement in mean nDCG@10 over the strongest applicable baseline, a positive lower bound on a paired 95% bootstrap interval by day, no named track losing over .03 absolute nDCG, and at least one additional useful low-attention paper per 20 on average. If uncertainty is too large, gather more days. Reject any release with a known retraction leak, duplicate canonical ID, unverifiable score or broken saved item.
5. **Keep evaluation private.** Use voluntary local comparisons and exported aggregate reports. Clicks and saves are secondary signals. Never infer a dislike from an unseen paper. No account, remote tracking or server-side profile is required.

### First implementation ticket

Capture a generation-matched candidate snapshot before truncation and add a deterministic replay report showing source mix, missing-field share, coverage by window, duplicate IDs and top-20 overlap. Include fixtures for a cursor denial, a changed pagination total, a zero counter, a counter decrease, a new paper with a short interval, conflicting aliases, an outage during retraction refresh and a small field. Run the existing suite with `python3 -m unittest discover -s tests`. Verify the live pair using `python3 -m scripts.update --check data.json --state state.json`. Keep the production order unchanged until the benchmark is ready.
