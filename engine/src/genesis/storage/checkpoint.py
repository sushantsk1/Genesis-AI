"""Sharded durable checkpoint export, restore, deterministic gzip segments, and canonical simulation hash (§14)."""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import sqlite3
from pathlib import Path
from typing import Any

from genesis.storage.sqlite import canonical_json, immediate_tx

# Tables included in canonical simulation state (excluding operational telemetry/timestamps).
TILE_CHUNK_SIZE = 16
CITIZEN_CHUNK_SIZE = 50


def _gzip_deterministic(data: bytes) -> bytes:
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0, compresslevel=6) as gz:
        gz.write(data)
    return buf.getvalue()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _rows(conn: sqlite3.Connection, query: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(query, params).fetchall()]


def compute_simulation_hash(conn: sqlite3.Connection) -> str:
    """Compute canonical simulation state hash, excluding wall timestamps and ops telemetry (§3.3, §24.4)."""
    world_row = dict(conn.execute("SELECT * FROM world LIMIT 1").fetchone())
    # Exclude wall-clock operational fields from simulation hash
    for k in ("pause_started_at",):
        world_row.pop(k, None)

    state_snapshot = {
        "world": world_row,
        "tiles": _rows(conn, "SELECT * FROM tile ORDER BY x, y"),
        "accounts": _rows(conn, "SELECT * FROM account ORDER BY id"),
        "balances": _rows(conn, "SELECT * FROM balance ORDER BY account_id, resource_id"),
        "settlements": _rows(conn, "SELECT * FROM settlement ORDER BY id"),
        "households": _rows(conn, "SELECT * FROM household ORDER BY id"),
        "citizens": _rows(conn, "SELECT * FROM citizen ORDER BY id"),
        "lineage": _rows(conn, "SELECT * FROM lineage ORDER BY child_id, parent_id, relation_type"),
        "relationships": _rows(conn, "SELECT * FROM relationship ORDER BY source_id, target_id"),
        "skills": _rows(conn, "SELECT * FROM skill ORDER BY citizen_id, skill_id"),
        "goals": _rows(conn, "SELECT * FROM goal ORDER BY id"),
        "plans": _rows(conn, "SELECT * FROM plan ORDER BY id"),
        "claims": _rows(conn, "SELECT * FROM claim ORDER BY id"),
        "observations": _rows(conn, "SELECT * FROM observation ORDER BY id"),
        "beliefs": _rows(conn, "SELECT * FROM belief ORDER BY citizen_id, claim_id"),
        "memories": _rows(conn, "SELECT * FROM memory ORDER BY id"),
        "structures": _rows(conn, "SELECT * FROM structure ORDER BY id"),
        "crops": _rows(conn, "SELECT * FROM crop ORDER BY id"),
        "tasks": _rows(conn, "SELECT * FROM task ORDER BY id"),
        "market_orders": _rows(conn, "SELECT * FROM market_order ORDER BY id"),
        "market_trades": _rows(conn, "SELECT * FROM market_trade ORDER BY id"),
        "job_contracts": _rows(conn, "SELECT * FROM job_contract ORDER BY id"),
        "leases": _rows(conn, "SELECT * FROM lease ORDER BY id"),
        "debts": _rows(conn, "SELECT * FROM debt ORDER BY id"),
        "estates": _rows(conn, "SELECT * FROM estate ORDER BY id"),
        "institutions": _rows(conn, "SELECT * FROM institution ORDER BY id"),
        "memberships": _rows(conn, "SELECT * FROM membership ORDER BY group_type, group_id, citizen_id"),
        "laws": _rows(conn, "SELECT * FROM law ORDER BY id"),
        "proposals": _rows(conn, "SELECT * FROM proposal ORDER BY id"),
        "proposal_responses": _rows(conn, "SELECT * FROM proposal_response ORDER BY proposal_id, citizen_id"),
        "proposal_votes": _rows(conn, "SELECT * FROM proposal_vote ORDER BY proposal_id, voter_id"),
        "justice_cases": _rows(conn, "SELECT * FROM justice_case ORDER BY id"),
        "evidence": _rows(conn, "SELECT * FROM evidence ORDER BY id"),
        "pregnancies": _rows(conn, "SELECT * FROM pregnancy ORDER BY id"),
        "birth_reservations": _rows(conn, "SELECT * FROM birth_reservation ORDER BY id"),
        "technologies": _rows(conn, "SELECT * FROM technology ORDER BY settlement_id, tech_id"),
        "citizen_knowledge": _rows(conn, "SELECT * FROM citizen_knowledge ORDER BY citizen_id, tech_id"),
        "knowledge_records": _rows(conn, "SELECT * FROM knowledge_record ORDER BY id"),
        "facilities": _rows(conn, "SELECT * FROM facility ORDER BY structure_id"),
        "power_accounts": _rows(conn, "SELECT * FROM power_account ORDER BY settlement_id"),
        "cultures": _rows(conn, "SELECT * FROM culture ORDER BY id"),
        "treaties": _rows(conn, "SELECT * FROM treaty ORDER BY id"),
        "conflicts": _rows(conn, "SELECT * FROM conflict ORDER BY id"),
        "ration_services": _rows(conn, "SELECT * FROM ration_service ORDER BY citizen_id, day"),
        "scheduled_events": _rows(conn, "SELECT * FROM scheduled_event ORDER BY id"),
        "metrics_daily": _rows(conn, "SELECT * FROM metric_daily ORDER BY day"),
    }
    return _sha256_bytes(canonical_json(state_snapshot).encode("utf-8"))


def _write_if_changed(path: Path, content: bytes) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    digest = _sha256_bytes(content)
    if path.exists():
        existing = path.read_bytes()
        if existing == content:
            return digest
    path.write_bytes(content)
    return digest


def export_checkpoint(conn: sqlite3.Connection, state_dir: Path, previous_state_hash: str = "") -> dict[str, Any]:
    """Export durable sharded text checkpoint + compressed event segments + manifest (§14.1)."""
    ckpt_dir = state_dir / "checkpoint"
    tiles_dir = ckpt_dir / "tiles"
    citizens_dir = ckpt_dir / "citizens"
    events_dir = state_dir / "events" / "era-0001"
    ops_dir = state_dir / "ops"
    for d in (tiles_dir, citizens_dir, events_dir, ops_dir):
        d.mkdir(parents=True, exist_ok=True)

    world_row = dict(conn.execute("SELECT * FROM world LIMIT 1").fetchone())
    world_id = world_row["id"]
    world_day = world_row["day"]
    last_seq = world_row["last_seq"]
    sim_hash = compute_simulation_hash(conn)

    file_hashes: dict[str, str] = {}

    def write_json(rel: str, payload: Any) -> None:
        raw = canonical_json(payload).encode("utf-8")
        file_hashes[rel] = _write_if_changed(state_dir / rel, raw)

    write_json("checkpoint/world.json", {
        "world": world_row,
        "world_epoch": _rows(conn, "SELECT * FROM world_epoch ORDER BY id"),
        "content_registry_version": _rows(conn, "SELECT * FROM content_registry_version ORDER BY config_hash"),
        "scheduled_events": _rows(conn, "SELECT * FROM scheduled_event ORDER BY id"),
    })

    # Shard tiles into 16x16 chunks
    tiles = _rows(conn, "SELECT * FROM tile ORDER BY x, y")
    tile_chunks: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for t in tiles:
        key = (t["x"] // TILE_CHUNK_SIZE, t["y"] // TILE_CHUNK_SIZE)
        tile_chunks.setdefault(key, []).append(t)
    for (cx, cy), chunk_tiles in sorted(tile_chunks.items()):
        write_json(f"checkpoint/tiles/chunk-{cx:02d}-{cy:02d}.json", chunk_tiles)

    # Shard citizens by stable ID ranges (50 per chunk)
    citizens = _rows(conn, "SELECT * FROM citizen ORDER BY id")
    skills_by_c: dict[str, list[dict[str, Any]]] = {}
    for s in _rows(conn, "SELECT * FROM skill ORDER BY citizen_id, skill_id"):
        skills_by_c.setdefault(s["citizen_id"], []).append(s)
    goals_by_c: dict[str, list[dict[str, Any]]] = {}
    for g in _rows(conn, "SELECT * FROM goal ORDER BY id"):
        goals_by_c.setdefault(g["citizen_id"], []).append(g)
    plans_by_c: dict[str, list[dict[str, Any]]] = {}
    for p in _rows(conn, "SELECT * FROM plan ORDER BY id"):
        plans_by_c.setdefault(p["citizen_id"], []).append(p)
    beliefs_by_c: dict[str, list[dict[str, Any]]] = {}
    for b in _rows(conn, "SELECT * FROM belief ORDER BY citizen_id, claim_id"):
        beliefs_by_c.setdefault(b["citizen_id"], []).append(b)
    memories_by_c: dict[str, list[dict[str, Any]]] = {}
    for m in _rows(conn, "SELECT * FROM memory ORDER BY id"):
        memories_by_c.setdefault(m["citizen_id"], []).append(m)
    obs_by_c: dict[str, list[dict[str, Any]]] = {}
    for o in _rows(conn, "SELECT * FROM observation ORDER BY id"):
        obs_by_c.setdefault(o["citizen_id"], []).append(o)
    ration_by_c: dict[str, list[dict[str, Any]]] = {}
    for r in _rows(conn, "SELECT * FROM ration_service ORDER BY citizen_id, day"):
        ration_by_c.setdefault(r["citizen_id"], []).append(r)

    for idx in range(0, max(1, len(citizens)), CITIZEN_CHUNK_SIZE):
        batch = citizens[idx : idx + CITIZEN_CHUNK_SIZE]
        chunk_idx = idx // CITIZEN_CHUNK_SIZE
        chunk_data = {
            "citizens": batch,
            "skills": [s for c in batch for s in skills_by_c.get(c["id"], [])],
            "goals": [g for c in batch for g in goals_by_c.get(c["id"], [])],
            "plans": [p for c in batch for p in plans_by_c.get(c["id"], [])],
            "beliefs": [b for c in batch for b in beliefs_by_c.get(c["id"], [])],
            "memories": [m for c in batch for m in memories_by_c.get(c["id"], [])],
            "observations": [o for c in batch for o in obs_by_c.get(c["id"], [])],
            "ration_services": [r for c in batch for r in ration_by_c.get(c["id"], [])],
        }
        write_json(f"checkpoint/citizens/chunk-{chunk_idx:03d}.json", chunk_data)

    write_json("checkpoint/economy.json", {
        "accounts": _rows(conn, "SELECT * FROM account ORDER BY id"),
        "balances": _rows(conn, "SELECT * FROM balance ORDER BY account_id, resource_id"),
        "ledger": _rows(conn, "SELECT * FROM ledger ORDER BY id"),
        "structures": _rows(conn, "SELECT * FROM structure ORDER BY id"),
        "crops": _rows(conn, "SELECT * FROM crop ORDER BY id"),
        "tasks": _rows(conn, "SELECT * FROM task ORDER BY id"),
        "market_orders": _rows(conn, "SELECT * FROM market_order ORDER BY id"),
        "market_trades": _rows(conn, "SELECT * FROM market_trade ORDER BY id"),
        "job_contracts": _rows(conn, "SELECT * FROM job_contract ORDER BY id"),
        "leases": _rows(conn, "SELECT * FROM lease ORDER BY id"),
        "debts": _rows(conn, "SELECT * FROM debt ORDER BY id"),
        "estates": _rows(conn, "SELECT * FROM estate ORDER BY id"),
    })

    write_json("checkpoint/society.json", {
        "settlements": _rows(conn, "SELECT * FROM settlement ORDER BY id"),
        "households": _rows(conn, "SELECT * FROM household ORDER BY id"),
        "lineage": _rows(conn, "SELECT * FROM lineage ORDER BY child_id, parent_id, relation_type"),
        "relationships": _rows(conn, "SELECT * FROM relationship ORDER BY source_id, target_id"),
        "claims": _rows(conn, "SELECT * FROM claim ORDER BY id"),
        "institutions": _rows(conn, "SELECT * FROM institution ORDER BY id"),
        "memberships": _rows(conn, "SELECT * FROM membership ORDER BY group_type, group_id, citizen_id"),
        "laws": _rows(conn, "SELECT * FROM law ORDER BY id"),
        "proposals": _rows(conn, "SELECT * FROM proposal ORDER BY id"),
        "proposal_responses": _rows(conn, "SELECT * FROM proposal_response ORDER BY proposal_id, citizen_id"),
        "proposal_votes": _rows(conn, "SELECT * FROM proposal_vote ORDER BY proposal_id, voter_id"),
        "justice_cases": _rows(conn, "SELECT * FROM justice_case ORDER BY id"),
        "evidence": _rows(conn, "SELECT * FROM evidence ORDER BY id"),
        "pregnancies": _rows(conn, "SELECT * FROM pregnancy ORDER BY id"),
        "birth_reservations": _rows(conn, "SELECT * FROM birth_reservation ORDER BY id"),
        "cultures": _rows(conn, "SELECT * FROM culture ORDER BY id"),
        "treaties": _rows(conn, "SELECT * FROM treaty ORDER BY id"),
        "conflicts": _rows(conn, "SELECT * FROM conflict ORDER BY id"),
    })

    write_json("checkpoint/technology.json", {
        "technologies": _rows(conn, "SELECT * FROM technology ORDER BY settlement_id, tech_id"),
        "citizen_knowledge": _rows(conn, "SELECT * FROM citizen_knowledge ORDER BY citizen_id, tech_id"),
        "knowledge_records": _rows(conn, "SELECT * FROM knowledge_record ORDER BY id"),
        "facilities": _rows(conn, "SELECT * FROM facility ORDER BY structure_id"),
        "power_accounts": _rows(conn, "SELECT * FROM power_account ORDER BY settlement_id"),
    })

    write_json("checkpoint/pending.json", {
        "scheduled_events": _rows(conn, "SELECT * FROM scheduled_event WHERE status='pending' ORDER BY id"),
        "public_texts": _rows(conn, "SELECT * FROM public_text ORDER BY id"),
    })

    write_json("checkpoint/metrics.json", {
        "metrics_daily": _rows(conn, "SELECT * FROM metric_daily ORDER BY day"),
    })

    # Export compressed event segments in 7-day buckets (day-000000-000006, etc.)
    # Reuse already-finalized immutable segments whose day range is strictly before world_day
    prev_segs: dict[str, dict[str, Any]] = {}
    manifest_path = state_dir / "manifest.json"
    if manifest_path.exists():
        try:
            old_m = json.loads(manifest_path.read_text(encoding="utf-8"))
            for s in old_m.get("event_segments", []):
                prev_segs[s["path"]] = s
        except Exception:
            prev_segs = {}

    segments: list[dict[str, Any]] = []
    max_day_row = conn.execute("SELECT COALESCE(MAX(day), 0) AS md FROM event").fetchone()
    max_ev_day = int(max_day_row["md"]) if max_day_row else 0
    num_buckets = (max_ev_day // 7) + 1
    for b_idx in range(num_buckets):
        d_start = b_idx * 7
        d_end = d_start + 6
        rel = f"events/era-0001/day-{d_start:06d}-{d_end:06d}.jsonl.gz"
        seg_path = state_dir / rel
        old_seg = prev_segs.get(rel)
        if old_seg and d_end < world_day and seg_path.exists():
            cnt_row = conn.execute(
                "SELECT COUNT(*) AS cnt, MIN(seq) AS mn, MAX(seq) AS mx FROM event WHERE day BETWEEN ? AND ?",
                (d_start, d_end),
            ).fetchone()
            if (
                cnt_row
                and cnt_row["cnt"] == old_seg["count"]
                and cnt_row["mn"] == old_seg["first_seq"]
                and cnt_row["mx"] == old_seg["last_seq"]
            ):
                segments.append(old_seg)
                continue

        ev_list = _rows(conn, "SELECT * FROM event WHERE day BETWEEN ? AND ? ORDER BY seq", (d_start, d_end))
        if not ev_list:
            continue
        jsonl = "\n".join(canonical_json(e) for e in ev_list) + "\n"
        gz_bytes = _gzip_deterministic(jsonl.encode("utf-8"))
        seg_hash = _write_if_changed(seg_path, gz_bytes)
        segments.append({
            "path": rel,
            "first_seq": ev_list[0]["seq"],
            "last_seq": ev_list[-1]["seq"],
            "count": len(ev_list),
            "sha256": seg_hash,
        })

    # Ops files (separate from sim hash)
    _write_if_changed(
        ops_dir / "command-receipts.json",
        canonical_json(_rows(conn, "SELECT * FROM command_receipt ORDER BY external_id")).encode("utf-8"),
    )

    manifest = {
        "world_id": world_id,
        "schema_version": world_row["schema_version"],
        "rules_version": world_row["rules_version"],
        "config_hash": world_row["config_hash"],
        "world_day": world_day,
        "last_seq": last_seq,
        "simulation_hash": sim_hash,
        "previous_state_hash": previous_state_hash,
        "file_hashes": file_hashes,
        "event_segments": segments,
    }
    _write_if_changed(state_dir / "manifest.json", canonical_json(manifest).encode("utf-8"))
    return manifest


def _insert_rows(conn: sqlite3.Connection, table: str, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    cols = list(rows[0].keys())
    placeholders = ",".join("?" for _ in cols)
    col_names = ",".join(cols)
    sql = f"INSERT INTO {table} ({col_names}) VALUES ({placeholders})"
    conn.executemany(sql, [tuple(r[c] for c in cols) for r in rows])


def restore_checkpoint(state_dir: Path, conn: sqlite3.Connection) -> dict[str, Any]:
    """Verify file hashes & event segment seq continuity, and restore into clean SQLite DB."""
    manifest_path = state_dir / "manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"Missing manifest at {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    # Verify all checkpoint file hashes
    for rel, expected_hash in manifest["file_hashes"].items():
        fpath = state_dir / rel
        if not fpath.exists():
            raise ValueError(f"Missing checkpoint file: {rel}")
        actual = _sha256_bytes(fpath.read_bytes())
        if actual != expected_hash:
            raise ValueError(f"Corrupt checkpoint file {rel}: hash {actual} != {expected_hash}")

    # Verify event segments continuity and hashes
    all_events: list[dict[str, Any]] = []
    expected_seq = 1
    for seg in manifest.get("event_segments", []):
        spath = state_dir / seg["path"]
        if not spath.exists():
            raise ValueError(f"Missing event segment: {seg['path']}")
        raw = spath.read_bytes()
        if _sha256_bytes(raw) != seg["sha256"]:
            raise ValueError(f"Corrupt event segment: {seg['path']}")
        lines = gzip.decompress(raw).decode("utf-8").splitlines()
        for line in lines:
            if not line.strip():
                continue
            ev = json.loads(line)
            if ev["seq"] != expected_seq:
                raise ValueError(f"Event seq gap/mismatch: got {ev['seq']}, expected {expected_seq}")
            expected_seq += 1
            all_events.append(ev)

    world_doc = json.loads((state_dir / "checkpoint/world.json").read_text(encoding="utf-8"))
    econ_doc = json.loads((state_dir / "checkpoint/economy.json").read_text(encoding="utf-8"))
    soc_doc = json.loads((state_dir / "checkpoint/society.json").read_text(encoding="utf-8"))
    tech_doc = json.loads((state_dir / "checkpoint/technology.json").read_text(encoding="utf-8"))
    pending_doc = json.loads((state_dir / "checkpoint/pending.json").read_text(encoding="utf-8"))
    metrics_doc = json.loads((state_dir / "checkpoint/metrics.json").read_text(encoding="utf-8"))

    tile_rows: list[dict[str, Any]] = []
    for rel in sorted(p for p in manifest["file_hashes"] if p.startswith("checkpoint/tiles/")):
        tile_rows.extend(json.loads((state_dir / rel).read_text(encoding="utf-8")))

    citizen_docs: list[dict[str, Any]] = []
    for rel in sorted(p for p in manifest["file_hashes"] if p.startswith("checkpoint/citizens/")):
        citizen_docs.append(json.loads((state_dir / rel).read_text(encoding="utf-8")))

    receipts_path = state_dir / "ops/command-receipts.json"
    receipts = json.loads(receipts_path.read_text(encoding="utf-8")) if receipts_path.exists() else []

    with immediate_tx(conn):
        conn.execute("PRAGMA foreign_keys = OFF")
        _insert_rows(conn, "world", [world_doc["world"]])
        _insert_rows(conn, "world_epoch", world_doc.get("world_epoch", []))
        _insert_rows(conn, "content_registry_version", world_doc.get("content_registry_version", []))
        _insert_rows(conn, "tile", tile_rows)
        _insert_rows(conn, "account", econ_doc["accounts"])
        _insert_rows(conn, "balance", econ_doc["balances"])
        _insert_rows(conn, "ledger", econ_doc["ledger"])
        _insert_rows(conn, "settlement", soc_doc["settlements"])
        _insert_rows(conn, "household", soc_doc["households"])
        for cd in citizen_docs:
            _insert_rows(conn, "citizen", cd["citizens"])
            _insert_rows(conn, "skill", cd["skills"])
            _insert_rows(conn, "goal", cd["goals"])
            _insert_rows(conn, "plan", cd["plans"])
            _insert_rows(conn, "belief", cd["beliefs"])
            _insert_rows(conn, "memory", cd["memories"])
            _insert_rows(conn, "observation", cd["observations"])
            _insert_rows(conn, "ration_service", cd["ration_services"])
        _insert_rows(conn, "lineage", soc_doc["lineage"])
        _insert_rows(conn, "relationship", soc_doc["relationships"])
        _insert_rows(conn, "claim", soc_doc["claims"])
        _insert_rows(conn, "structure", econ_doc["structures"])
        _insert_rows(conn, "crop", econ_doc["crops"])
        _insert_rows(conn, "task", econ_doc["tasks"])
        _insert_rows(conn, "market_order", econ_doc["market_orders"])
        _insert_rows(conn, "market_trade", econ_doc["market_trades"])
        _insert_rows(conn, "job_contract", econ_doc["job_contracts"])
        _insert_rows(conn, "lease", econ_doc["leases"])
        _insert_rows(conn, "debt", econ_doc["debts"])
        _insert_rows(conn, "estate", econ_doc["estates"])
        _insert_rows(conn, "institution", soc_doc["institutions"])
        _insert_rows(conn, "membership", soc_doc["memberships"])
        _insert_rows(conn, "law", soc_doc["laws"])
        _insert_rows(conn, "proposal", soc_doc["proposals"])
        _insert_rows(conn, "proposal_response", soc_doc["proposal_responses"])
        _insert_rows(conn, "proposal_vote", soc_doc["proposal_votes"])
        _insert_rows(conn, "justice_case", soc_doc["justice_cases"])
        _insert_rows(conn, "evidence", soc_doc["evidence"])
        _insert_rows(conn, "pregnancy", soc_doc["pregnancies"])
        _insert_rows(conn, "birth_reservation", soc_doc["birth_reservations"])
        _insert_rows(conn, "culture", soc_doc["cultures"])
        _insert_rows(conn, "treaty", soc_doc["treaties"])
        _insert_rows(conn, "conflict", soc_doc["conflicts"])
        _insert_rows(conn, "technology", tech_doc["technologies"])
        _insert_rows(conn, "citizen_knowledge", tech_doc["citizen_knowledge"])
        _insert_rows(conn, "knowledge_record", tech_doc["knowledge_records"])
        _insert_rows(conn, "facility", tech_doc["facilities"])
        _insert_rows(conn, "power_account", tech_doc["power_accounts"])
        _insert_rows(conn, "scheduled_event", world_doc.get("scheduled_events", []))
        _insert_rows(conn, "public_text", pending_doc.get("public_texts", []))
        _insert_rows(conn, "metric_daily", metrics_doc.get("metrics_daily", []))
        _insert_rows(conn, "event", all_events)
        _insert_rows(conn, "command_receipt", receipts)
        conn.execute("PRAGMA foreign_keys = ON")

    actual_sim_hash = compute_simulation_hash(conn)
    if actual_sim_hash != manifest["simulation_hash"]:
        raise ValueError(
            f"Restored simulation hash mismatch: {actual_sim_hash} != {manifest['simulation_hash']}"
        )
    return manifest
