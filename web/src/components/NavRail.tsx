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
            <span>{item.label}</span>
          </a>
        );
      })}
    </nav>
  );
};
