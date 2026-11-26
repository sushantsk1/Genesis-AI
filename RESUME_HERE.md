# Genesis AI — Resumption Guide

**Last session ended:** 2026-11-26 ~23:11 IST (Gemini quota exhausted)  
**Status:** All Round 1 + Round 2 edits on disk and GREEN (27/27 pytest, 3/3 Vitest, 0 ruff errors, build OK)

## First Thing To Do After Quota Refills

### Step 1 — Re-verify (5 min)
```powershell
cd C:\Users\sushk\OneDrive\Documents\GitHub\Genesis-AI\engine
uv run ruff check src tests
uv run pytest -v --ignore=tests/soak

cd ..\web
npm run typecheck ; npm test ; npm run build
```

### Step 2 — Soak Test (30 min)
```powershell
cd C:\Users\sushk\OneDrive\Documents\GitHub\Genesis-AI\engine
uv run pytest tests/soak/test_calibration_and_soak.py -v -s
```

### Step 3 — Git Init (2 min)
```powershell
cd C:\Users\sushk\OneDrive\Documents\GitHub\Genesis-AI
git init
git add -A
git commit -m "feat: Genesis AI v2.0 initial implementation"
```

## What's Still Pending (Priority Order)
See full detail in the conversation status artifact.

| # | Task | Effort |
|---|------|--------|
| P4 | Fault injection tests (100 cases) | ~2h |
| P5 | Playwright E2E — extend to all 11 routes | ~1h |
| P6 | Missing action handler tests | ~1h |
| P7 | PixiJS CDN externalization (bundle size) | ~15m |
| P8 | 30-seed × 365-day calibration | ~2h |
| P9 | 10-seed × 3,650-day soak (overnight) | ~5h |
| P10 | 200-citizen stress benchmark | ~30m |
| P11 | Regenerate state checkpoint | ~20m |
| P12 | Technology tier parametric tests | ~1h |
| P13 | Storage growth measurement | ~15m |

## How to Resume With a New AI Session

Paste this into the new conversation:

> "Resume Genesis AI implementation. Repo: `C:\Users\sushk\OneDrive\Documents\GitHub\Genesis-AI`. Read `Genesis_AI_Final_Technical_Specification_v2.0.md` from that path (do NOT ask me to paste it inline). Read the status artifact at `C:\Users\sushk\.gemini\antigravity\brain\e4a3bc49-6e34-449f-b9a9-794cb63549ad\GENESIS_AI_STATUS.md`. Start with P1 (re-verify: ruff + pytest + typecheck + vitest + build), then P2 (soak test), then P3 (git init), then continue P4–P13 in order. All rules in `AGENTS.md` are non-negotiable: `paid_provider_allowed=false`, `world.yml` schedule stays commented out."

## Non-Negotiables
- `paid_provider_allowed = false` — `Literal[False]` in Pydantic, cannot change
- `world.yml` schedule — stays commented out until `github_actions_schedule_approved = true` in `config/owner.toml`  
- Never inline the 167 KB spec — always reference by file path
- Ruff + pytest + typecheck + vitest + build must all pass before claiming done
