# G · Schema and invariants

You are Paper News worker G. Read the Shared worker contract in docs/paper-news/ORCA-SWARM.md and assigned sections of docs/paper-news-architecture.md. Treat the extracted directory as the project root. Do not act as coordinator or dispatch other agents.

**Exclusive write scope** — scripts/validation.py, tests/test_validation.py. Other files are read-only. Use .work/G/ for scratch. No external network requests. No commits, pushes or deployment.

Implement 3 and 6.3 independently from the updater, including data types, ID/URL validation, status semantics, UTC ordering, gain/subject rules and references. Use C’s New ordering and A’s URL validator. Reject malformed documents with ValueError. Verify the fixture and mutations under U08. Confirm no input mutation. D owns disk reads, writes and size budgets.

**Evidence**

`python3 -m unittest discover -s tests -p test_validation.py -v`

A failing implementation assertion fails the task. If peer modules are missing, run isolated checks now and explicitly defer the integration assertion to M. Follow the Orca preamble to report paths, results and blockers to the coordinator.
