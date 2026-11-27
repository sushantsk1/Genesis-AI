import React, { useMemo, useState } from 'react';
import { useWorldStore } from '../store/useWorldStore';

export const HistoryRoute: React.FC<{ initialEventId?: string | null }> = ({ initialEventId }) => {
  const { recentEvents, citizens } = useWorldStore();
  const [typeFilter, setTypeFilter] = useState('all');
  const [selectedEvId, setSelectedEvId] = useState<string | null>(initialEventId || null);

  const eventMap = useMemo(() => new Map(recentEvents.map((e) => [e.id, e])), [recentEvents]);
  const eventTypes = useMemo(() => Array.from(new Set(recentEvents.map((e) => e.type))).sort(), [recentEvents]);

  const filtered = useMemo(
    () => recentEvents.filter((e) => (typeFilter === 'all' ? true : e.type === typeFilter)),
    [recentEvents, typeFilter],
  );

  // Build causal chain ("Why did this happen?") up to depth 4
  const causalChain = useMemo(() => {
    if (!selectedEvId) return [];
    const chain: Array<{ depth: number; id: string; headline: string; type: string }> = [];
    const seen = new Set<string>();
    const walk = (id: string, depth: number) => {
      if (depth > 4 || seen.has(id)) return;
      seen.add(id);
      const ev = eventMap.get(id);
      if (!ev) {
        chain.push({ depth, id, headline: `Root / Archived event ${id}`, type: 'ROOT' });
        return;
      }
      chain.push({ depth, id: ev.id, headline: `Day ${ev.day}: ${ev.headline}`, type: ev.type });
      for (const cid of ev.cause_ids) {
        walk(cid, depth + 1);
      }
    };
    walk(selectedEvId, 0);
    return chain;
  }, [selectedEvId, eventMap]);

  const nameMap = useMemo(() => Object.fromEntries(citizens.map((c) => [c.id, c.name])), [citizens]);

  return (
    <div className="grid-2">
      <div className="card gazette-card">
        <div className="gazette-masthead">THE GENESIS GAZETTE · OFFICIAL WORLD CHRONICLE</div>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
          <h2 style={{ margin: 0 }}>World Chronicle ({filtered.length})</h2>
          <select aria-label="Filter event type" value={typeFilter} onChange={(e) => setTypeFilter(e.target.value)}>
            <option value="all">All Event Types</option>
            {eventTypes.map((t) => (
              <option key={t} value={t}>{t}</option>
            ))}
          </select>
        </div>
        {filtered.length === 0 ? (
          <p style={{ color: 'var(--text-secondary)' }}>No recorded events match filter.</p>
        ) : (
          <table className="table">
            <thead><tr><th>Day</th><th>Type</th><th>Description</th><th>Why?</th></tr></thead>
            <tbody>
              {filtered.slice(0, 80).map((ev) => (
                <tr key={ev.id}>
                  <td>D{ev.day} {ev.phase}</td>
                  <td><code>{ev.type}</code></td>
                  <td>{ev.headline}</td>
                  <td>
                    <button type="button" className="btn-secondary" onClick={() => setSelectedEvId(ev.id)}>
                      Trace
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      <div className="card">
        <h3 style={{ marginTop: 0 }}>Why did this happen? (Causal Explorer)</h3>
        {!selectedEvId ? (
          <p style={{ color: 'var(--text-secondary)' }}>
            Select any event in the Chronicle to inspect its causal parent DAG (up to depth 4).
          </p>
        ) : (
          <div>
            <p style={{ fontSize: 12 }}>
              Inspecting event <code>{selectedEvId}</code>
              {eventMap.get(selectedEvId)?.actor_id && (
                <> · Actor: <a href={`#/citizens/${eventMap.get(selectedEvId)!.actor_id}`}>{nameMap[eventMap.get(selectedEvId)!.actor_id!] || eventMap.get(selectedEvId)!.actor_id}</a></>
              )}
            </p>
            <ul style={{ listStyle: 'none', paddingLeft: 0 }}>
              {causalChain.map((node) => (
                <li
                  key={`${node.depth}-${node.id}`}
                  style={{ marginLeft: node.depth * 18, padding: '6px 10px', marginBottom: 6, background: 'var(--bg-muted)', borderRadius: 6 }}
                >
                  <strong>[{node.type}]</strong> {node.headline} <span style={{ fontSize: 11, color: 'var(--text-secondary)' }}>({node.id})</span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </div>
  );
};
