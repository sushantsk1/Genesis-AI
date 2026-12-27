import type { ActivityEvent, CitizenSummary } from '../types/genesis';

export type WorldPhase = 'DAWN' | 'WORK' | 'SOCIAL' | 'NIGHT';

export type CitizenActionPose =
  | 'idle'
  | 'walking'
  | 'farming'
  | 'gathering'
  | 'building'
  | 'crafting'
  | 'trading'
  | 'researching'
  | 'water'
  | 'hunting'
  | 'socializing'
  | 'resting'
  | 'exploring';

export interface ActivityMeta {
  label: string;
  icon: string;
  color: string;
  pose: CitizenActionPose;
  burstKind?: 'dust' | 'gold' | 'leaf' | 'spark' | 'water' | 'heart' | 'wood';
  priority: number;
}

export const ACTION_TYPE_META: Record<string, ActivityMeta> = {
  HARVEST: { label: 'Harvest', icon: '🌾', color: '#58a846', pose: 'farming', burstKind: 'gold', priority: 5 },
  PLANT: { label: 'Plant', icon: '🌱', color: '#61a852', pose: 'farming', burstKind: 'leaf', priority: 4 },
  FARM: { label: 'Farm', icon: '🌾', color: '#6ba84f', pose: 'farming', burstKind: 'leaf', priority: 3 },
  GATHER: { label: 'Gather', icon: '🪓', color: '#b57b3c', pose: 'gathering', burstKind: 'wood', priority: 3 },
  WORK_BUILD: { label: 'Build', icon: '🔨', color: '#d4862f', pose: 'building', burstKind: 'wood', priority: 5 },
  CRAFT: { label: 'Craft', icon: '⚒', color: '#c46a3b', pose: 'crafting', burstKind: 'spark', priority: 4 },
  OFFER_TRADE: { label: 'Trade', icon: '⚖', color: '#8f62d4', pose: 'trading', burstKind: 'gold', priority: 4 },
  RESEARCH: { label: 'Study', icon: '📚', color: '#3b82c4', pose: 'researching', burstKind: 'spark', priority: 4 },
  COLLECT_WATER: { label: 'Water', icon: '💧', color: '#3996bf', pose: 'water', burstKind: 'water', priority: 3 },
  HUNT: { label: 'Hunt', icon: '🏹', color: '#9c6244', pose: 'hunting', burstKind: 'dust', priority: 4 },
  TALK: { label: 'Talk', icon: '💬', color: '#c45b84', pose: 'socializing', burstKind: 'heart', priority: 2 },
  FRIEND: { label: 'Friend', icon: '🤝', color: '#d67856', pose: 'socializing', burstKind: 'heart', priority: 3 },
  PROPOSE_PARTNERSHIP: { label: 'Bond', icon: '♥', color: '#d94f78', pose: 'socializing', burstKind: 'heart', priority: 5 },
  PROPOSE_LAW: { label: 'Law', icon: '📜', color: '#8f7236', pose: 'researching', burstKind: 'spark', priority: 5 },
  EXPLORE: { label: 'Explore', icon: '🧭', color: '#4b8f8c', pose: 'exploring', burstKind: 'dust', priority: 2 },
  LEISURE: { label: 'Rest', icon: '☕', color: '#6b7d6f', pose: 'resting', priority: 1 },
  MOVE: { label: 'Walk', icon: '•', color: '#96a58d', pose: 'walking', priority: 0 },
};

export const EVENT_TYPE_META: Record<string, ActivityMeta> = {
  CROP_HARVESTED: { label: 'Harvested!', icon: '🌾', color: '#58a846', pose: 'farming', burstKind: 'gold', priority: 5 },
  CROP_PLANTED: { label: 'Planted', icon: '🌱', color: '#61a852', pose: 'farming', burstKind: 'leaf', priority: 4 },
  STRUCTURE_CREATED: { label: 'Built!', icon: '🏠', color: '#d4862f', pose: 'building', burstKind: 'gold', priority: 6 },
  TASK_PROGRESSED: { label: 'Building', icon: '🔨', color: '#d4862f', pose: 'building', burstKind: 'wood', priority: 4 },
  MARKET_ORDER_CREATED: { label: 'Market', icon: '🧺', color: '#7a5cc4', pose: 'trading', burstKind: 'gold', priority: 4 },
  MARKET_ORDER_FILLED: { label: 'Sold!', icon: '💰', color: '#e0a82e', pose: 'trading', burstKind: 'gold', priority: 5 },
  TECH_RESEARCH_PROGRESSED: { label: 'Study', icon: '📚', color: '#3977b8', pose: 'researching', burstKind: 'spark', priority: 4 },
  TECH_UNLOCKED: { label: 'Tech!', icon: '✨', color: '#3c9ee5', pose: 'researching', burstKind: 'spark', priority: 7 },
  PROPOSAL_CREATED: { label: 'Proposal', icon: '📜', color: '#b58b36', pose: 'socializing', burstKind: 'spark', priority: 5 },
  BIRTH_COMPLETED: { label: 'New Birth!', icon: '★', color: '#e6b83e', pose: 'socializing', burstKind: 'gold', priority: 7 },
  FESTIVAL_HELD: { label: 'Festival!', icon: '🎉', color: '#d95c82', pose: 'socializing', burstKind: 'gold', priority: 7 },
  CITIZEN_CREATED: { label: 'Joined', icon: '★', color: '#58a846', pose: 'idle', burstKind: 'gold', priority: 5 },
  CITIZEN_DIED: { label: 'Passed', icon: '✝', color: '#7c7e85', pose: 'resting', priority: 6 },
};

export function resolveActivityMeta(ev: ActivityEvent | undefined): ActivityMeta | null {
  if (!ev) return null;
  if (ev.type === 'ACTION_SUCCEEDED') {
    const rawAction = typeof ev.data?.action_type === 'string' ? ev.data.action_type.toUpperCase() : '';
    if (rawAction && ACTION_TYPE_META[rawAction]) return ACTION_TYPE_META[rawAction];
  }
  if (ev.type === 'CITIZEN_MOVED') return ACTION_TYPE_META.MOVE;
  return EVENT_TYPE_META[ev.type] ?? null;
}

export interface CitizenVisualState {
  x: number;
  y: number;
  targetX: number;
  targetY: number;
  facingX: number; // -1 facing left, 1 facing right
  moving: boolean;
  pose: CitizenActionPose;
  badge: ActivityMeta | null;
  badgeAge: number; // 0..1 normalized freshness
  activitySeq: number;
}

export interface FloatingCallout {
  id: string;
  actorId: string | null;
  gx: number;
  gy: number;
  label: string;
  icon: string;
  color: string;
  age: number; // seconds elapsed
  duration: number;
}

export interface MoveSegment {
  fromX: number;
  fromY: number;
  toX: number;
  toY: number;
  startedAt: number; // wall animation seconds
  duration: number;
}

export function smoothstep(t: number): number {
  const c = Math.max(0, Math.min(1, t));
  return c * c * (3 - 2 * c);
}

/** Find a sensible starting index so visitors immediately watch the most recent recorded day(s). */
export function findInitialReplayIndex(activity: ActivityEvent[], maxEvents = 140): number {
  if (activity.length === 0) return 0;
  return Math.max(0, activity.length - Math.min(activity.length, maxEvents));
}

/**
 * Reconstruct exact integer tile positions + latest real action badges at replayIndex.
 * Strictly replays real events — never fabricates unrecorded citizen movement.
 */
export function computeReplaySnapshot(
  citizens: CitizenSummary[],
  activity: ActivityEvent[],
  replayIndex: number,
): {
  positions: Map<string, { x: number; y: number }>;
  badges: Map<string, { meta: ActivityMeta; seq: number; ageEvents: number }>;
  activePhase: WorldPhase | null;
  currentEvent: ActivityEvent | null;
} {
  const positions = new Map<string, { x: number; y: number }>();
  for (const c of citizens) {
    positions.set(c.id, { x: c.x, y: c.y });
  }

  if (activity.length === 0) {
    return { positions, badges: new Map(), activePhase: null, currentEvent: null };
  }

  const endIdx = Math.max(0, Math.min(activity.length - 1, replayIndex));
  const currentEvent = activity[endIdx] ?? null;
  const activePhase = (currentEvent?.phase as WorldPhase | undefined) ?? null;

  // When scrubbed to the very end, show canonical final positions from snapshot
  const atCanonicalEnd = endIdx >= activity.length - 1;
  if (!atCanonicalEnd) {
    // Rewind positions for citizens that have recorded future moves so replay starts where they actually stood
    const firstSeenFrom = new Map<string, { x: number; y: number }>();
    for (let i = 0; i < activity.length; i++) {
      const ev = activity[i];
      if (!ev?.actor_id || ev.type !== 'CITIZEN_MOVED') continue;
      if (!firstSeenFrom.has(ev.actor_id)) {
        const fx = Number(ev.data?.from_x);
        const fy = Number(ev.data?.from_y);
        if (Number.isFinite(fx) && Number.isFinite(fy)) {
          firstSeenFrom.set(ev.actor_id, { x: fx, y: fy });
        }
      }
    }
    for (const [cid, startPos] of firstSeenFrom.entries()) {
      positions.set(cid, { x: startPos.x, y: startPos.y });
    }
    for (let i = 0; i <= endIdx; i++) {
      const ev = activity[i];
      if (!ev?.actor_id || ev.type !== 'CITIZEN_MOVED') continue;
      const toX = ev.tile ? ev.tile[0] : Number(ev.data?.to_x);
      const toY = ev.tile ? ev.tile[1] : Number(ev.data?.to_y);
      if (Number.isFinite(toX) && Number.isFinite(toY)) {
        positions.set(ev.actor_id, { x: toX, y: toY });
      }
    }
  }

  // Keep the freshest meaningful action badge per citizen within the last 48 events
  const badges = new Map<string, { meta: ActivityMeta; seq: number; ageEvents: number }>();
  const badgeWindow = 48;
  const startIdx = Math.max(0, endIdx - badgeWindow);
  for (let i = startIdx; i <= endIdx; i++) {
    const ev = activity[i];
    if (!ev?.actor_id) continue;
    const meta = resolveActivityMeta(ev);
    if (!meta || meta.pose === 'walking') continue;
    badges.set(ev.actor_id, {
      meta,
      seq: ev.seq,
      ageEvents: endIdx - i,
    });
  }

  return { positions, badges, activePhase, currentEvent };
}

export interface PhaseLighting {
  tintColor: number;
  tintAlpha: number;
  shadowDx: number;
  shadowDy: number;
  shadowAlpha: number;
  windowGlowAlpha: number;
  lanternGlowAlpha: number;
  fireflies: boolean;
  label: string;
}

export function getPhaseLighting(phase: string | null | undefined, forceDaylight = false): PhaseLighting {
  if (forceDaylight) {
    return {
      tintColor: 0xffffff,
      tintAlpha: 0,
      shadowDx: 3,
      shadowDy: 4,
      shadowAlpha: 0.28,
      windowGlowAlpha: 0.12,
      lanternGlowAlpha: 0,
      fireflies: false,
      label: 'Daylight',
    };
  }
  switch ((phase || 'WORK').toUpperCase()) {
    case 'DAWN':
      return {
        tintColor: 0xffc694,
        tintAlpha: 0.14,
        shadowDx: -6,
        shadowDy: 5,
        shadowAlpha: 0.34,
        windowGlowAlpha: 0.65,
        lanternGlowAlpha: 0.32,
        fireflies: false,
        label: 'Dawn',
      };
    case 'SOCIAL':
      return {
        tintColor: 0xffa65e,
        tintAlpha: 0.17,
        shadowDx: 7,
        shadowDy: 5,
        shadowAlpha: 0.35,
        windowGlowAlpha: 0.72,
        lanternGlowAlpha: 0.38,
        fireflies: true,
        label: 'Golden Hour',
      };
    case 'NIGHT':
      return {
        tintColor: 0x1e2c52,
        tintAlpha: 0.34,
        shadowDx: 2,
        shadowDy: 3,
        shadowAlpha: 0.22,
        windowGlowAlpha: 1.0,
        lanternGlowAlpha: 0.65,
        fireflies: true,
        label: 'Night',
      };
    case 'WORK':
    default:
      return {
        tintColor: 0xfff8e6,
        tintAlpha: 0.03,
        shadowDx: 3,
        shadowDy: 4,
        shadowAlpha: 0.29,
        windowGlowAlpha: 0.14,
        lanternGlowAlpha: 0,
        fireflies: false,
        label: 'Day',
      };
  }
}

export function formatActivityLine(ev: ActivityEvent | null, citizenNames: Map<string, string>): string {
  if (!ev) return 'Awaiting recorded activity';
  const meta = resolveActivityMeta(ev);
  const name = (ev.actor_id && citizenNames.get(ev.actor_id)) || ev.actor_id || 'World';
  const shortName = name.split(' ')[0] || name;
  if (ev.type === 'CITIZEN_MOVED') {
    const tx = ev.tile ? ev.tile[0] : ev.data?.to_x;
    const ty = ev.tile ? ev.tile[1] : ev.data?.to_y;
    return `D${ev.day} · ${ev.phase} · ${shortName} walked to (${tx}, ${ty})`;
  }
  if (meta) {
    return `D${ev.day} · ${ev.phase} · ${meta.icon} ${shortName} — ${meta.label}`;
  }
  return `D${ev.day} · ${ev.phase} · ${shortName}`;
}
