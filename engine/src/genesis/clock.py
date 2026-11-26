"""Virtual calendar and UTC slot clock semantics (§3.1)."""

from __future__ import annotations

from dataclasses import dataclass

PHASES: tuple[str, ...] = ("DAWN", "WORK", "SOCIAL", "NIGHT")
SEASON_LENGTHS: tuple[tuple[str, int], ...] = (
    ("spring", 91),
    ("summer", 91),
    ("autumn", 91),
    ("winter", 92),
)
DAYS_PER_YEAR = 365


def day_to_calendar(day: int) -> tuple[int, str, int]:
    """Convert virtual day (0-indexed) to (year_1based, season_name, day_of_season_1based)."""
    if day < 0:
        raise ValueError(f"Virtual day must be >= 0, got {day}")
    year = (day // DAYS_PER_YEAR) + 1
    day_in_year = day % DAYS_PER_YEAR
    acc = 0
    for season, length in SEASON_LENGTHS:
        if day_in_year < acc + length:
            return year, season, (day_in_year - acc) + 1
        acc += length
    return year, "winter", 92


def utc_epoch_to_slot(utc_seconds: int, slot_seconds: int = 3600) -> int:
    return utc_seconds // slot_seconds


@dataclass
class ClockState:
    world_day: int
    phase: str
    last_completed_slot: int
    pending_slot: int | None
    days_completed_in_pending_slot: int
    paused: bool
    pause_started_at: int | None
    skipped_slots: int

    def due_slots(
        self,
        now_utc_seconds: int,
        slot_seconds: int = 3600,
        max_catchup_slots: int = 24,
        max_slots_per_run: int = 2,
    ) -> tuple[list[int], int]:
        """Compute ordered due UTC slots to process and any clock-gap excess slots skipped."""
        if self.paused:
            return [], 0
        current_slot = utc_epoch_to_slot(now_utc_seconds, slot_seconds)
        backlog: list[int] = []
        if self.pending_slot is not None and self.pending_slot <= current_slot:
            backlog.append(self.pending_slot)
            start_next = self.pending_slot + 1
        else:
            start_next = self.last_completed_slot + 1

        if current_slot >= start_next:
            backlog.extend(range(start_next, current_slot + 1))

        excess_skipped = 0
        if len(backlog) > max_catchup_slots:
            excess_skipped = len(backlog) - max_catchup_slots
            backlog = backlog[-max_catchup_slots:]

        return backlog[:max_slots_per_run], excess_skipped
