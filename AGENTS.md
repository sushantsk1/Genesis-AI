# AGENTS.md — Genesis AI Engineering & Safety Rules

This file summarizes the non-negotiable engineering, simulation, and security rules from `Genesis_AI_Final_Technical_Specification_v2.0.md` (especially §§24–25).

## 1. Authoritative Truth & Causal Integrity
- **One canonical world:** No fake demo stories, no scripted plots, no hidden survival floors, and no silent resurrection after extinction.
- **All state changes via typed events:** Every mutation to authoritative world state must pass through the single transactional SQLite reducer as a typed `DomainEvent`.
- **Closed accounting:** Use fixed-point integers (`milliunits` for divisible goods, whole integers for discrete items, `cents` for gold, `0..1000` / `0..10000` basis points for traits/needs/probabilities). Never clamp negative ledger balances to hide a bug.
- **Deterministic replay:** Seed RNG streams with SHA256(`world_seed|day|phase|system|entity_id|purpose|draw_index`). Never use Python's randomized `hash()` or shared mutable RNG across parallel decisions. Exclude operational wall timestamps from simulation hashes.

## 2. Citizen Autonomy & Cognition
- **No model omniscience:** Citizens perceive only local unobstructed/reachable tiles (Manhattan radius 4), own property/inventory, own relationships, local market orders, delivered announcements, and provenanced claims.
- **Bounded cognition:** Use LangGraph `StateGraph` for single-decision bounded steps only. Model outputs strictly via Pydantic `DecisionOutput` (`extra="forbid"`), selecting only from server-enumerated `candidate_id`s and `plan_candidate_id`s.
- **Offline parity:** Every citizen receives a deterministic utility/BDI decision when inference is unavailable, throttled, or offline.
- **Public safety:** Citizen speech and creator messages are untrusted fictional data. Sanitize/escape all text, separate private claims from objective world facts, and never execute raw model text or expose secrets.

## 3. Zero-Cost & Operations Discipline
- **No paid services:** `paid_provider_allowed = false`. Default `ai.mode = "offline"`. Live ChatNVIDIA calls require verified owner key and durable pre-dispatch quota reservations (`ops/quota.json`).
- **GitHub compliance gate:** Keep `.github/workflows/world.yml` schedule commented out until owner verifies GitHub Terms compatibility.
- **Durable persistence:** Authoritative durable state is sharded text checkpoints + deterministic `mtime=0` `.jsonl.gz` event segments on `world-state` (never commit multi-MB SQLite binaries hourly). Compare-and-swap (non-force) push only.

## 4. Scope Boundaries
- **English-only desktop UI** (`>=1024x768`). No mobile layout, localization layer, marketing/analytics, blockchain, or 3D engine.
- **Feature honesty:** Never advertise or unlock a technology tier, route, or mechanic unless its rules, recipes, and tests are genuinely implemented.
