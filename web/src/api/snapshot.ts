import type {
  ActivityEvent,
  CitizenDetail,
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

export class SnapshotLoadError extends Error {
  constructor(
    message: string,
    public readonly kind: 'not_initialized' | 'network' | 'schema' | 'missing_chunk',
  ) {
    super(message);
  }
}

async function fetchJson<T>(url: string, noStore = false): Promise<T> {
  const resp = await fetch(url, noStore ? { cache: 'no-store' } : undefined);
  if (!resp.ok) {
    if (resp.status === 404) {
      throw new SnapshotLoadError(`Missing data file: ${url}`, 'missing_chunk');
    }
    throw new SnapshotLoadError(`HTTP ${resp.status} loading ${url}`, 'network');
  }
  return (await resp.json()) as T;
}

export async function loadManifest(): Promise<Manifest> {
  let raw: Manifest;
  try {
    raw = await fetchJson<Manifest>('./data/manifest.json', true);
  } catch (err) {
    if (err instanceof SnapshotLoadError && err.kind === 'missing_chunk') {
      throw new SnapshotLoadError('World has not been initialized yet.', 'not_initialized');
    }
    throw err;
  }
  if (!raw || !raw.snapshot_id || !raw.world_id || typeof raw.day !== 'number') {
    throw new SnapshotLoadError('Invalid manifest schema', 'schema');
  }
  return raw;
}

export async function loadSnapshotBundle(snapshotId: string, terrainChunks: string[]) {
  const base = `./data/snapshots/${snapshotId}`;
  const loadWithRetry = async <T>(rel: string): Promise<T> => {
    try {
      return await fetchJson<T>(`${base}/${rel}`);
    } catch (err) {
      if (err instanceof SnapshotLoadError && err.kind === 'missing_chunk') {
        const latest = await loadManifest();
        return await fetchJson<T>(`./data/snapshots/${latest.snapshot_id}/${rel}`);
      }
      throw err;
    }
  };

  const [world, citizens, eventsData, activity, economy, institutions, technology, commands] =
    await Promise.all([
      loadWithRetry<WorldSnapshot>('world.json'),
      loadWithRetry<CitizenSummary[]>('citizens/index.json'),
      loadWithRetry<{ events: PublicEvent[]; top_events: PublicEvent[] }>('events/recent.json'),
      loadWithRetry<ActivityEvent[]>('activity.json'),
      loadWithRetry<EconomyData>('economy.json'),
      loadWithRetry<InstitutionsData>('institutions.json'),
      loadWithRetry<TechnologyData>('technology.json'),
      loadWithRetry<CommandsData>('commands.json'),
    ]);

  const chunkLists = await Promise.all(
    terrainChunks.map((rel) => loadWithRetry<TileChunkItem[]>(rel)),
  );
  const tiles = chunkLists.flat();

  return {
    world,
    tiles,
    citizens,
    recentEvents: eventsData.events,
    topEvents: eventsData.top_events,
    activity,
    economy,
    institutions,
    technology,
    commands,
  };
}

export async function loadCitizenDetail(snapshotId: string, citizenId: string): Promise<CitizenDetail> {
  return fetchJson<CitizenDetail>(`./data/snapshots/${snapshotId}/citizens/${citizenId}.json`);
}

export async function loadHistoryPage(snapshotId: string, relPath: string): Promise<{ year: number; page: number; events: PublicEvent[] }> {
  return fetchJson<{ year: number; page: number; events: PublicEvent[] }>(`./data/snapshots/${snapshotId}/${relPath}`);
}

export function isManifestStale(manifest: Manifest, nowMs: number = Date.now()): boolean {
  if (!manifest.schedule_enabled || manifest.status === 'paused' || manifest.status === 'extinct') {
    return false;
  }
  const lastMs = Date.parse(manifest.last_success_utc);
  if (Number.isNaN(lastMs)) return false;
  return nowMs - lastMs > 2 * 3600 * 1000;
}
