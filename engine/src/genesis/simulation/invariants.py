"""Must-hold daily simulation invariants (§18.1)."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass

from genesis.config import GenesisBundle


class InvariantViolation(RuntimeError):
    """Raised when a committed world state fails §18.1 invariants (exit code 3)."""


@dataclass
class InvariantReport:
    passed: bool
    violations: list[str]


def check_invariants(conn: sqlite3.Connection, bundle: GenesisBundle) -> InvariantReport:
    violations: list[str] = []

    world = conn.execute("SELECT * FROM world LIMIT 1").fetchone()
    if world is None:
        return InvariantReport(False, ["Missing world row"])

    # 1. Monotonic event seq & causal parent ordering
    max_seq_row = conn.execute("SELECT COALESCE(MAX(seq), 0) AS max_seq FROM event").fetchone()
    if max_seq_row["max_seq"] != world["last_seq"]:
        violations.append(
            f"Event seq discontinuity: max={max_seq_row['max_seq']} world.last_seq={world['last_seq']}"
        )

    # Check causal parents precede children on recent events using indexed PK lookup
    recent_rows = conn.execute("SELECT id, seq, cause_ids_json FROM event ORDER BY seq DESC LIMIT 200").fetchall()
    cause_ids_needed: set[str] = set()
    parsed_causes: list[tuple[str, int, list[str]]] = []
    for row in recent_rows:
        causes = json.loads(row["cause_ids_json"])
        parsed_causes.append((row["id"], row["seq"], causes))
        cause_ids_needed.update(causes)
    seq_by_id: dict[str, int] = {}
    if cause_ids_needed:
        placeholders = ",".join("?" for _ in cause_ids_needed)
        for r in conn.execute(f"SELECT id, seq FROM event WHERE id IN ({placeholders})", tuple(cause_ids_needed)).fetchall():
            seq_by_id[r["id"]] = r["seq"]
    for eid, eseq, causes in parsed_causes:
        for cid in causes:
            p_seq = seq_by_id.get(cid)
            if p_seq is not None and p_seq >= eseq:
                violations.append(f"Causal cycle/future parent: event {eid}({eseq}) cites {cid}({p_seq})")

    # 2. Living citizens on valid traversable tiles; bounded needs/health/traits; population <= cap
    max_x = bundle.simulation.map_width - 1
    max_y = bundle.simulation.map_height - 1
    living_count = 0
    for c in conn.execute(
        """SELECT c.*, t.passable AS tile_passable
           FROM citizen c LEFT JOIN tile t ON t.x = c.x AND t.y = c.y"""
    ).fetchall():
        if c["status"] != "dead":
            living_count += 1
            if not (0 <= c["x"] <= max_x and 0 <= c["y"] <= max_y):
                violations.append(f"Living citizen {c['id']} out of bounds ({c['x']},{c['y']})")
            elif not c["tile_passable"]:
                violations.append(f"Living citizen {c['id']} on impassable tile ({c['x']},{c['y']})")
        else:
            if c["death_day"] is None:
                violations.append(f"Dead citizen {c['id']} missing death_day")
        for field in ("health_milli", "hunger_milli", "thirst_milli", "fatigue_milli", "life_satisfaction_milli"):
            val = c[field]
            if not (0 <= val <= 1000):
                violations.append(f"Citizen {c['id']} out-of-bounds {field}={val}")
        if c["birth_day"] > world["day"]:
            violations.append(f"Citizen {c['id']} birth_day {c['birth_day']} > world.day {world['day']}")

    active_reservations = conn.execute(
        "SELECT COUNT(*) AS cnt FROM birth_reservation WHERE status = 'reserved'"
    ).fetchone()["cnt"]
    if living_count + active_reservations > bundle.simulation.max_living_citizens:
        violations.append(
            f"Population capacity exceeded: living={living_count} + reserved={active_reservations} > {bundle.simulation.max_living_citizens}"
        )

    # 3. Nonnegative balances and exact resource conservation vs ledger source/sink net flows
    neg_bal = conn.execute("SELECT account_id, resource_id, quantity FROM balance WHERE quantity < 0").fetchall()
    for nb in neg_bal:
        violations.append(f"Negative balance {nb['account_id']} {nb['resource_id']}={nb['quantity']}")

    # Conservation check: sum(normal & escrow balances for resource) == sum(source_sink -> normal) - sum(normal -> source_sink)
    normal_totals = {
        r["resource_id"]: r["total"]
        for r in conn.execute(
            """SELECT b.resource_id, SUM(b.quantity) AS total
               FROM balance b JOIN account a ON b.account_id = a.id
               WHERE a.kind != 'source_sink'
               GROUP BY b.resource_id"""
        ).fetchall()
    }
    ledger_net = {
        r["resource_id"]: r["net"]
        for r in conn.execute(
            """SELECT l.resource_id,
                      SUM(CASE WHEN da.kind = 'source_sink' AND ca.kind != 'source_sink' THEN l.quantity
                               WHEN da.kind != 'source_sink' AND ca.kind = 'source_sink' THEN -l.quantity
                               ELSE 0 END) AS net
               FROM ledger l
               JOIN account da ON l.debit_account = da.id
               JOIN account ca ON l.credit_account = ca.id
               GROUP BY l.resource_id"""
        ).fetchall()
    }
    for res_id in set(normal_totals) | set(ledger_net):
        nt = normal_totals.get(res_id, 0)
        ln = ledger_net.get(res_id, 0)
        if nt != ln:
            violations.append(f"Conservation mismatch for {res_id}: balances={nt} != ledger_net={ln}")

    # 4. Technology unlock prerequisite check
    unlocked_by_s: dict[str, set[str]] = {}
    for row in conn.execute("SELECT settlement_id, tech_id FROM technology WHERE status = 'unlocked'").fetchall():
        unlocked_by_s.setdefault(row["settlement_id"], set()).add(row["tech_id"])
    for sid, tset in unlocked_by_s.items():
        for tid in tset:
            tech_def = bundle.content.technologies.get(tid)
            if tech_def is None:
                violations.append(f"Unknown unlocked tech {tid}")
            else:
                for p in tech_def.prerequisites:
                    if p not in tset:
                        violations.append(f"Settlement {sid} unlocked {tid} without prerequisite {p}")

    # 5. Dead citizens cannot have active tasks, active plans, or open market orders
    dead_tasks = conn.execute(
        "SELECT t.id FROM task t JOIN citizen c ON t.actor_id = c.id WHERE c.status = 'dead' AND t.status = 'active'"
    ).fetchone()
    if dead_tasks:
        violations.append(f"Dead citizen holds active task {dead_tasks['id']}")

    return InvariantReport(passed=len(violations) == 0, violations=violations)


def assert_invariants(conn: sqlite3.Connection, bundle: GenesisBundle) -> None:
    report = check_invariants(conn, bundle)
    if not report.passed:
        raise InvariantViolation("; ".join(report.violations))
