# ADR-0001: Engine Architecture & Fixed-Point Integer Accounting

- **Status:** Accepted
- **Date:** 2026-11-26

## Context
Genesis requires deterministic replay across platforms, zero silent resource creation, transactional safety per simulated day, and clean separation between simulation truth and UI presentation.

## Decision
1. **Python 3.12 simulation engine** with **Pydantic v2** (`extra="forbid"`, `strict=True`) contracts and **SQLite** (`PRAGMA foreign_keys = ON`, `BEGIN IMMEDIATE` per virtual day) as the authoritative execution store.
2. **Single Reducer Pattern:** Action `validate` and `resolve` functions operate strictly on immutable read-only state views (`ReadOnlyState` / `WorldView`). Only `Reducer.apply` writes to SQLite tables inside a day transaction, recording typed `DomainEvent`s.
3. **Fixed-Point Integer Units:**
   - Divisible resources: integer **milliunits** (`1.0 unit = 1000 milliunits`), with deterministic carry/half-up rounding for spoilage.
   - Discrete items (`basic_tool`, `iron_tool`, `electric_tool`, `machine_parts`, `electronics`, structures): integer whole counts.
   - Currency (`gold`): integer **cents** (`1.0 gold = 100 cents`).
   - Traits, needs, emotions, confidence, weather factors: integer **basis points / thousandths** (`0..1000` or `0..10000`, signed `-1000..1000` or `0..10000` as specified).
   - No floating-point balances anywhere in authoritative state or hashes.

## Consequences
- Cross-platform replay produces identical canonical SHA256 hashes without IEEE-754 drift.
- Resource conservation invariants hold exactly across normal accounts and explicit source/sink ledger accounts.
