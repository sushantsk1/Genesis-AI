"""Closed-accounting economy, market clearing, labor, estates, and metrics (§8, §24.3)."""

from __future__ import annotations

import sqlite3
from typing import Any

from genesis.config import GenesisBundle


def get_balance(conn: sqlite3.Connection, account_id: str, resource_id: str) -> int:
    row = conn.execute(
        "SELECT quantity FROM balance WHERE account_id = ? AND resource_id = ?",
        (account_id, resource_id),
    ).fetchone()
    return int(row["quantity"]) if row else 0


def ceil_escrow_cents(price_cents: int, qty: int, discrete: bool) -> int:
    if discrete:
        return price_cents * qty
    return (price_cents * qty + 999) // 1000


def fill_cost_cents(price_cents: int, qty: int, discrete: bool) -> int:
    if discrete:
        return price_cents * qty
    return (price_cents * qty + 999) // 1000


def clear_markets_and_expire(
    conn: sqlite3.Connection,
    bundle: GenesisBundle,
    day: int,
    emit_fn: Any,
    ids: Any,
    root_ev_id: str,
) -> None:
    """Clear open market orders and expire orders past max lifetime (§8.2)."""
    # 1. Expire old orders
    for order in conn.execute(
        "SELECT * FROM market_order WHERE status = 'open' AND expiry_day <= ? ORDER BY created_seq",
        (day,),
    ).fetchall():
        if order["side"] == "sell" and order["qty_remaining"] > 0:
            c_acct = conn.execute("SELECT account_id FROM citizen WHERE id = ?", (order["actor_id"],)).fetchone()["account_id"]
            refund_qty = min(order["qty_remaining"], get_balance(conn, order["escrow_account_id"], order["resource"]))
            if refund_qty > 0:
                emit_fn(
                    "LEDGER_TRANSFER",
                    {
                        "ledger_id": ids.next_id("ledger"),
                        "debit_account": order["escrow_account_id"],
                        "credit_account": c_acct,
                        "resource_id": order["resource"],
                        "quantity": refund_qty,
                        "reason": "market_order_expire_refund",
                    },
                    actor_id=order["actor_id"],
                    cause_ids=[root_ev_id],
                    root_id=root_ev_id,
                )
        elif order["side"] == "buy" and order["escrow_cents_remaining"] > 0:
            c_acct = conn.execute("SELECT account_id FROM citizen WHERE id = ?", (order["actor_id"],)).fetchone()["account_id"]
            refund_cents = min(order["escrow_cents_remaining"], get_balance(conn, order["escrow_account_id"], "gold"))
            if refund_cents > 0:
                emit_fn(
                    "LEDGER_TRANSFER",
                    {
                        "ledger_id": ids.next_id("ledger"),
                        "debit_account": order["escrow_account_id"],
                        "credit_account": c_acct,
                        "resource_id": "gold",
                        "quantity": refund_cents,
                        "reason": "market_order_expire_refund",
                    },
                    actor_id=order["actor_id"],
                    cause_ids=[root_ev_id],
                    root_id=root_ev_id,
                )
        emit_fn("MARKET_ORDER_EXPIRED", {"order_id": order["id"]}, actor_id=order["actor_id"], cause_ids=[root_ev_id], root_id=root_ev_id)

    # 2. Match open orders per (market_id, resource)
    pairs = conn.execute(
        "SELECT DISTINCT market_id, resource FROM market_order WHERE status = 'open' ORDER BY market_id, resource"
    ).fetchall()
    for pair in pairs:
        mid = pair["market_id"]
        res = pair["resource"]
        res_def = bundle.content.resources[res]
        buys = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM market_order WHERE market_id = ? AND resource = ? AND side = 'buy' AND status = 'open' ORDER BY limit_price_cents DESC, created_seq ASC, actor_id ASC",
                (mid, res),
            ).fetchall()
        ]
        sells = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM market_order WHERE market_id = ? AND resource = ? AND side = 'sell' AND status = 'open' ORDER BY limit_price_cents ASC, created_seq ASC, actor_id ASC",
                (mid, res),
            ).fetchall()
        ]
        bi = 0
        si = 0
        while bi < len(buys) and si < len(sells):
            b = buys[bi]
            s = sells[si]
            if b["qty_remaining"] <= 0:
                bi += 1
                continue
            if s["qty_remaining"] <= 0:
                si += 1
                continue
            if b["actor_id"] == s["actor_id"]:
                # Prevent self-trade
                if len(sells) > si + 1:
                    si += 1
                else:
                    bi += 1
                continue
            if b["limit_price_cents"] < s["limit_price_cents"]:
                break

            # Execution price = older order's limit
            s_avail = get_balance(conn, s["escrow_account_id"], res)
            if s_avail <= 0:
                s["qty_remaining"] = 0
                emit_fn("MARKET_ORDER_EXPIRED", {"order_id": s["id"]}, actor_id=s["actor_id"], cause_ids=[root_ev_id], root_id=root_ev_id)
                si += 1
                continue
            b_avail = get_balance(conn, b["escrow_account_id"], "gold")
            b_escrow_cap = min(b["escrow_cents_remaining"], b_avail)
            exec_price = b["limit_price_cents"] if b["created_seq"] < s["created_seq"] else s["limit_price_cents"]
            fill_qty = min(b["qty_remaining"], s["qty_remaining"], s_avail)
            cost_cents = fill_cost_cents(exec_price, fill_qty, res_def.discrete)
            if cost_cents > b_escrow_cap:
                if exec_price > 0:
                    max_q = (b_escrow_cap // exec_price) if res_def.discrete else ((b_escrow_cap * 1000) // exec_price)
                    fill_qty = min(fill_qty, max_q)
                else:
                    fill_qty = 0
                cost_cents = fill_cost_cents(exec_price, fill_qty, res_def.discrete) if fill_qty > 0 else 0
            if fill_qty <= 0 or cost_cents > b_avail:
                if b_avail <= 0:
                    b["qty_remaining"] = 0
                    b["escrow_cents_remaining"] = 0
                    emit_fn("MARKET_ORDER_EXPIRED", {"order_id": b["id"]}, actor_id=b["actor_id"], cause_ids=[root_ev_id], root_id=root_ev_id)
                bi += 1
                continue

            buyer_acct = conn.execute("SELECT account_id FROM citizen WHERE id = ?", (b["actor_id"],)).fetchone()["account_id"]
            seller_acct = conn.execute("SELECT account_id FROM citizen WHERE id = ?", (s["actor_id"],)).fetchone()["account_id"]

            # Atomic goods & gold transfer
            emit_fn(
                "LEDGER_TRANSFER",
                {
                    "ledger_id": ids.next_id("ledger"),
                    "debit_account": s["escrow_account_id"],
                    "credit_account": buyer_acct,
                    "resource_id": res,
                    "quantity": fill_qty,
                    "reason": "market_trade_goods",
                },
                cause_ids=[root_ev_id],
                root_id=root_ev_id,
            )
            if cost_cents > 0:
                emit_fn(
                    "LEDGER_TRANSFER",
                    {
                        "ledger_id": ids.next_id("ledger"),
                        "debit_account": b["escrow_account_id"],
                        "credit_account": seller_acct,
                        "resource_id": "gold",
                        "quantity": cost_cents,
                        "reason": "market_trade_payment",
                    },
                    cause_ids=[root_ev_id],
                    root_id=root_ev_id,
                )

            b["qty_remaining"] -= fill_qty
            b["escrow_cents_remaining"] -= cost_cents
            s["qty_remaining"] = min(s["qty_remaining"] - fill_qty, s_avail - fill_qty)

            # Release excess buy escrow when order finishes or price lower than limit
            b_status = "filled" if b["qty_remaining"] == 0 else "open"
            if b_status == "filled" and b["escrow_cents_remaining"] > 0:
                emit_fn(
                    "LEDGER_TRANSFER",
                    {
                        "ledger_id": ids.next_id("ledger"),
                        "debit_account": b["escrow_account_id"],
                        "credit_account": buyer_acct,
                        "resource_id": "gold",
                        "quantity": b["escrow_cents_remaining"],
                        "reason": "market_buy_excess_release",
                    },
                    cause_ids=[root_ev_id],
                    root_id=root_ev_id,
                )
                b["escrow_cents_remaining"] = 0

            s_status = "filled" if s["qty_remaining"] == 0 else "open"
            trade_id = f"tr_{ids.next_id('order')}"
            emit_fn(
                "MARKET_ORDER_FILLED",
                {
                    "order_id": b["id"],
                    "qty_remaining": b["qty_remaining"],
                    "escrow_cents_remaining": b["escrow_cents_remaining"],
                    "status": b_status,
                    "trade": {
                        "id": trade_id,
                        "market_id": mid,
                        "resource": res,
                        "quantity": fill_qty,
                        "price_cents": exec_price,
                        "buyer_id": b["actor_id"],
                        "seller_id": s["actor_id"],
                    },
                },
                cause_ids=[root_ev_id],
                root_id=root_ev_id,
            )
            emit_fn(
                "MARKET_ORDER_FILLED",
                {
                    "order_id": s["id"],
                    "qty_remaining": s["qty_remaining"],
                    "escrow_cents_remaining": 0,
                    "status": s_status,
                },
                cause_ids=[root_ev_id],
                root_id=root_ev_id,
            )


def release_citizen_on_death(
    conn: sqlite3.Connection,
    citizen_id: str,
    emit_fn: Any,
    ids: Any,
    root_ev_id: str,
) -> None:
    """Cancel open orders, settle estate liabilities, and distribute remaining assets without losing currency (§8.2, §24.3)."""
    c = conn.execute("SELECT * FROM citizen WHERE id = ?", (citizen_id,)).fetchone()
    c_acct = c["account_id"]

    # 1. Cancel open market orders
    for order in conn.execute(
        "SELECT * FROM market_order WHERE actor_id = ? AND status = 'open' ORDER BY id",
        (citizen_id,),
    ).fetchall():
        if order["side"] == "sell" and order["qty_remaining"] > 0:
            refund_qty = min(order["qty_remaining"], get_balance(conn, order["escrow_account_id"], order["resource"]))
            if refund_qty > 0:
                emit_fn(
                    "LEDGER_TRANSFER",
                    {
                        "ledger_id": ids.next_id("ledger"),
                        "debit_account": order["escrow_account_id"],
                        "credit_account": c_acct,
                        "resource_id": order["resource"],
                        "quantity": refund_qty,
                        "reason": "death_order_release",
                    },
                    cause_ids=[root_ev_id],
                    root_id=root_ev_id,
                )
        elif order["side"] == "buy" and order["escrow_cents_remaining"] > 0:
            refund_cents = min(order["escrow_cents_remaining"], get_balance(conn, order["escrow_account_id"], "gold"))
            if refund_cents > 0:
                emit_fn(
                    "LEDGER_TRANSFER",
                    {
                        "ledger_id": ids.next_id("ledger"),
                        "debit_account": order["escrow_account_id"],
                        "credit_account": c_acct,
                        "resource_id": "gold",
                        "quantity": refund_cents,
                        "reason": "death_order_release",
                    },
                    cause_ids=[root_ev_id],
                    root_id=root_ev_id,
                )
        emit_fn("MARKET_ORDER_CANCELLED", {"order_id": order["id"]}, cause_ids=[root_ev_id], root_id=root_ev_id)

    # 2. Open estate
    estate_id = ids.next_id("estate")
    emit_fn("ESTATE_OPENED", {"id": estate_id, "deceased_citizen_id": citizen_id}, cause_ids=[root_ev_id], root_id=root_ev_id)

    # Settle open debts from deceased citizen's gold
    for debt in conn.execute(
        "SELECT * FROM debt WHERE debtor_account_id = ? AND status = 'open' ORDER BY id",
        (c_acct,),
    ).fetchall():
        gold_avail = get_balance(conn, c_acct, "gold")
        pay = min(gold_avail, debt["remaining_cents"])
        if pay > 0:
            emit_fn(
                "LEDGER_TRANSFER",
                {
                    "ledger_id": ids.next_id("ledger"),
                    "debit_account": c_acct,
                    "credit_account": debt["creditor_account_id"],
                    "resource_id": "gold",
                    "quantity": pay,
                    "reason": "estate_debt_settlement",
                },
                cause_ids=[root_ev_id],
                root_id=root_ev_id,
            )
            rem = debt["remaining_cents"] - pay
            emit_fn(
                "DEBT_REPAID",
                {"debt_id": debt["id"], "remaining_cents": rem, "status": "repaid" if rem == 0 else "defaulted"},
                cause_ids=[root_ev_id],
                root_id=root_ev_id,
            )

    # 3. Determine heirs: living children/partner in household, else settlement public account
    heirs: list[str] = []
    if c["household_id"]:
        for h in conn.execute(
            "SELECT account_id FROM citizen WHERE household_id = ? AND id != ? AND status != 'dead' ORDER BY id",
            (c["household_id"], citizen_id),
        ).fetchall():
            heirs.append(h["account_id"])
    if not heirs:
        for ch in conn.execute(
            """SELECT ci.account_id FROM lineage l JOIN citizen ci ON l.child_id = ci.id
               WHERE l.parent_id = ? AND ci.status != 'dead' ORDER BY ci.id""",
            (citizen_id,),
        ).fetchall():
            heirs.append(ch["account_id"])
    if not heirs and c["settlement_id"]:
        st = conn.execute("SELECT public_account_id FROM settlement WHERE id = ?", (c["settlement_id"],)).fetchone()
        if st:
            heirs.append(st["public_account_id"])

    transferred: dict[str, int] = {}
    if heirs:
        for bal in conn.execute(
            "SELECT resource_id, quantity FROM balance WHERE account_id = ? AND quantity > 0 ORDER BY resource_id",
            (c_acct,),
        ).fetchall():
            res = bal["resource_id"]
            qty = bal["quantity"]
            share = qty // len(heirs)
            rem = qty % len(heirs)
            for idx, heir_acct in enumerate(heirs):
                amt = share + (1 if idx < rem else 0)
                if amt > 0:
                    emit_fn(
                        "LEDGER_TRANSFER",
                        {
                            "ledger_id": ids.next_id("ledger"),
                            "debit_account": c_acct,
                            "credit_account": heir_acct,
                            "resource_id": res,
                            "quantity": amt,
                            "reason": "estate_inheritance",
                        },
                        cause_ids=[root_ev_id],
                        root_id=root_ev_id,
                    )
            transferred[res] = qty

        # Transfer owned land/structures to primary heir
        primary_heir = heirs[0]
        for t in conn.execute("SELECT x, y FROM tile WHERE owner_id = ?", (c_acct,)).fetchall():
            emit_fn("PROPERTY_TRANSFERRED", {"target_type": "tile", "x": t["x"], "y": t["y"], "new_owner_account_id": primary_heir}, cause_ids=[root_ev_id], root_id=root_ev_id)
        for s in conn.execute("SELECT id FROM structure WHERE owner_account_id = ?", (c_acct,)).fetchall():
            emit_fn("PROPERTY_TRANSFERRED", {"target_type": "structure", "target_id": s["id"], "new_owner_account_id": primary_heir}, cause_ids=[root_ev_id], root_id=root_ev_id)

    emit_fn("ESTATE_SETTLED", {"estate_id": estate_id, "summary": {"heirs": heirs, "transferred": transferred}}, cause_ids=[root_ev_id], root_id=root_ev_id)


def compute_gini_cents(balances: list[int]) -> float | None:
    """Compute Gini coefficient of nonnegative citizen gold balances (null for empty or all-zero) (§8.2)."""
    n = len(balances)
    if n == 0:
        return None
    total = sum(balances)
    if total == 0:
        return None
    sorted_b = sorted(balances)
    weighted = sum((2 * (i + 1) - n - 1) * x for i, x in enumerate(sorted_b))
    return round(weighted / (n * total), 4)


def compute_daily_metrics(conn: sqlite3.Connection, day: int) -> dict[str, Any]:
    living = conn.execute("SELECT * FROM citizen WHERE status != 'dead'").fetchall()
    pop = len(living)
    gold_balances = [get_balance(conn, c["account_id"], "gold") for c in living]
    total_food_milli = conn.execute(
        """SELECT COALESCE(SUM(b.quantity), 0) AS q FROM balance b
           JOIN account a ON b.account_id = a.id
           WHERE b.resource_id = 'food' AND a.kind != 'source_sink'"""
    ).fetchone()["q"]
    total_water_milli = conn.execute(
        """SELECT COALESCE(SUM(b.quantity), 0) AS q FROM balance b
           JOIN account a ON b.account_id = a.id
           WHERE b.resource_id = 'water' AND a.kind != 'source_sink'"""
    ).fetchone()["q"]
    total_seed_milli = conn.execute(
        """SELECT COALESCE(SUM(b.quantity), 0) AS q FROM balance b
           JOIN account a ON b.account_id = a.id
           WHERE b.resource_id = 'seed' AND a.kind != 'source_sink'"""
    ).fetchone()["q"]
    food_reserve_days = round(total_food_milli / (pop * 1000), 2) if pop > 0 else None
    avg_health = round(sum(c["health_milli"] for c in living) / pop, 1) if pop > 0 else None
    avg_sat = round(sum(c["life_satisfaction_milli"] for c in living) / pop, 1) if pop > 0 else None
    births = conn.execute("SELECT COUNT(*) AS cnt FROM event WHERE day = ? AND type = 'BIRTH_COMPLETED'", (day,)).fetchone()["cnt"]
    deaths = conn.execute("SELECT COUNT(*) AS cnt FROM event WHERE day = ? AND type = 'CITIZEN_DIED'", (day,)).fetchone()["cnt"]
    trades = conn.execute("SELECT COUNT(*) AS cnt FROM market_trade WHERE day = ?", (day,)).fetchone()["cnt"]
    unlocked_techs = conn.execute("SELECT COUNT(DISTINCT tech_id) AS cnt FROM technology WHERE status = 'unlocked'").fetchone()["cnt"]
    return {
        "day": day,
        "population": pop,
        "births": births,
        "deaths": deaths,
        "total_food_milli": total_food_milli,
        "total_water_milli": total_water_milli,
        "total_seed_milli": total_seed_milli,
        "food_reserve_days": food_reserve_days,
        "total_gold_cents": sum(gold_balances),
        "gini": compute_gini_cents(gold_balances),
        "avg_health_milli": avg_health,
        "avg_satisfaction_milli": avg_sat,
        "trades_count": trades,
        "unlocked_techs": unlocked_techs,
    }
