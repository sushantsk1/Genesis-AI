import React from 'react';

interface StatBarProps {
  label: string;
  valuePct: number;
  tone?: 'health' | 'energy' | 'mood' | 'hunger' | 'neutral';
  icon?: string;
}

export const StatBar: React.FC<StatBarProps> = ({
  label,
  valuePct,
  tone = 'neutral',
  icon,
}) => {
  const clamped = Math.max(0, Math.min(100, Math.round(valuePct)));
  return (
    <div className="stat-bar-row">
      <div className="stat-bar-head">
        <span>
          {icon ? `${icon} ` : ''}
          {label}
        </span>
        <strong>{clamped}%</strong>
      </div>
      <div
        className="stat-bar-track"
        role="progressbar"
        aria-label={label}
        aria-valuenow={clamped}
        aria-valuemin={0}
        aria-valuemax={100}
      >
        <div
          className={`stat-bar-fill stat-tone-${tone}`}
          style={{ width: `${clamped}%` }}
        />
      </div>
    </div>
  );
};
