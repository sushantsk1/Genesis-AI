# ADR-0003: Bounded Citizen Cognition & Offline-First ChatNVIDIA Adapter

- **Status:** Accepted
- **Date:** 2026-11-26

## Context
At 7 virtual days per hour (168 virtual days per real day), continuous per-citizen LLM polling would exhaust free API tiers and break determinism/budgets.

## Decision
1. Default `ai.mode = "offline"`, using trait-weighted BDI/utility scoring, declarative multi-day plan templates (`{1, 7, 14, 30, 90}` days), and bounded EMA action-family reinforcement.
2. When `ai.mode = "budgeted"` and `NVIDIA_API_KEY` + verified owner limits exist, a single shared `ChatNVIDIA` adapter (`nvidia/nemotron-3.5-lightning-30b-a3b` primary, `nvidia/nemotron-3-ultra-550b-a55b` optional strategic) runs inside a single-decision LangGraph `StateGraph`.
3. Every inference attempt requires a durable pre-dispatch reservation in `ops/quota.json`, obeys global concurrency `<= 2`, 2400-token input cap, strict `DecisionOutput` Pydantic validation, and falls back seamlessly to local utility policy on any error, timeout, 429, or invalid candidate.

## Consequences
- Zero paid infrastructure risk; full offline feature parity; fair LLM allocation via aging + impact ranking.
