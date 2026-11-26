"""Bounded causal reaction & scheduled event queue (§3.2, §6, §24.3)."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from genesis.domain.event import ScheduledEvent
from genesis.ids import IdAllocator
from genesis.storage.sqlite import canonical_json


class BoundedEventQueue:
    """Enforces max_causal_depth_per_day (4) and max_reactions_per_day (200)."""

    def __init__(self, max_depth: int = 4, max_reactions_per_day: int = 200) -> None:
        self.max_depth = max_depth
        self.max_reactions_per_day = max_reactions_per_day
        self.reactions_today = 0

    def reset_day(self) -> None:
        self.reactions_today = 0

    def can_emit_reaction(self, depth: int) -> bool:
        return depth <= self.max_depth and self.reactions_today < self.max_reactions_per_day

    def record_reaction(self) -> None:
        self.reactions_today += 1


def enqueue_scheduled_event(
    conn: sqlite3.Connection,
    ids: IdAllocator,
    due_day: int,
    phase: str,
    priority: int,
    parent_event_id: str,
    kind: str,
    target_id: str | None,
    payload: dict[str, Any],
) -> ScheduledEvent:
    se_id = ids.next_id("scheduled_event")
    se = ScheduledEvent(
        id=se_id,
        due_day=due_day,
        phase=phase,  # type: ignore[arg-type]
        priority=priority,
        parent_event_id=parent_event_id,
        kind=kind,
        target_id=target_id,
        payload=payload,
        status="pending",
    )
    conn.execute(
        """INSERT INTO scheduled_event(id, due_day, phase, priority, parent_event_id, kind, target_id, payload_json, status, cancel_reason)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', NULL)""",
        (se.id, se.due_day, se.phase, se.priority, se.parent_event_id, se.kind, se.target_id, canonical_json(se.payload)),
    )
    return se


def fetch_due_scheduled_events(conn: sqlite3.Connection, day: int, phase: str) -> list[ScheduledEvent]:
    rows = conn.execute(
        """SELECT * FROM scheduled_event
           WHERE status = 'pending' AND (due_day < ? OR (due_day = ? AND phase = ?))
           ORDER BY due_day ASC, priority ASC, id ASC""",
        (day, day, phase),
    ).fetchall()
    return [
        ScheduledEvent(
            id=r["id"],
            due_day=r["due_day"],
            phase=r["phase"],
            priority=r["priority"],
            parent_event_id=r["parent_event_id"],
            kind=r["kind"],
            target_id=r["target_id"],
            payload=json.loads(r["payload_json"]),
            status=r["status"],
            cancel_reason=r["cancel_reason"],
        )
        for r in rows
    ]
