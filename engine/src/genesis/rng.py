"""Deterministic SHA256-seeded RNG streams (§3.3)."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field


@dataclass
class RandomStream:
    """Deterministic stream derived from world_seed|day|phase|system|entity_id|purpose|draw_index."""

    world_seed: int
    day: int
    phase: str
    system: str
    entity_id: str = "world"
    purpose: str = "default"
    draw_index: int = field(default=0)

    def _next_digest(self) -> bytes:
        payload = (
            f"{self.world_seed}|{self.day}|{self.phase}|{self.system}|"
            f"{self.entity_id}|{self.purpose}|{self.draw_index}"
        ).encode()
        self.draw_index += 1
        return hashlib.sha256(payload).digest()

    def next_uint64(self) -> int:
        return int.from_bytes(self._next_digest()[:8], "big", signed=False)

    def rand_range(self, low: int, high: int) -> int:
        """Inclusive integer in [low, high]."""
        if high < low:
            raise ValueError(f"Invalid range [{low}, {high}]")
        span = high - low + 1
        return low + (self.next_uint64() % span)

    def rand_bp(self) -> int:
        """Uniform integer basis points in [0, 9999]."""
        return self.next_uint64() % 10000

    def chance_bp(self, prob_bp: int) -> bool:
        """Return True with probability prob_bp / 10000 (clamped 0..10000)."""
        if prob_bp <= 0:
            self._next_digest()  # keep draw consumption consistent if called
            return False
        if prob_bp >= 10000:
            self._next_digest()
            return True
        return self.rand_bp() < prob_bp

    def choice(self, items: list):
        if not items:
            raise ValueError("Cannot choose from empty sequence")
        idx = self.next_uint64() % len(items)
        return items[idx]

    def fork(self, system: str | None = None, entity_id: str | None = None, purpose: str | None = None) -> RandomStream:
        return RandomStream(
            world_seed=self.world_seed,
            day=self.day,
            phase=self.phase,
            system=system if system is not None else self.system,
            entity_id=entity_id if entity_id is not None else self.entity_id,
            purpose=purpose if purpose is not None else self.purpose,
            draw_index=0,
        )
