import React, { useEffect, useState } from 'react';
import { loadCitizenDetail } from '../api/snapshot';
import { CitizenPortrait } from '../components/CitizenPortrait';
import { StatBar } from '../components/StatBar';
import { useWorldStore } from '../store/useWorldStore';
import type { CitizenDetail } from '../types/genesis';

function toneForNeedKey(key: string): 'health' | 'energy' | 'mood' | 'hunger' | 'neutral' {
  if (key.includes('health') || key.includes('safety')) return 'health';
  if (key.includes('energy') || key.includes('rest')) return 'energy';
  if (key.includes('hunger') || key.includes('thirst')) return 'hunger';
  if (key.includes('social') || key.includes('comfort') || key.includes('esteem')) return 'mood';
  return 'neutral';
}

export const CitizenDetailRoute: React.FC<{ citizenId: string }> = ({ citizenId }) => {
  const { manifest, followedIds, toggleFollow, citizens } = useWorldStore();
  const [detail, setDetail] = useState<CitizenDetail | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    if (!manifest) return;
    setDetail(null);
    setErr(null);
    loadCitizenDetail(manifest.snapshot_id, citizenId)
      .then(setDetail)
      .catch((e) => setErr(e instanceof Error ? e.message : 'Failed loading citizen profile'));
  }, [manifest, citizenId]);

  if (err) return <div className="banner banner-danger">{err}</div>;
  if (!detail) return <div className="card">Loading citizen profile...</div>;

  const p = detail.profile;
  const nameMap = Object.fromEntries(citizens.map((c) => [c.id, c.name]));

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
      {p.status === 'dead' && (
        <div className="banner banner-danger">
          Deceased Archive (Read-Only): Died on day {p.death_day} ({p.death_cause}).
        </div>
      )}

      <div className="card citizen-spotlight-card" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 16 }}>
        <div style={{ display: 'flex', gap: 14, alignItems: 'center' }}>
          <CitizenPortrait
            seed={p.appearance_seed}
            name={p.name}
            job={p.job}
            ageYears={p.age_years}
            category={p.reproductive_category}
            size={80}
          />
          <div>
            <h2 style={{ margin: 0 }}>{p.name}</h2>
            <p style={{ margin: '4px 0', color: 'var(--text-secondary)' }}>
              ID {p.id} · Age {p.age_years} · Category {p.reproductive_category} · Role: {p.job || 'None'} · Hobby: {p.hobby}
            </p>
            <p style={{ margin: 0, fontSize: 12 }}>
              Last decision mode: <code>{p.last_decision_mode}</code> on day {p.last_decision_day}
            </p>
          </div>
        </div>
        <div style={{ display: 'flex', gap: 8 }}>
          <button type="button" className="btn-secondary" onClick={() => toggleFollow(p.id)}>
            {followedIds.includes(p.id) ? 'Following' : 'Follow Citizen'}
          </button>
          {p.status !== 'dead' && (
            <a className="btn" href={`#/creator?target=${p.id}&type=MESSAGE_CITIZEN`}>
              Message as Mysterious Entity
            </a>
          )}
        </div>
      </div>

      <div className="grid-3">
        <div className="card">
          <h3 style={{ marginTop: 0 }}>Needs & Health</h3>
          <div style={{ display: 'grid', gap: 7 }}>
            {Object.entries(detail.needs).map(([k, v]) => (
              <StatBar
                key={k}
                label={k.replace('_milli', '')}
                valuePct={v / 10}
                tone={toneForNeedKey(k)}
              />
            ))}
          </div>
        </div>

        <div className="card">
          <h3 style={{ marginTop: 0 }}>Personality & Emotions</h3>
          {Object.entries(detail.personality).slice(0, 6).map(([k, v]) => (
            <div key={k} style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12 }}>
              <span>{k}</span>
              <span>{(v / 1000).toFixed(2)}</span>
            </div>
          ))}
        </div>

        <div className="card">
          <h3 style={{ marginTop: 0 }}>Inventory & Skills</h3>
          <p style={{ fontSize: 12, margin: '0 0 6px' }}>
            <strong>Inventory:</strong>{' '}
            {Object.keys(detail.inventory).length === 0
              ? 'Empty'
              : Object.entries(detail.inventory).map(([k, v]) => `${k}: ${k === 'gold' ? `${(v / 100).toFixed(2)}g` : v}`).join(', ')}
          </p>
          <div style={{ fontSize: 12 }}>
            {detail.skills.slice(0, 6).map((s) => (
              <div key={s.skill_id} style={{ display: 'flex', justifyContent: 'space-between' }}>
                <span>{s.skill_id}</span>
                <span>Lv {s.level} ({s.xp}xp)</span>
              </div>
            ))}
          </div>
        </div>
      </div>

      <div className="grid-2">
        <div className="card">
          <h3 style={{ marginTop: 0 }}>Beliefs vs Observed Sources (Fictional)</h3>
          {detail.beliefs.length === 0 ? (
            <p style={{ color: 'var(--text-secondary)' }}>No recorded beliefs yet.</p>
          ) : (
            <ul style={{ margin: 0, paddingLeft: 18 }}>
              {detail.beliefs.map((b) => (
                <li key={b.claim_id}>
                  {b.proposition} — confidence {Math.round(b.confidence_milli / 10)}% (day {b.last_updated_day})
                </li>
              ))}
            </ul>
          )}
          <h4>Memories</h4>
          <ul style={{ margin: 0, paddingLeft: 18, fontSize: 12 }}>
            {detail.memories.map((m) => (
              <li key={m.id}>D{m.day} [{m.kind}]: {m.summary}</li>
            ))}
          </ul>
        </div>

        <div className="card">
          <h3 style={{ marginTop: 0 }}>Family & Relationships</h3>
          <p style={{ fontSize: 12 }}>
            <strong>Parents:</strong>{' '}
            {detail.family.parents.length === 0
              ? 'Founder (no prior parents)'
              : detail.family.parents.map((pid) => <a key={pid} href={`#/citizens/${pid}`}>{nameMap[pid] || pid} </a>)}
          </p>
          <p style={{ fontSize: 12 }}>
            <strong>Children:</strong>{' '}
            {detail.family.children.length === 0
              ? 'None'
              : detail.family.children.map((cid) => <a key={cid} href={`#/citizens/${cid}`}>{nameMap[cid] || cid} </a>)}
          </p>
          <table className="table">
            <thead>
              <tr><th>Citizen</th><th>Trust</th><th>Affection</th><th>Status</th></tr>
            </thead>
            <tbody>
              {detail.relationships.slice(0, 8).map((r) => (
                <tr key={r.target_id}>
                  <td><a href={`#/citizens/${r.target_id}`}>{nameMap[r.target_id] || r.target_id}</a></td>
                  <td>{Math.round(r.trust / 100)}%</td>
                  <td>{Math.round(r.affection / 100)}%</td>
                  <td>{r.is_partner ? 'Partner' : r.is_friend ? 'Friend' : 'Acquaintance'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="card">
        <h3 style={{ marginTop: 0 }}>Personal Chronicle</h3>
        <ul style={{ margin: 0, paddingLeft: 18 }}>
          {detail.chronicle.map((ev) => (
            <li key={ev.id}>
              <a href={`#/history?event=${ev.id}`}>Day {ev.day} ({ev.phase}): {ev.headline}</a>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
};
