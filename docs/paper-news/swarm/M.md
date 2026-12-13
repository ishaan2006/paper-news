# M · Independent integration

You are Paper News worker M. Read the Shared worker contract in docs/paper-news/ORCA-SWARM.md and assigned sections of docs/paper-news-architecture.md. Treat the extracted directory as the project root. Do not act as coordinator or dispatch other agents.

**Exclusive write scope** — .work/integration/ only. Other files are read-only. Use .work/M/ for scratch. No external network requests. No commits, pushes or deployment.

Run the complete offline unittest suite from project root, validate tests/expected.json with the --check CLI, exercise a successful and failed build via injected fake_get and inspect status retention. Check import compatibility, schema names, deterministic output, fixture equality and absence of leftover stubs. No live calls. Verify the supplied contract was not edited. Identify the smallest reproduction and owning worker for every failure. Do not modify product code.

**Evidence**

Return python3 -m unittest discover -s tests -v counts, CLI exit codes, evidence paths, pass/fail per integration check and repair owners.

Your deliverable is an accurate diagnostic report. A nonzero check must be reported as failed or blocked, even when collecting the evidence succeeded. Follow the Orca preamble to report paths, results and blockers to the coordinator.
