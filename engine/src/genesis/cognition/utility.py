"""Trait-weighted utility scoring, deterministic softmax, and EMA learning (§5.3, §25.3)."""

from __future__ import annotations

import math

from genesis.cognition.schemas import WorldView
from genesis.config import GenesisBundle
from genesis.domain.action import CandidateAction, Intent, PlanCandidate
from genesis.rng import RandomStream


def _scale_weight(base: int, trait_milli: int) -> int:
    # Base * (0.75 + 0.5 * trait) -> base * (750 + trait // 2) // 1000
    return (base * (750 + trait_milli // 2)) // 1000


def score_candidate(
    view: WorldView,
    cand: CandidateAction,
    action_prefs: dict[str, int],
    rng: RandomStream,
    active_plan_template: str | None = None,
    jitter_milli: int = 25,
) -> int:
    """Compute integer utility score in milli-scale with trait weights (§5.3, §25.3)."""
    p = view.personality
    w_need = _scale_weight(340, 1000 - p.get("risk_tolerance", 500))
    w_goal = _scale_weight(240, p.get("ambition", 500))
    w_val = _scale_weight(120, p.get("conscientiousness", 500))
    w_soc = _scale_weight(120, p.get("empathy", 500))
    w_cur = _scale_weight(80, p.get("curiosity", 500))
    w_com = _scale_weight(100, p.get("conscientiousness", 500))

    pos_sum = max(1, w_need + w_goal + w_val + w_soc + w_cur + w_com)
    # Normalize positive weights to sum to 1000
    w_need = (w_need * 1000) // pos_sum
    w_goal = (w_goal * 1000) // pos_sum
    w_val = (w_val * 1000) // pos_sum
    w_soc = (w_soc * 1000) // pos_sum
    w_cur = (w_cur * 1000) // pos_sum
    w_com = 1000 - (w_need + w_goal + w_val + w_soc + w_cur)

    # Plan continuity boost
    plan_boost = 0
    if active_plan_template == "improve_farm" and cand.action_family == "farm" or active_plan_template == "gather_trade" and cand.action_family in ("gather", "craft", "trade") or active_plan_template == "social_community" and cand.action_family in ("social", "leisure") or active_plan_template == "research_craft" and cand.action_family in ("research", "craft"):
        plan_boost = 200

    pref_bonus = (action_prefs.get(cand.action_family, 500) - 500) // 4
    risk_scale = 500 + (1000 - p.get("risk_tolerance", 500)) // 2

    pos_score = (
        w_need * cand.need_relief_milli
        + w_goal * cand.goal_progress_milli
        + w_val * cand.value_fit_milli
        + w_soc * cand.social_effect_milli
        + w_cur * cand.curiosity_milli
        + w_com * min(1000, cand.commitment_milli + plan_boost)
    ) // 1000

    neg_score = (180 * cand.risk_milli * risk_scale // 1000 + 120 * cand.cost_milli) // 1000
    jitter = rng.rand_range(-jitter_milli, jitter_milli)
    return pos_score - neg_score + pref_bonus + jitter


def choose_utility_intent(
    view: WorldView,
    candidates: list[CandidateAction],
    plan_candidates: list[PlanCandidate],
    action_prefs: dict[str, int],
    world_seed: int,
    bundle: GenesisBundle,
    mode: str = "utility",
) -> Intent:
    """Choose deterministic trait-weighted utility intent with seeded softmax for non-urgent ties."""
    rng = RandomStream(world_seed, view.day, view.phase, "utility", view.citizen_id, "choose")
    active_tpl = view.active_plan["template_id"] if view.active_plan else None
    jitter = bundle.balance["cognition"]["jitter_milli"]

    # Check emergency override
    emergencies = [c for c in candidates if c.priority_class == "emergency"]
    if emergencies:
        emergencies.sort(key=lambda c: (-c.need_relief_milli, c.candidate_id))
        chosen = emergencies[0]
        return Intent(
            actor_id=view.citizen_id,
            day=view.day,
            phase=view.phase,
            candidate_id=chosen.candidate_id,
            action_type=chosen.action_type,
            params=chosen.params,
            rationale=f"Urgent need: {chosen.summary}",
            decision_mode=mode,  # type: ignore[arg-type]
        )

    scored = [
        (score_candidate(view, c, action_prefs, rng, active_tpl, jitter), c)
        for c in candidates
    ]
    scored.sort(key=lambda item: (-item[0], item[1].candidate_id))

    # Deterministic quantized softmax among top choices (temp = 100 milli)
    temp = max(1, bundle.balance["cognition"]["softmax_temp_milli"])
    max_s = scored[0][0]
    weights: list[int] = []
    for s, _ in scored:
        diff = max(-1000, s - max_s)
        w = max(1, int(round(1000.0 * math.exp(diff / temp))))
        weights.append(w)
    total_w = sum(weights)
    roll = rng.next_uint64() % total_w
    acc = 0
    chosen = scored[0][1]
    for idx, w in enumerate(weights):
        acc += w
        if roll < acc:
            chosen = scored[idx][1]
            break

    chosen_plan_id: str | None = None
    horizon: int | None = None
    if view.active_plan is None and plan_candidates:
        # Pick plan matching personality/job
        best_pc = plan_candidates[0]
        if view.job in ("gatherer", "trader", "crafter") and len(plan_candidates) > 1:
            best_pc = plan_candidates[1]
        elif view.values.get("knowledge", 0) > 200 and len(plan_candidates) > 3:
            best_pc = plan_candidates[3]
        chosen_plan_id = best_pc.plan_candidate_id
        horizon = best_pc.allowed_horizons[0] if best_pc.allowed_horizons else 14

    return Intent(
        actor_id=view.citizen_id,
        day=view.day,
        phase=view.phase,
        candidate_id=chosen.candidate_id,
        action_type=chosen.action_type,
        params=chosen.params,
        rationale=chosen.summary[:240],
        plan_candidate_id=chosen_plan_id,
        horizon_days=horizon,  # type: ignore[arg-type]
        decision_mode=mode,  # type: ignore[arg-type]
    )


def update_ema_preference(
    action_prefs: dict[str, int],
    family: str,
    reward_milli: int,
    old_bp: int = 9000,
    new_bp: int = 1000,
) -> dict[str, int]:
    updated = dict(action_prefs)
    old_val = updated.get(family, 500)
    clamped_reward = max(0, min(1000, reward_milli))
    updated[family] = (old_val * old_bp + clamped_reward * new_bp) // 10000
    return updated
