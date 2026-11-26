"""Hypothesis property tests for conservation, causality, and malformed model output safety (§18.2)."""

from __future__ import annotations

import asyncio
import json

from hypothesis import given, settings
from hypothesis import strategies as st

from genesis.bootstrap import initialize_world
from genesis.cognition.nvidia import NvidiaAdapter
from genesis.cognition.perception import build_world_view, generate_candidates
from genesis.config import load_bundle
from genesis.domain.action import Intent
from genesis.ids import IdAllocator
from genesis.simulation.invariants import assert_invariants
from genesis.simulation.phases import _load_tile_grid, _make_emitter
from genesis.simulation.reducer import Reducer
from genesis.simulation.resolver import execute_intent
from genesis.storage.checkpoint import compute_simulation_hash
from genesis.storage.repository import StateRepository


@settings(max_examples=20, deadline=None)
@given(actions=st.lists(st.sampled_from(["REST", "EAT", "DRINK", "LEISURE", "GATHER", "OFFER_TRADE"]), min_size=1, max_size=8))
def test_random_action_sequences_preserve_conservation_and_invariants(tmp_path_factory, actions: list[str]) -> None:
    tmp_dir = tmp_path_factory.mktemp("hyp")
    bundle = load_bundle()
    repo = StateRepository(tmp_dir / "state")
    conn = repo.create_fresh()
    initialize_world(conn, bundle, seed=281019, world_id="prop_w")
    world = conn.execute("SELECT * FROM world LIMIT 1").fetchone()
    ids = IdAllocator.from_dict(json.loads(world["next_ids_json"]))
    reducer = Reducer()
    tile_grid = _load_tile_grid(conn)

    conn.execute("BEGIN IMMEDIATE")
    emit = _make_emitter(conn, reducer, ids, bundle, "prop_w", 1, 1, "WORK")
    root = ids.next_id("event")
    emit("WORLD_STATUS_CHANGED", {"status": "running"}, ev_id=root)
    for idx, act in enumerate(actions):
        cid = f"c_{(idx % 5) + 1:06d}"
        params = {}
        if act == "GATHER":
            params = {"x": 0, "y": 0, "resource": "wood"}
        elif act == "OFFER_TRADE":
            params = {"market_id": "b_000005", "side": "sell", "resource": "wood", "quantity": 1000, "limit_price_cents": 100}
        elif act == "LEISURE":
            params = {"hobby": "games"}
        execute_intent(
            conn, bundle,
            Intent(actor_id=cid, day=1, phase="WORK", candidate_id=f"p_{idx}", action_type=act, params=params),
            [], emit, ids, root, tile_grid,
        )
    assert_invariants(conn, bundle)
    conn.execute("COMMIT")
    conn.close()


@settings(max_examples=20, deadline=None)
@given(arbitrary_text=st.text(min_size=0, max_size=200))
def test_arbitrary_malformed_model_output_never_mutates_state(tmp_path_factory, arbitrary_text: str) -> None:
    tmp_dir = tmp_path_factory.mktemp("hyp_llm")
    bundle = load_bundle()
    repo = StateRepository(tmp_dir / "state")
    conn = repo.create_fresh()
    initialize_world(conn, bundle, seed=281019, world_id="prop_llm")
    before_hash = compute_simulation_hash(conn)

    view = build_world_view(conn, bundle, "c_000001", 1, "WORK")
    cands, pcands = generate_candidates(conn, bundle, view)

    async def weird_transport(model: str, s: str, u: str, t: float) -> str:
        return arbitrary_text

    ai_cfg = bundle.ai.model_copy(update={"mode": "budgeted", "provider_verified_rpm": 10, "max_attempts_per_intent": 1})
    adapter = NvidiaAdapter(ai_cfg, transport=weird_transport)
    res = asyncio.run(adapter.decide(view, cands, pcands))
    # If output somehow parsed, candidate_id must belong to cands
    if res.output is not None:
        assert res.output.candidate_id in {c.candidate_id for c in cands}
    after_hash = compute_simulation_hash(conn)
    assert before_hash == after_hash
    conn.close()
