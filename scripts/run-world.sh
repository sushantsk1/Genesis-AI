#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
STATE_DIR="${ROOT_DIR}/state-worktree"
BRANCH="world-state"

# Ensure state branch worktree exists; never auto-init if world-state already exists with corrupt files
rm -rf "${STATE_DIR}"
if git ls-remote --exit-code --heads origin "${BRANCH}" >/dev/null 2>&1; then
  git fetch origin "${BRANCH}"
  git worktree add "${STATE_DIR}" "origin/${BRANCH}"
  git -C "${STATE_DIR}" checkout -B "${BRANCH}" "origin/${BRANCH}"
  git -C "${STATE_DIR}" config user.name "github-actions[bot]"
  git -C "${STATE_DIR}" config user.email "41898282+github-actions[bot]@users.noreply.github.com"
else
  echo "world-state branch not initialized; explicit owner init required." >&2
  exit 5
fi

cd "${ROOT_DIR}/engine"
if [[ "${GITHUB_EVENT_NAME:-}" == "schedule" ]]; then
  uv run python -c "
from genesis.config import load_bundle
b = load_bundle()
raise SystemExit(0 if b.owner.github_actions_schedule_approved else 5)
"
fi

if [[ -n "${GITHUB_REPOSITORY:-}" ]]; then
  uv run genesis commands ingest --repo "${GITHUB_REPOSITORY}" --state-dir "${STATE_DIR}"
fi
AI_ARGS=""
if [[ -n "${NVIDIA_API_KEY:-}" ]]; then
  AI_ARGS="--budgeted"
fi
uv run genesis tick --due-slots --state-dir "${STATE_DIR}" --deadline-seconds 600 --live ${AI_ARGS}

STATE_SHA="$(git -C "${STATE_DIR}" rev-parse HEAD)"
echo "state_sha=${STATE_SHA}" >> "${GITHUB_OUTPUT:-/dev/null}"
