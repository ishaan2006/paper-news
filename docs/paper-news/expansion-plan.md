# Expanding Paper News past arXiv

Planning draft for review, 13 December 2026.

**Start with bioRxiv and medRxiv in New.** Both servers supply dated records, subject categories and stable DOIs. This gives biology and medicine a discovery feed even on days when papers receive little social attention. Next, let papers earn a place in Hot and 24h through measured gains on Bluesky or Hacker News. For journals, start with individual articles people share. A journal-wide New feed would answer a different question and deserves its own selection criteria.

## Evidence for the rollout order

The two preprint APIs reported **602 first postings across 10–11 December**. Revisions bring the total to 723 records. The details endpoint returns 30 records per page and reports first postings separately. One bioRxiv record used the prefix `10.64898`. Use the server field to identify the source. [bioRxiv results](https://api.biorxiv.org/details/biorxiv/2026-12-10/2026-12-11/0) · [medRxiv results](https://api.medrxiv.org/details/medrxiv/2026-12-10/2026-12-11/0) · [API documentation](https://api.biorxiv.org/)

| Feed | First postings | All records | Requests to read the two-day interval |
|---|---:|---:|---:|
| bioRxiv | 505 | 597 | 20 |
| medRxiv | 97 | 126 | 5 |

The table below records two different observations. HN counts unique story IDs whose submitted URL points to the named host or a subdomain, during the seven days ending **13 December at 08:28 UTC**. Peak points are the highest story total at observation. For Bluesky, the 13 December probe requested up to 100 latest posts per domain. The span is the difference between the earliest and latest indexing times, rounded to hours. Reactions sum lifetime likes, reposts and quotes on the returned posts. Publisher domains include news and commentary. These figures show where to look for papers. Ranking requires a resolved paper and a gain inside the scoring window.

| Domain | HN stories | Peak HN points | Bluesky posts | Span (hours) | Reactions |
|---|---:|---:|---:|---:|---:|
| arxiv.org | 75 | 223 | 100 | 18 | 314 |
| biorxiv.org | 0 | — | 100 | 21 | 221 |
| medrxiv.org | 0 | — | 100 | 277 | 360 |
| nature.com | 22 | 59 | 97 | 18 | 434 |
| science.org | 14 | 377 | 96 | 25 | 482 |
| pnas.org | 3 | 19 | 97 | 105 | 771 |
| cell.com | 0 | — | 97 | 52 | 704 |
| osf.io | 0 | — | 100 | 247 | 355 |
| chemrxiv.org | 1 | 1 | 98 | 1,474 | 164 |
| ssrn.com | 1 | 1 | 100 | 589 | 86 |

To repeat the HN sample, use `search_by_date` with `tags=story`, `query=<domain>`, `restrictSearchableAttributes=url`, both bounds on `created_at_i` and `hitsPerPage=1000`. Check pagination and parse each returned hostname. For Bluesky, use `app.bsky.feed.searchPosts` with `q=domain:<domain>`, `sort=latest` and `limit=100`. A post can appear in multiple domain searches. Counts from different domains should therefore be read separately. [HN Search API](https://hn.algolia.com/api) · [Bluesky search endpoint](https://docs.bsky.app/docs/api/app-bsky-feed-search-posts)

**Bluesky is the first attention source to test for the two new servers.** The medRxiv sample spans nearly twelve days, so a post appearing in search tells us little about when it earned reactions. Keep the existing 26-hour history and baseline rule. For an older post, count only the increase from an observed baseline. A post first seen inside the window can contribute its full count only if its posting time also falls inside the window. The current Bluesky adapter uses indexing time as a proxy. Test old posts indexed late before extending that rule to more domains.

| Later source | Probe result | Proposed use |
|---|---|---|
| Crossref | A Nature ISSN query returned 20 works dated 10–11 December. Crossref supplies deposited metadata by DOI. | Resolve shared journal links. Check work type and article metadata before admitting a candidate. [Crossref REST API](https://www.crossref.org/documentation/retrieve-metadata/rest-api/) |
| Europe PMC | A 10 December query returned 1,171 preprint hits. The first 1,000 included 494 Research Square and 158 Preprints.org records. A large detailed response timed out, and a separate query returned HTTP 500. | Pilot selected additional servers with small cursor pages. Measure delay against source dates. The probe did not establish a typical delay or daily volume. [Europe PMC REST service](https://europepmc.org/RestfulWebService) |
| OSF | An open-ended query for publications since 11 December returned 47 records when sampled. | Evaluate provider-specific PsyArXiv and SocArXiv feeds after measuring DOI coverage. [OSF preprints API](https://api.osf.io/v2/preprints/) |
| ChemRxiv | The probed listing endpoint returned HTTP 403 with a challenge page. | Defer the direct feed pending a supported access route. |

## Paper identity, links and fields

- Keep existing bare arXiv keys. Use `doi:<lowercase DOI>` for other works. Map a recognized arXiv DOI to the existing arXiv key. Remove presentation suffixes such as a bioRxiv version or PDF extension only on documented host-specific paths. DOI suffixes elsewhere can contain punctuation or end in a literal version string.
- Give each paper a source label, a validated HTTPS landing page and an optional PDF URL. For a DOI-only record use its DOI landing page. Older Saved snapshots need to render from local storage even when their paper is absent from the current build. Preserve existing arXiv subject hashes and save/remove behavior.
- Keep arXiv subjects and add namespaced server categories, such as `biorxiv:neuroscience`. Map them to broad field filters across Hot, 24h, New and Saved. Start with computing, mathematics and statistics, physics and astronomy, biology, medicine, economics and finance, and electrical engineering. Allow multiple fields for cross-listed papers. Keep an unclassified journal paper visible under All.
- Merge identities only on an explicit source assertion, such as the preprint server's published DOI, a Crossref preprint relation or corroborating Semantic Scholar external IDs. Store alias evidence across builds. Prefer an existing arXiv key, then a known preprint DOI, then the journal DOI. Retain the old key as an alias when a better canonical key appears. Keep conflicting preprint mappings separate for review.
- Group attention by canonical paper **before** computing gains, scales and scores. Count each HN story ID or Bluesky post URI once per paper even if both versions are linked. One post linking two genuinely distinct papers can count for each.

The main changes touch identity and subjects in `scripts/arxiv.py`, provider parsing in `scripts/sources.py`, metadata resolution and feed carryover in `scripts/update.py`, New ordering in `scripts/ranking.py`, schema checks in `scripts/validation.py`, and the renderer and Saved snapshots in `site/index.html`.

## Ranking across fields

**Keep the current weights for the first release and add field filters.** At its current scale, a gain contributes 1.0 from Hugging Face, 0.8 from Hacker News or 0.5 from Bluesky. Larger gains can exceed those values. A biology paper can lead All on one source, while an ML paper has more opportunities to accumulate points across sources. Field filters let readers discover papers within an area using the existing score.

Review a week of results with counts of eligible papers per field and source, positive gains, and representation in the first 30 rows. If the goal becomes equal field representation, compare a weighted mean over available sources with source scales calculated within each field. The former requires defining source availability for multidisciplinary papers. The latter can fluctuate in fields with few observations.

## Implementation phases and acceptance checks

| Phase | Work | Ready to ship when |
|---|---|---|
| 0. Artifact and identity | Measure a populated weekday edition. Move build-only history and cache timestamps to a companion state file. Keep public citations, TLDRs and venue links in the UI data. Add the DOI key, source links and fields across build, validator, UI and local storage. | A schema-6 fixture migrates with identical window gains and arXiv row order. The workflow reads both previous files, checks that their generation IDs match, and validates both before publishing together. A missing or mismatched state file cannot manufacture gains. Legacy Saved snapshots render offline. |
| 1. bioRxiv and medRxiv in New | Fetch both servers independently by date, including weekends. Advance by the actual record count, detect repeated pages, and accept an edition only after all pages succeed. Recheck the open date and revisit the previous date for late postings. For each DOI, a v1 qualifies it for New and the highest version supplies metadata. A later revision alone does not create a new listing. | A two-build fixture covers a late first posting, a revision-only date, a quiet server, and a second-page failure. A failed or capped fetch retains that server's last complete edition and date. Other feeds still publish. Show each server's date and source label. |
| 2. DOI-linked attention | Extend both HN and Bluesky searches to the new servers and selected journal hosts. Start with explicit DOI links and tested publisher article paths. Resolve Nature article slugs against Crossref. Skip newsroom pages, unrecognized paths and unsupported work types. Add host-specific parsing for opaque publisher IDs only after verifying an authoritative mapping. Batch Semantic Scholar by the appropriate external ID scheme. | Tests cover preprint landing and PDF links, DOI redirects as submitted URLs, journal and news URLs, mixed Semantic Scholar batches, duplicate posts across searches and a failed domain. A social-only DOI paper can enter each ranked view with metadata and a verifiable window gain. Log resolved paper links per queried domain. |
| 3. Preprint and journal duplicates | Persist the alias map, reconcile existing Saved IDs and consolidate social readings by stable story/post ID. | A paper first observed under its journal DOI still opens from Saved after a preprint match. A post linking both versions produces one scored row and one gain. Delayed or conflicting evidence and rerunning a build have fixture coverage. |
| 4. Additional feeds | Pilot Europe PMC with a server allowlist and daily cursor traversal. Consider OSF next for psychology and social science. Decide on Research Square after measuring overlap, volume and payload. | Report unique new works, DOI coverage, indexing lag and duplicate rate for each candidate. An interrupted cursor traversal preserves the last complete feed. |

**Shipped 13 December 2026 (schema 8).** Phase 4 landed beyond the original pilot. New now adds OSF Preprints (PsyArXiv, SocArXiv, EdArXiv), PubMed preprints and flagship journal articles, and Europe PMC Research Square/Preprints.org records. Europe PMC stays server-filtered and capped at three cursor pages (≤150 items) per day. Attention adds Lobste.rs alongside HN and Bluesky, and DOI papers carry an OpenAlex `retracted` integrity flag that never affects ranking. ChemRxiv, SSRN, PubPeer, Mastodon and Crossref Event Data remain out of scope for the reasons recorded above.

For each release, run the existing test suite, validate the generated artifacts, and build twice from the same fixture to exercise history and carryover. Use two successive live snapshots to check freshness, elapsed time, request counts and compressed payload. The current build relies on Hugging Face snapshots to establish the ranked windows. Preserve its carryover behavior on outage during the initial expansion.

## Operating budgets

The deployed schema-6 snapshot generated at 08:15:43 UTC on 13 December contained 138 papers and zero New rows. It was 157,164 bytes raw and 47,342 bytes gzipped. Measure a populated weekday before projecting the new payload. Keep the repository's 1 MiB gzip target. Use 300 KB gzip as a proposed point to evaluate lazy-loading New and its exclusive paper records. [Current data](https://ishaan2006.github.io/paper-news/data.json) · [Repository measurements](../validation.md)

| Source | Proposed allowance per hourly build |
|---|---|
| arXiv and Hugging Face | Retain the existing budgets. Up to 20 arXiv feeds and 25 Atom batches before retries. |
| bioRxiv and medRxiv | Start with 20 pages per server per build, including date overlap. Record cap hits and resume or retry incomplete editions. A two-day catch-up at the observed volume would take 25 calls across both servers. |
| OSF, PubMed and Europe PMC | Three OSF provider queries (≤25 items each), one PubMed esearch plus one esummary (≤100 IDs), and up to three Europe PMC cursor pages (≤150 items) per day. |
| HN, Lobste.rs and Bluesky | One HN query and two Bluesky queries (latest and top) per enabled domain, plus six Lobste.rs category/listing queries. Eight domains including arXiv and doi.org would take 8 + 6 + 16 logical requests before retries. Assess the resolution rate before enabling each publisher. |
| Crossref | Up to 30 uncached DOI candidates. Cache successful metadata for seven days and defer excess candidates. Use the public API initially. Contact information for its polite pool is optional. |
| OpenReview and Semantic Scholar | Up to 20 title checks and one batch of up to 500 IDs, respectively, before transport retries. |

Five minutes is a proposed target for a typical refresh. The existing GET transport checks a 20-minute elapsed budget and the workflow allows 25 minutes for the refresh job. Domain-level failures should preserve other domains' results. If Bluesky access becomes unreliable, report reduced coverage and measure the remaining signals before adding another access method.

**First implementation milestone:** migrate a real schema-6 artifact and render one fixture containing both an arXiv paper and a DOI paper through New and Saved. That tests the largest compatibility risk before adding hourly network traffic. The product choices for review are the first two servers, journal coverage limited to Hot and 24h, and keeping the existing score during the field-filter pilot.
