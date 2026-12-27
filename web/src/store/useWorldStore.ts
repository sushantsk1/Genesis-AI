import { create } from 'zustand';
import {
  isManifestStale,
  loadManifest,
  loadSnapshotBundle,
  SnapshotLoadError,
} from '../api/snapshot';
import { findInitialReplayIndex } from '../world/activityReplay';
import type {
  ActivityEvent,
  CitizenSummary,
  CommandsData,
  EconomyData,
  InstitutionsData,
  Manifest,
  PublicEvent,
  TechnologyData,
  TileChunkItem,
  WorldSnapshot,
} from '../types/genesis';

export interface LastSeenCursor {
  world_id: string;
  day: number;
  event_seq: number;
  snapshot_id: string;
}

export interface RecapSummary {
  hasNewUpdates: boolean;
  newWorldNotice: boolean;
  daysElapsed: number;
  births: number;
  deaths: number;
  builds: number;
  techs: number;
  topEvents: PublicEvent[];
}

const LAST_SEEN_KEY = 'genesis_last_seen_v2';
const FOLLOWED_KEY = 'genesis_followed_v2';

function readFollowed(): string[] {
  try {
    const raw = localStorage.getItem(FOLLOWED_KEY);
    return raw ? (JSON.parse(raw) as string[]) : [];
  } catch {
    return [];
  }
}

function readLastSeen(): LastSeenCursor | null {
  try {
    const raw = localStorage.getItem(LAST_SEEN_KEY);
    return raw ? (JSON.parse(raw) as LastSeenCursor) : null;
  } catch {
    return null;
  }
}

function computeRecap(manifest: Manifest, events: PublicEvent[], prev: LastSeenCursor | null): RecapSummary {
  if (!prev) {
    return {
      hasNewUpdates: events.length > 0,
      newWorldNotice: false,
      daysElapsed: manifest.day,
      births: events.filter((e) => e.type === 'BIRTH_COMPLETED').length,
      deaths: events.filter((e) => e.type === 'CITIZEN_DIED').length,
      builds: events.filter((e) => e.type === 'STRUCTURE_CREATED').length,
      techs: events.filter((e) => e.type === 'TECH_UNLOCKED').length,
      topEvents: events.slice(0, 3),
    };
  }
  if (prev.world_id !== manifest.world_id) {
    return {
      hasNewUpdates: true,
      newWorldNotice: true,
      daysElapsed: manifest.day,
      births: events.filter((e) => e.type === 'BIRTH_COMPLETED').length,
      deaths: events.filter((e) => e.type === 'CITIZEN_DIED').length,
      builds: events.filter((e) => e.type === 'STRUCTURE_CREATED').length,
      techs: events.filter((e) => e.type === 'TECH_UNLOCKED').length,
      topEvents: events.slice(0, 3),
    };
  }
  const newer = events.filter((e) => e.seq > prev.event_seq);
  return {
    hasNewUpdates: manifest.latest_event_seq > prev.event_seq,
    newWorldNotice: false,
    daysElapsed: Math.max(0, manifest.day - prev.day),
    births: newer.filter((e) => e.type === 'BIRTH_COMPLETED').length,
    deaths: newer.filter((e) => e.type === 'CITIZEN_DIED').length,
    builds: newer.filter((e) => e.type === 'STRUCTURE_CREATED').length,
    techs: newer.filter((e) => e.type === 'TECH_UNLOCKED').length,
    topEvents: newer.slice(0, 3),
  };
}

interface WorldStoreState {
  loading: boolean;
  error: { message: string; kind: string } | null;
  stale: boolean;
  manifest: Manifest | null;
  world: WorldSnapshot | null;
  tiles: TileChunkItem[];
  citizens: CitizenSummary[];
  recentEvents: PublicEvent[];
  topEvents: PublicEvent[];
  activity: ActivityEvent[];
  economy: EconomyData | null;
  institutions: InstitutionsData | null;
  technology: TechnologyData | null;
  commands: CommandsData | null;

  selectedCitizenId: string | null;
  selectedStructureId: string | null;
  selectedTile: { x: number; y: number } | null;
  selectedEventId: string | null;
  followCitizenId: string | null;
  forceDaylight: boolean;
  mapOverlay: 'terrain' | 'fertility' | 'ownership';
  replayPlaying: boolean;
  replaySpeed: 0.5 | 1 | 2 | 4;
  replayIndex: number;
  followedIds: string[];
  recap: RecapSummary | null;

  fetchSnapshot: () => Promise<void>;
  selectCitizen: (id: string | null) => void;
  selectStructure: (id: string | null) => void;
  selectTile: (pos: { x: number; y: number } | null) => void;
  selectEvent: (id: string | null) => void;
  setFollowCitizenId: (id: string | null) => void;
  setForceDaylight: (force: boolean) => void;
  setMapOverlay: (overlay: 'terrain' | 'fertility' | 'ownership') => void;
  setReplayPlaying: (playing: boolean) => void;
  setReplaySpeed: (speed: 0.5 | 1 | 2 | 4) => void;
  setReplayIndex: (idx: number) => void;
  toggleFollow: (id: string) => void;
}

export const useWorldStore = create<WorldStoreState>((set, get) => ({
  loading: true,
  error: null,
  stale: false,
  manifest: null,
  world: null,
  tiles: [],
  citizens: [],
  recentEvents: [],
  topEvents: [],
  activity: [],
  economy: null,
  institutions: null,
  technology: null,
  commands: null,

  selectedCitizenId: null,
  selectedStructureId: null,
  selectedTile: null,
  selectedEventId: null,
  followCitizenId: null,
  forceDaylight: false,
  mapOverlay: 'terrain',
  replayPlaying: false,
  replaySpeed: 1,
  replayIndex: 0,
  followedIds: readFollowed(),
  recap: null,

  fetchSnapshot: async () => {
    try {
      const manifest = await loadManifest();
      const stale = isManifestStale(manifest);
      const currentSnap = get().manifest?.snapshot_id;
      if (currentSnap === manifest.snapshot_id && get().world !== null) {
        set({ manifest, stale, loading: false, error: null });
        return;
      }

      const bundle = await loadSnapshotBundle(manifest.snapshot_id, manifest.available_chunks.terrain);
      const prevCursor = readLastSeen();
      const recap = computeRecap(manifest, bundle.recentEvents, prevCursor);

      try {
        localStorage.setItem(
          LAST_SEEN_KEY,
          JSON.stringify({
            world_id: manifest.world_id,
            day: manifest.day,
            event_seq: manifest.latest_event_seq,
            snapshot_id: manifest.snapshot_id,
          } satisfies LastSeenCursor),
        );
      } catch {
        // ignore storage quota errors
      }

      const prefersReducedMotion =
        typeof window !== 'undefined' &&
        (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false);
      const shouldAutoPlay = !prefersReducedMotion && bundle.activity.length > 1;
      const startReplayIdx = shouldAutoPlay
        ? findInitialReplayIndex(bundle.activity, 140)
        : Math.max(0, bundle.activity.length - 1);

      set({
        loading: false,
        error: null,
        stale,
        manifest,
        world: bundle.world,
        tiles: bundle.tiles,
        citizens: bundle.citizens,
        recentEvents: bundle.recentEvents,
        topEvents: bundle.topEvents,
        activity: bundle.activity,
        economy: bundle.economy,
        institutions: bundle.institutions,
        technology: bundle.technology,
        commands: bundle.commands,
        replayPlaying: shouldAutoPlay,
        replayIndex: startReplayIdx,
        recap,
      });
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to load Genesis world snapshot';
      const kind = err instanceof SnapshotLoadError ? err.kind : 'network';
      set({ loading: false, error: { message: msg, kind } });
    }
  },

  selectCitizen: (id) => set((s) => ({ selectedCitizenId: id, selectedStructureId: id ? null : s.selectedStructureId, followCitizenId: id ? s.followCitizenId : null })),
  selectStructure: (id) => set((s) => ({ selectedStructureId: id, selectedCitizenId: id ? null : s.selectedCitizenId, followCitizenId: id ? null : s.followCitizenId })),
  selectTile: (pos) => set({ selectedTile: pos }),
  selectEvent: (id) => set({ selectedEventId: id }),
  setFollowCitizenId: (followCitizenId) => set({ followCitizenId }),
  setForceDaylight: (forceDaylight) => set({ forceDaylight }),
  setMapOverlay: (mapOverlay) => set({ mapOverlay }),
  setReplayPlaying: (replayPlaying) => set({ replayPlaying }),
  setReplaySpeed: (replaySpeed) => set({ replaySpeed }),
  setReplayIndex: (replayIndex) => set({ replayIndex }),
  toggleFollow: (id) => {
    const cur = get().followedIds;
    const next = cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id];
    try {
      localStorage.setItem(FOLLOWED_KEY, JSON.stringify(next));
    } catch {
      // ignore
    }
    set({ followedIds: next });
  },
}));
