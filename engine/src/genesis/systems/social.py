"""Claims, observations, belief confidence updates, and social communication (§5.2, §10.1, §24.4)."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from genesis.ids import IdAllocator


def record_claim_and_observation(
    conn: sqlite3.Connection,
    ids: IdAllocator,
    citizen_id: str,
    kind: str,
    subject_id: str,
    object_id: str,
    content_code: str,
    proposition: str,
    origin_event_id: str,
    source_id: str,
    evidence_confidence_milli: int,
    day: int,
    emit_fn: Any,
    cause_ids: list[str],
    root_id: str,
    is_false_rumor: bool = False,
    contradicts_claim_id: str | None = None,
) -> str:
    """Create or reuse claim, record observation, and update citizen belief with provenance deduplication (§5.2)."""
    existing_claim = conn.execute(
        "SELECT id FROM claim WHERE kind = ? AND subject_id = ? AND object_id = ? AND content_code = ?",
        (kind, subject_id, object_id, content_code),
    ).fetchone()
    if existing_claim:
        claim_id = existing_claim["id"]
    else:
        claim_id = ids.next_id("claim")
        emit_fn(
            "CLAIM_CREATED",
            {
                "id": claim_id,
                "kind": kind,
                "subject_id": subject_id,
                "object_id": object_id,
                "content_code": content_code,
                "origin_event_id": origin_event_id,
                "is_false_rumor": is_false_rumor,
            },
            cause_ids=cause_ids,
            root_id=root_id,
        )

    obs_id = ids.next_id("observation")
    emit_fn(
        "OBSERVATION_RECORDED",
        {
            "id": obs_id,
            "citizen_id": citizen_id,
            "claim_id": claim_id,
            "event_id": origin_event_id,
            "source_id": source_id,
            "confidence_milli": evidence_confidence_milli,
        },
        actor_id=citizen_id,
        cause_ids=cause_ids,
        root_id=root_id,
    )

    belief = conn.execute(
        "SELECT * FROM belief WHERE citizen_id = ? AND claim_id = ?",
        (citizen_id, claim_id),
    ).fetchone()
    if belief is None:
        new_conf = max(0, min(1000, evidence_confidence_milli))
        prov = [origin_event_id]
        sources = [source_id]
    else:
        sources = json.loads(belief["source_ids_json"])
        prov = json.loads(belief["provenance_event_ids_json"])
        c_old = belief["confidence_milli"]
        if source_id in sources:
            # Repeated same source does not multiply evidence (§5.2)
            new_conf = c_old
        else:
            sources.append(source_id)
            if origin_event_id not in prov:
                prov.append(origin_event_id)
            # c_new = c_old + (1 - c_old) * evidence * 0.3
            delta = ((1000 - c_old) * evidence_confidence_milli * 300) // 1_000_000
            new_conf = min(1000, c_old + max(1, delta))

    emit_fn(
        "BELIEF_UPDATED",
        {
            "citizen_id": citizen_id,
            "claim_id": claim_id,
            "proposition": proposition,
            "confidence_milli": new_conf,
            "provenance_event_ids": prov[-12:],
            "source_ids": sources[-12:],
            "contradicts_claim_id": contradicts_claim_id,
        },
        actor_id=citizen_id,
        cause_ids=cause_ids,
        root_id=root_id,
    )

    # If contradicting claim exists on citizen, reduce its confidence (§5.2)
    if contradicts_claim_id:
        contra = conn.execute(
            "SELECT * FROM belief WHERE citizen_id = ? AND claim_id = ?",
            (citizen_id, contradicts_claim_id),
        ).fetchone()
        if contra is not None:
            c_old = contra["confidence_milli"]
            drop = (c_old * evidence_confidence_milli * 300) // 1_000_000
            new_c = max(0, c_old - max(1, drop))
            emit_fn(
                "BELIEF_UPDATED",
                {
                    "citizen_id": citizen_id,
                    "claim_id": contradicts_claim_id,
                    "proposition": contra["proposition"],
                    "confidence_milli": new_c,
                    "provenance_event_ids": json.loads(contra["provenance_event_ids_json"]),
                    "source_ids": json.loads(contra["source_ids_json"]),
                    "contradicts_claim_id": claim_id,
                },
                actor_id=citizen_id,
                cause_ids=cause_ids,
                root_id=root_id,
            )

    return claim_id
