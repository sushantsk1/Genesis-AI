"""Structured JSON operational logging (§19)."""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from typing import Any


def emit_log(event_name: str, **fields: Any) -> None:
    # Never include secrets or raw prompts in operational logs
    safe = {
        k: v
        for k, v in fields.items()
        if "key" not in k.lower() and "token" not in k.lower() and "prompt" not in k.lower()
    }
    record = {
        "ts_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "event": event_name,
        **safe,
    }
    sys.stderr.write(json.dumps(record, separators=(",", ":"), ensure_ascii=False) + "\n")
