"""GitHub issue command ingestion, authorization, and DAWN command application (§13, §24.5)."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from datetime import UTC, datetime
from typing import Any

import httpx
from pydantic import ValidationError

from genesis.bootstrap import PERSONALITY_AXES, SKILL_IDS, VALUE_AXES
from genesis.cognition.nvidia import sanitize_public_text
from genesis.config import GenesisBundle
from genesis.domain.command import CommandReceipt, CreatorCommand
from genesis.ids import IdAllocator
from genesis.rng import RandomStream
from genesis.storage.sqlite import canonical_json
from genesis.systems.social import record_claim_and_observation


def _payload_sha256(body_text: str) -> str:
    return hashlib.sha256(body_text.strip().encode("utf-8")).hexdigest()


def extract_json_block(issue_body: str) -> str:
    text = issue_body.strip()
    if "```json" in text:
        start = text.index("```json") + len("```json")
        end = text.index("```", start)
        return text[start:end].strip()
    if "```" in text:
        start = text.index("```") + len("```")
        end = text.index("```", start)
        return text[start:end].strip()
    return text


def ingest_github_issues(
    conn: sqlite3.Connection,
    bundle: GenesisBundle,
    repo_slug: str,
    issues_payload: list[dict[str, Any]] | None = None,
) -> list[CommandReceipt]:
    """Validate and queue owner-authored GitHub command issues without mutating world state (§13)."""
    if bundle.owner.owner_github_user_id <= 0:
        return []
    if bundle.owner.repository and repo_slug != bundle.owner.repository:
        return []

    if issues_payload is None:
        token = os.environ.get("GH_TOKEN", "")
        headers = {"Accept": "application/vnd.github+json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        issues_payload = []
        with httpx.Client(timeout=15.0) as client:
            page = 1
            while page <= 50:
                resp = client.get(
                    f"https://api.github.com/repos/{repo_slug}/issues",
                    params={"labels": "genesis-command", "state": "all", "per_page": 100, "page": page, "sort": "created", "direction": "asc"},
                    headers=headers,
                )
                resp.raise_for_status()
                batch = resp.json()
                if not batch:
                    break
                issues_payload.extend(batch)
                if len(batch) < 100:
                    break
                page += 1

    world_row = conn.execute("SELECT id FROM world LIMIT 1").fetchone()
    world_id = world_row["id"] if world_row else ""
    receipts: list[CommandReceipt] = []
    now_iso = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    conn.execute("BEGIN IMMEDIATE")
    try:
        for issue in sorted(issues_payload, key=lambda i: int(i["number"])):
            if len(receipts) >= bundle.owner.max_commands_per_run:
                break
            ext_id = f"github:{repo_slug}:issue:{issue['number']}"
            author_id = int(issue.get("user", {}).get("id", 0))
            raw_body = str(issue.get("body") or "")
            p_hash = _payload_sha256(raw_body)

            existing = conn.execute("SELECT * FROM command_receipt WHERE external_id = ?", (ext_id,)).fetchone()
            if existing is not None:
                if existing["payload_hash"] != p_hash:
                    conn.execute(
                        "UPDATE command_receipt SET reason = ? WHERE external_id = ?",
                        ("edited_after_receipt_ignored", ext_id),
                    )
                continue

            if author_id != bundle.owner.owner_github_user_id:
                rec = CommandReceipt(
                    external_id=ext_id,
                    payload_hash=p_hash,
                    actor_id=f"github_user:{author_id}",
                    status="rejected",
                    reason="unauthorized_author_id",
                    accepted_at=now_iso,
                )
            else:
                try:
                    raw_json = json.loads(extract_json_block(raw_body))
                    cmd = CreatorCommand.model_validate(raw_json)
                    if cmd.world_id != world_id:
                        raise ValueError(f"world_id mismatch: {cmd.world_id} != {world_id}")
                    if cmd.type == "MESSAGE_CITIZEN":
                        pending_msg = conn.execute(
                            """SELECT 1 FROM scheduled_event
                               WHERE status = 'pending' AND kind = 'creator_command'
                                 AND target_id = ? AND json_extract(payload_json, '$.type') = 'MESSAGE_CITIZEN'
                               LIMIT 1""",
                            (cmd.target,),
                        ).fetchone()
                        if pending_msg is not None:
                            raise ValueError("one_pending_message_per_citizen")
                    rec = CommandReceipt(
                        external_id=ext_id,
                        payload_hash=p_hash,
                        actor_id=f"github_user:{author_id}",
                        status="pending",
                        reason="queued",
                        accepted_at=now_iso,
                    )
                    # Store parsed command in scheduled_event or receipt? Keep validated JSON in reason/payload? Store in scheduled_event!
                    ids_row = conn.execute("SELECT next_ids_json FROM world WHERE id = ?", (world_id,)).fetchone()
                    ids = IdAllocator.from_dict(json.loads(ids_row["next_ids_json"]))
                    se_id = ids.next_id("scheduled_event")
                    conn.execute(
                        "INSERT INTO scheduled_event(id, due_day, phase, priority, parent_event_id, kind, target_id, payload_json, status, cancel_reason) VALUES (?, 0, 'DAWN', 1, ?, 'creator_command', ?, ?, 'pending', NULL)",
                        (se_id, ext_id, cmd.target, canonical_json(cmd.model_dump())),
                    )
                    conn.execute("UPDATE world SET next_ids_json = ? WHERE id = ?", (canonical_json(ids.to_dict()), world_id))
                except (json.JSONDecodeError, ValidationError, ValueError) as exc:
                    rec = CommandReceipt(
                        external_id=ext_id,
                        payload_hash=p_hash,
                        actor_id=f"github_user:{author_id}",
                        status="rejected",
                        reason=f"invalid_command:{type(exc).__name__}",
                        accepted_at=now_iso,
                    )

            conn.execute(
                "INSERT INTO command_receipt(external_id, payload_hash, actor_id, status, reason, result_event_ids_json, accepted_at) VALUES (?, ?, ?, ?, ?, '[]', ?)",
                (rec.external_id, rec.payload_hash, rec.actor_id, rec.status, rec.reason, rec.accepted_at),
            )
            receipts.append(rec)
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return receipts


def apply_command_direct(
    conn: sqlite3.Connection,
    bundle: GenesisBundle,
    cmd: CreatorCommand,
    external_id: str,
    day: int,
    emit_fn: Any,
    ids: IdAllocator,
    root_ev_id: str,
) -> tuple[bool, str, list[str]]:
    """Execute one validated CreatorCommand inside an active DAWN transaction (§13)."""
    world = conn.execute("SELECT * FROM world LIMIT 1").fetchone()
    emitted: list[str] = []
    ct = cmd.type
    p = cmd.params
    rng = RandomStream(world["seed"], day, "DAWN", "creator", external_id, ct)

    if ct == "PAUSE":
        ev = emit_fn("WORLD_PAUSED", {"pause_started_at": int(p.get("utc", 0))}, cause_ids=[root_ev_id], root_id=root_ev_id)
        emitted.append(ev)
    elif ct == "RESUME":
        ev = emit_fn("WORLD_RESUMED", {"last_completed_slot": int(p.get("slot", world["last_completed_slot"])), "skipped_slots": 0, "status": "running"}, cause_ids=[root_ev_id], root_id=root_ev_id)
        emitted.append(ev)
    elif ct == "RAIN":
        intensity = max(0, min(100, int(p.get("intensity", 50))))
        new_m = min(1000, world["global_moisture_milli"] + intensity * 3)
        ev = emit_fn("WEATHER_UPDATED", {
            "weather_pattern": "rain", "temperature_c_tenths": world["temperature_c_tenths"],
            "global_moisture_milli": new_m, "drought_streak_days": 0, "flood_streak_days": world["flood_streak_days"],
        }, cause_ids=[root_ev_id], root_id=root_ev_id)
        emitted.append(ev)
    elif ct == "DROUGHT":
        intensity = max(0, min(100, int(p.get("intensity", 50))))
        new_m = max(0, world["global_moisture_milli"] - intensity * 4)
        ev = emit_fn("WEATHER_UPDATED", {
            "weather_pattern": "clear", "temperature_c_tenths": world["temperature_c_tenths"] + 40,
            "global_moisture_milli": new_m, "drought_streak_days": world["drought_streak_days"] + 3, "flood_streak_days": 0,
        }, cause_ids=[root_ev_id], root_id=root_ev_id)
        emitted.append(ev)
    elif ct == "FLOOD":
        ev = emit_fn("WEATHER_UPDATED", {
            "weather_pattern": "storm", "temperature_c_tenths": world["temperature_c_tenths"],
            "global_moisture_milli": 950, "drought_streak_days": 0, "flood_streak_days": 3,
        }, cause_ids=[root_ev_id], root_id=root_ev_id)
        emitted.append(ev)
    elif ct == "EARTHQUAKE":
        intensity = max(0, min(100, int(p.get("intensity", 40))))
        dmg = intensity * 30
        for st in conn.execute("SELECT * FROM structure WHERE status != 'ruined' ORDER BY id LIMIT 10").fetchall():
            new_c = max(0, st["condition_bp"] - dmg)
            ev = emit_fn("STRUCTURE_CONDITION_UPDATED", {
                "structure_id": st["id"], "condition_bp": new_c,
                "status": "ruined" if new_c == 0 else ("unusable" if new_c < 2000 else "active"),
            }, cause_ids=[root_ev_id], root_id=root_ev_id)
            emitted.append(ev)
    elif ct == "DISEASE":
        count = max(1, min(5, int(p.get("count", 2))))
        living = conn.execute("SELECT * FROM citizen WHERE status != 'dead' ORDER BY id LIMIT ?", (count,)).fetchall()
        for c in living:
            ev = emit_fn("CITIZEN_NEEDS_UPDATED", {
                "citizen_id": c["id"], "hunger_milli": c["hunger_milli"], "thirst_milli": c["thirst_milli"],
                "fatigue_milli": c["fatigue_milli"], "safety_deficit_milli": c["safety_deficit_milli"],
                "social_deficit_milli": c["social_deficit_milli"], "health_milli": c["health_milli"],
                "life_satisfaction_milli": c["life_satisfaction_milli"],
                "illness_days_remaining": 7, "illness_daily_damage_milli": 25,
            }, actor_id=c["id"], cause_ids=[root_ev_id], root_id=root_ev_id)
            emitted.append(ev)
    elif ct == "GIFT_RESOURCE":
        res = str(p["resource"])
        qty = max(1, min(1000, int(p["quantity"])))
        if res not in bundle.content.resources:
            return False, "unknown_resource", []
        res_def = bundle.content.resources[res]
        amt = qty if res_def.discrete else (qty * 100 if res == "gold" else qty * 1000)
        acct_id = cmd.target
        if conn.execute("SELECT 1 FROM account WHERE id = ?", (acct_id,)).fetchone() is None:
            st = conn.execute("SELECT public_account_id FROM settlement WHERE id = ? OR status = 'active' LIMIT 1", (cmd.target,)).fetchone()
            if st is None:
                return False, "invalid_target_account", []
            acct_id = st["public_account_id"]
        ev = emit_fn("LEDGER_TRANSFER", {
            "ledger_id": ids.next_id("ledger"), "debit_account": "src_intervention", "credit_account": acct_id,
            "resource_id": res, "quantity": amt, "reason": "creator_gift",
        }, cause_ids=[root_ev_id], root_id=root_ev_id)
        emitted.append(ev)
    elif ct == "DISCOVER_DEPOSIT":
        tx, ty = int(p["x"]), int(p["y"])
        res = str(p["resource"])
        qty = max(1, min(500, int(p["quantity"]))) * 1000
        t = conn.execute("SELECT * FROM tile WHERE x = ? AND y = ?", (tx, ty)).fetchone()
        col = {"stone": "stone_stock_milli", "iron_ore": "iron_ore_stock_milli", "gold_ore": "gold_ore_stock_milli"}.get(res)
        if t is None or col is None:
            return False, "invalid_tile_or_deposit_resource", []
        nt = dict(t)
        nt[col] += qty
        ev = emit_fn("TILE_ENVIRONMENT_UPDATED", nt, tile=(tx, ty), cause_ids=[root_ev_id], root_id=root_ev_id)
        emitted.append(ev)
    elif ct == "INTRODUCE_CITIZENS":
        count = max(1, min(20, int(p.get("count", 2))))
        living_cnt = conn.execute("SELECT COUNT(*) AS c FROM citizen WHERE status != 'dead'").fetchone()["c"]
        reserved_cnt = conn.execute("SELECT COUNT(*) AS c FROM birth_reservation WHERE status = 'reserved'").fetchone()["c"]
        if living_cnt + reserved_cnt + count > bundle.simulation.max_living_citizens:
            return False, "capacity_constraint", []
        st = conn.execute("SELECT * FROM settlement WHERE status = 'active' ORDER BY id LIMIT 1").fetchone()
        if st is None:
            return False, "no_settlement", []
        sx, sy = st["center_x"], st["center_y"]
        fnames = bundle.content.names["first_names"]
        lnames = bundle.content.names["family_names"]
        for i in range(count):
            cid = ids.next_id("citizen")
            cacct = ids.next_id("account")
            emit_fn("ACCOUNT_CREATED", {"id": cacct, "owner_type": "citizen", "owner_id": cid, "kind": "normal"}, cause_ids=[root_ev_id], root_id=root_ev_id)
            p_vec = {ax: rng.rand_range(150, 850) for ax in PERSONALITY_AXES}
            vals = {ax: 1000 // len(VALUE_AXES) for ax in VALUE_AXES}
            skills = {sk: rng.rand_range(15, 45) for sk in SKILL_IDS}
            ev = emit_fn("CITIZEN_CREATED", {
                "citizen": {
                    "id": cid, "name": f"{rng.choice(fnames)} {rng.choice(lnames)}",
                    "birth_day": day - rng.rand_range(18, 32) * 365,
                    "appearance_seed": rng.rand_range(1, 1_000_000),
                    "reproductive_category": "A" if i % 2 == 0 else "B",
                    "x": sx, "y": sy, "settlement_id": st["id"], "household_id": None, "account_id": cacct,
                    "job": "farmer", "hobby": "storytelling",
                    "emotion": {"fear": 0, "anger": 0, "joy": 550, "grief": 0, "stress": 80, "loneliness": 50, "boredom": 0, "recognition_deficit": 0, "curiosity_drive": 400},
                    "personality": p_vec, "values": vals,
                },
                "skills": skills, "parent_ids": [],
            }, actor_id=cid, tile=(sx, sy), cause_ids=[root_ev_id], root_id=root_ev_id)
            emitted.append(ev)
        if world["status"] == "extinct":
            emit_fn("WORLD_STATUS_CHANGED", {"status": "running"}, cause_ids=[root_ev_id], root_id=root_ev_id)
    elif ct == "MESSAGE_CITIZEN":
        target = conn.execute("SELECT * FROM citizen WHERE id = ? AND status != 'dead'", (cmd.target,)).fetchone()
        if target is None:
            return False, "target_dead_or_missing", []
        raw_text = str(p.get("text", ""))
        safe_txt, withheld, w_reason = sanitize_public_text(raw_text, bundle.ai.max_dialogue_chars)
        pt_id = f"pt_{ids.next_id('event')}"
        ev = emit_fn("CREATOR_MESSAGE_RECEIVED", {
            "citizen_id": target["id"], "safe_text": safe_txt,
            "public_text": {
                "id": pt_id, "citizen_id": target["id"],
                "raw_hash": hashlib.sha256(raw_text.encode("utf-8")).hexdigest(),
                "safe_text": safe_txt, "withheld": withheld, "withheld_reason": w_reason,
            },
        }, actor_id=target["id"], cause_ids=[root_ev_id], root_id=root_ev_id)
        emitted.append(ev)
        record_claim_and_observation(
            conn, ids, target["id"], "mysterious_entity", target["id"], "", "creator_message",
            f"Heard mysterious voice: {safe_txt[:120]}", ev, "mysterious_entity", 500, day, emit_fn, [ev], root_ev_id,
        )

    applied_ev = emit_fn("CREATOR_COMMAND_APPLIED", {"external_id": external_id, "command_type": ct, "target": cmd.target}, cause_ids=[root_ev_id], root_id=root_ev_id)
    emitted.append(applied_ev)
    return True, "applied", emitted


def apply_admin_pause_resume(
    conn: sqlite3.Connection,
    bundle: GenesisBundle,
    now_utc: int,
) -> int:
    """Process pending PAUSE/RESUME administrative transitions outside virtual day advancement (§3.1, §24.5)."""
    from genesis.clock import utc_epoch_to_slot
    from genesis.domain.event import DomainEvent
    from genesis.simulation.reducer import Reducer

    rows = conn.execute(
        """SELECT * FROM scheduled_event
           WHERE status = 'pending' AND kind = 'creator_command'
             AND json_extract(payload_json, '$.type') IN ('PAUSE', 'RESUME')
           ORDER BY id"""
    ).fetchall()
    if not rows:
        return 0
    world = conn.execute("SELECT * FROM world LIMIT 1").fetchone()
    ids = IdAllocator.from_dict(json.loads(world["next_ids_json"]))
    reducer = Reducer()
    applied = 0
    conn.execute("BEGIN IMMEDIATE")
    try:
        for se in rows:
            cmd = CreatorCommand.model_validate(json.loads(se["payload_json"]))
            ext_id = se["parent_event_id"]
            eid = ids.next_id("event")
            seq = conn.execute("SELECT last_seq FROM world WHERE id = ?", (world["id"],)).fetchone()["last_seq"] + 1
            if cmd.type == "PAUSE":
                ev = DomainEvent(
                    id=eid, seq=seq, world_id=world["id"], epoch_id=world["epoch_id"],
                    day=world["day"], phase=world["phase"], type="WORLD_PAUSED",
                    data={"pause_started_at": now_utc}, root_id=eid,
                    rules_version=bundle.simulation.rules_version, schema_version=bundle.simulation.schema_version,
                )
            else:
                w_cur = conn.execute("SELECT last_completed_slot, pause_started_at FROM world LIMIT 1").fetchone()
                new_slot = utc_epoch_to_slot(now_utc, bundle.simulation.slot_seconds)
                skipped = max(0, new_slot - w_cur["last_completed_slot"] - 1)
                ev = DomainEvent(
                    id=eid, seq=seq, world_id=world["id"], epoch_id=world["epoch_id"],
                    day=world["day"], phase=world["phase"], type="WORLD_RESUMED",
                    data={"last_completed_slot": new_slot, "skipped_slots": skipped, "status": "running"},
                    root_id=eid, rules_version=bundle.simulation.rules_version, schema_version=bundle.simulation.schema_version,
                )
            reducer.apply(conn, ev)
            conn.execute("UPDATE scheduled_event SET status = 'applied' WHERE id = ?", (se["id"],))
            conn.execute(
                "UPDATE command_receipt SET status = 'applied', reason = 'applied', result_event_ids_json = ? WHERE external_id = ?",
                (canonical_json([eid]), ext_id),
            )
            applied += 1
        conn.execute("UPDATE world SET next_ids_json = ? WHERE id = ?", (canonical_json(ids.to_dict()), world["id"]))
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return applied


def apply_pending_dawn_commands(
    conn: sqlite3.Connection,
    bundle: GenesisBundle,
    day: int,
    emit_fn: Any,
    ids: IdAllocator,
    root_ev_id: str,
) -> None:
    """Apply pending owner commands queued by ingest_github_issues at DAWN."""
    rows = conn.execute(
        "SELECT * FROM scheduled_event WHERE status = 'pending' AND kind = 'creator_command' ORDER BY id"
    ).fetchall()
    msg_count = 0
    for se in rows:
        cmd = CreatorCommand.model_validate(json.loads(se["payload_json"]))
        ext_id = se["parent_event_id"]
        if cmd.type == "MESSAGE_CITIZEN":
            if msg_count >= bundle.owner.max_creator_messages_per_run:
                continue
            msg_count += 1
        ok, reason, ev_ids = apply_command_direct(conn, bundle, cmd, ext_id, day, emit_fn, ids, root_ev_id)
        conn.execute(
            "UPDATE scheduled_event SET status = ?, cancel_reason = ? WHERE id = ?",
            ("applied" if ok else "cancelled", None if ok else reason, se["id"]),
        )
        conn.execute(
            "UPDATE command_receipt SET status = ?, reason = ?, result_event_ids_json = ? WHERE external_id = ?",
            ("applied" if ok else "rejected", reason, canonical_json(ev_ids), ext_id),
        )
