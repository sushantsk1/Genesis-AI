#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
STATE_DIR="${ROOT_DIR}/state-worktree"
BRANCH="world-state"

if [[ -z "${STATE_SHA:-}" ]] || ! [[ "${STATE_SHA}" =~ ^[0-9a-f]{40}$ ]]; then
  echo "Invalid or missing STATE_SHA: ${STATE_SHA:-unset}" >&2
  exit 6
fi

rm -rf "${STATE_DIR}"
git fetch origin "${BRANCH}"
git worktree add "${STATE_DIR}" "${STATE_SHA}"

cd "${ROOT_DIR}/engine"
uv run genesis validate --state-dir "${STATE_DIR}"
uv run genesis export --state-dir "${STATE_DIR}" --out "${ROOT_DIR}/web/public" --state-revision "${STATE_SHA}"

cd "${ROOT_DIR}/web"
npm ci
npm run typecheck
npm run build
