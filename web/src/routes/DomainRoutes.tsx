import React from 'react';
import { useWorldStore } from '../store/useWorldStore';

export const SettlementsRoute: React.FC = () => {
  const { world } = useWorldStore();
  if (!world) return null;
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
      <h2 style={{ margin: 0 }}>Settlements ({world.settlements.length})</h2>
      {world.settlements.map((s) => (
        <div className="card" key={s.id}>
          <div style={{ display: 'flex', justifyContent: 'space-between' }}>
            <h3 style={{ margin: 0 }}>{s.name} ({s.id})</h3>
            <span className="badge badge-running">Era: {s.era}</span>
          </div>
          <p style={{ margin: '6px 0' }}>
            Center: ({s.center_x}, {s.center_y}) · Founded Day {s.founding_day} · Population: {s.population}
          </p>
          <p style={{ margin: '4px 0', fontSize: 12 }}>
            <strong>Public Treasury/Stocks:</strong>{' '}
            {Object.keys(s.stocks).length === 0
              ? 'None'
              : Object.entries(s.stocks).map(([k, v]) => `${k}: ${v}`).join(', ')}
          </p>
        </div>
      ))}
      <div className="card">
        <h3 style={{ marginTop: 0 }}>Structures ({world.structures.length})</h3>
        <table className="table">
          <thead>
            <tr><th>ID</th><th>Kind</th><th>Location</th><th>Condition</th><th>Status</th><th>Capacity</th></tr>
          </thead>
          <tbody>
            {world.structures.map((st) => (
              <tr key={st.id}>
                <td>{st.id}</td>
                <td>{st.kind}</td>
                <td>({st.x}, {st.y})</td>
                <td>{Math.round(st.condition_bp / 100)}%</td>
                <td>{st.status}</td>
                <td>{st.capacity}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
};

export const EconomyRoute: React.FC = () => {
  const { economy } = useWorldStore();
  if (!economy) return null;
  const latest = economy.metrics_history[economy.metrics_history.length - 1];

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
      <div className="grid-3">
        <div className="card">
          <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>Food Reserve Days</div>
          <strong style={{ fontSize: 22 }}>{latest?.food_reserve_days ?? 'N/A'}</strong>
        </div>
        <div className="card">
          <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>Total Gold Supply</div>
          <strong style={{ fontSize: 22 }}>{latest?.total_gold_cents != null ? `${(latest.total_gold_cents / 100).toFixed(2)}g` : 'N/A'}</strong>
        </div>
        <div className="card">
          <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>Citizen Gold Gini</div>
          <strong style={{ fontSize: 22 }}>{latest?.gini != null ? latest.gini.toFixed(3) : 'Null (empty/zero)'}</strong>
        </div>
      </div>

      <div className="grid-2">
        <div className="card">
          <h3 style={{ marginTop: 0 }}>Open Market Orders ({economy.open_orders.length})</h3>
          {economy.open_orders.length === 0 ? (
            <p style={{ color: 'var(--text-secondary)' }}>No open market orders in snapshot.</p>
          ) : (
            <table className="table">
              <thead><tr><th>Side</th><th>Resource</th><th>Qty</th><th>Limit (cents)</th></tr></thead>
              <tbody>
                {economy.open_orders.map((o) => (
                  <tr key={String(o.id)}>
                    <td>{String(o.side)}</td>
                    <td>{String(o.resource)}</td>
                    <td>{String(o.qty_remaining)}</td>
                    <td>{String(o.limit_price_cents)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>

        <div className="card">
          <h3 style={{ marginTop: 0 }}>Recent Market Trades ({economy.recent_trades.length})</h3>
          {economy.recent_trades.length === 0 ? (
            <p style={{ color: 'var(--text-secondary)' }}>Insufficient trade data in snapshot.</p>
          ) : (
            <table className="table">
              <thead><tr><th>Day</th><th>Resource</th><th>Qty</th><th>Price (cents)</th></tr></thead>
              <tbody>
                {economy.recent_trades.map((tr) => (
                  <tr key={String(tr.id)}>
                    <td>{String(tr.day)}</td>
                    <td>{String(tr.resource)}</td>
                    <td>{String(tr.quantity)}</td>
                    <td>{String(tr.price_cents)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>

      <div className="card">
        <h3 style={{ marginTop: 0 }}>Daily Economic History</h3>
        <table className="table">
          <thead>
            <tr><th>Day</th><th>Pop</th><th>Food (units)</th><th>Water (units)</th><th>Seed (units)</th><th>Trades</th></tr>
          </thead>
          <tbody>
            {economy.metrics_history.slice(-14).reverse().map((m) => (
              <tr key={m.day}>
                <td>{m.day}</td>
                <td>{m.population}</td>
                <td>{Math.round((m.total_food_milli || 0) / 1000)}</td>
                <td>{Math.round((m.total_water_milli || 0) / 1000)}</td>
                <td>{Math.round((m.total_seed_milli || 0) / 1000)}</td>
                <td>{m.trades_count ?? 0}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
};

export const SocietyRoute: React.FC = () => {
  const { institutions } = useWorldStore();
  if (!institutions) return null;
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
      <div className="banner banner-info">
        All cultures, beliefs, and traditions in Genesis are purely fictional emergent groups; no real-world religions or political parties are modeled.
      </div>
      <div className="card">
        <h2 style={{ marginTop: 0 }}>Cultures & Belief Groups ({institutions.cultures.length})</h2>
        {institutions.cultures.length === 0 ? (
          <p style={{ color: 'var(--text-secondary)' }}>No formal cultural groups have formed yet.</p>
        ) : (
          <table className="table">
            <thead><tr><th>Name</th><th>Practices</th><th>Doctrines</th><th>Members</th></tr></thead>
            <tbody>
              {institutions.cultures.map((cu) => (
                <tr key={String(cu.id)}>
                  <td>{String(cu.name)}</td>
                  <td>{String(cu.practices_json)}</td>
                  <td>{String(cu.doctrine_tags_json)}</td>
                  <td>{JSON.parse(String(cu.member_ids_json)).length}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
};

export const PoliticsRoute: React.FC = () => {
  const { institutions } = useWorldStore();
  if (!institutions) return null;
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
      <div className="grid-2">
        <div className="card">
          <h3 style={{ marginTop: 0 }}>Institutions ({institutions.institutions.length})</h3>
          {institutions.institutions.length === 0 ? (
            <p style={{ color: 'var(--text-secondary)' }}>No formal institutions established yet.</p>
          ) : (
            <table className="table">
              <thead><tr><th>Name</th><th>Kind</th><th>Leader</th><th>Legitimacy</th></tr></thead>
              <tbody>
                {institutions.institutions.map((i) => (
                  <tr key={String(i.id)}>
                    <td>{String(i.name)}</td>
                    <td>{String(i.kind)}</td>
                    <td>{String(i.leader_id || 'Vacant')}</td>
                    <td>{Math.round(Number(i.legitimacy_milli) / 10)}%</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>

        <div className="card">
          <h3 style={{ marginTop: 0 }}>Enacted Laws ({institutions.laws.length})</h3>
          {institutions.laws.length === 0 ? (
            <p style={{ color: 'var(--text-secondary)' }}>No laws enacted yet.</p>
          ) : (
            <table className="table">
              <thead><tr><th>Kind</th><th>Param</th><th>Enacted Day</th></tr></thead>
              <tbody>
                {institutions.laws.map((l) => (
                  <tr key={String(l.id)}>
                    <td>{String(l.kind)}</td>
                    <td>{String(l.parameter)}</td>
                    <td>{String(l.enacted_day)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>

      <div className="grid-3">
        <div className="card">
          <h3 style={{ marginTop: 0 }}>Justice Cases ({institutions.cases.length})</h3>
          {institutions.cases.length === 0 ? <p style={{ color: 'var(--text-secondary)' }}>None</p> : (
            <ul style={{ margin: 0, paddingLeft: 18 }}>
              {institutions.cases.map((cs) => (
                <li key={String(cs.id)}>{String(cs.offense)} — {String(cs.status)} ({String(cs.verdict || 'pending')})</li>
              ))}
            </ul>
          )}
        </div>
        <div className="card">
          <h3 style={{ marginTop: 0 }}>Treaties ({institutions.treaties.length})</h3>
          {institutions.treaties.length === 0 ? <p style={{ color: 'var(--text-secondary)' }}>None</p> : (
            <ul style={{ margin: 0, paddingLeft: 18 }}>
              {institutions.treaties.map((tr) => (
                <li key={String(tr.id)}>{String(tr.kind)} — {String(tr.status)}</li>
              ))}
            </ul>
          )}
        </div>
        <div className="card">
          <h3 style={{ marginTop: 0 }}>Conflicts ({institutions.conflicts.length})</h3>
          {institutions.conflicts.length === 0 ? <p style={{ color: 'var(--text-secondary)' }}>Peaceful</p> : (
            <ul style={{ margin: 0, paddingLeft: 18 }}>
              {institutions.conflicts.map((cf) => (
                <li key={String(cf.id)}>{String(cf.id)} — {String(cf.status)}</li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </div>
  );
};

export const TechnologyRoute: React.FC = () => {
  const { technology } = useWorldStore();
  if (!technology) return null;
  const progressMap = new Map(technology.progress.map((p) => [p.tech_id, p]));
  const unlockedSet = new Set(technology.progress.filter((p) => p.status === 'unlocked').map((p) => p.tech_id));

  return (
    <div className="card">
      <h2 style={{ marginTop: 0 }}>Technology Progression DAG</h2>
      <p style={{ color: 'var(--text-secondary)', fontSize: 13 }}>
        Technologies unlock only when prerequisites, operational facilities, knowledgeable staff, and material inputs are satisfied.
      </p>
      <table className="table">
        <thead>
          <tr><th>Tier</th><th>Technology</th><th>Status</th><th>Progress</th><th>Prerequisites</th><th>Facility & Mechanic</th></tr>
        </thead>
        <tbody>
          {Object.values(technology.catalog).map((t) => {
            const prog = progressMap.get(t.id);
            const prereqsMet = t.prerequisites.every((p) => unlockedSet.has(p));
            const status = prog?.status === 'unlocked' ? 'Unlocked' : prog ? 'Researching' : prereqsMet ? 'Available' : 'Locked';
            return (
              <tr key={t.id}>
                <td>{t.tier}</td>
                <td><strong>{t.name}</strong></td>
                <td>
                  <span className={`badge ${status === 'Unlocked' ? 'badge-running' : status === 'Available' ? 'badge-ai' : 'badge-paused'}`}>
                    {status}
                  </span>
                </td>
                <td>{prog ? `${prog.research_points}/${t.points_required}` : `0/${t.points_required}`}</td>
                <td>{t.prerequisites.length ? t.prerequisites.join(', ') : 'Initial'}</td>
                <td style={{ fontSize: 12 }}>{t.facility} · {t.effect}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
};
