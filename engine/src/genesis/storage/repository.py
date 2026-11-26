"""State repository coordinator bridging SQLite execution DB and sharded durable checkpoints."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from genesis.storage.archive import check_storage_gates
from genesis.storage.checkpoint import export_checkpoint, restore_checkpoint
from genesis.storage.sqlite import open_db


class StateRepository:
    def __init__(self, state_dir: Path) -> None:
        self.state_dir = state_dir
        self.db_path = state_dir / ".runtime" / "world.sqlite"

    def exists(self) -> bool:
        return self.db_path.exists() or (self.state_dir / "manifest.json").exists()

    def open(self) -> sqlite3.Connection:
        if self.db_path.exists():
            return open_db(self.db_path)
        if (self.state_dir / "manifest.json").exists():
            conn = open_db(self.db_path)
            restore_checkpoint(self.state_dir, conn)
            return conn
        raise FileNotFoundError(f"No initialized world in {self.state_dir}")

    def create_fresh(self) -> sqlite3.Connection:
        if self.db_path.exists():
            self.db_path.unlink()
        return open_db(self.db_path)

    def commit_checkpoint(
        self,
        conn: sqlite3.Connection,
        previous_state_hash: str = "",
        warn_mib: int = 200,
        pack_warn_mib: int = 250,
        hard_stop_mib: int = 500,
    ) -> tuple[dict[str, Any], str, int]:
        manifest = export_checkpoint(conn, self.state_dir, previous_state_hash=previous_state_hash)
        status, checkout_bytes, _ = check_storage_gates(
            self.state_dir,
            warn_mib=warn_mib,
            pack_warn_mib=pack_warn_mib,
            hard_stop_mib=hard_stop_mib,
        )
        return manifest, status, checkout_bytes
