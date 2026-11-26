"""Manifest and health ops persistence (§14.1, §19)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from genesis.storage.sqlite import canonical_json


def read_health(state_dir: Path) -> dict[str, Any]:
    path = state_dir / "ops" / "health.json"
    if not path.exists():
        return {
            "consecutive_failures": 0,
            "frozen": False,
            "last_success_utc": None,
            "last_error": None,
            "degraded_reason": None,
            "storage_status": "ok",
            "checkout_bytes": 0,
        }
    return json.loads(path.read_text(encoding="utf-8"))


def write_health(state_dir: Path, health: dict[str, Any]) -> None:
    path = state_dir / "ops" / "health.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(canonical_json(health), encoding="utf-8")
