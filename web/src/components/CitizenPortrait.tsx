import React from 'react';

interface CitizenPortraitProps {
  seed: number;
  name: string;
  job: string | null;
  ageYears: number;
  category: 'A' | 'B';
  size?: number;
}

const SKIN_TONES = ['#f5d0b5', '#e8b996', '#d49b72', '#a86f4c', '#7c4e32'];
const HAIR_COLORS = ['#3b2820', '#69412b', '#b97b38', '#222633', '#8c3b2b', '#c6b89e'];
const JOB_TUNICS: Record<string, { main: string; trim: string; badge: string }> = {
  farmer: { main: '#468c4c', trim: '#d7b45c', badge: '🌾' },
  crafter: { main: '#b85b3f', trim: '#e6b87d', badge: '🔨' },
  trader: { main: '#694b9b', trim: '#f0ca5c', badge: '🪙' },
  healer: { main: '#d8edf4', trim: '#2e9e75', badge: '🌿' },
  researcher: { main: '#3d639e', trim: '#92c5f9', badge: '📜' },
  gatherer: { main: '#7c623d', trim: '#9ec464', badge: '🧺' },
  laborer: { main: '#587496', trim: '#cbb793', badge: '⛏' },
};

export const CitizenPortrait: React.FC<CitizenPortraitProps> = ({
  seed,
  name,
  job,
  ageYears,
  category,
  size = 64,
}) => {
  const s = Math.abs(Math.floor(seed || 1));
  const skin = SKIN_TONES[s % SKIN_TONES.length];
  const hair = ageYears >= 62 ? '#dcdad5' : HAIR_COLORS[(s >>> 3) % HAIR_COLORS.length];
  const palette = (job && JOB_TUNICS[job]) || {
    main: category === 'A' ? '#4979b8' : '#b8597e',
    trim: '#ecd79b',
    badge: '',
  };
  const hasBeard = category === 'A' && ageYears >= 24 && (s % 3 === 0);
  const longHair = (category === 'B' || s % 5 === 0) && ageYears >= 8;
  const eyeColor = '#1e2430';

  return (
    <div
      className="portrait-frame"
      style={{ width: size, height: size }}
      aria-label={`${name} pixel portrait`}
    >
      <svg
        viewBox="0 0 16 16"
        width={size}
        height={size}
        shapeRendering="crispEdges"
        aria-hidden="true"
      >
        {/* Warm pastoral backdrop */}
        <rect x="0" y="0" width="16" height="16" fill="#dce8cc" />
        <rect x="0" y="11" width="16" height="5" fill="#bfd6a3" />

        {/* Back hair for long styles */}
        {longHair && (
          <>
            <rect x="4" y="4" width="8" height="8" fill={hair} />
            <rect x="3" y="5" width="10" height="6" fill={hair} />
          </>
        )}

        {/* Tunic / shoulders */}
        <rect x="3" y="11" width="10" height="5" fill={palette.main} />
        <rect x="4" y="11" width="8" height="1" fill={palette.trim} />
        <rect x="7" y="12" width="2" height="4" fill={palette.trim} opacity="0.55" />

        {/* Neck & head */}
        <rect x="7" y="9" width="2" height="2" fill={skin} />
        <rect x="5" y="4" width="6" height="6" fill={skin} />
        <rect x="4" y="5" width="8" height="4" fill={skin} />

        {/* Hair crown */}
        <rect x="4" y="2" width="8" height="3" fill={hair} />
        <rect x="5" y="1" width="6" height="1" fill={hair} />
        <rect x="4" y="4" width="1" height="2" fill={hair} />
        <rect x="11" y="4" width="1" height="2" fill={hair} />

        {/* Eyes & cheeks */}
        <rect x="6" y="6" width="1" height="1" fill={eyeColor} />
        <rect x="9" y="6" width="1" height="1" fill={eyeColor} />
        <rect x="5" y="7" width="1" height="1" fill="#e28d7b" opacity="0.55" />
        <rect x="10" y="7" width="1" height="1" fill="#e28d7b" opacity="0.55" />

        {/* Mouth or beard */}
        {hasBeard ? (
          <>
            <rect x="5" y="8" width="6" height="2" fill={hair} />
            <rect x="6" y="10" width="4" height="1" fill={hair} />
          </>
        ) : (
          <rect x="7" y="8" width="2" height="1" fill="#9d584b" />
        )}
      </svg>
    </div>
  );
};
