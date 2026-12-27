import { describe, expect, it } from 'vitest';
import type { ActivityEvent, CitizenSummary } from '../../src/types/genesis';
import {
  computeReplaySnapshot,
  findInitialReplayIndex,
  formatActivityLine,
  getPhaseLighting,
  resolveActivityMeta,
} from '../../src/world/activityReplay';

const sampleCitizen: CitizenSummary = {
  id: 'c_1',
  name: 'Mara Stone',
  age_years: 24,
  birth_day: 0,
  death_day: null,
  death_cause: null,
  appearance_seed: 7,
  reproductive_category: 'A',
  x: 12,
  y: 10,
  settlement_id: 's_1',
  household_id: 'h_1',
  job: 'farmer',
  hobby: 'weaving',
  status: 'alive',
  health_milli: 900,
  life_satisfaction_milli: 820,
  last_decision_mode: 'utility',
  last_decision_day: 5,
};

const sampleActivity: ActivityEvent[] = [
  {
    seq: 1,
    id: 'e_1',
    day: 5,
    phase: 'DAWN',
    type: 'CITIZEN_MOVED',
    actor_id: 'c_1',
    tile: [11, 10],
    data: { from_x: 10, from_y: 10, to_x: 11, to_y: 10 },
  },
  {
    seq: 2,
    id: 'e_2',
    day: 5,
    phase: 'WORK',
    type: 'ACTION_SUCCEEDED',
    actor_id: 'c_1',
    tile: null,
    data: { action_type: 'HARVEST' },
  },
  {
    seq: 3,
    id: 'e_3',
    day: 5,
    phase: 'NIGHT',
    type: 'CITIZEN_MOVED',
    actor_id: 'c_1',
    tile: [12, 10],
    data: { from_x: 11, from_y: 10, to_x: 12, to_y: 10 },
  },
];

describe('activityReplay helpers', () => {
  it('resolves ACTION_SUCCEEDED action_type and enriched milestone events', () => {
    expect(resolveActivityMeta(sampleActivity[1])?.pose).toBe('farming');
    expect(resolveActivityMeta(sampleActivity[1])?.label).toBe('Harvest');
    expect(
      resolveActivityMeta({
        seq: 9,
        id: 'e_9',
        day: 5,
        phase: 'WORK',
        type: 'TECH_UNLOCKED',
        actor_id: 'c_1',
        tile: [10, 10],
        data: {},
      })?.label,
    ).toBe('Tech!');
  });

  it('reconstructs real positions and badges without teleporting at intermediate replay frames', () => {
    const mid = computeReplaySnapshot([sampleCitizen], sampleActivity, 1);
    expect(mid.positions.get('c_1')).toEqual({ x: 11, y: 10 });
    expect(mid.badges.get('c_1')?.meta.label).toBe('Harvest');
    expect(mid.activePhase).toBe('WORK');

    const end = computeReplaySnapshot([sampleCitizen], sampleActivity, 2);
    expect(end.positions.get('c_1')).toEqual({ x: 12, y: 10 });
    expect(end.activePhase).toBe('NIGHT');
  });

  it('computes distinct phase lighting and daylight override', () => {
    const night = getPhaseLighting('NIGHT', false);
    const day = getPhaseLighting('NIGHT', true);
    expect(night.windowGlowAlpha).toBeGreaterThan(0.8);
    expect(night.fireflies).toBe(true);
    expect(day.tintAlpha).toBe(0);
    expect(day.fireflies).toBe(false);
  });

  it('picks a recent replay starting index and formats ticker lines cleanly', () => {
    expect(findInitialReplayIndex(sampleActivity, 2)).toBe(1);
    const names = new Map([['c_1', 'Mara Stone']]);
    expect(formatActivityLine(sampleActivity[1], names)).toContain('Mara');
    expect(formatActivityLine(sampleActivity[1], names)).toContain('Harvest');
  });
});
