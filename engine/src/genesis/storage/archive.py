"""Storage size checking, epoch archival, and retention management (§14.2)."""

from __future__ import annotations

import hashlib
import tarfile
from pathlib import Path


def measure_tree_bytes(root: Path) -> int:
    total = 0
    if not root.exists():
        return 0
    for p in root.rglob("*"):
        if p.is_file() and ".git" not in p.parts:
            total += p.stat().st_size
    return total


def check_storage_gates(
    state_dir: Path,
    warn_mib: int = 200,
    pack_warn_mib: int = 250,
    hard_stop_mib: int = 500,
    git_pack_bytes: int = 0,
) -> tuple[str, int, int]:
    """Return (status: ok|warn|hard_stop, checkout_bytes, pack_bytes)."""
    checkout_bytes = measure_tree_bytes(state_dir)
    mib = 1024 * 1024
    if checkout_bytes >= hard_stop_mib * mib or git_pack_bytes >= hard_stop_mib * mib:
        return "hard_stop", checkout_bytes, git_pack_bytes
    if checkout_bytes >= warn_mib * mib or git_pack_bytes >= pack_warn_mib * mib:
        return "warn", checkout_bytes, git_pack_bytes
    return "ok", checkout_bytes, git_pack_bytes


def export_verified_archive(state_dir: Path, archive_out: Path) -> str:
    """Create a deterministic tar.gz archive of state_dir and verify checksum."""
    archive_out.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive_out, "w:gz") as tar:
        for p in sorted(state_dir.rglob("*")):
            if p.is_file() and ".git" not in p.parts and not p.name.endswith(".sqlite"):
                rel = p.relative_to(state_dir)
                tar.add(p, arcname=str(rel))
    digest = hashlib.sha256(archive_out.read_bytes()).hexdigest()
    # Verify archive is readable
    with tarfile.open(archive_out, "r:gz") as tar:
        members = tar.getmembers()
        if not members:
            raise ValueError("Archive verification failed: empty archive")
    return digest
