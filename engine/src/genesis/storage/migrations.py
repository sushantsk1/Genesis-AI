"""Numbered transactional SQLite migrations (§4, §24.4)."""

from __future__ import annotations

import sqlite3

MIGRATION_1_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS world (
    id TEXT PRIMARY KEY,
    seed INTEGER NOT NULL,
    day INTEGER NOT NULL,
    phase TEXT NOT NULL,
    schema_version INTEGER NOT NULL,
    rules_version TEXT NOT NULL,
    config_hash TEXT NOT NULL,
    status TEXT NOT NULL,
    epoch_id INTEGER NOT NULL DEFAULT 1,
    last_completed_slot INTEGER NOT NULL,
    pending_slot INTEGER,
    days_completed_in_pending_slot INTEGER NOT NULL DEFAULT 0,
    paused INTEGER NOT NULL DEFAULT 0,
    pause_started_at INTEGER,
    skipped_slots INTEGER NOT NULL DEFAULT 0,
    next_ids_json TEXT NOT NULL,
    last_seq INTEGER NOT NULL DEFAULT 0,
    terrain_version INTEGER NOT NULL DEFAULT 1,
    weather_pattern TEXT NOT NULL,
    temperature_c_tenths INTEGER NOT NULL,
    global_moisture_milli INTEGER NOT NULL,
    drought_streak_days INTEGER NOT NULL DEFAULT 0,
    flood_streak_days INTEGER NOT NULL DEFAULT 0,
    wildlife_stock INTEGER NOT NULL DEFAULT 60,
    wildlife_capacity INTEGER NOT NULL DEFAULT 100,
    pollution_milli INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS world_epoch (
    id INTEGER PRIMARY KEY,
    world_id TEXT NOT NULL REFERENCES world(id) ON DELETE RESTRICT,
    previous_hash TEXT NOT NULL,
    first_seq INTEGER NOT NULL,
    last_seq INTEGER NOT NULL,
    archive_hash TEXT NOT NULL,
    status TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS content_registry_version (
    config_hash TEXT PRIMARY KEY,
    content_hash TEXT NOT NULL,
    rules_version TEXT NOT NULL,
    recorded_day INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS tile (
    x INTEGER NOT NULL,
    y INTEGER NOT NULL,
    biome TEXT NOT NULL,
    elevation INTEGER NOT NULL,
    fertility_milli INTEGER NOT NULL,
    moisture_milli INTEGER NOT NULL,
    wood_stock_milli INTEGER NOT NULL DEFAULT 0,
    stone_stock_milli INTEGER NOT NULL DEFAULT 0,
    iron_ore_stock_milli INTEGER NOT NULL DEFAULT 0,
    gold_ore_stock_milli INTEGER NOT NULL DEFAULT 0,
    water_stock_milli INTEGER NOT NULL DEFAULT 0,
    replant_days_remaining INTEGER NOT NULL DEFAULT 0,
    owner_id TEXT,
    settlement_id TEXT,
    passable INTEGER NOT NULL DEFAULT 1,
    has_road INTEGER NOT NULL DEFAULT 0,
    has_bridge INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (x, y)
);
CREATE INDEX IF NOT EXISTS idx_tile_settlement ON tile(settlement_id);
CREATE INDEX IF NOT EXISTS idx_tile_replant ON tile(replant_days_remaining) WHERE replant_days_remaining > 0;
CREATE INDEX IF NOT EXISTS idx_tile_forest_stock ON tile(biome, wood_stock_milli) WHERE biome = 'forest';

CREATE TABLE IF NOT EXISTS account (
    id TEXT PRIMARY KEY,
    owner_type TEXT NOT NULL,
    owner_id TEXT,
    kind TEXT NOT NULL,
    capacity_limits_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_account_owner ON account(owner_type, owner_id);

CREATE TABLE IF NOT EXISTS balance (
    account_id TEXT NOT NULL REFERENCES account(id) ON DELETE RESTRICT,
    resource_id TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity >= 0),
    carry_milli INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (account_id, resource_id)
);

CREATE TABLE IF NOT EXISTS ledger (
    id TEXT PRIMARY KEY,
    event_id TEXT NOT NULL,
    day INTEGER NOT NULL,
    resource_id TEXT NOT NULL,
    debit_account TEXT NOT NULL REFERENCES account(id) ON DELETE RESTRICT,
    credit_account TEXT NOT NULL REFERENCES account(id) ON DELETE RESTRICT,
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    reason TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ledger_event ON ledger(event_id);
CREATE INDEX IF NOT EXISTS idx_ledger_day ON ledger(day);

CREATE TABLE IF NOT EXISTS settlement (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    center_x INTEGER NOT NULL,
    center_y INTEGER NOT NULL,
    founding_day INTEGER NOT NULL,
    institution_id TEXT,
    status TEXT NOT NULL,
    public_account_id TEXT NOT NULL REFERENCES account(id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS household (
    id TEXT PRIMARY KEY,
    dwelling_id TEXT,
    shared_account_id TEXT NOT NULL REFERENCES account(id) ON DELETE RESTRICT,
    settlement_id TEXT REFERENCES settlement(id) ON DELETE RESTRICT,
    last_child_attempt_day INTEGER NOT NULL DEFAULT -100
);

CREATE TABLE IF NOT EXISTS citizen (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    birth_day INTEGER NOT NULL,
    death_day INTEGER,
    death_cause TEXT,
    appearance_seed INTEGER NOT NULL,
    reproductive_category TEXT NOT NULL,
    x INTEGER NOT NULL,
    y INTEGER NOT NULL,
    settlement_id TEXT REFERENCES settlement(id) ON DELETE RESTRICT,
    household_id TEXT REFERENCES household(id) ON DELETE RESTRICT,
    account_id TEXT NOT NULL REFERENCES account(id) ON DELETE RESTRICT,
    job TEXT,
    hobby TEXT NOT NULL DEFAULT 'storytelling',
    health_milli INTEGER NOT NULL,
    hunger_milli INTEGER NOT NULL,
    thirst_milli INTEGER NOT NULL,
    fatigue_milli INTEGER NOT NULL,
    safety_deficit_milli INTEGER NOT NULL DEFAULT 0,
    social_deficit_milli INTEGER NOT NULL DEFAULT 100,
    life_satisfaction_milli INTEGER NOT NULL DEFAULT 700,
    emotion_json TEXT NOT NULL,
    personality_json TEXT NOT NULL,
    values_json TEXT NOT NULL,
    status TEXT NOT NULL,
    detained_until_day INTEGER,
    illness_days_remaining INTEGER NOT NULL DEFAULT 0,
    illness_daily_damage_milli INTEGER NOT NULL DEFAULT 0,
    last_decision_day INTEGER NOT NULL DEFAULT -1,
    last_decision_mode TEXT NOT NULL DEFAULT 'genesis',
    last_llm_day INTEGER NOT NULL DEFAULT -1,
    last_llm_attempt_day INTEGER NOT NULL DEFAULT -1,
    last_goal_reassess_day INTEGER NOT NULL DEFAULT 0,
    action_preferences_json TEXT NOT NULL DEFAULT '{}',
    recent_action_families_json TEXT NOT NULL DEFAULT '[]',
    failed_action_counts_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_citizen_loc ON citizen(x, y);
CREATE INDEX IF NOT EXISTS idx_citizen_status ON citizen(status);
CREATE INDEX IF NOT EXISTS idx_citizen_settlement ON citizen(settlement_id);

CREATE TABLE IF NOT EXISTS lineage (
    child_id TEXT NOT NULL REFERENCES citizen(id) ON DELETE RESTRICT,
    parent_id TEXT NOT NULL REFERENCES citizen(id) ON DELETE RESTRICT,
    relation_type TEXT NOT NULL,
    PRIMARY KEY (child_id, parent_id, relation_type)
);

CREATE TABLE IF NOT EXISTS relationship (
    source_id TEXT NOT NULL REFERENCES citizen(id) ON DELETE RESTRICT,
    target_id TEXT NOT NULL REFERENCES citizen(id) ON DELETE RESTRICT,
    trust INTEGER NOT NULL DEFAULT 5000,
    affection INTEGER NOT NULL DEFAULT 0,
    respect INTEGER NOT NULL DEFAULT 5000,
    fear INTEGER NOT NULL DEFAULT 0,
    familiarity INTEGER NOT NULL DEFAULT 0,
    resentment INTEGER NOT NULL DEFAULT 0,
    obligation_milli INTEGER NOT NULL DEFAULT 0,
    is_friend INTEGER NOT NULL DEFAULT 0,
    is_partner INTEGER NOT NULL DEFAULT 0,
    last_interaction_day INTEGER NOT NULL DEFAULT -1,
    evidence_event_ids_json TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (source_id, target_id)
);
CREATE INDEX IF NOT EXISTS idx_relationship_target ON relationship(target_id);

CREATE TABLE IF NOT EXISTS skill (
    citizen_id TEXT NOT NULL REFERENCES citizen(id) ON DELETE RESTRICT,
    skill_id TEXT NOT NULL,
    level INTEGER NOT NULL DEFAULT 0,
    xp INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (citizen_id, skill_id)
);

CREATE TABLE IF NOT EXISTS goal (
    id TEXT PRIMARY KEY,
    citizen_id TEXT NOT NULL REFERENCES citizen(id) ON DELETE RESTRICT,
    kind TEXT NOT NULL,
    target_id TEXT,
    priority_milli INTEGER NOT NULL,
    progress_milli INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    is_long_term INTEGER NOT NULL DEFAULT 0,
    deadline_day INTEGER,
    created_day INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_goal_citizen ON goal(citizen_id, status);

CREATE TABLE IF NOT EXISTS plan (
    id TEXT PRIMARY KEY,
    citizen_id TEXT NOT NULL REFERENCES citizen(id) ON DELETE RESTRICT,
    origin_decision_event TEXT NOT NULL,
    origin_mode TEXT NOT NULL,
    goal_id TEXT,
    template_id TEXT NOT NULL,
    target_ids_json TEXT NOT NULL,
    created_day INTEGER NOT NULL,
    review_due_day INTEGER NOT NULL,
    expiry_day INTEGER NOT NULL,
    step_index INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    interrupt_reason TEXT,
    rules_version TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_plan_citizen ON plan(citizen_id, status);

CREATE TABLE IF NOT EXISTS claim (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    subject_id TEXT NOT NULL,
    object_id TEXT NOT NULL DEFAULT '',
    content_code TEXT NOT NULL,
    origin_event_id TEXT NOT NULL,
    is_false_rumor INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS observation (
    id TEXT PRIMARY KEY,
    citizen_id TEXT NOT NULL REFERENCES citizen(id) ON DELETE RESTRICT,
    claim_id TEXT NOT NULL REFERENCES claim(id) ON DELETE RESTRICT,
    event_id TEXT NOT NULL,
    source_id TEXT NOT NULL,
    confidence_milli INTEGER NOT NULL,
    observed_day INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_observation_citizen ON observation(citizen_id, observed_day);

CREATE TABLE IF NOT EXISTS belief (
    citizen_id TEXT NOT NULL REFERENCES citizen(id) ON DELETE RESTRICT,
    claim_id TEXT NOT NULL REFERENCES claim(id) ON DELETE RESTRICT,
    proposition TEXT NOT NULL,
    confidence_milli INTEGER NOT NULL,
    provenance_event_ids_json TEXT NOT NULL,
    source_ids_json TEXT NOT NULL,
    last_updated_day INTEGER NOT NULL,
    contradicts_claim_id TEXT,
    PRIMARY KEY (citizen_id, claim_id)
);

CREATE TABLE IF NOT EXISTS memory (
    id TEXT PRIMARY KEY,
    citizen_id TEXT NOT NULL REFERENCES citizen(id) ON DELETE RESTRICT,
    day INTEGER NOT NULL,
    event_ids_json TEXT NOT NULL,
    kind TEXT NOT NULL,
    salience_milli INTEGER NOT NULL,
    tags_json TEXT NOT NULL,
    summary TEXT NOT NULL,
    visibility TEXT NOT NULL DEFAULT 'private',
    related_citizen_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_memory_citizen_day ON memory(citizen_id, day);

CREATE TABLE IF NOT EXISTS structure (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    owner_account_id TEXT NOT NULL REFERENCES account(id) ON DELETE RESTRICT,
    settlement_id TEXT REFERENCES settlement(id) ON DELETE RESTRICT,
    x INTEGER NOT NULL,
    y INTEGER NOT NULL,
    width INTEGER NOT NULL DEFAULT 1,
    height INTEGER NOT NULL DEFAULT 1,
    condition_bp INTEGER NOT NULL DEFAULT 10000,
    status TEXT NOT NULL,
    capacity INTEGER NOT NULL DEFAULT 4,
    inventory_account_id TEXT REFERENCES account(id) ON DELETE RESTRICT
);
CREATE INDEX IF NOT EXISTS idx_structure_loc ON structure(x, y);

CREATE TABLE IF NOT EXISTS crop (
    id TEXT PRIMARY KEY,
    plot_id TEXT NOT NULL REFERENCES structure(id) ON DELETE RESTRICT,
    owner_id TEXT NOT NULL,
    planted_day INTEGER NOT NULL,
    seed_input_milli INTEGER NOT NULL,
    growth_units INTEGER NOT NULL DEFAULT 0,
    tended_days INTEGER NOT NULL DEFAULT 0,
    last_tended_day INTEGER NOT NULL DEFAULT -1,
    moisture_milli INTEGER NOT NULL DEFAULT 600,
    fertility_at_planting_milli INTEGER NOT NULL DEFAULT 850,
    damage_milli INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_crop_plot ON crop(plot_id, status);

CREATE TABLE IF NOT EXISTS task (
    id TEXT PRIMARY KEY,
    actor_id TEXT,
    kind TEXT NOT NULL,
    target_json TEXT NOT NULL,
    progress INTEGER NOT NULL DEFAULT 0,
    required_work INTEGER NOT NULL,
    reserved_account_id TEXT,
    deadline_day INTEGER,
    status TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_task_status ON task(status, actor_id);

CREATE TABLE IF NOT EXISTS market_order (
    id TEXT PRIMARY KEY,
    actor_id TEXT NOT NULL,
    market_id TEXT NOT NULL,
    side TEXT NOT NULL,
    resource TEXT NOT NULL,
    qty_remaining INTEGER NOT NULL CHECK (qty_remaining >= 0),
    limit_price_cents INTEGER NOT NULL CHECK (limit_price_cents > 0),
    escrow_account_id TEXT NOT NULL REFERENCES account(id) ON DELETE RESTRICT,
    escrow_cents_remaining INTEGER NOT NULL DEFAULT 0 CHECK (escrow_cents_remaining >= 0),
    created_seq INTEGER NOT NULL,
    expiry_day INTEGER NOT NULL,
    status TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_market_order_status ON market_order(market_id, resource, status);

CREATE TABLE IF NOT EXISTS market_trade (
    id TEXT PRIMARY KEY,
    market_id TEXT NOT NULL,
    day INTEGER NOT NULL,
    resource TEXT NOT NULL,
    quantity INTEGER NOT NULL,
    price_cents INTEGER NOT NULL,
    buyer_id TEXT NOT NULL,
    seller_id TEXT NOT NULL,
    event_id TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_market_trade_day ON market_trade(resource, day);

CREATE TABLE IF NOT EXISTS job_contract (
    id TEXT PRIMARY KEY,
    employer_account_id TEXT NOT NULL REFERENCES account(id) ON DELETE RESTRICT,
    worker_id TEXT NOT NULL REFERENCES citizen(id) ON DELETE RESTRICT,
    job_kind TEXT NOT NULL,
    daily_wage_cents INTEGER NOT NULL,
    start_day INTEGER NOT NULL,
    end_day INTEGER NOT NULL,
    status TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS lease (
    id TEXT PRIMARY KEY,
    lessor_account_id TEXT NOT NULL,
    lessee_account_id TEXT NOT NULL,
    target_type TEXT NOT NULL,
    target_id TEXT NOT NULL,
    daily_rent_cents INTEGER NOT NULL,
    start_day INTEGER NOT NULL,
    end_day INTEGER NOT NULL,
    status TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS debt (
    id TEXT PRIMARY KEY,
    creditor_account_id TEXT NOT NULL,
    debtor_account_id TEXT NOT NULL,
    principal_cents INTEGER NOT NULL,
    remaining_cents INTEGER NOT NULL,
    due_day INTEGER NOT NULL,
    status TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS estate (
    id TEXT PRIMARY KEY,
    deceased_citizen_id TEXT NOT NULL REFERENCES citizen(id) ON DELETE RESTRICT,
    opened_day INTEGER NOT NULL,
    settled_day INTEGER,
    status TEXT NOT NULL,
    summary_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS institution (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    settlement_id TEXT REFERENCES settlement(id) ON DELETE RESTRICT,
    constitution TEXT NOT NULL,
    leader_id TEXT,
    term_start_day INTEGER NOT NULL,
    term_days INTEGER NOT NULL,
    treasury_account_id TEXT NOT NULL REFERENCES account(id) ON DELETE RESTRICT,
    legitimacy_milli INTEGER NOT NULL,
    member_ids_json TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS membership (
    group_type TEXT NOT NULL,
    group_id TEXT NOT NULL,
    citizen_id TEXT NOT NULL REFERENCES citizen(id) ON DELETE RESTRICT,
    joined_day INTEGER NOT NULL,
    left_day INTEGER,
    role TEXT NOT NULL DEFAULT 'member',
    PRIMARY KEY (group_type, group_id, citizen_id)
);

CREATE TABLE IF NOT EXISTS law (
    id TEXT PRIMARY KEY,
    institution_id TEXT NOT NULL REFERENCES institution(id) ON DELETE RESTRICT,
    kind TEXT NOT NULL,
    parameter INTEGER NOT NULL,
    enacted_day INTEGER NOT NULL,
    repealed_day INTEGER,
    vote_event_id TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS proposal (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    initiator_id TEXT NOT NULL,
    institution_id TEXT,
    targets_json TEXT NOT NULL,
    terms_json TEXT NOT NULL,
    created_day INTEGER NOT NULL,
    expiry_day INTEGER NOT NULL,
    status TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS proposal_response (
    proposal_id TEXT NOT NULL REFERENCES proposal(id) ON DELETE RESTRICT,
    citizen_id TEXT NOT NULL REFERENCES citizen(id) ON DELETE RESTRICT,
    choice TEXT NOT NULL,
    day INTEGER NOT NULL,
    PRIMARY KEY (proposal_id, citizen_id)
);

CREATE TABLE IF NOT EXISTS proposal_vote (
    proposal_id TEXT NOT NULL REFERENCES proposal(id) ON DELETE RESTRICT,
    voter_id TEXT NOT NULL REFERENCES citizen(id) ON DELETE RESTRICT,
    choice TEXT NOT NULL,
    day INTEGER NOT NULL,
    eligibility_snapshot_json TEXT NOT NULL,
    PRIMARY KEY (proposal_id, voter_id)
);

CREATE TABLE IF NOT EXISTS justice_case (
    id TEXT PRIMARY KEY,
    institution_id TEXT NOT NULL,
    claimant_id TEXT NOT NULL,
    accused_id TEXT NOT NULL,
    offense TEXT NOT NULL,
    allegation_event_id TEXT NOT NULL,
    evidence_ids_json TEXT NOT NULL,
    adjudicator_id TEXT,
    created_day INTEGER NOT NULL,
    hearing_deadline_day INTEGER NOT NULL,
    verdict TEXT,
    sanction_json TEXT,
    status TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS evidence (
    id TEXT PRIMARY KEY,
    case_id TEXT NOT NULL REFERENCES justice_case(id) ON DELETE RESTRICT,
    kind TEXT NOT NULL,
    source_id TEXT NOT NULL,
    event_id TEXT NOT NULL,
    confidence_milli INTEGER NOT NULL,
    day INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS pregnancy (
    id TEXT PRIMARY KEY,
    parent_a_id TEXT NOT NULL REFERENCES citizen(id) ON DELETE RESTRICT,
    parent_b_id TEXT NOT NULL REFERENCES citizen(id) ON DELETE RESTRICT,
    conception_day INTEGER NOT NULL,
    due_day INTEGER NOT NULL,
    status TEXT NOT NULL,
    household_id TEXT NOT NULL REFERENCES household(id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS birth_reservation (
    id TEXT PRIMARY KEY,
    pregnancy_id TEXT REFERENCES pregnancy(id) ON DELETE RESTRICT,
    kind TEXT NOT NULL,
    created_day INTEGER NOT NULL,
    status TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS technology (
    settlement_id TEXT NOT NULL,
    tech_id TEXT NOT NULL,
    research_points INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    unlock_event_id TEXT,
    unlocked_day INTEGER,
    known_by_json TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (settlement_id, tech_id)
);

CREATE TABLE IF NOT EXISTS citizen_knowledge (
    citizen_id TEXT NOT NULL REFERENCES citizen(id) ON DELETE RESTRICT,
    tech_id TEXT NOT NULL,
    points INTEGER NOT NULL DEFAULT 0,
    mastered INTEGER NOT NULL DEFAULT 0,
    source_event_id TEXT,
    PRIMARY KEY (citizen_id, tech_id)
);

CREATE TABLE IF NOT EXISTS knowledge_record (
    id TEXT PRIMARY KEY,
    settlement_id TEXT NOT NULL,
    tech_id TEXT NOT NULL,
    author_id TEXT NOT NULL,
    created_day INTEGER NOT NULL,
    condition_bp INTEGER NOT NULL DEFAULT 10000,
    status TEXT NOT NULL DEFAULT 'intact'
);
CREATE INDEX IF NOT EXISTS idx_kr_tech_loc ON knowledge_record(tech_id, settlement_id);

CREATE TABLE IF NOT EXISTS facility (
    structure_id TEXT PRIMARY KEY REFERENCES structure(id) ON DELETE RESTRICT,
    settlement_id TEXT,
    operational INTEGER NOT NULL DEFAULT 1,
    power_required_milli INTEGER NOT NULL DEFAULT 0,
    power_supplied_milli INTEGER NOT NULL DEFAULT 0,
    last_used_day INTEGER NOT NULL DEFAULT -1
);

CREATE TABLE IF NOT EXISTS power_account (
    settlement_id TEXT PRIMARY KEY,
    generated_milli INTEGER NOT NULL DEFAULT 0,
    stored_milli INTEGER NOT NULL DEFAULT 0,
    consumed_milli INTEGER NOT NULL DEFAULT 0,
    lost_milli INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS culture (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    practices_json TEXT NOT NULL,
    doctrine_tags_json TEXT NOT NULL,
    ideology_json TEXT NOT NULL,
    member_ids_json TEXT NOT NULL,
    origin_event_id TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS treaty (
    id TEXT PRIMARY KEY,
    parties_json TEXT NOT NULL,
    kind TEXT NOT NULL,
    terms_json TEXT NOT NULL,
    start_day INTEGER NOT NULL,
    end_day INTEGER NOT NULL,
    status TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS conflict (
    id TEXT PRIMARY KEY,
    parties_json TEXT NOT NULL,
    cause_event_id TEXT NOT NULL,
    status TEXT NOT NULL,
    objectives_json TEXT NOT NULL,
    readiness_json TEXT NOT NULL,
    supply_json TEXT NOT NULL,
    start_day INTEGER NOT NULL,
    end_day INTEGER
);

CREATE TABLE IF NOT EXISTS ration_service (
    citizen_id TEXT NOT NULL REFERENCES citizen(id) ON DELETE RESTRICT,
    day INTEGER NOT NULL,
    food_consumed_milli INTEGER NOT NULL DEFAULT 0,
    water_consumed_milli INTEGER NOT NULL DEFAULT 0,
    slept_night INTEGER NOT NULL DEFAULT 0,
    sheltered INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (citizen_id, day)
);

CREATE TABLE IF NOT EXISTS event (
    seq INTEGER PRIMARY KEY,
    id TEXT NOT NULL UNIQUE,
    world_id TEXT NOT NULL,
    epoch_id INTEGER NOT NULL DEFAULT 1,
    day INTEGER NOT NULL,
    phase TEXT NOT NULL,
    type TEXT NOT NULL,
    actor_id TEXT,
    target_ids_json TEXT NOT NULL,
    tile_json TEXT,
    cause_ids_json TEXT NOT NULL,
    root_id TEXT NOT NULL,
    batch_id TEXT,
    batch_order INTEGER NOT NULL DEFAULT 0,
    visibility TEXT NOT NULL,
    data_json TEXT NOT NULL,
    rules_version TEXT NOT NULL,
    schema_version INTEGER NOT NULL,
    created_at_utc TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_event_day_type ON event(day, type);
CREATE INDEX IF NOT EXISTS idx_event_actor ON event(actor_id);

CREATE TABLE IF NOT EXISTS scheduled_event (
    id TEXT PRIMARY KEY,
    due_day INTEGER NOT NULL,
    phase TEXT NOT NULL,
    priority INTEGER NOT NULL,
    parent_event_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    target_id TEXT,
    payload_json TEXT NOT NULL,
    status TEXT NOT NULL,
    cancel_reason TEXT
);
CREATE INDEX IF NOT EXISTS idx_scheduled_due ON scheduled_event(status, due_day, phase, priority);

CREATE TABLE IF NOT EXISTS command_receipt (
    external_id TEXT PRIMARY KEY,
    payload_hash TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    status TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    result_event_ids_json TEXT NOT NULL DEFAULT '[]',
    accepted_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ai_usage (
    request_id TEXT PRIMARY KEY,
    utc_day TEXT NOT NULL,
    slot INTEGER NOT NULL,
    model TEXT NOT NULL,
    citizen_id TEXT,
    status TEXT NOT NULL,
    input_tokens INTEGER,
    output_tokens INTEGER,
    latency_ms INTEGER,
    purpose TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS public_text (
    id TEXT PRIMARY KEY,
    event_id TEXT NOT NULL,
    citizen_id TEXT,
    raw_hash TEXT NOT NULL,
    safe_text TEXT NOT NULL,
    withheld INTEGER NOT NULL DEFAULT 0,
    withheld_reason TEXT
);

CREATE TABLE IF NOT EXISTS publication_outbox (
    snapshot_id TEXT PRIMARY KEY,
    state_sha TEXT NOT NULL,
    status TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT
);

CREATE TABLE IF NOT EXISTS metric_daily (
    day INTEGER PRIMARY KEY,
    metrics_json TEXT NOT NULL
);
"""


MIGRATIONS: list[tuple[int, str]] = [
    (1, MIGRATION_1_SQL),
]


def apply_migrations(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    existing = {
        row[0] for row in conn.execute("SELECT version FROM schema_migrations").fetchall()
    }
    for version, sql in MIGRATIONS:
        if version not in existing:
            conn.executescript(sql)
            conn.execute(
                "INSERT INTO schema_migrations(version, applied_at) VALUES (?, '1970-01-01T00:00:00Z')",
                (version,),
            )
    conn.commit()
