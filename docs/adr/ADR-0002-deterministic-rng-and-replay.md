# ADR-0002: Deterministic RNG Streams & Replay Contract

- **Status:** Accepted
- **Date:** 2026-11-26

## Context
Parallel/independent candidate generation and daily environmental progression must remain deterministic regardless of dict iteration order, Python `PYTHONHASHSEED`, or asynchronous LLM call timings.

## Decision
1. `RandomStream` derives every draw from `SHA256(f"{world_seed}|{day}|{phase}|{system}|{entity_id}|{purpose}|{draw_index}")`.
2. Probability checks use integer basis points `0..10000`.
3. Non-deterministic external factors (wall timestamps, AI latency, provider quota metadata, publication status) are excluded from the canonical simulation hash.
4. Replay re-applies logged events and observed decisions without re-invoking LLMs or re-rolling settled stochastic outcomes.

## Consequences
- Golden replay produces bit-exact canonical simulation hashes across runs and machines.
