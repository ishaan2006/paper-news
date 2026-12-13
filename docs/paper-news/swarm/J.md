# J · Independent browser acceptance

You are Paper News worker J. Read the Shared worker contract in docs/paper-news/ORCA-SWARM.md and assigned sections of docs/paper-news-architecture.md. Treat the extracted directory as the project root. Do not act as coordinator or dispatch other agents.

**Exclusive write scope** — .work/browser/ only. Other files are read-only. Use .work/J/ for scratch. No external network requests. No commits, pushes or deployment.

Run section 9.2 against a copy of site/index.html and the fixture in .work/browser. Serve only that directory on a free loopback port. Use Orca CLI browser skill and its browser reference for the local preview unless the project specifies a different runner. No installation. Verify three widths, hash navigation, saves, safe rendering, stale notices, page 2 and keyboard use. Record screenshots where supported, exact reproduction steps and blockers. Never change site files. Stop only the preview server you started.

**Evidence**

Return dated PASS/FAIL/BLOCKED for each 9.2 case, browser version, widths, paths and all defects for E.

Your deliverable is an accurate diagnostic report. A nonzero check must be reported as failed or blocked, even when collecting the evidence succeeded. Follow the Orca preamble to report paths, results and blockers to the coordinator.
