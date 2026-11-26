import React from 'react';
import { useWorldStore } from '../store/useWorldStore';

export const AboutRoute: React.FC = () => {
  const { manifest } = useWorldStore();
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
      <div className="card">
        <h2 style={{ marginTop: 0 }}>About Genesis AI</h2>
        <p>
          Genesis AI is a persistent, deterministic, finite artificial society simulation. Twenty founders start in an
          early agricultural settlement with finite tools, food, water, seed, and shelters. Every state transition is
          governed by typed domain events, double-entry fixed-point accounting, and bounded individual perception.
        </p>
        <ul>
          <li><strong>Clock:</strong> 7 virtual days per hourly slot (365 days/year, 4 phases/day).</li>
          <li><strong>Cognition:</strong> Local trait-weighted BDI/utility policy with optional budgeted ChatNVIDIA (Lightning / Ultra) behind hard zero-cost caps.</li>
          <li><strong>Consciousness Disclaimer:</strong> Citizens are simulated cognitive systems; displayed explanations are fictional character state, never proof of subjective consciousness.</li>
          <li><strong>Asset Licenses:</strong> Original 16×16 pixel-art sprite atlas generated under the MIT License (<code>scripts/generate_assets/build_atlas.py</code>).</li>
        </ul>
      </div>
      {manifest && (
        <div className="card">
          <h3 style={{ marginTop: 0 }}>Operational Status & Limitations</h3>
          <p>Snapshot ID: <code>{manifest.snapshot_id}</code> · Rules v{manifest.rules_version}</p>
          <p>State Revision: <code>{manifest.state_revision}</code> · Storage: {manifest.health.storage_status} ({manifest.health.checkout_bytes} bytes)</p>
          <p>Scheduled Automation Enabled: <strong>{manifest.schedule_enabled ? 'Yes' : 'No (Manual / Local CLI mode per compliance gate)'}</strong></p>
        </div>
      )}
    </div>
  );
};
