import React, { useEffect, useMemo } from 'react';
import { CitizenPortrait } from '../components/CitizenPortrait';
import { StatBar } from '../components/StatBar';
import { useWorldStore } from '../store/useWorldStore';
import { findInitialReplayIndex } from '../world/activityReplay';
import { WorldCanvas } from '../world/WorldCanvas';

const TELEMETRY_EVENT_TYPES = new Set([
  'DAILY_METRICS_RECORDED',
  'WORLD_CLOCK_UPDATED',
  'LEDGER_BATCH_TRANSFER',
  'INTENT_PROPOSED',
  'PLAN_CREATED',
  'PLAN_STATUS_CHANGED',
  'GOAL_CREATED',
  'GOAL_REASSESSMENT_BATCH',
  'ACCOUNT_CREATED',
  'CITIZEN_NEEDS_BATCH_UPDATED',
  'CITIZEN_EMOTION_BATCH_UPDATED',
  'ROUTINE_ACTIONS_BATCH',
  'STRUCTURE_CONDITION_BATCH_UPDATED',
  'CROP_PROGRESSED_BATCH',
  'CITIZEN_SLEEP_BATCH',
  'SPOILAGE_CARRY_BATCH_UPDATED',
  'RELATIONSHIP_BATCH_UPDATED',
  'TILE_ENVIRONMENT_BATCH_UPDATED',
  'ACTION_PREFERENCE_BATCH_UPDATED',
  'CITIZEN_RATION_BATCH',
  'SKILL_XP_GAINED',
  'MEMORY_ADDED',
]);

const SPEED_OPTIONS: Array<0.5 | 1 | 2 | 4> = [0.5, 1, 2, 4];

export const WorldRoute: React.FC = () => {
  const {
    world,
    manifest,
    tiles,
    citizens,
    topEvents,
    recentEvents,
    activity,
    selectedCitizenId,
    selectedStructureId,
    selectedTile,
    followCitizenId,
    forceDaylight,
    mapOverlay,
    replayPlaying,
    replaySpeed,
    replayIndex,
    recap,
    selectCitizen,
    selectStructure,
    selectTile,
    setFollowCitizenId,
    setForceDaylight,
    setMapOverlay,
    setReplayPlaying,
    setReplaySpeed,
    setReplayIndex,
  } = useWorldStore();

  useEffect(() => {
    const handler = (e: Event) => {
      const ce = e as CustomEvent<'terrain' | 'fertility' | 'ownership'>;
      setMapOverlay(ce.detail);
    };
    window.addEventListener('genesis:overlay', handler);
    return () => window.removeEventListener('genesis:overlay', handler);
  }, [setMapOverlay]);

  // Smooth looping replay of REAL recorded events
  useEffect(() => {
    if (!replayPlaying || activity.length <= 1) return;
    const intervalMs = Math.max(90, Math.round(420 / replaySpeed));
    const timer = window.setInterval(() => {
      const cur = useWorldStore.getState().replayIndex;
      if (cur >= activity.length - 1) {
        // Loop smoothly back to the start of the recent living window
        setReplayIndex(findInitialReplayIndex(activity, 140));
      } else {
        setReplayIndex(cur + 1);
      }
    }, intervalMs);
    return () => window.clearInterval(timer);
  }, [replayPlaying, replaySpeed, activity, setReplayIndex]);

  const selectedCitizen = useMemo(
    () => citizens.find((c) => c.id === selectedCitizenId) || null,
    [citizens, selectedCitizenId],
  );

  const selectedStructure = useMemo(
    () => world?.structures.find((s) => s.id === selectedStructureId) || null,
    [world, selectedStructureId],
  );

  const nearbyCitizens = useMemo(() => {
    if (!selectedStructure) return [];
    return citizens
      .filter(
        (c) =>
          c.status !== 'dead' &&
          Math.abs(c.x - selectedStructure.x) + Math.abs(c.y - selectedStructure.y) <= 4,
      )
      .slice(0, 6);
  }, [citizens, selectedStructure]);

  if (!world || !manifest) return null;

  const tileInfo = selectedTile
    ? tiles.find((t) => t.x === selectedTile.x && t.y === selectedTile.y)
    : null;
  const tileStructures = selectedTile
    ? world.structures.filter((s) => s.x === selectedTile.x && s.y === selectedTile.y)
    : [];

  const storyTopEvents = (() => {
    const filtered = topEvents.filter((ev) => !TELEMETRY_EVENT_TYPES.has(ev.type));
    return filtered.length > 0 ? filtered : topEvents;
  })();

  const storyRecentEvents = (() => {
    const filtered = recentEvents.filter((ev) => !TELEMETRY_EVENT_TYPES.has(ev.type));
    return filtered.length > 0 ? filtered : recentEvents;
  })();

  const focusEventOnMap = (ev: { actor_id: string | null; tile?: [number, number] | null }) => {
    if (ev.tile) {
      window.dispatchEvent(new CustomEvent('genesis:focus-tile', { detail: { x: ev.tile[0], y: ev.tile[1] } }));
      selectTile({ x: ev.tile[0], y: ev.tile[1] });
      return;
    }
    if (ev.actor_id) {
      const c = citizens.find((x) => x.id === ev.actor_id);
      if (c) {
        selectCitizen(c.id);
        window.dispatchEvent(new CustomEvent('genesis:focus-tile', { detail: { x: c.x, y: c.y } }));
      }
    }
  };

  return (
    <div className="world-layout">
      <WorldCanvas
        width={world.map_width}
        height={world.map_height}
        tiles={tiles}
        structures={world.structures}
        citizens={citizens}
        activity={activity}
        worldPhase={world.phase}
        weatherPattern={world.weather_pattern}
        replayIndex={replayIndex}
        replayPlaying={replayPlaying}
        overlay={mapOverlay}
        onOverlayChange={setMapOverlay}
        selectedCitizenId={selectedCitizenId}
        selectedStructureId={selectedStructureId}
        selectedTile={selectedTile}
        followCitizenId={followCitizenId}
        forceDaylight={forceDaylight}
        onToggleForceDaylight={() => setForceDaylight(!forceDaylight)}
        settlementName={world.settlements[0]?.name}
        onSelectCitizen={selectCitizen}
        onSelectStructure={selectStructure}
        onSelectTile={selectTile}
        onFollowCitizen={setFollowCitizenId}
      />

      <aside className="inspector-panel" aria-label="World inspector">
        {world.status === 'extinct' && (
          <div className="banner banner-danger">
            <strong>World Extinct:</strong> Zero living citizens remain. Natural processes continue;
            only an authorized <a href="#/creator">Creator command</a> can introduce new settlers.
          </div>
        )}

        {recap && (
          <div className="banner banner-info">
            {recap.newWorldNotice && <div><strong>New world started!</strong></div>}
            {recap.hasNewUpdates ? (
              <div>
                <strong>Since last visit (+{recap.daysElapsed}d):</strong> {recap.births} births,{' '}
                {recap.deaths} deaths, {recap.builds} builds, {recap.techs} techs.
              </div>
            ) : (
              <div>No new world update yet since your last visit.</div>
            )}
          </div>
        )}

        {selectedCitizen ? (
          <div className="card citizen-spotlight-card">
            <div className="citizen-spotlight-head">
              <CitizenPortrait
                seed={selectedCitizen.appearance_seed}
                name={selectedCitizen.name}
                job={selectedCitizen.job}
                ageYears={selectedCitizen.age_years}
                category={selectedCitizen.reproductive_category}
                size={64}
              />
              <div style={{ flex: 1, minWidth: 0 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 8 }}>
                  <div>
                    <h3 style={{ margin: 0 }}>{selectedCitizen.name}</h3>
                    <div className="citizen-submeta">
                      {selectedCitizen.status.toUpperCase()} · Age {selectedCitizen.age_years} ·{' '}
                      {selectedCitizen.job || 'Unassigned'} · ({selectedCitizen.x}, {selectedCitizen.y})
                    </div>
                  </div>
                  <button type="button" className="btn-secondary" onClick={() => selectCitizen(null)}>
                    Close
                  </button>
                </div>
              </div>
            </div>
            <div style={{ marginTop: 10, display: 'grid', gap: 6 }}>
              <StatBar
                label="Health"
                valuePct={selectedCitizen.health_milli / 10}
                tone="health"
                icon="♥"
              />
              <StatBar
                label="Satisfaction"
                valuePct={selectedCitizen.life_satisfaction_milli / 10}
                tone="mood"
                icon="★"
              />
            </div>
            <p style={{ margin: '8px 0 4px', fontSize: 12, color: 'var(--text-secondary)' }}>
              Last decision mode: <code>{selectedCitizen.last_decision_mode}</code> (day{' '}
              {selectedCitizen.last_decision_day})
            </p>
            <div style={{ display: 'flex', gap: 8, marginTop: 6 }}>
              <a className="btn" href={`#/citizens/${selectedCitizen.id}`} style={{ display: 'inline-block' }}>
                Inspect Full Life
              </a>
              <button
                type="button"
                className={`btn-secondary ${followCitizenId === selectedCitizen.id ? 'is-following' : ''}`}
                onClick={() =>
                  setFollowCitizenId(followCitizenId === selectedCitizen.id ? null : selectedCitizen.id)
                }
              >
                {followCitizenId === selectedCitizen.id ? 'Following' : 'Follow Camera'}
              </button>
            </div>
          </div>
        ) : selectedStructure ? (
          <div className="card citizen-spotlight-card">
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 8 }}>
              <div>
                <h3 style={{ margin: 0 }}>
                  {selectedStructure.kind.replace(/_/g, ' ').replace(/\b\w/g, (m) => m.toUpperCase())}
                </h3>
                <div className="citizen-submeta">
                  {selectedStructure.status.toUpperCase()} · Tile ({selectedStructure.x}, {selectedStructure.y})
                  {selectedStructure.capacity > 0 ? ` · Capacity ${selectedStructure.capacity}` : ''}
                </div>
              </div>
              <button type="button" className="btn-secondary" onClick={() => selectStructure(null)}>
                Close
              </button>
            </div>
            <div style={{ marginTop: 10 }}>
              <StatBar
                label="Condition"
                valuePct={selectedStructure.condition_bp / 100}
                tone={selectedStructure.condition_bp >= 7000 ? 'health' : 'hunger'}
                icon="🏛"
              />
            </div>
            {nearbyCitizens.length > 0 && (
              <div style={{ marginTop: 10 }}>
                <div style={{ fontSize: 11, fontWeight: 700, color: 'var(--text-secondary)', marginBottom: 4 }}>
                  NEARBY CITIZENS
                </div>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 5 }}>
                  {nearbyCitizens.map((c) => (
                    <button
                      key={c.id}
                      type="button"
                      className="btn-chip"
                      onClick={() => {
                        selectCitizen(c.id);
                        window.dispatchEvent(new CustomEvent('genesis:focus-tile', { detail: { x: c.x, y: c.y } }));
                      }}
                    >
                      {c.name.split(' ')[0]}
                    </button>
                  ))}
                </div>
              </div>
            )}
          </div>
        ) : (
          <div className="card">
            <h3 style={{ margin: '0 0 6px' }}>World Overview</h3>
            <p style={{ margin: '4px 0' }}>
              Weather: <strong>{world.weather_pattern}</strong> ({(world.temperature_c_tenths / 10).toFixed(1)}°C) ·
              Wildlife: {world.wildlife_stock}
            </p>
            <p style={{ margin: '4px 0', fontSize: 12, color: 'var(--text-secondary)' }}>
              Tip: Click a villager or building to inspect; double-click a villager to follow them.
            </p>
            {tileInfo && (
              <p style={{ margin: '4px 0', fontSize: 12, color: 'var(--text-secondary)' }}>
                Selected tile ({tileInfo.x},{tileInfo.y}): {tileInfo.biome}, fertility{' '}
                {Math.round(tileInfo.fertility_milli / 10)}%
                {tileStructures.length > 0 && ` · Structures: ${tileStructures.map((s) => s.kind).join(', ')}`}
              </p>
            )}
          </div>
        )}

        <div className="card gazette-card">
          <div className="gazette-masthead">
            {(world.settlements[0]?.name || 'World').toUpperCase()} GAZETTE · DAY {world.day}
          </div>
          <h3 style={{ margin: '0 0 8px' }}>Top Recorded Events</h3>
          {storyTopEvents.length === 0 ? (
            <p style={{ color: 'var(--text-secondary)', margin: 0 }}>No major events recorded yet.</p>
          ) : (
            <ul className="gazette-list">
              {storyTopEvents.slice(0, 3).map((ev) => (
                <li key={ev.id}>
                  <a
                    href={`#/history?event=${ev.id}`}
                    onClick={() => focusEventOnMap(ev)}
                  >
                    Day {ev.day}: {ev.headline}
                  </a>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="card gazette-card">
          <h3 style={{ margin: '0 0 8px' }}>Latest Chronicle</h3>
          <ul className="gazette-chronicle-list" style={{ fontSize: 12 }}>
            {storyRecentEvents.slice(0, 8).map((ev) => (
              <li key={ev.id}>
                <button
                  type="button"
                  className="chronicle-jump-btn"
                  onClick={() => focusEventOnMap(ev)}
                  title="Jump to event on map"
                >
                  <span className="day-tag">D{ev.day}</span> {ev.headline}
                </button>
              </li>
            ))}
          </ul>
        </div>
      </aside>

      <div className="playback-bar" aria-label="Activity replay controls">
        <span style={{ fontWeight: 600, whiteSpace: 'nowrap' }}>Recorded Activity Replay:</span>
        <button
          type="button"
          className="btn"
          onClick={() => {
            if (replayIndex >= activity.length - 1) setReplayIndex(findInitialReplayIndex(activity, 140));
            setReplayPlaying(!replayPlaying);
          }}
          disabled={activity.length === 0}
        >
          {replayPlaying ? 'Pause' : 'Play'}
        </button>
        <div className="speed-group" aria-label="Replay speed">
          {SPEED_OPTIONS.map((sp) => (
            <button
              key={sp}
              type="button"
              className={`speed-btn ${replaySpeed === sp ? 'is-active' : ''}`}
              onClick={() => setReplaySpeed(sp)}
            >
              {sp}x
            </button>
          ))}
        </div>
        <input
          type="range"
          aria-label="Replay activity scrubber"
          min={0}
          max={Math.max(0, activity.length - 1)}
          value={replayIndex}
          onChange={(e) => {
            setReplayPlaying(false);
            setReplayIndex(Number(e.target.value));
          }}
          style={{ flex: 1 }}
        />
        <button
          type="button"
          className="btn-secondary"
          onClick={() => {
            setReplayPlaying(false);
            setReplayIndex(Math.max(0, activity.length - 1));
          }}
          disabled={activity.length === 0}
        >
          Latest
        </button>
        <span style={{ fontSize: 12, color: 'var(--text-secondary)', whiteSpace: 'nowrap' }}>
          {activity[replayIndex]
            ? `Day ${activity[replayIndex].day} ${activity[replayIndex].phase} (${replayIndex + 1}/${activity.length})`
            : 'No retained activity'}
        </span>
      </div>
    </div>
  );
};
