# Genesis AI

**Tagline:** *A world that lives without you.*

Genesis AI is a deterministic, finite, causal artificial society simulation with a static desktop 2D pixel-art observer interface. Twenty adult founders start in an early agricultural settlement with finite shelters, tools, food, water, seed, and land.

## Repository Structure

- `config/`: Typed TOML configuration (`simulation.toml`, `ai.toml`, `world.toml`, `balance.toml`, `owner.toml`)
- `content/`: Validated JSON registries (`resources.json`, `buildings.json`, `recipes.json`, `jobs.json`, `technologies.json`, `laws.json`, `cultures.json`, `names.json`)
- `engine/`: Python 3.12 simulation package (`genesis` CLI), SQLite transactional reducer, BDI/utility cognition, budgeted `ChatNVIDIA` LangGraph adapter, and test suites
- `web/`: React + TypeScript + Vite + PixiJS/Canvas2D static desktop observer (`>=1024×768`, English-only)
- `scripts/`: Asset generator, deployment, and offline benchmark scripts
- `docs/`: Task ledger (`TASK_LEDGER.md`), ADRs (`docs/adr/`), and asset licenses (`docs/asset-licenses/ASSETS.md`)

## Local Quickstart (Offline)

### 1. Run Simulation Engine & Export Snapshot
```bash
cd engine
uv sync --python 3.12
uv run genesis doctor
uv run genesis init --seed 281019 --state-dir ../state
uv run genesis advance --days 14 --state-dir ../state --offline
uv run genesis validate --state-dir ../state
uv run genesis export --state-dir ../state --out ../web/public
```

### 2. Run Static Observer Website Locally
```bash
cd web
npm install
npm run dev
```

### 3. Run All Tests
```bash
# Python unit, property, scenario, replay & soak tests
cd engine
uv run ruff check src tests
uv run pytest -v

# Frontend typecheck, unit tests & production build
cd ../web
npm run typecheck
npm test
npm run build
```

## Owner-Only NVIDIA Build Verification (`--probe-nvidia`)

By default `config/ai.toml` sets `mode = "offline"` and `paid_provider_allowed = false`. Before enabling `mode = "budgeted"`:
1. Copy `.env.example` to `.env` (never commit `.env`) and set `NVIDIA_API_KEY`.
2. Run an explicit capped probe (uses up to 6 attempts):
   ```bash
   cd engine
   uv run genesis doctor --probe-nvidia --state-dir ../state
   ```
3. Set `provider_verified_rpm` and verified account ceilings in `config/ai.toml`.

## GitHub Pages & Scheduler Compliance Gate

- Continuous scheduled runs in `.github/workflows/world.yml` are **disabled by default** per §1.2 of the specification.
- Enable the `schedule` trigger only after reviewing GitHub Actions Terms for your repository workload, or run `genesis tick --due-slots` from a local scheduler pushing to `world-state` via compare-and-swap (`--live`) and triggering `.github/workflows/publish.yml`.
- Configure `owner_github_user_id` and `repository` in `config/owner.toml` before accepting `genesis-command` GitHub Issues.

## State Recovery

To audit and recover from a verified durable checkpoint in `./state`:
```bash
cd engine
uv run genesis replay --to-day 14 --state-dir ../state
uv run genesis recover --revision <git-sha> --state-dir ../state
```
