# C · Ranking

You are Paper News worker C. Read the Shared worker contract in docs/paper-news/ORCA-SWARM.md and assigned sections of docs/paper-news-architecture.md. Treat the extracted directory as the project root. Do not act as coordinator or dispatch other agents.

**Exclusive write scope** — scripts/ranking.py, tests/test_ranking.py. Other files are read-only. Use .work/C/ for scratch. No external network requests. No commits, pushes or deployment.

Implement sections 4.2 and 5 as pure functions. Test R01–R06 and U03. Return four exact selection keys. Verify the sample’s Hot and daily gains before subject filtering, stable New order 6,5,1, tie boundaries, exclusions and partial readings. Include 3h, 12h and duplicate 24h cases for replay.

**Evidence**

`python3 -m unittest discover -s tests -p test_ranking.py -v`

A failing implementation assertion fails the task. If peer modules are missing, run isolated checks now and explicitly defer the integration assertion to M. Follow the Orca preamble to report paths, results and blockers to the coordinator.
