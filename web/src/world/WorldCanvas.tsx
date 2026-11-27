import React, { useEffect, useMemo, useRef, useState } from 'react';
import type { ActivityEvent, CitizenSummary, StructureItem, TileChunkItem } from '../types/genesis';
import {
  drawIsoCitizen,
  drawIsoMountain,
  drawIsoStructure,
  drawIsoTerrainTile,
  drawIsoTree,
  ISO_TH,
  ISO_TW,
  isoProject,
  isoUnproject,
  makeCanvas2DPainter,
  type IsoPainter,
} from './isoDraw';

interface WorldCanvasProps {
  width: number;
  height: number;
  tiles: TileChunkItem[];
  structures: StructureItem[];
  citizens: CitizenSummary[];
  activity: ActivityEvent[];
  replayIndex: number;
  replayPlaying?: boolean;
  overlay: 'terrain' | 'fertility' | 'ownership';
  onOverlayChange?: (overlay: 'terrain' | 'fertility' | 'ownership') => void;
  selectedCitizenId: string | null;
  selectedTile?: { x: number; y: number } | null;
  settlementName?: string;
  onSelectCitizen: (id: string | null) => void;
  onSelectTile: (pos: { x: number; y: number }) => void;
}

declare global {
  interface Window {
    __GENESIS_DISABLE_WEBGL__?: boolean;
  }
}

const ACTIVITY_BADGE_MAP: Record<string, { label: string; color: string }> = {
  CROP_HARVESTED: { label: 'Harvest', color: '#46a05c' },
  CROP_PLANTED: { label: 'Plant', color: '#5fa850' },
  STRUCTURE_CREATED: { label: 'Built', color: '#d4862f' },
  TASK_PROGRESSED: { label: 'Build', color: '#d4862f' },
  MARKET_ORDER_CREATED: { label: 'Market', color: '#6b53b5' },
  MARKET_ORDER_FILLED: { label: 'Trade', color: '#8f62d4' },
  TECH_RESEARCH_PROGRESSED: { label: 'Study', color: '#3977b8' },
  PROPOSAL_CREATED: { label: 'Talk', color: '#c45b84' },
};

function canUseWebGL(): boolean {
  if (typeof window !== 'undefined' && window.__GENESIS_DISABLE_WEBGL__) {
    return false;
  }
  try {
    const c = document.createElement('canvas');
    return Boolean(c.getContext('webgl2') || c.getContext('webgl'));
  } catch {
    return false;
  }
}

function makePixiPainter(gfx: import('pixi.js').Graphics): IsoPainter {
  return {
    poly(pts, fill, alpha = 1) {
      gfx.poly(pts).fill({ color: fill, alpha });
    },
    polyStroke(pts, color, width = 1.5, alpha = 1) {
      gfx.poly(pts).stroke({ color, width, alpha });
    },
    ellipse(cx, cy, rx, ry, fill, alpha = 1) {
      gfx.ellipse(cx, cy, Math.max(0.5, rx), Math.max(0.5, ry)).fill({ color: fill, alpha });
    },
    circle(cx, cy, r, fill, alpha = 1) {
      gfx.circle(cx, cy, Math.max(0.5, r)).fill({ color: fill, alpha });
    },
    rect(x, y, w, h, fill) {
      gfx.rect(x, y, w, h).fill(fill);
    },
    roundRect(x, y, w, h, r, fill) {
      gfx.roundRect(x, y, w, h, r).fill(fill);
    },
    line(pts, color, width = 1, alpha = 1) {
      if (pts.length < 4) return;
      gfx.moveTo(pts[0], pts[1]);
      for (let i = 2; i < pts.length; i += 2) gfx.lineTo(pts[i], pts[i + 1]);
      gfx.stroke({ color, width, alpha });
    },
  };
}

function visibleIsoGridBounds(
  cw: number,
  ch: number,
  pan: { x: number; y: number },
  zoom: number,
  width: number,
  height: number,
): { minX: number; maxX: number; minY: number; maxY: number } {
  const corners = [
    isoUnproject((0 - pan.x) / zoom, (0 - pan.y) / zoom),
    isoUnproject((cw - pan.x) / zoom, (0 - pan.y) / zoom),
    isoUnproject((0 - pan.x) / zoom, (ch - pan.y) / zoom),
    isoUnproject((cw - pan.x) / zoom, (ch - pan.y) / zoom),
  ];
  let minX = width;
  let maxX = -1;
  let minY = height;
  let maxY = -1;
  for (const c of corners) {
    if (c.gx < minX) minX = c.gx;
    if (c.gx > maxX) maxX = c.gx;
    if (c.gy < minY) minY = c.gy;
    if (c.gy > maxY) maxY = c.gy;
  }
  return {
    minX: Math.max(0, minX - 3),
    maxX: Math.min(width - 1, maxX + 3),
    minY: Math.max(0, minY - 3),
    maxY: Math.min(height - 1, maxY + 3),
  };
}

export const WorldCanvas: React.FC<WorldCanvasProps> = ({
  width,
  height,
  tiles,
  structures,
  citizens,
  activity,
  replayIndex,
  replayPlaying = false,
  overlay,
  onOverlayChange,
  selectedCitizenId,
  selectedTile = null,
  settlementName,
  onSelectCitizen,
  onSelectTile,
}) => {
  const containerRef = useRef<HTMLDivElement>(null);
  const pixiHostRef = useRef<HTMLDivElement>(null);
  const canvas2dRef = useRef<HTMLCanvasElement>(null);
  const [zoom, setZoom] = useState(1.3);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [renderMode, setRenderMode] = useState<'pixi' | 'canvas2d'>(() =>
    canUseWebGL() ? 'pixi' : 'canvas2d',
  );
  const [dragging, setDragging] = useState(false);
  const dragStartRef = useRef<{ x: number; y: number; px: number; py: number } | null>(null);
  const [centeredOnce, setCenteredOnce] = useState(false);

  const viewRef = useRef({ zoom, pan });
  viewRef.current = { zoom, pan };

  const applyZoom = (nextZoom: number, anchorX?: number, anchorY?: number) => {
    const { zoom: curZoom, pan: curPan } = viewRef.current;
    const clamped = Math.max(0.35, Math.min(2.4, Number(nextZoom.toFixed(2))));
    if (clamped === curZoom) return;
    const rect = containerRef.current?.getBoundingClientRect();
    const cx = anchorX ?? (rect ? rect.width / 2 : 440);
    const cy = anchorY ?? (rect ? rect.height / 2 : 280);
    const ratio = clamped / curZoom;
    setPan({
      x: Math.round(cx - (cx - curPan.x) * ratio),
      y: Math.round(cy - (cy - curPan.y) * ratio),
    });
    setZoom(clamped);
  };

  // Spatial tile lookup for road seamless blending & isometric diagonal painting
  const tileLookup = useMemo(() => {
    const map = new Map<string, TileChunkItem>();
    for (const t of tiles) {
      map.set(`${t.x},${t.y}`, t);
    }
    return map;
  }, [tiles]);

  // Center tightly on settlement core on initial load
  useEffect(() => {
    if (!centeredOnce && structures.length > 0 && containerRef.current) {
      const rect = containerRef.current.getBoundingClientRect();
      const s = structures[0];
      const p = isoProject(s.x, s.y);
      setPan({
        x: Math.round((rect.width || 880) / 2 - p.x * zoom),
        y: Math.round((rect.height || 560) / 2 - p.y * zoom),
      });
      setCenteredOnce(true);
    }
  }, [structures, centeredOnce, zoom]);

  // Compute citizen replay positions up to replayIndex
  const displayPositions = useMemo(() => {
    const pos = new Map<string, { x: number; y: number; moving: boolean }>();
    for (const c of citizens) {
      pos.set(c.id, { x: c.x, y: c.y, moving: false });
    }
    if (activity.length > 0 && replayIndex < activity.length - 1) {
      for (let i = 0; i <= replayIndex && i < activity.length; i++) {
        const ev = activity[i];
        if (ev.actor_id && ev.type === 'CITIZEN_MOVED' && ev.tile) {
          pos.set(ev.actor_id, {
            x: ev.tile[0],
            y: ev.tile[1],
            moving: replayPlaying && i >= replayIndex - 2,
          });
        }
      }
    }
    return pos;
  }, [citizens, activity, replayIndex, replayPlaying]);

  const activityDots = useMemo(() => {
    const dots = new Map<string, { label: string; color: string }>();
    const endIdx = activity.length > 0 ? Math.min(activity.length - 1, replayIndex) : -1;
    const startIdx = Math.max(0, endIdx - 40);
    for (let i = startIdx; i <= endIdx; i++) {
      const ev = activity[i];
      if (!ev?.actor_id) continue;
      const badge = ACTIVITY_BADGE_MAP[ev.type];
      if (badge) dots.set(ev.actor_id, badge);
    }
    return dots;
  }, [activity, replayIndex]);

  const sceneStateRef = useRef({
    tiles,
    tileLookup,
    structures,
    citizens,
    displayPositions,
    overlay,
    selectedCitizenId,
    selectedTile,
    replayIndex,
    replayPlaying,
    zoom,
    pan,
    width,
    height,
  });
  sceneStateRef.current = {
    tiles,
    tileLookup,
    structures,
    citizens,
    displayPositions,
    overlay,
    selectedCitizenId,
    selectedTile,
    replayIndex,
    replayPlaying,
    zoom,
    pan,
    width,
    height,
  };

  // Primary PixiJS WebGL calm isometric vector renderer (0% idle redraw cost)
  useEffect(() => {
    if (renderMode !== 'pixi') return;
    const host = pixiHostRef.current;
    const container = containerRef.current;
    if (!host || !container) return;

    let disposed = false;
    let pixiApp: import('pixi.js').Application | null = null;
    let onVisibility: (() => void) | null = null;

    (async () => {
      try {
        if (!canUseWebGL()) {
          if (!disposed) setRenderMode('canvas2d');
          return;
        }
        const PIXI = await import('pixi.js');
        if (disposed) return;

        const w = container.clientWidth || 880;
        const h = container.clientHeight || 560;
        const app = new PIXI.Application();
        await app.init({
          width: w,
          height: h,
          background: 0x243934,
          antialias: true,
          resolution: Math.min(window.devicePixelRatio || 1, 2),
          autoDensity: true,
          preference: 'webgl',
        });
        if (disposed) {
          app.destroy(true, { children: true, texture: true });
          return;
        }
        pixiApp = app;
        app.ticker.maxFPS = 30;
        app.canvas.setAttribute('aria-label', 'Genesis 2D world map');
        app.canvas.style.width = '100%';
        app.canvas.style.height = '100%';
        app.canvas.style.display = 'block';
        host.innerHTML = '';
        host.appendChild(app.canvas);

        const worldLayer = new PIXI.Container();
        const terrainGfx = new PIXI.Graphics();
        const objectGfx = new PIXI.Graphics();
        worldLayer.addChild(terrainGfx, objectGfx);
        app.stage.addChild(worldLayer);

        const terrainPainter = makePixiPainter(terrainGfx);
        const objectPainter = makePixiPainter(objectGfx);

        const reducedMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false;
        let lastRenderKey = '';
        let animClock = 0;

        const renderScene = (deltaSeconds: number) => {
          if (disposed || document.hidden || !pixiApp) return;
          const cw = container.clientWidth || 880;
          const ch = container.clientHeight || 560;
          if (app.renderer.width !== cw || app.renderer.height !== ch) {
            app.renderer.resize(cw, ch);
          }

          const st = sceneStateRef.current;
          worldLayer.position.set(st.pan.x, st.pan.y);
          worldLayer.scale.set(st.zoom);

          const bounds = visibleIsoGridBounds(cw, ch, st.pan, st.zoom, st.width, st.height);
          const isAnimating = !reducedMotion && st.replayPlaying;
          if (isAnimating) animClock += deltaSeconds;

          const key = `${bounds.minX},${bounds.maxX},${bounds.minY},${bounds.maxY},${st.overlay},${st.selectedCitizenId},${st.selectedTile?.x ?? -1},${st.selectedTile?.y ?? -1},${st.replayIndex},${st.zoom.toFixed(2)},${st.citizens.length},${st.structures.length},${st.tiles.length},${isAnimating ? Math.floor(animClock * 15) : 'calm'}`;
          if (key === lastRenderKey) return;
          lastRenderKey = key;

          terrainGfx.clear();
          objectGfx.clear();

          const structTiles = new Set<string>();
          for (const s of st.structures) {
            if (s.kind !== 'road' && s.kind !== 'bridge') structTiles.add(`${s.x},${s.y}`);
          }

          // Painter's diagonal order for seamless isometric ground tiles
          const objects: Array<{ sortY: number; draw: () => void }> = [];
          for (let sum = bounds.minX + bounds.minY; sum <= bounds.maxX + bounds.maxY; sum++) {
            for (let gx = bounds.minX; gx <= bounds.maxX; gx++) {
              const gy = sum - gx;
              if (gy < bounds.minY || gy > bounds.maxY) continue;
              const t = st.tileLookup.get(`${gx},${gy}`);
              if (!t) continue;
              drawIsoTerrainTile(terrainPainter, t, st.overlay, {
                n: st.tileLookup.get(`${gx},${gy - 1}`),
                s: st.tileLookup.get(`${gx},${gy + 1}`),
                e: st.tileLookup.get(`${gx + 1},${gy}`),
                w: st.tileLookup.get(`${gx - 1},${gy}`),
                ne: st.tileLookup.get(`${gx + 1},${gy - 1}`),
                nw: st.tileLookup.get(`${gx - 1},${gy - 1}`),
                se: st.tileLookup.get(`${gx + 1},${gy + 1}`),
                sw: st.tileLookup.get(`${gx - 1},${gy + 1}`),
              });
              if (st.overlay === 'terrain' && !structTiles.has(`${gx},${gy}`)) {
                if (t.biome === 'forest') {
                  objects.push({ sortY: isoProject(gx, gy).y, draw: () => drawIsoTree(objectPainter, gx, gy) });
                } else if (t.biome === 'mountain') {
                  objects.push({ sortY: isoProject(gx, gy).y, draw: () => drawIsoMountain(objectPainter, gx, gy) });
                }
              }
            }
          }

          if (st.selectedTile) {
            const sp = isoProject(st.selectedTile.x, st.selectedTile.y);
            terrainPainter.polyStroke(
              [sp.x, sp.y - ISO_TH / 2, sp.x + ISO_TW / 2, sp.y, sp.x, sp.y + ISO_TH / 2, sp.x - ISO_TW / 2, sp.y],
              0xfff099,
              2,
              0.9,
            );
          }

          for (const s of st.structures) {
            if (s.x < bounds.minX || s.x > bounds.maxX || s.y < bounds.minY || s.y > bounds.maxY) continue;
            if (s.kind === 'road' || s.kind === 'bridge') continue;
            objects.push({
              sortY: isoProject(s.x, s.y).y + 0.2,
              draw: () => drawIsoStructure(objectPainter, s),
            });
          }

          for (const c of st.citizens) {
            if (c.status === 'dead') continue;
            const p = st.displayPositions.get(c.id) || { x: c.x, y: c.y, moving: false };
            if (p.x < bounds.minX || p.x > bounds.maxX || p.y < bounds.minY || p.y > bounds.maxY) continue;
            objects.push({
              sortY: isoProject(p.x, p.y).y + 0.5,
              draw: () =>
                drawIsoCitizen(
                  objectPainter,
                  c,
                  p.x,
                  p.y,
                  !reducedMotion && p.moving,
                  animClock,
                  c.id === st.selectedCitizenId,
                ),
            });
          }

          objects.sort((a, b) => a.sortY - b.sortY);
          for (const obj of objects) {
            obj.draw();
          }
        };

        app.ticker.add((ticker) => renderScene(ticker.deltaMS / 1000));
        onVisibility = () => {
          if (!pixiApp) return;
          if (document.hidden) pixiApp.ticker.stop();
          else pixiApp.ticker.start();
        };
        document.addEventListener('visibilitychange', onVisibility);
        renderScene(0);
      } catch {
        if (!disposed) setRenderMode('canvas2d');
      }
    })();

    return () => {
      disposed = true;
      if (onVisibility) document.removeEventListener('visibilitychange', onVisibility);
      if (pixiApp) {
        pixiApp.destroy(true, { children: true, texture: false });
        pixiApp = null;
      }
      if (pixiHostRef.current) {
        pixiHostRef.current.innerHTML = '';
      }
    };
  }, [renderMode]);

  // Shared Canvas2D isometric vector fallback (identical visuals when WebGL is disabled)
  useEffect(() => {
    if (renderMode !== 'canvas2d') return;
    const canvas = canvas2dRef.current;
    const container = containerRef.current;
    if (!canvas || !container) return;

    const w = container.clientWidth || 880;
    const h = container.clientHeight || 560;
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
    }
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    ctx.fillStyle = '#243934';
    ctx.fillRect(0, 0, w, h);
    ctx.save();
    ctx.translate(pan.x, pan.y);
    ctx.scale(zoom, zoom);

    const painter = makeCanvas2DPainter(ctx);
    const bounds = visibleIsoGridBounds(w, h, pan, zoom, width, height);
    const structTiles = new Set<string>();
    for (const s of structures) {
      if (s.kind !== 'road' && s.kind !== 'bridge') structTiles.add(`${s.x},${s.y}`);
    }

    const objects: Array<{ sortY: number; draw: () => void }> = [];
    for (let sum = bounds.minX + bounds.minY; sum <= bounds.maxX + bounds.maxY; sum++) {
      for (let gx = bounds.minX; gx <= bounds.maxX; gx++) {
        const gy = sum - gx;
        if (gy < bounds.minY || gy > bounds.maxY) continue;
        const t = tileLookup.get(`${gx},${gy}`);
        if (!t) continue;
        drawIsoTerrainTile(painter, t, overlay, {
          n: tileLookup.get(`${gx},${gy - 1}`),
          s: tileLookup.get(`${gx},${gy + 1}`),
          e: tileLookup.get(`${gx + 1},${gy}`),
          w: tileLookup.get(`${gx - 1},${gy}`),
          ne: tileLookup.get(`${gx + 1},${gy - 1}`),
          nw: tileLookup.get(`${gx - 1},${gy - 1}`),
          se: tileLookup.get(`${gx + 1},${gy + 1}`),
          sw: tileLookup.get(`${gx - 1},${gy + 1}`),
        });
        if (overlay === 'terrain' && !structTiles.has(`${gx},${gy}`)) {
          if (t.biome === 'forest') objects.push({ sortY: isoProject(gx, gy).y, draw: () => drawIsoTree(painter, gx, gy) });
          else if (t.biome === 'mountain') objects.push({ sortY: isoProject(gx, gy).y, draw: () => drawIsoMountain(painter, gx, gy) });
        }
      }
    }

    if (selectedTile) {
      const sp = isoProject(selectedTile.x, selectedTile.y);
      painter.polyStroke(
        [sp.x, sp.y - ISO_TH / 2, sp.x + ISO_TW / 2, sp.y, sp.x, sp.y + ISO_TH / 2, sp.x - ISO_TW / 2, sp.y],
        0xfff099,
        2,
        0.9,
      );
    }

    for (const s of structures) {
      if (s.x < bounds.minX || s.x > bounds.maxX || s.y < bounds.minY || s.y > bounds.maxY) continue;
      if (s.kind === 'road' || s.kind === 'bridge') continue;
      objects.push({ sortY: isoProject(s.x, s.y).y + 0.2, draw: () => drawIsoStructure(painter, s) });
    }
    for (const c of citizens) {
      if (c.status === 'dead') continue;
      const p = displayPositions.get(c.id) || { x: c.x, y: c.y, moving: false };
      if (p.x < bounds.minX || p.x > bounds.maxX || p.y < bounds.minY || p.y > bounds.maxY) continue;
      objects.push({
        sortY: isoProject(p.x, p.y).y + 0.5,
        draw: () => drawIsoCitizen(painter, c, p.x, p.y, false, 0, c.id === selectedCitizenId),
      });
    }
    objects.sort((a, b) => a.sortY - b.sortY);
    for (const o of objects) o.draw();
    ctx.restore();
  }, [renderMode, tileLookup, structures, citizens, displayPositions, overlay, selectedCitizenId, selectedTile, zoom, pan, width, height]);

  // Keyboard pan (WASD / Arrow keys)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement || e.target instanceof HTMLSelectElement) return;
      const step = 36;
      if (e.key === 'ArrowUp' || e.key === 'w') setPan((p) => ({ ...p, y: p.y + step }));
      else if (e.key === 'ArrowDown' || e.key === 's') setPan((p) => ({ ...p, y: p.y - step }));
      else if (e.key === 'ArrowLeft' || e.key === 'a') setPan((p) => ({ ...p, x: p.x + step }));
      else if (e.key === 'ArrowRight' || e.key === 'd') setPan((p) => ({ ...p, x: p.x - step }));
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  const handleFitWorld = () => {
    const rect = containerRef.current?.getBoundingClientRect();
    if (!rect) return;
    if (structures.length > 0) {
      const p = isoProject(structures[0].x, structures[0].y);
      setZoom(0.95);
      setPan({
        x: Math.round(rect.width / 2 - p.x * 0.95),
        y: Math.round(rect.height / 2 - p.y * 0.95),
      });
      return;
    }
    const p = isoProject(width / 2, height / 2);
    setZoom(0.5);
    setPan({ x: Math.round(rect.width / 2 - p.x * 0.5), y: Math.round(rect.height / 2 - p.y * 0.5) });
  };

  const handleClick = (e: React.MouseEvent<HTMLDivElement>) => {
    if (dragging) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const wx = (e.clientX - rect.left - pan.x) / zoom;
    const wy = (e.clientY - rect.top - pan.y) / zoom;

    // Depth-sorted citizen sprite hit check first
    const hitCitizen = citizens.find((c) => {
      if (c.status === 'dead') return false;
      const p = displayPositions.get(c.id) || { x: c.x, y: c.y, moving: false };
      const sp = isoProject(p.x, p.y);
      return Math.abs(wx - sp.x) <= 13 && wy >= sp.y - 26 && wy <= sp.y + 6;
    });
    if (hitCitizen) {
      onSelectCitizen(hitCitizen.id);
      onSelectTile({ x: hitCitizen.x, y: hitCitizen.y });
      return;
    }

    const { gx, gy } = isoUnproject(wx, wy);
    if (gx < 0 || gy < 0 || gx >= width || gy >= height) return;
    const tileCitizen = citizens.find((c) => {
      if (c.status === 'dead') return false;
      const p = displayPositions.get(c.id) || { x: c.x, y: c.y, moving: false };
      return p.x === gx && p.y === gy;
    });
    if (tileCitizen) onSelectCitizen(tileCitizen.id);
    onSelectTile({ x: gx, y: gy });
  };

  const visibleNameplates = useMemo(() => {
    if (zoom < 0.72) return [];
    const cw = containerRef.current?.clientWidth || 880;
    const ch = containerRef.current?.clientHeight || 560;
    const out: Array<{
      id: string;
      firstName: string;
      left: number;
      top: number;
      selected: boolean;
      badge: { label: string; color: string } | undefined;
    }> = [];
    for (const c of citizens) {
      if (c.status === 'dead') continue;
      const p = displayPositions.get(c.id) || { x: c.x, y: c.y, moving: false };
      const sp = isoProject(p.x, p.y);
      const left = pan.x + sp.x * zoom;
      const top = pan.y + (sp.y - 28) * zoom;
      if (left < -40 || left > cw + 40 || top < -24 || top > ch + 24) continue;
      out.push({
        id: c.id,
        firstName: c.name.split(' ')[0] || c.name,
        left,
        top,
        selected: c.id === selectedCitizenId,
        badge: activityDots.get(c.id),
      });
      if (out.length >= 28) break;
    }
    return out;
  }, [citizens, displayPositions, pan, zoom, selectedCitizenId, activityDots]);

  return (
    <div className="map-panel" ref={containerRef} data-render-mode={renderMode}>
      {settlementName && (
        <div className="map-settlement-banner" aria-label={`Settlement: ${settlementName}`}>
          <span className="map-settlement-crest" aria-hidden="true">🏘</span>
          <span>{settlementName}</span>
        </div>
      )}

      <div className="map-toolbar">
        <button type="button" onClick={() => applyZoom(zoom + 0.2)} aria-label="Zoom in">
          +
        </button>
        <button type="button" onClick={() => applyZoom(zoom - 0.2)} aria-label="Zoom out">
          -
        </button>
        <button type="button" onClick={handleFitWorld}>
          Fit
        </button>
        <span style={{ fontSize: 11, alignSelf: 'center', color: '#fdf5df' }}>{zoom.toFixed(2)}x</span>
        <select
          aria-label="Map overlay"
          value={overlay}
          onChange={(e) => {
            const val = e.target.value as 'terrain' | 'fertility' | 'ownership';
            if (onOverlayChange) onOverlayChange(val);
            window.dispatchEvent(new CustomEvent('genesis:overlay', { detail: val }));
          }}
        >
          <option value="terrain">Terrain</option>
          <option value="fertility">Soil Fertility</option>
          <option value="ownership">Ownership</option>
        </select>
      </div>

      <div
        style={{ width: '100%', height: '100%', cursor: dragging ? 'grabbing' : 'grab', position: 'relative' }}
        onWheel={(e) => {
          e.preventDefault();
          const rect = e.currentTarget.getBoundingClientRect();
          const delta = e.deltaY < 0 ? 0.15 : -0.15;
          applyZoom(zoom + delta, e.clientX - rect.left, e.clientY - rect.top);
        }}
        onMouseDown={(e) => {
          setDragging(false);
          dragStartRef.current = { x: e.clientX, y: e.clientY, px: pan.x, py: pan.y };
        }}
        onMouseMove={(e) => {
          if (!dragStartRef.current) return;
          const dx = e.clientX - dragStartRef.current.x;
          const dy = e.clientY - dragStartRef.current.y;
          if (Math.abs(dx) > 4 || Math.abs(dy) > 4) setDragging(true);
          setPan({ x: dragStartRef.current.px + dx, y: dragStartRef.current.py + dy });
        }}
        onMouseUp={() => {
          dragStartRef.current = null;
          setTimeout(() => setDragging(false), 30);
        }}
        onClick={handleClick}
      >
        {renderMode === 'pixi' ? (
          <div ref={pixiHostRef} style={{ width: '100%', height: '100%' }} />
        ) : (
          <canvas
            ref={canvas2dRef}
            aria-label="Genesis 2D world map"
            style={{ width: '100%', height: '100%', display: 'block' }}
          />
        )}

        {visibleNameplates.length > 0 && (
          <div className="map-nameplates" aria-hidden="true">
            {visibleNameplates.map((np) => (
              <div
                key={np.id}
                className={`map-nameplate ${np.selected ? 'is-selected' : ''}`}
                style={{ transform: `translate(${np.left}px, ${np.top}px) translate(-50%, -100%)` }}
              >
                {np.badge && (
                  <span
                    className="nameplate-dot"
                    style={{ background: np.badge.color }}
                    title={np.badge.label}
                  />
                )}
                <span>{np.firstName}</span>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
};
