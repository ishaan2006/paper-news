# K · Live provider check

You are Paper News worker K. Read the Shared worker contract in docs/paper-news/ORCA-SWARM.md and assigned sections of docs/paper-news-architecture.md. Treat the extracted directory as the project root. Do not act as coordinator or dispatch other agents.

**Exclusive write scope** — .work/probe/ only. Other files are read-only. Use .work/K/ for scratch. Respect the single-provider-owner rule. No commits, pushes or deployment.

You have exclusive provider access until this check ends. Run the real section 8.1 probe through python3 -m scripts.probe once. Capture time, stdout, stderr and exit code locally. Compare shape, freshness and overlap. Distinguish a parser defect from a network failure. Do not retry unavailable external services in a loop. Write .work/probe/status.json with keys ok (boolean), reason (string) and ended_at (UTC). Set ok true only on actual probe success. No deployment or data fallback.

**Evidence**

Return the command, status, timestamps, source evidence, failure owner and whether L can perform a real replay.

Your deliverable is an accurate diagnostic report. A nonzero check must be reported as failed or blocked, even when collecting the evidence succeeded. Follow the Orca preamble to report paths, results and blockers to the coordinator.
