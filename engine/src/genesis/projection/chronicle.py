"""Deterministic English chronicle templates, impact ranking, and weekly digests (§24.7)."""

from __future__ import annotations

from typing import Any

EVENT_WEIGHTS: dict[str, int] = {
    "CITIZEN_DIED": 90,
    "BIRTH_COMPLETED": 85,
    "TECH_UNLOCKED": 95,
    "SETTLEMENT_FOUNDED": 95,
    "INSTITUTION_CREATED": 80,
    "LAW_ENACTED": 80,
    "ELECTION_RESOLVED": 75,
    "CONFLICT_DECLARED": 92,
    "CONFLICT_UPDATED": 70,
    "TREATY_STATUS_CHANGED": 72,
    "CULTURE_CREATED": 75,
    "FESTIVAL_HELD": 60,
    "CREATOR_COMMAND_APPLIED": 88,
    "CREATOR_MESSAGE_RECEIVED": 68,
    "CITIZEN_REPLIED_TO_CREATOR": 68,
    "STRUCTURE_CREATED": 65,
    "CROP_HARVESTED": 55,
    "MARKET_ORDER_FILLED": 50,
    "CASE_ADJUDICATED": 74,
}


def format_event_headline(ev: dict[str, Any], citizen_names: dict[str, str]) -> str:
    t = ev["type"]
    d = ev["data"]
    actor = citizen_names.get(ev["actor_id"], ev["actor_id"] or "World")
    if t == "WORLD_INITIALIZED":
        return f"Genesis founded at ({d.get('center', [0, 0])[0]}, {d.get('center', [0, 0])[1]}) with seed {d.get('seed')}."
    if t == "BIRTH_COMPLETED":
        child = citizen_names.get(d.get("child_id", ""), d.get("child_id", "a child"))
        return f"{child} was born into the settlement."
    if t == "CITIZEN_DIED":
        return f"{actor} died ({d.get('cause', 'unknown cause')})."
    if t == "TECH_UNLOCKED":
        return f"{actor} unlocked technology {d.get('tech_id')}."
    if t == "SETTLEMENT_FOUNDED":
        return f"Settlement {d.get('name')} was founded at ({d.get('center_x')}, {d.get('center_y')})."
    if t == "STRUCTURE_CREATED":
        return f"{d.get('kind', 'Structure')} constructed at ({d.get('x')}, {d.get('y')})."
    if t == "CROP_HARVESTED":
        return f"{actor} harvested {d.get('food_milli', 0) // 1000} food and {d.get('seed_milli', 0) // 1000} seed."
    if t == "MARKET_ORDER_FILLED" and "trade" in d:
        tr = d["trade"]
        return f"Market trade: {tr['resource']} x{tr['quantity']} at {tr['price_cents']} cents."
    if t == "INSTITUTION_CREATED":
        return f"Institution {d.get('name')} ({d.get('kind')}) established."
    if t == "LAW_ENACTED":
        return f"Law {d.get('kind')} enacted (parameter {d.get('parameter')})."
    if t == "ELECTION_RESOLVED":
        leader = citizen_names.get(d.get("leader_id", ""), d.get("leader_id", ""))
        return f"{leader} elected leader of {d.get('institution_id')}."
    if t == "CASE_ADJUDICATED":
        return f"Case {d.get('case_id')} adjudicated: {d.get('verdict')}."
    if t == "CULTURE_CREATED":
        return f"Cultural group {d.get('name')} formed."
    if t == "FESTIVAL_HELD":
        return f"Festival {d.get('practice_id')} celebrated by {len(d.get('participants', []))} citizens."
    if t == "CREATOR_COMMAND_APPLIED":
        return f"Creator command {d.get('command_type')} applied."
    if t == "CREATOR_MESSAGE_RECEIVED":
        return f"Mysterious entity message delivered to {actor}."
    if t == "CITIZEN_REPLIED_TO_CREATOR":
        return f"{actor} replied to the mysterious entity."
    if t == "ACTION_SUCCEEDED":
        return f"{actor}: {d.get('action_type')} ({d.get('detail', '')})."
    if t == "ACTION_REJECTED":
        return f"{actor}: {d.get('action_type')} failed ({d.get('reason', '')})."
    return f"{t} on day {ev['day']}."


def rank_top_events(events: list[dict[str, Any]], limit: int = 5) -> list[dict[str, Any]]:
    scored = []
    for ev in events:
        w = EVENT_WEIGHTS.get(ev["type"], 10)
        targets = len(ev.get("target_ids", []))
        score = w + min(20, targets * 5)
        scored.append((score, ev["seq"], ev))
    scored.sort(key=lambda item: (-item[0], -item[1]))
    return [item[2] for item in scored[:limit]]
