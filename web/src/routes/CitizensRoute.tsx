import React, { useMemo, useState } from 'react';
import { CitizenPortrait } from '../components/CitizenPortrait';
import { useWorldStore } from '../store/useWorldStore';

export const CitizensRoute: React.FC = () => {
  const { citizens, followedIds, toggleFollow } = useWorldStore();
  const [query, setQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState<'all' | 'alive' | 'dead'>('all');
  const [onlyFollowed, setOnlyFollowed] = useState(false);
  const [sortKey, setSortKey] = useState<'name' | 'age' | 'health'>('name');
  const [page, setPage] = useState(0);
  const pageSize = 25;

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return citizens
      .filter((c) => {
        if (statusFilter === 'alive' && c.status === 'dead') return false;
        if (statusFilter === 'dead' && c.status !== 'dead') return false;
        if (onlyFollowed && !followedIds.includes(c.id)) return false;
        if (q && !c.name.toLowerCase().includes(q) && !(c.job || '').toLowerCase().includes(q)) return false;
        return true;
      })
      .sort((a, b) => {
        if (sortKey === 'age') return b.age_years - a.age_years;
        if (sortKey === 'health') return b.health_milli - a.health_milli;
        return a.name.localeCompare(b.name);
      });
  }, [citizens, query, statusFilter, onlyFollowed, followedIds, sortKey]);

  const pageSlice = filtered.slice(page * pageSize, (page + 1) * pageSize);

  return (
    <div className="card">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
        <h2 style={{ margin: 0 }}>Citizens ({filtered.length})</h2>
        <div style={{ display: 'flex', gap: 8 }}>
          <input
            type="search"
            placeholder="Search name or role..."
            aria-label="Search citizens"
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setPage(0);
            }}
          />
          <select aria-label="Filter status" value={statusFilter} onChange={(e) => setStatusFilter(e.target.value as 'all' | 'alive' | 'dead')}>
            <option value="all">All Status</option>
            <option value="alive">Living</option>
            <option value="dead">Deceased</option>
          </select>
          <select aria-label="Sort citizens" value={sortKey} onChange={(e) => setSortKey(e.target.value as 'name' | 'age' | 'health')}>
            <option value="name">Sort: Name</option>
            <option value="age">Sort: Age</option>
            <option value="health">Sort: Health</option>
          </select>
          <label style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
            <input type="checkbox" checked={onlyFollowed} onChange={(e) => setOnlyFollowed(e.target.checked)} />
            Followed
          </label>
        </div>
      </div>

      {pageSlice.length === 0 ? (
        <p style={{ color: 'var(--text-secondary)' }}>No citizens match the selected filters.</p>
      ) : (
        <table className="table">
          <thead>
            <tr>
              <th>Name</th>
              <th>Age</th>
              <th>Role</th>
              <th>Status</th>
              <th>Health</th>
              <th>Location</th>
              <th>Follow</th>
            </tr>
          </thead>
          <tbody>
            {pageSlice.map((c) => (
              <tr key={c.id}>
                <td>
                  <div className="citizen-name-cell">
                    <CitizenPortrait
                      seed={c.appearance_seed}
                      name={c.name}
                      job={c.job}
                      ageYears={c.age_years}
                      category={c.reproductive_category}
                      size={28}
                    />
                    <a href={`#/citizens/${c.id}`}>{c.name}</a>
                  </div>
                </td>
                <td>{c.age_years}</td>
                <td>{c.job || '—'}</td>
                <td>{c.status}</td>
                <td>{Math.round(c.health_milli / 10)}%</td>
                <td>({c.x}, {c.y})</td>
                <td>
                  <button type="button" className="btn-secondary" onClick={() => toggleFollow(c.id)}>
                    {followedIds.includes(c.id) ? 'Following' : 'Follow'}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      {filtered.length > pageSize && (
        <div style={{ display: 'flex', gap: 8, marginTop: 12 }}>
          <button type="button" className="btn-secondary" disabled={page === 0} onClick={() => setPage((p) => p - 1)}>
            Previous
          </button>
          <span>Page {page + 1} of {Math.ceil(filtered.length / pageSize)}</span>
          <button type="button" className="btn-secondary" disabled={(page + 1) * pageSize >= filtered.length} onClick={() => setPage((p) => p + 1)}>
            Next
          </button>
        </div>
      )}
    </div>
  );
};
