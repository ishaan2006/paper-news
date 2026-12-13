# F · Historical replay

You are Paper News worker F. Read the Shared worker contract in docs/paper-news/ORCA-SWARM.md and assigned sections of docs/paper-news-architecture.md. Treat the extracted directory as the project root. Do not act as coordinator or dispatch other agents.

**Exclusive write scope** — scripts/replay.py, tests/test_replay.py. Other files are read-only. Use .work/F/ for scratch. No external network requests. No commits, pushes or deployment.

Implement 8.2 and E01–E04. Share production selection/ranking and archive transport. Budget and resume downloads, prevent future leakage, pin the manifest, use common cohorts and supply a deterministic offline mode. Test the report and decision thresholds on synthetic time series, including insufficient data. L owns live measurements.

**Evidence**

`python3 -m unittest discover -s tests -p test_replay.py -v`

A failing implementation assertion fails the task. If peer modules are missing, run isolated checks now and explicitly defer the integration assertion to M. Follow the Orca preamble to report paths, results and blockers to the coordinator.
