"""Episodic, semantic, and social memory scoring, retrieval, and hot compaction (§5.5)."""

from __future__ import annotations

import json
import math
import sqlite3
from typing import Any

from genesis.ids import IdAllocator


def compute_salience_milli(
    novelty_milli: int,
    magnitude_milli: int,
    relevance_milli: int,
    emotion_milli: int,
) -> int:
    val = (250 * novelty_milli + 300 * magnitude_milli + 300 * relevance_milli + 150 * emotion_milli) // 1000
    return max(0, min(1000, val))


def _quantized_recency_milli(age_days: int) -> int:
    # Deterministic quantized exp(-age_days / 60) -> 0..1000 integer
    if age_days <= 0:
        return 1000
    if age_days >= 420:
        return 1
    return max(1, int(round(1000.0 * math.exp(-age_days / 60.0))))


def score_memories_from_rows(
    rows: list[Any],
    current_day: int,
    query_tags: set[str],
    fam_by_target: dict[str, int] | None = None,
    limit: int = 8,
) -> list[dict[str, Any]]:
    scored: list[tuple[int, str, dict[str, Any]]] = []
    for r in rows:
        tags = set(json.loads(r["tags_json"]))
        overlap = (1000 * len(tags & query_tags)) // max(1, len(query_tags)) if query_tags else 0
        recency = _quantized_recency_milli(max(0, current_day - r["day"]))
        rel_bonus = 0
        if r["related_citizen_id"] and fam_by_target:
            fam = fam_by_target.get(r["related_citizen_id"])
            if fam is not None:
                rel_bonus = min(1000, fam // 10)
        score = (450 * overlap + 250 * r["salience_milli"] + 200 * recency + 100 * rel_bonus) // 1000
        scored.append((score, r["id"], {
            "id": r["id"],
            "day": r["day"],
            "kind": r["kind"],
            "salience_milli": r["salience_milli"],
            "tags": sorted(tags),
            "summary": r["summary"],
            "event_ids": json.loads(r["event_ids_json"]),
        }))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [item[2] for item in scored[:limit]]


def retrieve_memories(
    conn: sqlite3.Connection,
    citizen_id: str,
    current_day: int,
    query_tags: set[str],
    limit: int = 8,
) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT * FROM memory WHERE citizen_id = ? ORDER BY day DESC, id DESC LIMIT 96", (citizen_id,)).fetchall()
    fam_by_target: dict[str, int] = {}
    if any(r["related_citizen_id"] for r in rows):
        fam_by_target = {
            rr["target_id"]: int(rr["familiarity"])
            for rr in conn.execute("SELECT target_id, familiarity FROM relationship WHERE source_id = ?", (citizen_id,)).fetchall()
        }
    return score_memories_from_rows(rows, current_day, query_tags, fam_by_target, limit=limit)


def add_memory_with_compaction(
    conn: sqlite3.Connection,
    ids: IdAllocator,
    citizen_id: str,
    kind: str,
    event_ids: list[str],
    salience_milli: int,
    tags: list[str],
    summary: str,
    emit_fn: Any,
    cause_ids: list[str],
    root_id: str,
    related_citizen_id: str | None = None,
    episodic_cap: int = 64,
    semantic_cap: int = 32,
) -> None:
    mid = ids.next_id("memory")
    emit_fn(
        "MEMORY_ADDED",
        {
            "id": mid,
            "citizen_id": citizen_id,
            "kind": kind,
            "event_ids": event_ids,
            "salience_milli": salience_milli,
            "tags": tags,
            "summary": summary[:240],
            "visibility": "private",
            "related_citizen_id": related_citizen_id,
            "episodic_cap": episodic_cap,
            "semantic_cap": semantic_cap,
        },
        actor_id=citizen_id,
        cause_ids=cause_ids,
        root_id=root_id,
    )
