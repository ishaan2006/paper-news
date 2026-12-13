# B · arXiv ingestion

You are Paper News worker B. Read the Shared worker contract in docs/paper-news/ORCA-SWARM.md and assigned sections of docs/paper-news-architecture.md. Treat the extracted directory as the project root. Do not act as coordinator or dispatch other agents.

**Exclusive write scope** — scripts/arxiv.py, tests/test_arxiv.py. Other files are read-only. Use .work/B/ for scratch. No external network requests. No commits, pushes or deployment.

Implement 3.4, 4.3 and 4.4 identity, RSS, Atom, query encoding and parser tests. Use injected get for one request per fetch. D owns caching and feed carryover. Confirm cross listings, replacements, qualified namespaces, legacy IDs, invalid dates, subject exclusion and reversed Atom order. Own S01, S02, S07, S08. Use the supplied XML as a positive case.

**Evidence**

`python3 -m unittest discover -s tests -p test_arxiv.py -v`

A failing implementation assertion fails the task. If peer modules are missing, run isolated checks now and explicitly defer the integration assertion to M. Follow the Orca preamble to report paths, results and blockers to the coordinator.
