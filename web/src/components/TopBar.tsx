import React from 'react';
import type { Manifest } from '../types/genesis';

interface TopBarProps {
  manifest: Manifest | null;
  stale: boolean;
}

export const TopBar: React.FC<TopBarProps> = ({ manifest, stale }) => {
  if (!manifest) {
    return (
      <header className="top-bar">
        <span>Genesis AI Observer</span>
        <span className="badge badge-paused">No snapshot</span>
      </header>
    );
  }

  const effectiveStatus = stale ? 'stale' : manifest.status;
  const badgeCls =
    effectiveStatus === 'running'
      ? 'badge-running'
      : effectiveStatus === 'extinct' || effectiveStatus === 'degraded'
        ? 'badge-extinct'
        : 'badge-paused';

  return (
    <header className="top-bar">
      <div className="top-stats">
        <strong>
          Year {manifest.year}, {manifest.season} day {manifest.day_of_season} (Day {manifest.day})
        </strong>
        <span>Phase: {manifest.phase}</span>
        <span>Pop: {manifest.metrics.population}</span>
        {manifest.metrics.food_reserve_days != null && (
          <span>Food Reserve: {manifest.metrics.food_reserve_days}d</span>
        )}
        <span className={`badge ${badgeCls}`}>{effectiveStatus}</span>
        <span className="badge badge-ai">
          AI: {manifest.ai_mode === 'offline' ? 'Offline Utility' : `Hybrid (${manifest.ai_profile})`}
        </span>
      </div>
      <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
        <span>Last commit: {manifest.last_success_utc}</span>
        {manifest.next_nominal_slot_utc && (
          <span style={{ marginLeft: 10 }}>Next slot: {manifest.next_nominal_slot_utc}</span>
        )}
      </div>
    </header>
  );
};
