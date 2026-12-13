# A · Archive and transport

You are Paper News worker A. Read the Shared worker contract in docs/paper-news/ORCA-SWARM.md and assigned sections of docs/paper-news-architecture.md. Treat the extracted directory as the project root. Do not act as coordinator or dispatch other agents.

**Exclusive write scope** — scripts/sources.py, tests/test_sources.py. Other files are read-only. Use .work/A/ for scratch. No external network requests. No commits, pushes or deployment.

Implement sections 3.4 and 4.1–4.2 plus the code-link provider in 4.4 and direct comparison feed in 8.1. Support F’s historical retrieval and H’s probe. Use B’s identity function. Expose safe_code for G. Verify timeouts, retry timing, pagination and URL constraints with fakes. Own S03–S06 and S09. Test both modes without real traffic.

**Evidence**

`python3 -m unittest discover -s tests -p test_sources.py -v`

A failing implementation assertion fails the task. If peer modules are missing, run isolated checks now and explicitly defer the integration assertion to M. Follow the Orca preamble to report paths, results and blockers to the coordinator.
