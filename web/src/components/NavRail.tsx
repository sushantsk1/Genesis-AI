import React from 'react';

const NAV_ITEMS = [
  { path: '/', label: 'World' },
  { path: '/citizens', label: 'Citizens' },
  { path: '/settlements', label: 'Settlements' },
  { path: '/economy', label: 'Economy' },
  { path: '/society', label: 'Society' },
  { path: '/politics', label: 'Politics' },
  { path: '/technology', label: 'Technology' },
  { path: '/history', label: 'History' },
  { path: '/creator', label: 'Creator' },
  { path: '/about', label: 'About' },
];

const NAV_ICONS: Record<string, string> = {
  '/': 'M12 3L3 10h2v9h5v-6h4v6h5v-9h2L12 3z',
  '/citizens': 'M12 12a4 4 0 1 0-4-4 4 4 0 0 0 4 4zm0 2c-4.4 0-8 2-8 4.5V21h16v-2.5c0-2.5-3.6-4.5-8-4.5z',
  '/settlements': 'M3 20h18v-2H3v2zm2-4h4v-6H5v6zm5 0h4V6h-4v10zm5 0h4v-9h-4v9z',
  '/economy': 'M12 2a10 10 0 1 0 10 10A10 10 0 0 0 12 2zm1 15h-2v-1H9v-2h4v-1H9v-2h2V9H9V7h2V6h2v1h2v2h-4v1h4v2h-2v5z',
  '/society': 'M16 11a3 3 0 1 0-3-3 3 3 0 0 0 3 3zm-8 0a3 3 0 1 0-3-3 3 3 0 0 0 3 3zm0 2c-2.7 0-5 1.3-5 3v2h10v-2c0-1.7-2.3-3-5-3zm8 0c-.6 0-1.2.1-1.7.2 1.1.8 1.7 1.8 1.7 2.8v2h5v-2c0-1.7-2.3-3-5-3z',
  '/politics': 'M4 10v7h3v-7H4zm6 0v7h4v-7h-4zm7 0v7h3v-7h-3zM2 21h20v-2H2v2zM12 2L2 7v2h20V7L12 2z',
  '/technology': 'M9 21h6v-2H9v2zm3-19a7 7 0 0 0-4 12.7V17h8v-2.3A7 7 0 0 0 12 2z',
  '/history': 'M19 3H5c-1.1 0-2 .9-2 2v14c0 1.1.9 2 2 2h14c1.1 0 2-.9 2-2V5c0-1.1-.9-2-2-2zm-2 14H7v-2h10v2zm0-4H7v-2h10v2zm0-4H7V7h10v2z',
  '/creator': 'M12 2l2.4 7.4H22l-6.2 4.5 2.4 7.4L12 16.8l-6.2 4.5 2.4-7.4L2 9.4h7.6L12 2z',
  '/about': 'M12 2a10 10 0 1 0 10 10A10 10 0 0 0 12 2zm1 15h-2v-6h2v6zm0-8h-2V7h2v2z',
};

export const NavRail: React.FC<{ currentRoute: string }> = ({ currentRoute }) => {
  return (
    <nav className="nav-rail" aria-label="Primary navigation">
      <div className="nav-brand">
        <h1>GENESIS AI</h1>
        <p>A world that lives without you</p>
      </div>
      {NAV_ITEMS.map((item) => {
        const isActive =
          item.path === '/'
            ? currentRoute === '/' || currentRoute === ''
            : currentRoute.startsWith(item.path);
        return (
          <a
            key={item.path}
            href={`#${item.path}`}
            className={`nav-link ${isActive ? 'active' : ''}`}
          >
            <svg viewBox="0 0 24 24" width={16} height={16} fill="currentColor" aria-hidden="true" style={{ flexShrink: 0, opacity: isActive ? 1 : 0.8 }}>
              <path d={NAV_ICONS[item.path] || NAV_ICONS['/']} />
            </svg>
            <span>{item.label}</span>
          </a>
        );
      })}
    </nav>
  );
};
