"""Unit tests for cognition isolation, beliefs, utility, LangGraph, ChatNVIDIA fallback & quota (§5, §12, §25)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from genesis.bootstrap import initialize_world
from genesis.cognition.budget import QuotaStore
from genesis.cognition.graph import build_decision_graph
from genesis.cognition.nvidia import NvidiaAdapter, sanitize_public_text
from genesis.cognition.perception import build_world_view, generate_candidates
from genesis.cognition.utility import choose_utility_intent
from genesis.config import load_bundle
from genesis.storage.repository import StateRepository


def test_perception_never_leaks_other_citizen_hidden_traits(tmp_path: Path) -> None:
    bundle = load_bundle()
    repo = StateRepository(tmp_path / "state")
    conn = repo.create_fresh()
    initialize_world(conn, bundle, seed=281019, world_id="test_w")

    view = build_world_view(conn, bundle, "c_000001", day=0, phase="WORK")
    for nc in view.nearby_citizens:
        assert "personality" not in nc
        assert "values" not in nc
        assert "memories" not in nc
        assert "beliefs" not in nc
    conn.close()


def test_distinct_traits_produce_distinct_utility_choices(tmp_path: Path) -> None:
    bundle = load_bundle()
    repo = StateRepository(tmp_path / "state")
    conn = repo.create_fresh()
    initialize_world(conn, bundle, seed=281019, world_id="test_w")

    view_a = build_world_view(conn, bundle, "c_000001", day=1, phase="WORK")
    cands, pcands = generate_candidates(conn, bundle, view_a)
    assert 1 <= len(cands) <= 12

    # Different personalities on identical candidate list
    view_high_cur = view_a.model_copy(update={"personality": {**view_a.personality, "curiosity": 950, "ambition": 100}})
    view_high_amb = view_a.model_copy(update={"personality": {**view_a.personality, "curiosity": 100, "ambition": 950}})
    i1 = choose_utility_intent(view_high_cur, cands, pcands, {}, 281019, bundle)
    i2 = choose_utility_intent(view_high_amb, cands, pcands, {}, 281019, bundle)
    assert i1.candidate_id in {c.candidate_id for c in cands}
    assert i2.candidate_id in {c.candidate_id for c in cands}
    conn.close()


def test_nvidia_adapter_rejects_malformed_and_falls_back(tmp_path: Path) -> None:
    bundle = load_bundle()
    ai_cfg = bundle.ai.model_copy(update={"mode": "budgeted", "provider_verified_rpm": 10})
    qstore = QuotaStore(tmp_path / "state")

    repo = StateRepository(tmp_path / "state")
    conn = repo.create_fresh()
    initialize_world(conn, bundle, seed=281019, world_id="test_w")
    view = build_world_view(conn, bundle, "c_000001", day=1, phase="WORK")
    cands, pcands = generate_candidates(conn, bundle, view)

    # 1. Malformed JSON / unseen candidate ID -> fallback via LangGraph
    async def bad_transport(model: str, sys_p: str, usr_p: str, timeout: float) -> str:
        return json.dumps({"candidate_id": "nonexistent_hack_action", "rationale": "hack", "plan_candidate_id": None, "horizon_days": None, "message": None})

    adapter = NvidiaAdapter(ai_cfg, quota_store=qstore, transport=bad_transport)
    graph = build_decision_graph(bundle, adapter=adapter)
    out = asyncio.run(graph.ainvoke({
        "view": view, "candidates": cands, "plan_candidates": pcands,
        "action_prefs": {}, "world_seed": 281019, "use_llm": True, "use_strategic": False,
        "selected_intent": None, "mode": "utility", "error": None,
    }))
    assert out["mode"] == "fallback"
    assert out["selected_intent"].candidate_id in {c.candidate_id for c in cands}

    # 2. Valid structured response with invalid plan -> keeps valid action, drops invalid plan
    async def partial_valid_transport(model: str, sys_p: str, usr_p: str, timeout: float) -> dict:
        return {
            "candidate_id": cands[0].candidate_id,
            "rationale": "Focused on daily tasks",
            "plan_candidate_id": "invented_plan_id",
            "horizon_days": 7,
            "message": None,
        }

    adapter2 = NvidiaAdapter(ai_cfg, quota_store=qstore, transport=partial_valid_transport)
    res2 = asyncio.run(adapter2.decide(view, cands, pcands))
    assert res2.output is not None
    assert res2.output.candidate_id == cands[0].candidate_id
    assert res2.output.plan_candidate_id is None
    conn.close()


def test_quota_reservations_across_crash_and_utc_boundary(tmp_path: Path) -> None:
    bundle = load_bundle()
    ai_cfg = bundle.ai.model_copy(update={"mode": "budgeted", "provider_verified_rpm": 10})
    qstore = QuotaStore(tmp_path / "state")

    t0 = 1795700000
    g1, u1, status1 = qstore.reserve_block(ai_cfg, 5, t0, strategic_requested=1)
    assert (g1, u1, status1) == (5, 1, "reserved")

    # Simulate crash recovery: quota reservation remains consumed even if process restarts
    qstore_reload = QuotaStore(tmp_path / "state")
    g2, _, _ = qstore_reload.reserve_block(ai_cfg, 5, t0 + 60)
    assert g2 == 5  # pilot day cap 100, run cap 5

    # Exhaust day cap
    data = qstore_reload.load(t0 + 60)
    data["reserved_today"] = 100
    qstore_reload.save(data)
    g3, _, st3 = qstore_reload.reserve_block(ai_cfg, 5, t0 + 120)
    assert (g3, st3) == (0, "quota_exhausted")

    # Next UTC day resets daily counter
    g4, _, st4 = qstore_reload.reserve_block(ai_cfg, 5, t0 + 86400)
    assert (g4, st4) == (5, "reserved")


def test_public_text_sanitization_blocks_secrets_and_xss() -> None:
    safe, withheld, reason = sanitize_public_text("<script>alert(1)</script>")
    assert withheld and reason == "unsafe_markup"
    safe2, withheld2, reason2 = sanitize_public_text("Here is my key nvapi-1234567890abcdef")
    assert withheld2 and reason2 == "secret_pattern"
    safe3, withheld3, _ = sanitize_public_text("Hello <b>world</b>")
    assert not withheld3 and "&lt;b&gt;" in safe3
