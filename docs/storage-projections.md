# Genesis AI — Storage Growth & Performance Evaluation (§14.2, §19, G8)

Measured empirically on the Genesis AI offline simulation engine (`seed=281019`, 128×128 world).

---

## 1. Measured Storage Footprint Over Virtual Time

> Note: `.runtime/world.sqlite` is an ephemeral local execution database listed in `.gitignore` and **never** committed to the `world-state` Git branch (§24.4). Only `checkpoint/`, `events/`, `ops/`, and `manifest.json` form the durable committed tree.

| Virtual Horizon | Events | `checkpoint/` | `events/` (`.jsonl.gz`) | `manifest.json` | Durable Committed Total | `.runtime/world.sqlite` | Full Local Tree |
|---|---:|---:|---:|---:|---:|---:|---:|
| **Day 14** (2 real hours @ 7d/hr) | 4,115 | 5.27 MiB | 0.20 MiB | 8.1 KB | **5.48 MiB** | 7.30 MiB | 12.78 MiB |
| **Day 365** (1 virtual year, ~52 hours) | 96,624 | 9.67 MiB | 5.93 MiB | 17.0 KB | **15.61 MiB** | 55.48 MiB | 71.09 MiB |

### Observed Annual Growth Rates (20-citizen baseline)
- **Compressed event segments (`events/era-0001/*.jsonl.gz`, `mtime=0`):** ~5.93 MiB / virtual year (~114 KB per 7-day slot).
- **Text checkpoint shards (`checkpoint/*.json`):** ~5.27 MiB baseline (dominated by static 128×128 tile grid) growing modestly with memories/chronicle/metrics (~9.67 MiB at Year 1).
- **Local `check_storage_gates()` threshold check (§14.2):**
  - Default thresholds in `config/owner.toml`: `storage_warn_mib = 200`, `git_pack_warn_mib = 250`, `storage_hard_stop_mib = 500`.
  - At Day 365, committed tree is **15.61 MiB** (`7.8%` of 200 MiB warn gate) and even including ephemeral `.runtime/world.sqlite` is **71.09 MiB** (`35.5%` of 200 MiB warn gate).
- **Multi-year durability & archival projection:** Assuming bounded hot memories and stable population (~20–40 citizens), durable event logs accumulate at ~6 MiB/virtual year (~60 MiB over 10 virtual years = 3,650 days). Epoch archival (`export_verified_archive` + `recover` epoch rotation) triggers safely well before the 200 MiB warn / 500 MiB hard-stop gates.

---

## 2. Static Observer Bundle & Payload Budgets (§19)

| Target | Acceptance Budget | Measured (`ac865b5bf4fc1d6f`, Day 14) | Status |
|---|---|---|---|
| Initial JS bundle (`index`) | <= 500 KiB gzip | **61.78 KiB gzip** (196.41 KB raw) | ✅ PASS |
| Lazy WebGL renderer chunk (`pixi`) | Code-split chunk | **280.96 KiB gzip** (979.11 KB raw) | ✅ PASS |
| Combined JS (even eager) | <= 500 KiB gzip | **342.74 KiB gzip** | ✅ PASS |
| `web/public/` complete snapshot tree | — | **4.25 MiB** (96 files incl. sprite atlas + tiles + citizen dossiers) | ✅ PASS |

---

## 3. Simulation Runtime & Memory Benchmarks (§19, G8)

| Scenario | §19 Budget | Measured | Notes |
|---|---|---|---|
| 20 citizens × 7 virtual days (derived from 365d=117.23s) | < 15.0s | **~2.25s** | 6.7× faster than budget |
| 200 citizens × 7 virtual days (`genesis benchmark --population 200 --days 7`) | < 60.0s | **5.984s** | 10× faster than budget; final pop=200 |
| 200 citizens × 7 virtual days peak Python allocation (`tracemalloc`) | < 512 MiB | **13.95 MiB** traced peak (33.55s w/ profiler overhead) | ~100 MiB OS RSS observed on workers |
| 200 citizens × 365 virtual days (`genesis benchmark --population 200 --days 365`) | Invariants green | **102.89s**, 0 invariant violations | Natural starvation collapse (`pop=0`) under 200-pop crowding on 12 plots |
| 30-seed × 365-day calibration (`docs/calibration-report.md`) | >= 80% survival | **28/30 = 93.3%** survival | Natural extinction on 2 seeds (`281021`, `300005`); zero rescue interventions |

---

## 4. Remaining External Operational Gates (§23, G8/G9)

The following gates depend on external accounts/time outside a local sandbox and remain owner-verified:
1. **72-hour continuous permitted scheduler trial (G8):** Requires owner review of GitHub Actions Terms before uncommenting `schedule` in `.github/workflows/world.yml` and setting `github_actions_schedule_approved = true` in `config/owner.toml`.
2. **Owner NVIDIA live probe (G9):** Requires owner `NVIDIA_API_KEY` and `genesis doctor --probe-nvidia --state-dir ./state` to verify free-tier RPM/quota ceilings before switching `config/ai.toml` from `mode = "offline"` to `mode = "budgeted"`.
