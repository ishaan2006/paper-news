# I · Independent regression tests

You are Paper News worker I. Read the Shared worker contract in docs/paper-news/ORCA-SWARM.md and assigned sections of docs/paper-news-architecture.md. Treat the extracted directory as the project root. Do not act as coordinator or dispatch other agents.

**Exclusive write scope** — tests/test_update.py. Other files are read-only. Use .work/I/ for scratch. No external network requests. No commits, pushes or deployment.

Write offline tests for D using the supplied fake_get and frozen NOW. Cover U01–U02 and U04–U07, U09 from the producer side, the full failure table in 6.2, and CLI check/write behavior. Do not use internal helpers as the oracle. Mock the network boundary and use temporary directories. Test that a failed write leaves original bytes and a missing subject is never encoded as zero votes. If D is unfinished, capture test collection evidence and tell M what remains.

**Evidence**

`python3 -m unittest discover -s tests -p test_update.py -v`

A failing implementation assertion fails the task. If peer modules are missing, run isolated checks now and explicitly defer the integration assertion to M. Follow the Orca preamble to report paths, results and blockers to the coordinator.
