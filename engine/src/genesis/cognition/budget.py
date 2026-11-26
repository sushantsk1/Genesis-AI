"""Durable pre-dispatch quota reservations, UTC-day accounting, circuit breaker, and fairness ranking (§12.2, §24.2)."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from genesis.config import AIConfig
from genesis.storage.sqlite import canonical_json

PROFILE_CEILINGS: dict[str, dict[str, int]] = {
    "offline": {"run": 0, "day": 0, "month": 0, "ultra_day": 0, "ultra_run": 0, "rpm": 0},
    "pilot": {"run": 5, "day": 100, "month": 3100, "ultra_day": 4, "ultra_run": 1, "rpm": 10},
    "target": {"run": 40, "day": 960, "month": 29760, "ultra_day": 48, "ultra_run": 2, "rpm": 10},
}


def _utc_day_str(now_utc: int) -> str:
    return datetime.fromtimestamp(now_utc, tz=UTC).strftime("%Y-%m-%d")


def _utc_month_str(now_utc: int) -> str:
    return datetime.fromtimestamp(now_utc, tz=UTC).strftime("%Y-%m")


def effective_rpm(ai_cfg: AIConfig) -> int:
    """Effective RPM is minimum of internal rate_limit_rpm, profile ceiling, and verified provider RPM (§12.2)."""
    if ai_cfg.mode == "offline" or ai_cfg.profile == "offline" or ai_cfg.paid_provider_allowed:
        return 0
    if ai_cfg.provider_verified_rpm <= 0:
        return 0
    ceiling = PROFILE_CEILINGS.get(ai_cfg.profile, {}).get("rpm", 0)
    if ceiling <= 0:
        return 0
    return min(ai_cfg.rate_limit_rpm, ai_cfg.provider_verified_rpm, ceiling)


class QuotaStore:
    """Persistent durable quota ledger in ops/quota.json (§12.2)."""

    def __init__(self, state_dir: Path) -> None:
        self.path = state_dir / "ops" / "quota.json"

    def load(self, now_utc: int) -> dict[str, Any]:
        day_s = _utc_day_str(now_utc)
        month_s = _utc_month_str(now_utc)
        if not self.path.exists():
            return {
                "utc_day": day_s,
                "utc_month": month_s,
                "reserved_today": 0,
                "used_today": 0,
                "ultra_reserved_today": 0,
                "ultra_used_today": 0,
                "reserved_month": 0,
                "used_month": 0,
                "lifetime_used": 0,
                "last_dispatch_utc": 0,
                "consecutive_errors": 0,
                "cooldown_until_utc": 0,
                "auth_disabled": False,
                "disabled_reason": None,
            }
        data = json.loads(self.path.read_text(encoding="utf-8"))
        if data.get("utc_day") != day_s:
            data["utc_day"] = day_s
            data["reserved_today"] = 0
            data["used_today"] = 0
            data["ultra_reserved_today"] = 0
            data["ultra_used_today"] = 0
        if data.get("utc_month") != month_s:
            data["utc_month"] = month_s
            data["reserved_month"] = 0
            data["used_month"] = 0
        return data

    def save(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(canonical_json(data), encoding="utf-8")

    def reserve_block(
        self,
        ai_cfg: AIConfig,
        requested: int,
        now_utc: int,
        strategic_requested: int = 0,
    ) -> tuple[int, int, str]:
        """Durably reserve up to requested ordinary + strategic attempts before network dispatch."""
        if ai_cfg.mode == "offline" or ai_cfg.profile == "offline" or ai_cfg.paid_provider_allowed:
            return 0, 0, "offline_mode"
        if ai_cfg.provider_verified_rpm <= 0:
            return 0, 0, "provider_unverified"

        data = self.load(now_utc)
        if data.get("auth_disabled"):
            return 0, 0, f"auth_disabled:{data.get('disabled_reason')}"
        if now_utc < data.get("cooldown_until_utc", 0):
            return 0, 0, "circuit_breaker_cooldown"

        ceilings = PROFILE_CEILINGS[ai_cfg.profile]
        eff_run = min(ceilings["run"], ai_cfg.max_requests_per_run)
        eff_day = min(ceilings["day"], ai_cfg.max_requests_per_utc_day)
        if ai_cfg.provider_verified_daily_limit > 0:
            eff_day = min(eff_day, ai_cfg.provider_verified_daily_limit)
        eff_month = min(ceilings["month"], ai_cfg.max_requests_per_utc_month)
        if ai_cfg.provider_verified_monthly_limit > 0:
            eff_month = min(eff_month, ai_cfg.provider_verified_monthly_limit)

        rem_day = max(0, eff_day - data["reserved_today"])
        rem_month = max(0, eff_month - data["reserved_month"])
        rem_life = (
            max(0, ai_cfg.provider_verified_lifetime_limit - data["lifetime_used"])
            if ai_cfg.provider_verified_lifetime_limit > 0
            else eff_run
        )

        grant_total = min(requested, eff_run, rem_day, rem_month, rem_life)
        if grant_total <= 0:
            return 0, 0, "quota_exhausted"

        eff_ultra_day = min(ceilings["ultra_day"], ai_cfg.max_strategic_requests_per_utc_day)
        rem_ultra = max(0, eff_ultra_day - data["ultra_reserved_today"])
        grant_ultra = min(strategic_requested, ceilings["ultra_run"], grant_total, rem_ultra)

        data["reserved_today"] += grant_total
        data["reserved_month"] += grant_total
        data["ultra_reserved_today"] += grant_ultra
        self.save(data)
        return grant_total, grant_ultra, "reserved"

    def can_dispatch(
        self,
        ai_cfg: AIConfig,
        now_utc: int,
        reserved_utc_day: str | None = None,
    ) -> tuple[bool, str]:
        """Verify quota, auth, cooldown, and UTC boundary guard before any network dispatch (§12.2)."""
        if ai_cfg.paid_provider_allowed:
            return False, "paid_provider_forbidden"
        if ai_cfg.mode == "offline" or ai_cfg.profile == "offline":
            return False, "offline_mode"
        if effective_rpm(ai_cfg) <= 0:
            return False, "provider_unverified"
        cur_day = _utc_day_str(now_utc)
        if reserved_utc_day is not None and cur_day != reserved_utc_day:
            return False, "utc_boundary_crossed"
        seconds_to_midnight = 86400 - (now_utc % 86400)
        if seconds_to_midnight < ai_cfg.request_timeout_seconds + 5:
            return False, "near_utc_boundary"
        data = self.load(now_utc)
        if data.get("auth_disabled"):
            return False, f"auth_disabled:{data.get('disabled_reason')}"
        if now_utc < data.get("cooldown_until_utc", 0):
            return False, "circuit_breaker_cooldown"
        return True, "ok"

    def forfeit_unused(
        self,
        now_utc: int,
        reserved_total: int,
        used_total: int,
        reserved_ultra: int = 0,
        used_ultra: int = 0,
        reserved_utc_day: str | None = None,
    ) -> None:
        """Conservatively forfeit known-unused reserved attempts at run end without refunding dispatched calls (§12.2)."""
        unused = max(0, reserved_total - used_total)
        unused_ultra = max(0, reserved_ultra - used_ultra)
        if unused == 0 and unused_ultra == 0:
            return
        cur_day = _utc_day_str(now_utc)
        if reserved_utc_day is not None and cur_day != reserved_utc_day:
            return
        data = self.load(now_utc)
        data["reserved_today"] = max(data["used_today"], data["reserved_today"] - unused)
        data["reserved_month"] = max(data["used_month"], data["reserved_month"] - unused)
        data["ultra_reserved_today"] = max(data["ultra_used_today"], data["ultra_reserved_today"] - unused_ultra)
        self.save(data)

    def record_attempt(self, now_utc: int, strategic: bool, success: bool, status_code: int | None = None, retry_after_s: int = 0) -> None:
        data = self.load(now_utc)
        data["used_today"] += 1
        data["used_month"] += 1
        data["lifetime_used"] += 1
        data["last_dispatch_utc"] = now_utc
        if strategic:
            data["ultra_used_today"] += 1
        if success:
            data["consecutive_errors"] = 0
        else:
            if status_code in (401, 402, 403):
                data["auth_disabled"] = True
                data["disabled_reason"] = f"http_{status_code}"
            elif status_code == 429:
                data["consecutive_errors"] += 1
                data["cooldown_until_utc"] = max(data["cooldown_until_utc"], now_utc + max(3600, retry_after_s))
            else:
                data["consecutive_errors"] += 1
                if data["consecutive_errors"] >= 3:
                    backoff = min(86400, 300 * (2 ** (data["consecutive_errors"] - 3)))
                    data["cooldown_until_utc"] = now_utc + backoff
        self.save(data)


def select_citizens_for_llm(
    conn: sqlite3.Connection,
    day: int,
    budget: int,
) -> list[str]:
    """Select eligible citizens (>=13y, alive, not served today, non-critical) with >=50% aging fairness (§24.2)."""
    if budget <= 0:
        return []
    eligible: list[tuple[int, int, str]] = []
    for c in conn.execute("SELECT * FROM citizen WHERE status = 'alive' ORDER BY id").fetchall():
        age = max(0, (day - c["birth_day"]) // 365)
        if age < 13:
            continue
        if c["last_llm_day"] == day or c["last_llm_attempt_day"] == day:
            continue
        # Critical survival uses local deterministic policy immediately (§5.4)
        if c["hunger_milli"] >= 850 or c["thirst_milli"] >= 850 or c["health_milli"] <= 200:
            continue
        wait_days = day - c["last_llm_day"] if c["last_llm_day"] >= 0 else day + 100
        # Impact score: creator message pending, goal reassess due, or recent failure
        has_msg = conn.execute(
            "SELECT 1 FROM event WHERE day >= ? AND type = 'CREATOR_MESSAGE_RECEIVED' AND actor_id = ? LIMIT 1",
            (max(0, day - 2), c["id"]),
        ).fetchone() is not None
        impact = 500 if has_msg else (200 if day - c["last_goal_reassess_day"] >= 14 else 50)
        eligible.append((wait_days, impact, c["id"]))

    if not eligible:
        return []

    chosen: list[str] = []
    half = max(1, budget // 2)
    by_wait = sorted(eligible, key=lambda x: (-x[0], x[2]))
    for _, _, cid in by_wait[:half]:
        chosen.append(cid)
    rem = budget - len(chosen)
    if rem > 0:
        by_impact = sorted((e for e in eligible if e[2] not in chosen), key=lambda x: (-x[1], -x[0], x[2]))
        for _, _, cid in by_impact[:rem]:
            chosen.append(cid)
    return chosen
