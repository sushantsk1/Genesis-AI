#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/../engine"
uv sync --frozen --python 3.12
