"""Unit tests for virtual clock, 365-day calendar, and deterministic SHA256 RNG streams (§3.1, §3.3)."""

from __future__ import annotations

from genesis.clock import ClockState, day_to_calendar
from genesis.rng import RandomStream


def test_calendar_365_days_seasons() -> None:
    assert day_to_calendar(0) == (1, "spring", 1)
    assert day_to_calendar(90) == (1, "spring", 91)
    assert day_to_calendar(91) == (1, "summer", 1)
    assert day_to_calendar(182) == (1, "autumn", 1)
    assert day_to_calendar(273) == (1, "winter", 1)
    assert day_to_calendar(364) == (1, "winter", 92)
    assert day_to_calendar(365) == (2, "spring", 1)


def test_clock_backlog_cap_and_pause() -> None:
    clock = ClockState(
        world_day=0,
        phase="DAWN",
        last_completed_slot=100,
        pending_slot=None,
        days_completed_in_pending_slot=0,
        paused=False,
        pause_started_at=None,
        skipped_slots=0,
    )
    # 30 hours elapsed -> cap at 24 backlog, max 2 per run, skip 6 excess
    due, skipped = clock.due_slots(now_utc_seconds=130 * 3600, slot_seconds=3600, max_catchup_slots=24, max_slots_per_run=2)
    assert skipped == 6
    assert due == [107, 108]

    # Paused clock yields zero due slots
    clock.paused = True
    due_p, skipped_p = clock.due_slots(now_utc_seconds=130 * 3600)
    assert due_p == []
    assert skipped_p == 0


def test_rng_stream_deterministic_and_isolated() -> None:
    r1 = RandomStream(281019, 5, "WORK", "economy", "c_000001", "trade")
    r2 = RandomStream(281019, 5, "WORK", "economy", "c_000001", "trade")
    other = RandomStream(281019, 5, "WORK", "economy", "c_000002", "trade")

    _ = other.rand_bp()
    _ = other.rand_range(1, 100)
    assert [r1.rand_bp() for _ in range(10)] == [r2.rand_bp() for _ in range(10)]
