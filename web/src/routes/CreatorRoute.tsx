import React, { useState } from 'react';
import { useWorldStore } from '../store/useWorldStore';

const COMMAND_TYPES = [
  'MESSAGE_CITIZEN',
  'GIFT_RESOURCE',
  'RAIN',
  'DROUGHT',
  'FLOOD',
  'EARTHQUAKE',
  'DISEASE',
  'DISCOVER_DEPOSIT',
  'INTRODUCE_CITIZENS',
  'PAUSE',
  'RESUME',
] as const;

export const CreatorRoute: React.FC<{ initialTarget?: string; initialType?: string }> = ({
  initialTarget = 'world',
  initialType = 'MESSAGE_CITIZEN',
}) => {
  const { manifest, commands, citizens } = useWorldStore();
  const [cmdType, setCmdType] = useState<string>(initialType);
  const [target, setTarget] = useState<string>(initialTarget);
  const [messageText, setMessageText] = useState('');
  const [resourceId, setResourceId] = useState('food');
  const [quantity, setQuantity] = useState(50);
  const [intensity, setIntensity] = useState(50);
  const [copied, setCopied] = useState(false);

  if (!manifest) return null;

  const params: Record<string, unknown> =
    cmdType === 'MESSAGE_CITIZEN'
      ? { text: messageText.slice(0, 400) }
      : cmdType === 'GIFT_RESOURCE'
        ? { resource: resourceId, quantity }
        : cmdType === 'INTRODUCE_CITIZENS'
          ? { count: Math.max(1, Math.min(20, quantity)) }
          : cmdType === 'RAIN' || cmdType === 'DROUGHT' || cmdType === 'EARTHQUAKE'
            ? { intensity }
            : {};

  const envelope = {
    schema_version: 1,
    world_id: manifest.world_id,
    type: cmdType,
    target,
    params,
  };
  const jsonText = JSON.stringify(envelope, null, 2);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(jsonText);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // ignore clipboard restrictions
    }
  };

  return (
    <div className="grid-2">
      <div className="card">
        <h2 style={{ marginTop: 0 }}>Creator Console (Public GitHub Issue Workflow)</h2>
        <div className="banner banner-warn">
          <strong>Public Notice:</strong> This static site never stores GitHub credentials or mutates the world directly.
          Copy the validated JSON envelope below and submit it via an owner-authored GitHub Issue labeled{' '}
          <code>genesis-command</code>. Commands from non-owner GitHub accounts are ignored, and all creator
          messages are public by design.
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
          <label>
            Command Type:
            <select value={cmdType} onChange={(e) => setCmdType(e.target.value)} style={{ marginLeft: 8 }}>
              {COMMAND_TYPES.map((t) => (
                <option key={t} value={t}>{t}</option>
              ))}
            </select>
          </label>

          {cmdType === 'MESSAGE_CITIZEN' ? (
            <>
              <label>
                Target Citizen:
                <select value={target} onChange={(e) => setTarget(e.target.value)} style={{ marginLeft: 8 }}>
                  {citizens.filter((c) => c.status !== 'dead').map((c) => (
                    <option key={c.id} value={c.id}>{c.name} ({c.id})</option>
                  ))}
                </select>
              </label>
              <label>
                Message (&lt;= 400 chars, citizen may reply or ignore):
                <textarea
                  rows={3}
                  maxLength={400}
                  value={messageText}
                  onChange={(e) => setMessageText(e.target.value)}
                  style={{ width: '100%', marginTop: 4 }}
                />
              </label>
            </>
          ) : (
            <label>
              Target ID:
              <input type="text" value={target} onChange={(e) => setTarget(e.target.value)} style={{ marginLeft: 8 }} />
            </label>
          )}

          {cmdType === 'GIFT_RESOURCE' && (
            <div style={{ display: 'flex', gap: 10 }}>
              <label>
                Resource:
                <input type="text" value={resourceId} onChange={(e) => setResourceId(e.target.value)} style={{ marginLeft: 6 }} />
              </label>
              <label>
                Qty (1–1000):
                <input type="number" min={1} max={1000} value={quantity} onChange={(e) => setQuantity(Number(e.target.value))} style={{ marginLeft: 6, width: 80 }} />
              </label>
            </div>
          )}

          {(cmdType === 'RAIN' || cmdType === 'DROUGHT' || cmdType === 'EARTHQUAKE') && (
            <label>
              Intensity (0–100):
              <input type="number" min={0} max={100} value={intensity} onChange={(e) => setIntensity(Number(e.target.value))} style={{ marginLeft: 8, width: 80 }} />
            </label>
          )}

          <pre style={{ background: '#181a24', color: '#f2efe9', padding: 12, borderRadius: 6, overflow: 'auto' }}>
            {jsonText}
          </pre>

          <button type="button" className="btn" onClick={handleCopy}>
            {copied ? 'Copied Command JSON!' : 'Copy Command JSON'}
          </button>
        </div>
      </div>

      <div className="card">
        <h3 style={{ marginTop: 0 }}>Command Receipts & Public Interactions</h3>
        {!commands || commands.receipts.length === 0 ? (
          <p style={{ color: 'var(--text-secondary)' }}>No creator commands recorded in this world yet.</p>
        ) : (
          <table className="table">
            <thead><tr><th>External ID</th><th>Status</th><th>Reason</th><th>Accepted</th></tr></thead>
            <tbody>
              {commands.receipts.map((r) => (
                <tr key={r.external_id}>
                  <td style={{ fontSize: 12 }}>{r.external_id}</td>
                  <td>{r.status}</td>
                  <td>{r.reason}</td>
                  <td style={{ fontSize: 12 }}>{r.accepted_at}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
};
