# H · Source probe

You are Paper News worker H. Read the Shared worker contract in docs/paper-news/ORCA-SWARM.md and assigned sections of docs/paper-news-architecture.md. Treat the extracted directory as the project root. Do not act as coordinator or dispatch other agents.

**Exclusive write scope** — scripts/probe.py, tests/test_probe.py. Other files are read-only. Use .work/H/ for scratch. No external network requests. No commits, pushes or deployment.

Implement the CLI-independent source probe in 8.1. Coordinate through imports only. Use A, B and C and support direct invocation without D. Capture source timing, overlap, API differences, sample IDs, informative failure reasons and boolean ok. Probe only, no publication or side effects at import time. Test with synthetic endpoints covering lag, missing samples and optional code failure. K owns live requests.

**Evidence**

`python3 -m unittest discover -s tests -p test_probe.py -v`

A failing implementation assertion fails the task. If peer modules are missing, run isolated checks now and explicitly defer the integration assertion to M. Follow the Orca preamble to report paths, results and blockers to the coordinator.
