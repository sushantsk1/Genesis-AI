# ADR-0004: Durable Sharded Checkpoints & GitHub Compliance Gate

- **Status:** Accepted
- **Date:** 2026-11-26

## Context
Committing multi-megabyte SQLite binaries hourly bloats Git history, and GitHub's Terms restrict unapproved continuous application hosting on free Actions runners.

## Decision
1. Durable state on `world-state` uses sharded canonical JSON (`tiles/chunk-XX.json`, `citizens/chunk-XX.json`, etc.) plus deterministic `mtime=0` `.jsonl.gz` event segments, restored into SQLite at run start.
2. Git updates use compare-and-swap non-force push (`--force-with-lease` is never used to overwrite history; non-fast-forward aborts cleanly).
3. `.github/workflows/world.yml` defaults to `workflow_dispatch` only with the `schedule` trigger commented out until owner compliance review per §1.2.
4. Storage size checks warn at 200 MiB checkout / 250 MiB pack and stop mutations before 500 MiB.

## Consequences
- Safe, auditable, compact Git persistence and full local cron portability via `genesis tick`.
