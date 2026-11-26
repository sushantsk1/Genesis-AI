"""Bounded single-decision LangGraph StateGraph (§1.1, §12.1, §25.6)."""

from __future__ import annotations

from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from genesis.cognition.nvidia import NvidiaAdapter
from genesis.cognition.schemas import WorldView
from genesis.cognition.utility import choose_utility_intent
from genesis.config import GenesisBundle
from genesis.domain.action import CandidateAction, Intent, PlanCandidate


class DecisionGraphState(TypedDict):
    view: WorldView
    candidates: list[CandidateAction]
    plan_candidates: list[PlanCandidate]
    action_prefs: dict[str, int]
    world_seed: int
    use_llm: bool
    use_strategic: bool
    selected_intent: Intent | None
    mode: str
    error: str | None


def build_decision_graph(bundle: GenesisBundle, adapter: NvidiaAdapter | None = None):
    """Build a bounded, single-decision StateGraph with no open tool loops."""

    async def node_decide(state: DecisionGraphState) -> dict[str, Any]:
        view = state["view"]
        cands = state["candidates"]
        pcands = state["plan_candidates"]
        if state["use_llm"] and adapter is not None:
            res = await adapter.decide(view, cands, pcands, use_strategic=state["use_strategic"])
            if res.output is not None:
                chosen_c = next(c for c in cands if c.candidate_id == res.output.candidate_id)
                intent = Intent(
                    actor_id=view.citizen_id,
                    day=view.day,
                    phase=view.phase,
                    candidate_id=chosen_c.candidate_id,
                    action_type=chosen_c.action_type,
                    params=chosen_c.params,
                    rationale=res.output.rationale,
                    message=res.output.message,
                    plan_candidate_id=res.output.plan_candidate_id,
                    horizon_days=res.output.horizon_days,
                    decision_mode=res.mode,  # type: ignore[arg-type]
                )
                return {"selected_intent": intent, "mode": res.mode, "error": None}
            # Fallback to local utility policy
            fb = choose_utility_intent(
                view, cands, pcands, state["action_prefs"], state["world_seed"], bundle, mode="fallback"
            )
            return {"selected_intent": fb, "mode": "fallback", "error": res.error_reason}

        util_intent = choose_utility_intent(
            view, cands, pcands, state["action_prefs"], state["world_seed"], bundle, mode="utility"
        )
        return {"selected_intent": util_intent, "mode": "utility", "error": None}

    graph = StateGraph(DecisionGraphState)
    graph.add_node("decide", node_decide)
    graph.add_edge(START, "decide")
    graph.add_edge("decide", END)
    return graph.compile()
