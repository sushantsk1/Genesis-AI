"""Deterministic A* pathfinding and 4-movement-point travel (§7, §25.2)."""

from __future__ import annotations

import heapq
import sqlite3
from collections import OrderedDict

DIRS_NESW: tuple[tuple[int, int], ...] = ((0, -1), (1, 0), (0, 1), (-1, 0))


class PathCache:
    """Bounded 1024-entry LRU path cache invalidated by terrain_version (§19)."""

    def __init__(self, max_entries: int = 1024) -> None:
        self.max_entries = max_entries
        self.terrain_version: int = -1
        self._cache: OrderedDict[tuple[int, int, int, int], list[tuple[int, int]] | None] = OrderedDict()

    def ensure_version(self, terrain_version: int) -> None:
        if terrain_version != self.terrain_version:
            self._cache.clear()
            self.terrain_version = terrain_version

    def get(self, key: tuple[int, int, int, int]) -> list[tuple[int, int]] | None:
        val = self._cache.get(key)
        if val is not None:
            self._cache.move_to_end(key)
        return val

    def put(self, key: tuple[int, int, int, int], path: list[tuple[int, int]] | None) -> None:
        if key in self._cache:
            self._cache.move_to_end(key)
        self._cache[key] = path
        if len(self._cache) > self.max_entries:
            self._cache.popitem(last=False)


def tile_move_cost(biome: str, has_road: bool, has_bridge: bool, passable: bool) -> int | None:
    if not passable and not has_bridge:
        return None
    if has_road or has_bridge:
        return 1
    if biome in ("grass", "coast"):
        return 1
    if biome == "forest":
        return 2
    if biome == "hill":
        return 3
    return None


def find_path(
    conn: sqlite3.Connection,
    start: tuple[int, int],
    goal: tuple[int, int],
    max_nodes: int = 2048,
    cache: PathCache | None = None,
    terrain_version: int = 1,
    tile_grid: dict[tuple[int, int], tuple[str, bool, bool, bool]] | None = None,
) -> list[tuple[int, int]] | None:
    """A* Manhattan heuristic with deterministic N,E,S,W neighbor order."""
    if start == goal:
        return [start]

    if cache is not None:
        cache.ensure_version(terrain_version)
        cached = cache.get((start[0], start[1], goal[0], goal[1]))
        if cached is not None:
            return cached

    if tile_grid is None:
        rows = conn.execute("SELECT x, y, biome, has_road, has_bridge, passable FROM tile").fetchall()
        tile_grid = {
            (r["x"], r["y"]): (r["biome"], bool(r["has_road"]), bool(r["has_bridge"]), bool(r["passable"]))
            for r in rows
        }

    if goal not in tile_grid:
        return None
    g_info = tile_grid[goal]
    if tile_move_cost(*g_info) is None:
        return None

    open_heap: list[tuple[int, int, int, int]] = []
    # (f_score, tie_order, x, y)
    seq = 0
    h0 = abs(goal[0] - start[0]) + abs(goal[1] - start[1])
    heapq.heappush(open_heap, (h0, seq, start[0], start[1]))
    came_from: dict[tuple[int, int], tuple[int, int]] = {}
    g_score: dict[tuple[int, int], int] = {start: 0}
    closed: set[tuple[int, int]] = set()
    expanded = 0

    while open_heap and expanded < max_nodes:
        _, _, cx, cy = heapq.heappop(open_heap)
        cur = (cx, cy)
        if cur in closed:
            continue
        if cur == goal:
            path = [cur]
            while cur in came_from:
                cur = came_from[cur]
                path.append(cur)
            path.reverse()
            if cache is not None:
                cache.put((start[0], start[1], goal[0], goal[1]), path)
            return path
        closed.add(cur)
        expanded += 1

        for dx, dy in DIRS_NESW:
            nxt = (cx + dx, cy + dy)
            info = tile_grid.get(nxt)
            if info is None:
                continue
            step_cost = tile_move_cost(*info)
            if step_cost is None:
                continue
            tentative_g = g_score[cur] + step_cost
            if tentative_g < g_score.get(nxt, 1_000_000_000):
                came_from[nxt] = cur
                g_score[nxt] = tentative_g
                seq += 1
                f = tentative_g + abs(goal[0] - nxt[0]) + abs(goal[1] - nxt[1])
                heapq.heappush(open_heap, (f, seq, nxt[0], nxt[1]))

    return None


def step_along_path(
    path: list[tuple[int, int]],
    tile_grid: dict[tuple[int, int], tuple[str, bool, bool, bool]],
    movement_budget: int = 4,
) -> tuple[tuple[int, int], int]:
    """Advance along path up to movement_budget points (at least 1 step if reachable)."""
    if len(path) <= 1:
        return path[0], 0
    spent = 0
    pos = path[0]
    for nxt in path[1:]:
        cost = tile_move_cost(*tile_grid[nxt])
        if cost is None:
            break
        if spent + cost > movement_budget and pos != path[0]:
            break
        spent += cost
        pos = nxt
        if spent >= movement_budget:
            break
    return pos, spent
