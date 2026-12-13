# D · Build and CLI

You are Paper News worker D. Read the Shared worker contract in docs/paper-news/ORCA-SWARM.md and assigned sections of docs/paper-news-architecture.md. Treat the extracted directory as the project root. Do not act as coordinator or dispatch other agents.

**Exclusive write scope** — scripts/update.py. Other files are read-only. Use .work/D/ for scratch. No external network requests. No commits, pushes or deployment.

Implement 2.3, 3, 4.3–4.4 and 6 in full. Wire the interfaces in the shared contract. Own caching, batching, status transitions, carryover, merge priority, output validation, atomic writes and CLI. Honor the exact injected get and frozen now in the fixture. I writes extra tests. Use in-memory doubles until peers are ready. Never change fixture expectations. Report deferred peer checks by name.

**Evidence**

`python3 -m unittest discover -s tests -p test_contract.py -v`

A failing implementation assertion fails the task. If peer modules are missing, run isolated checks now and explicitly defer the integration assertion to M. Follow the Orca preamble to report paths, results and blockers to the coordinator.
