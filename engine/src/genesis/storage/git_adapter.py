"""Compare-and-swap Git adapter for durable world-state branch (§14.1, §24.5)."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path


class CASConflictError(RuntimeError):
    """Raised when expected parent SHA or remote push fails compare-and-swap (exit code 4)."""


@dataclass
class GitResult:
    returncode: int
    stdout: str
    stderr: str


def _run_git(repo_dir: Path, args: list[str]) -> GitResult:
    proc = subprocess.run(
        ["git", "-C", str(repo_dir), *args],
        capture_output=True,
        text=True,
        check=False,
    )
    return GitResult(proc.returncode, proc.stdout.strip(), proc.stderr.strip())


def current_head_sha(repo_dir: Path) -> str:
    res = _run_git(repo_dir, ["rev-parse", "HEAD"])
    if res.returncode != 0:
        raise RuntimeError(f"git rev-parse HEAD failed: {res.stderr}")
    return res.stdout


def git_pack_size_bytes(repo_dir: Path) -> int:
    res = _run_git(repo_dir, ["count-objects", "-v"])
    if res.returncode != 0:
        return 0
    size_pack_kb = 0
    for line in res.stdout.splitlines():
        if line.startswith("size-pack:"):
            size_pack_kb = int(line.split(":", 1)[1].strip())
    return size_pack_kb * 1024


def cas_commit_and_push(
    state_dir: Path,
    branch: str,
    expected_parent_sha: str | None,
    message: str,
    push_remote: bool = True,
) -> str:
    """Stage durable files (excluding SQLite DBs), verify expected parent SHA, commit, and non-force push."""
    if expected_parent_sha is not None:
        actual_head = current_head_sha(state_dir)
        if actual_head != expected_parent_sha:
            raise CASConflictError(
                f"Head changed concurrently: expected {expected_parent_sha}, found {actual_head}"
            )

    durable_paths = [p for p in ("manifest.json", "checkpoint", "events", "ops", "archives") if (state_dir / p).exists()]
    if durable_paths:
        add_res = _run_git(state_dir, ["add", *durable_paths])
        if add_res.returncode != 0:
            raise RuntimeError(f"git add failed: {add_res.stderr}")
    diff = _run_git(state_dir, ["diff", "--cached", "--quiet"])
    if diff.returncode == 0:
        # Nothing changed
        return current_head_sha(state_dir)

    commit = _run_git(state_dir, ["commit", "-m", message])
    if commit.returncode != 0:
        raise RuntimeError(f"git commit failed: {commit.stderr}")

    new_sha = current_head_sha(state_dir)
    if push_remote:
        push = _run_git(state_dir, ["push", "origin", f"HEAD:{branch}"])
        if push.returncode != 0:
            raise CASConflictError(f"CAS non-force push failed: {push.stderr}")
    return new_sha
