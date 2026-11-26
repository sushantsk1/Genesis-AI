import React, { useEffect, useState } from 'react';
import { NavRail } from '../components/NavRail';
import { TopBar } from '../components/TopBar';
import { AboutRoute } from '../routes/AboutRoute';
import { CitizenDetailRoute } from '../routes/CitizenDetailRoute';
import { CitizensRoute } from '../routes/CitizensRoute';
import { CreatorRoute } from '../routes/CreatorRoute';
import {
  EconomyRoute,
  PoliticsRoute,
  SettlementsRoute,
  SocietyRoute,
  TechnologyRoute,
} from '../routes/DomainRoutes';
import { HistoryRoute } from '../routes/HistoryRoute';
import { WorldRoute } from '../routes/WorldRoute';
import { useWorldStore } from '../store/useWorldStore';

function parseHash(): { path: string; params: URLSearchParams } {
  const raw = window.location.hash.replace(/^#/, '') || '/';
  const [pathPart, queryPart] = raw.split('?');
  return {
    path: pathPart.startsWith('/') ? pathPart : `/${pathPart}`,
    params: new URLSearchParams(queryPart || ''),
  };
}

export const App: React.FC = () => {
  const { loading, error, manifest, stale, fetchSnapshot } = useWorldStore();
  const [route, setRoute] = useState(parseHash);

  useEffect(() => {
    const onHash = () => setRoute(parseHash());
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, []);

  // Initial load + 5-minute visible polling with jitter & backoff (§15, §24.6)
  useEffect(() => {
    let timer = 0;
    let backoffIdx = 0;
    const backoffMinutes = [5, 10, 20, 60];

    const scheduleNext = (hadError: boolean) => {
      const mins = hadError ? backoffMinutes[Math.min(backoffIdx, backoffMinutes.length - 1)] : 5;
      if (hadError) backoffIdx += 1;
      else backoffIdx = 0;
      const jitterMs = Math.floor(Math.random() * 15000);
      timer = window.setTimeout(runPoll, mins * 60 * 1000 + jitterMs);
    };

    const runPoll = async () => {
      if (document.hidden) {
        scheduleNext(false);
        return;
      }
      await fetchSnapshot();
      scheduleNext(useWorldStore.getState().error !== null);
    };

    runPoll();
    const onFocus = () => {
      if (!document.hidden && useWorldStore.getState().stale) {
        fetchSnapshot();
      }
    };
    window.addEventListener('focus', onFocus);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener('focus', onFocus);
    };
  }, [fetchSnapshot]);

  const renderRoute = () => {
    if (loading && !manifest) {
      return <div className="card">Loading Genesis AI snapshot...</div>;
    }
    if (error && !manifest) {
      return (
        <div className="card">
          <div className="banner banner-warn">
            <strong>{error.kind === 'not_initialized' ? 'World Not Initialized' : 'Snapshot Load Error'}:</strong>{' '}
            {error.message}
          </div>
          {error.kind === 'not_initialized' ? (
            <p>
              Run <code>genesis init --seed 281019 --state-dir ./state</code> and{' '}
              <code>genesis export --state-dir ./state --out web/public</code> to generate a real world snapshot.
            </p>
          ) : (
            <button type="button" className="btn" onClick={() => fetchSnapshot()}>
              Retry Load
            </button>
          )}
        </div>
      );
    }

    const p = route.path;
    if (p === '/' || p === '') return <WorldRoute />;
    if (p === '/citizens') return <CitizensRoute />;
    if (p.startsWith('/citizens/')) return <CitizenDetailRoute citizenId={p.slice('/citizens/'.length)} />;
    if (p === '/settlements') return <SettlementsRoute />;
    if (p === '/economy') return <EconomyRoute />;
    if (p === '/society') return <SocietyRoute />;
    if (p === '/politics') return <PoliticsRoute />;
    if (p === '/technology') return <TechnologyRoute />;
    if (p === '/history') return <HistoryRoute initialEventId={route.params.get('event')} />;
    if (p === '/creator') {
      return (
        <CreatorRoute
          initialTarget={route.params.get('target') || 'world'}
          initialType={route.params.get('type') || 'MESSAGE_CITIZEN'}
        />
      );
    }
    if (p === '/about') return <AboutRoute />;
    return <WorldRoute />;
  };

  return (
    <div className="app-shell">
      <NavRail currentRoute={route.path} />
      <TopBar manifest={manifest} stale={stale} />
      <main className="main-area">
        {stale && (
          <div className="banner banner-warn">
            Snapshot data is older than 2 nominal intervals; displaying last committed snapshot.
          </div>
        )}
        {renderRoute()}
      </main>
    </div>
  );
};
