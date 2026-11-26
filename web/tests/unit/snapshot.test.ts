import { describe, expect, it } from 'vitest';
import { isManifestStale } from '../../src/api/snapshot';
import type { Manifest } from '../../src/types/genesis';

const baseManifest: Manifest = {
  world_id: 'world_001',
  schema_version: 1,
  rules_version: '2.0.0',
  snapshot_id: 'abcdef1234567890',
  day: 7,
  year: 1,
  season: 'spring',
  day_of_season: 8,
  phase: 'DAWN',
  status: 'running',
  last_success_utc: '2026-11-26T12:00:00Z',
  last_slot: 100,
  next_nominal_slot_utc: null,
  schedule_enabled: false,
  state_revision: 'local',
  latest_event_seq: 500,
  ai_mode: 'offline',
  ai_profile: 'pilot',
  primary_model: 'nvidia/nemotron-3.5-lightning-30b-a3b',
  metrics: { day: 7, population: 20 },
  available_chunks: { terrain: [], history: [] },
  health: {
    consecutive_failures: 0,
    frozen: false,
    last_success_utc: null,
    last_error: null,
    storage_status: 'ok',
    checkout_bytes: 1024,
  },
};

describe('manifest staleness rules', () => {
  it('is not stale when schedule_enabled is false', () => {
    const oldMs = Date.parse('2026-11-26T18:00:00Z');
    expect(isManifestStale(baseManifest, oldMs)).toBe(false);
  });

  it('becomes stale after >2 hours when scheduled', () => {
    const sched = { ...baseManifest, schedule_enabled: true };
    const tWithin = Date.parse('2026-11-26T13:30:00Z');
    const tStale = Date.parse('2026-11-26T14:30:00Z');
    expect(isManifestStale(sched, tWithin)).toBe(false);
    expect(isManifestStale(sched, tStale)).toBe(true);
  });

  it('paused or extinct worlds are not marked stale', () => {
    const paused = { ...baseManifest, schedule_enabled: true, status: 'paused' as const };
    const extinct = { ...baseManifest, schedule_enabled: true, status: 'extinct' as const };
    const tFuture = Date.parse('2026-11-30T00:00:00Z');
    expect(isManifestStale(paused, tFuture)).toBe(false);
    expect(isManifestStale(extinct, tFuture)).toBe(false);
  });
});
