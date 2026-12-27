import React, { useEffect, useRef } from 'react';
import type { CitizenSummary, StructureItem, TileChunkItem } from '../types/genesis';
import { isoProject, isoUnproject } from './isoDraw';

interface MiniMapProps {
  width: number;
  height: number;
  tiles: TileChunkItem[];
  structures: StructureItem[];
  citizens: CitizenSummary[];
  displayPositions: Map<string, { x: number; y: number }>;
  selectedCitizenId: string | null;
  viewport: { cw: number; ch: number; panX: number; panY: number; zoom: number };
  onJumpToGrid: (gx: number, gy: number) => void;
}

const MINI_W = 148;
const MINI_H = 112;

export const MiniMap: React.FC<MiniMapProps> = ({
  width,
  height,
  tiles,
  structures,
  citizens,
  displayPositions,
  selectedCitizenId,
  viewport,
  onJumpToGrid,
}) => {
  const terrainCanvasRef = useRef<HTMLCanvasElement>(null);
  const overlayCanvasRef = useRef<HTMLCanvasElement>(null);
  const draggingRef = useRef(false);

  // Cache static terrain dots onto background canvas
  useEffect(() => {
    const canvas = terrainCanvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    ctx.fillStyle = '#1d2d28';
    ctx.fillRect(0, 0, MINI_W, MINI_H);

    const sx = MINI_W / Math.max(1, width);
    const sy = MINI_H / Math.max(1, height);
    const pw = Math.max(1.2, sx + 0.35);
    const ph = Math.max(1.2, sy + 0.35);

    for (const t of tiles) {
      let col = '#6f964e';
      if (t.biome === 'forest') col = '#4b7338';
      else if (t.biome === 'hill') col = '#8c9c56';
      else if (t.biome === 'mountain') col = '#7a8077';
      else if (t.biome === 'river' || t.biome === 'lake') col = '#3b7f9c';
      else if (t.biome === 'coast') col = '#c9b478';
      if (t.has_road) col = '#c7aa78';
      ctx.fillStyle = col;
      ctx.fillRect(t.x * sx, t.y * sy, pw, ph);
    }

    for (const s of structures) {
      if (s.kind === 'road' || s.kind === 'bridge') continue;
      ctx.fillStyle = s.kind === 'farm_plot' ? '#d8b552' : '#f29f4b';
      ctx.fillRect(s.x * sx - 1, s.y * sy - 1, Math.max(2.6, pw + 1), Math.max(2.6, ph + 1));
    }
  }, [tiles, structures, width, height]);

  // Redraw living citizen dots & camera viewport box
  useEffect(() => {
    const canvas = overlayCanvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    ctx.clearRect(0, 0, MINI_W, MINI_H);

    const sx = MINI_W / Math.max(1, width);
    const sy = MINI_H / Math.max(1, height);

    for (const c of citizens) {
      if (c.status === 'dead') continue;
      const p = displayPositions.get(c.id) || { x: c.x, y: c.y };
      const px = p.x * sx;
      const py = p.y * sy;
      if (c.id === selectedCitizenId) {
        ctx.strokeStyle = '#ffe066';
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        ctx.arc(px, py, 3.6, 0, Math.PI * 2);
        ctx.stroke();
        ctx.fillStyle = '#ffe066';
      } else {
        ctx.fillStyle = '#d9ffcb';
      }
      ctx.beginPath();
      ctx.arc(px, py, 1.8, 0, Math.PI * 2);
      ctx.fill();
    }

    // Approximate camera viewport diamond mapped into grid coords
    const c1 = isoUnproject((0 - viewport.panX) / viewport.zoom, (0 - viewport.panY) / viewport.zoom);
    const c2 = isoUnproject((viewport.cw - viewport.panX) / viewport.zoom, (0 - viewport.panY) / viewport.zoom);
    const c3 = isoUnproject((viewport.cw - viewport.panX) / viewport.zoom, (viewport.ch - viewport.panY) / viewport.zoom);
    const c4 = isoUnproject((0 - viewport.panX) / viewport.zoom, (viewport.ch - viewport.panY) / viewport.zoom);

    ctx.strokeStyle = 'rgba(255, 245, 200, 0.9)';
    ctx.lineWidth = 1.25;
    ctx.beginPath();
    ctx.moveTo(c1.gx * sx, c1.gy * sy);
    ctx.lineTo(c2.gx * sx, c2.gy * sy);
    ctx.lineTo(c3.gx * sx, c3.gy * sy);
    ctx.lineTo(c4.gx * sx, c4.gy * sy);
    ctx.closePath();
    ctx.stroke();

    // Ensure isoProject stays used cleanly if needed in future zoom tweaks
    void isoProject;
  }, [citizens, displayPositions, selectedCitizenId, viewport, width, height]);

  const jumpFromEvent = (e: React.MouseEvent<HTMLDivElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const rx = (e.clientX - rect.left) / rect.width;
    const ry = (e.clientY - rect.top) / rect.height;
    const gx = Math.max(0, Math.min(width - 1, Math.round(rx * width)));
    const gy = Math.max(0, Math.min(height - 1, Math.round(ry * height)));
    onJumpToGrid(gx, gy);
  };

  return (
    <div
      className="map-minimap"
      aria-label="World minimap"
      title="Click or drag to pan camera"
      onMouseDown={(e) => {
        e.stopPropagation();
        draggingRef.current = true;
        jumpFromEvent(e);
      }}
      onMouseMove={(e) => {
        if (!draggingRef.current) return;
        e.stopPropagation();
        jumpFromEvent(e);
      }}
      onMouseUp={() => {
        draggingRef.current = false;
      }}
      onMouseLeave={() => {
        draggingRef.current = false;
      }}
      onClick={(e) => e.stopPropagation()}
    >
      <canvas ref={terrainCanvasRef} width={MINI_W} height={MINI_H} className="minimap-layer" />
      <canvas ref={overlayCanvasRef} width={MINI_W} height={MINI_H} className="minimap-layer" />
      <span className="minimap-label">MAP</span>
    </div>
  );
};
