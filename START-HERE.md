# Paper News · start here

Extract into a **fresh directory**. Open the resulting `paper-news` folder in Orca as a project. Start one local coordinator chat at the folder root. Paste this prompt once.

> Use Orca orchestration to build Paper News in this workspace. Read docs/paper-news/ORCA-SWARM.md and execute it as coordinator. Create a single supervised run. Start all nine independent workers A–I immediately up to available capacity, then dispatch J–M as their dependencies finish. Keep each file under one writer. Use the supplied contracts, verify the local site, route defects back to their owners, and collect real evidence in docs/validation.md. Continue offline work if providers are blocked. Return a working preview, test results and remaining release checks. Leave public deployment disabled.

The [coordinator prompt](docs/paper-news/ORCA-SWARM.md) contains the dependency graph, file ownership and recovery rules. The [architecture](docs/paper-news-architecture.md) defines the product. Worker files under `docs/paper-news/swarm/` are consumed automatically by the coordinator. No need to paste 13 prompts. The package contains starter tests and an inactive workflow template. No agent starts on extraction.

**Existing run interrupted?** Resume the same coordinator chat and paste this instead.

> Resume the Paper News Orca run using .work/orca-run.md and the installed Orca orchestration guide. Reconcile recorded Task and Dispatch IDs with the existing run, preserve completed work, and dispatch only unstarted tasks with satisfied prerequisites. Continue through integration and verification. Do not create a second run or reassign a live writer.

## Single-agent alternative

Read docs/paper-news-architecture.md and implement tickets 01–07 in this directory. Use the supplied tests unchanged. Check the browser, run the probe and replay wherever network access permits, and record any blocked checks in docs/validation.md. Report the local preview command. Keep publication disabled.

## Offline starter check

```sh
python3 tests/test_contract.py Contract.test_fixture
```

This verifies the supplied fixture. The other contract test needs the updater that the workers will implement.
