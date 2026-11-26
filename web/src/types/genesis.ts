export type WorldStatus = 'running' | 'paused' | 'extinct' | 'stale' | 'storage_paused' | 'degraded';

export interface DailyMetrics {
  day: number;
  population: number;
  births?: number;
  deaths?: number;
  total_food_milli?: number;
  total_water_milli?: number;
  total_seed_milli?: number;
  food_reserve_days?: number | null;
  total_gold_cents?: number;
  gini?: number | null;
  avg_health_milli?: number | null;
  avg_satisfaction_milli?: number | null;
  trades_count?: number;
  unlocked_techs?: number;
}

export interface Manifest {
  world_id: string;
  schema_version: number;
  rules_version: string;
  snapshot_id: string;
  day: number;
  year: number;
  season: string;
  day_of_season: number;
  phase: 'DAWN' | 'WORK' | 'SOCIAL' | 'NIGHT';
  status: WorldStatus;
  last_success_utc: string;
  last_slot: number;
  next_nominal_slot_utc: string | null;
  schedule_enabled: boolean;
  state_revision: string;
  latest_event_seq: number;
  ai_mode: string;
  ai_profile: string;
  primary_model: string;
  metrics: DailyMetrics;
  available_chunks: {
    terrain: string[];
    history: string[];
  };
  health: {
    consecutive_failures: number;
    frozen: boolean;
    last_success_utc: string | null;
    last_error: string | null;
    storage_status: string;
    checkout_bytes: number;
  };
}

export interface TileChunkItem {
  x: number;
  y: number;
  biome: string;
  elevation: number;
  fertility_milli: number;
  moisture_milli: number;
  wood_stock_milli: number;
  stone_stock_milli: number;
  iron_ore_stock_milli: number;
  owner_id: string | null;
  settlement_id: string | null;
  passable: number;
  has_road: number;
  has_bridge: number;
}

export interface StructureItem {
  id: string;
  kind: string;
  owner_account_id: string;
  settlement_id: string | null;
  x: number;
  y: number;
  width: number;
  height: number;
  condition_bp: number;
  status: string;
  capacity: number;
}

export interface SettlementItem {
  id: string;
  name: string;
  center_x: number;
  center_y: number;
  founding_day: number;
  institution_id: string | null;
  status: string;
  public_account_id: string;
  era: string;
  population: number;
  stocks: Record<string, number>;
}

export interface WorldSnapshot {
  world_id: string;
  seed: number;
  day: number;
  year: number;
  season: string;
  day_of_season: number;
  phase: string;
  status: WorldStatus;
  map_width: number;
  map_height: number;
  weather_pattern: string;
  temperature_c_tenths: number;
  global_moisture_milli: number;
  wildlife_stock: number;
  pollution_milli: number;
  settlements: SettlementItem[];
  structures: StructureItem[];
}

export interface CitizenSummary {
  id: string;
  name: string;
  age_years: number;
  birth_day: number;
  death_day: number | null;
  death_cause: string | null;
  appearance_seed: number;
  reproductive_category: 'A' | 'B';
  x: number;
  y: number;
  settlement_id: string | null;
  household_id: string | null;
  job: string | null;
  hobby: string;
  status: 'alive' | 'dead' | 'detained';
  health_milli: number;
  life_satisfaction_milli: number;
  last_decision_mode: string;
  last_decision_day: number;
}

export interface CitizenDetail {
  profile: CitizenSummary;
  needs: Record<string, number>;
  emotion: Record<string, number>;
  personality: Record<string, number>;
  values: Record<string, number>;
  skills: Array<{ skill_id: string; level: number; xp: number }>;
  goals: Array<Record<string, unknown>>;
  plans: Array<Record<string, unknown>>;
  inventory: Record<string, number>;
  relationships: Array<{
    target_id: string;
    trust: number;
    affection: number;
    respect: number;
    fear: number;
    familiarity: number;
    is_friend: number;
    is_partner: number;
  }>;
  beliefs: Array<{
    claim_id: string;
    proposition: string;
    confidence_milli: number;
    last_updated_day: number;
  }>;
  memories: Array<{
    id: string;
    day: number;
    kind: string;
    salience_milli: number;
    summary: string;
  }>;
  family: {
    parents: string[];
    children: string[];
  };
  chronicle: Array<{
    id: string;
    seq: number;
    day: number;
    phase: string;
    type: string;
    cause_ids: string[];
    root_id: string;
    headline: string;
  }>;
}

export interface PublicEvent {
  id: string;
  seq: number;
  day: number;
  phase: string;
  type: string;
  actor_id: string | null;
  target_ids: string[];
  tile?: [number, number] | null;
  cause_ids: string[];
  root_id: string;
  data: Record<string, unknown>;
  headline: string;
}

export interface ActivityEvent {
  seq: number;
  id: string;
  day: number;
  phase: string;
  type: string;
  actor_id: string | null;
  tile: [number, number] | null;
  data: Record<string, unknown>;
}

export interface EconomyData {
  metrics_history: DailyMetrics[];
  open_orders: Array<Record<string, unknown>>;
  recent_trades: Array<Record<string, unknown>>;
  resources: Record<string, { id: string; name: string; unit: string; discrete: boolean; reference_price_cents: number; tech_tier: string }>;
}

export interface InstitutionsData {
  institutions: Array<Record<string, unknown>>;
  laws: Array<Record<string, unknown>>;
  proposals: Array<Record<string, unknown>>;
  cases: Array<Record<string, unknown>>;
  cultures: Array<Record<string, unknown>>;
  treaties: Array<Record<string, unknown>>;
  conflicts: Array<Record<string, unknown>>;
}

export interface TechnologyData {
  catalog: Record<string, {
    id: string;
    name: string;
    tier: string;
    points_required: number;
    prerequisites: string[];
    facility: string;
    research_inputs: Record<string, number>;
    effect: string;
  }>;
  progress: Array<{
    settlement_id: string;
    tech_id: string;
    research_points: number;
    status: string;
    unlocked_day: number | null;
    known_by_json: string;
  }>;
  knowledge_records: Array<Record<string, unknown>>;
  power_accounts: Array<Record<string, unknown>>;
}

export interface CommandsData {
  receipts: Array<{
    external_id: string;
    payload_hash: string;
    actor_id: string;
    status: string;
    reason: string;
    result_event_ids_json: string;
    accepted_at: string;
  }>;
  public_texts: Array<{
    id: string;
    event_id: string;
    citizen_id: string | null;
    safe_text: string;
    withheld: number;
    withheld_reason: string | null;
  }>;
}
