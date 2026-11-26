"""Per-world monotonic ID allocator (§3.3)."""

from __future__ import annotations

from dataclasses import dataclass, field

PREFIX_MAP = {
    "citizen": ("c", 6),
    "settlement": ("s", 6),
    "event": ("e", 10),
    "household": ("h", 6),
    "account": ("a", 6),
    "structure": ("b", 6),
    "task": ("t", 6),
    "goal": ("g", 6),
    "plan": ("p", 6),
    "claim": ("cl", 6),
    "observation": ("ob", 8),
    "memory": ("m", 8),
    "order": ("o", 8),
    "institution": ("in", 6),
    "law": ("lw", 6),
    "proposal": ("pr", 6),
    "job_contract": ("jc", 6),
    "lease": ("ls", 6),
    "debt": ("db", 6),
    "estate": ("es", 6),
    "case": ("cs", 6),
    "evidence": ("ev", 6),
    "crop": ("cr", 6),
    "pregnancy": ("pg", 6),
    "birth_reservation": ("br", 6),
    "culture": ("cu", 6),
    "treaty": ("tr", 6),
    "conflict": ("cf", 6),
    "knowledge_record": ("kr", 6),
    "scheduled_event": ("se", 8),
    "ledger": ("ld", 10),
    "batch": ("bt", 8),
}


@dataclass
class IdAllocator:
    """Monotonic counter-based ID allocator persisted in world state."""

    counters: dict[str, int] = field(default_factory=dict)

    def next_id(self, kind: str) -> str:
        if kind not in PREFIX_MAP:
            raise ValueError(f"Unknown ID kind: {kind}")
        prefix, width = PREFIX_MAP[kind]
        val = self.counters.get(kind, 0) + 1
        self.counters[kind] = val
        return f"{prefix}_{val:0{width}d}"

    def peek_next(self, kind: str) -> int:
        return self.counters.get(kind, 0) + 1

    def ensure_min(self, kind: str, minimum: int) -> None:
        if self.counters.get(kind, 0) < minimum:
            self.counters[kind] = minimum

    def to_dict(self) -> dict[str, int]:
        return dict(sorted(self.counters.items()))

    @classmethod
    def from_dict(cls, data: dict[str, int]) -> IdAllocator:
        return cls(counters={str(k): int(v) for k, v in data.items()})
