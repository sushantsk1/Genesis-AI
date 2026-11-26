import React, { useEffect, useMemo, useRef, useState } from 'react';
import type { ActivityEvent, CitizenSummary, StructureItem, TileChunkItem } from '../types/genesis';

interface AtlasFrame {
  x: number;
  y: number;
  w: number;
  h: number;
}

interface AtlasData {
  tile_size: number;
  frames: Record<string, AtlasFrame>;
}

interface WorldCanvasProps {
  width: number;
  height: number;
  tiles: TileChunkItem[];
  structures: StructureItem[];
  citizens: CitizenSummary[];
  activity: ActivityEvent[];
  replayIndex: number;
  overlay: 'terrain' | 'fertility' | 'ownership';
  onOverlayChange?: (overlay: 'terrain' | 'fertility' | 'ownership') => void;
  selectedCitizenId: string | null;
  onSelectCitizen: (id: string | null) => void;
  onSelectTile: (pos: { x: number; y: number }) => void;
}

declare global {
  interface Window {
    __GENESIS_DISABLE_WEBGL__?: boolean;
  }
}

const BIOME_COLORS: Record<string, string> = {
  grass: '#6ab04c',
  forest: '#488a40',
  hill: '#869e5e',
  mountain: '#686870',
  river: '#3884ce',
  lake: '#3884ce',
  coast: '#dac68a',
};

const STRUCT_COLORS: Record<string, string> = {
  hut: '#c45e42',
  farm_plot: '#e2b83e',
  well: '#4ba3e3',
  granary: '#c0985e',
  communal_store: '#a87d48',
  workshop: '#8a5a4a',
  market: '#ba445c',
  road: '#b09470',
  bridge: '#9c7048',
  school: '#5276b0',
  clinic: '#d64e56',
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

function spriteNameForTile(t: TileChunkItem): string {
  if (t.has_bridge) return 'bridge';
  if (t.has_road) return 'road';
  return t.biome || 'grass';
}

function spriteNameForStructure(st: StructureItem): string {
  if (st.status === 'ruined') return 'ruin';
  return st.kind;
}

function spriteNameForCitizen(c: CitizenSummary): string {
  if (c.age_years < 13) return 'citizen_child';
  return c.reproductive_category === 'A' ? 'citizen_a' : 'citizen_b';
}

export const WorldCanvas: React.FC<WorldCanvasProps> = ({
  width,
  height,
  tiles,
  structures,
  citizens,
  activity,
  replayIndex,
  overlay,
  onOverlayChange,
  selectedCitizenId,
  onSelectCitizen,
  onSelectTile,
}) => {
  const containerRef = useRef<HTMLDivElement>(null);
  const pixiHostRef = useRef<HTMLDivElement>(null);
  const canvas2dRef = useRef<HTMLCanvasElement>(null);
  const [zoom, setZoom] = useState(1.2);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [renderMode, setRenderMode] = useState<'pixi' | 'canvas2d'>(() =>
    canUseWebGL() ? 'pixi' : 'canvas2d',
  );
  const [dragging, setDragging] = useState(false);
  const dragStartRef = useRef<{ x: number; y: number; px: number; py: number } | null>(null);
  const [centeredOnce, setCenteredOnce] = useState(false);

  // Shared loaded sprite atlas for both PixiJS and Canvas2D fallback
  const [atlasAssets, setAtlasAssets] = useState<{ img: HTMLImageElement; data: AtlasData } | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const resp = await fetch('./assets/atlas.json');
        if (!resp.ok) return;
        const data = (await resp.json()) as AtlasData;
        const img = new Image();
        img.src = './assets/atlas.png';
        await new Promise<void>((resolve, reject) => {
          img.onload = () => resolve();
          img.onerror = () => reject(new Error('atlas_image_load_failed'));
        });
        if (!cancelled) {
          setAtlasAssets({ img, data });
        }
      } catch {
        // Fallback solid palette remains active
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  // Center on settlement on first load
  useEffect(() => {
    if (!centeredOnce && structures.length > 0 && containerRef.current) {
      const rect = containerRef.current.getBoundingClientRect();
      const s = structures[0];
      const tilePx = 16 * zoom;
      setPan({
        x: Math.round((rect.width || 800) / 2 - s.x * tilePx),
        y: Math.round((rect.height || 540) / 2 - s.y * tilePx),
      });
      setCenteredOnce(true);
    }
  }, [structures, centeredOnce, zoom]);

  // Compute citizen replay positions up to replayIndex
  const displayPositions = useMemo(() => {
    const pos = new Map<string, { x: number; y: number }>();
    for (const c of citizens) {
      pos.set(c.id, { x: c.x, y: c.y });
    }
    if (activity.length > 0 && replayIndex < activity.length - 1) {
      for (let i = 0; i <= replayIndex && i < activity.length; i++) {
        const ev = activity[i];
        if (ev.actor_id && ev.type === 'CITIZEN_MOVED' && ev.tile) {
          pos.set(ev.actor_id, { x: ev.tile[0], y: ev.tile[1] });
        }
      }
    }
    return pos;
  }, [citizens, activity, replayIndex]);

  // Latest render params stored in ref for PixiJS ticker without recreating Application
  const sceneStateRef = useRef({
    tiles,
    structures,
    citizens,
    displayPositions,
    overlay,
    selectedCitizenId,
    zoom,
    pan,
    width,
    height,
  });
  sceneStateRef.current = {
    tiles,
    structures,
    citizens,
    displayPositions,
    overlay,
    selectedCitizenId,
    zoom,
    pan,
    width,
    height,
  };

  // Primary PixiJS WebGL renderer with nearest-neighbor atlas blitting & clean disposal
  useEffect(() => {
    if (renderMode !== 'pixi') return;
    const host = pixiHostRef.current;
    const container = containerRef.current;
    if (!host || !container) return;

    let disposed = false;
    let pixiApp: import('pixi.js').Application | null = null;
    let onVisibility: (() => void) | null = null;
    let frameTextures: Record<string, import('pixi.js').Texture> = {};

    (async () => {
      try {
        if (!canUseWebGL()) {
          if (!disposed) setRenderMode('canvas2d');
          return;
        }
        const PIXI = await import('pixi.js');
        if (disposed) return;

        PIXI.TextureStyle.defaultOptions.scaleMode = 'nearest';
        const w = container.clientWidth || 800;
        const h = container.clientHeight || 540;
        const app = new PIXI.Application();
        await app.init({
          width: w,
          height: h,
          background: '#141e15',
          antialias: false,
          resolution: window.devicePixelRatio || 1,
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

        if (atlasAssets) {
          const baseTex = PIXI.Texture.from(atlasAssets.img);
          for (const [fname, f] of Object.entries(atlasAssets.data.frames)) {
            frameTextures[fname] = new PIXI.Texture({
              source: baseTex.source,
              frame: new PIXI.Rectangle(f.x, f.y, f.w, f.h),
            });
          }
        }

        const worldLayer = new PIXI.Container();
        const terrainLayer = new PIXI.Container();
        const structLayer = new PIXI.Container();
        const citizenLayer = new PIXI.Container();
        const highlightGfx = new PIXI.Graphics();
        worldLayer.addChild(terrainLayer, structLayer, citizenLayer, highlightGfx);
        app.stage.addChild(worldLayer);

        const reducedMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false;
        let lastRenderKey = '';

        const renderScene = () => {
          if (disposed || document.hidden || !pixiApp) return;
          const cw = container.clientWidth || 800;
          const ch = container.clientHeight || 540;
          if (app.renderer.width !== cw || app.renderer.height !== ch) {
            app.renderer.resize(cw, ch);
          }

          const st = sceneStateRef.current;
          worldLayer.position.set(st.pan.x, st.pan.y);
          worldLayer.scale.set(st.zoom);

          const tilePx = 16 * st.zoom;
          const minX = Math.max(0, Math.floor(-st.pan.x / tilePx) - 1);
          const maxX = Math.min(st.width - 1, Math.ceil((cw - st.pan.x) / tilePx) + 1);
          const minY = Math.max(0, Math.floor(-st.pan.y / tilePx) - 1);
          const maxY = Math.min(st.height - 1, Math.ceil((ch - st.pan.y) / tilePx) + 1);

          const key = `${minX},${maxX},${minY},${maxY},${st.overlay},${st.selectedCitizenId},${st.citizens.length},${st.structures.length},${st.tiles.length},${Object.keys(frameTextures).length},${reducedMotion ? 'rm' : 'n'}`;
          if (key === lastRenderKey) return;
          lastRenderKey = key;

          terrainLayer.removeChildren();
          structLayer.removeChildren();
          citizenLayer.removeChildren();
          highlightGfx.clear();

          for (const t of st.tiles) {
            if (t.x < minX || t.x > maxX || t.y < minY || t.y > maxY) continue;
            const tex = frameTextures[spriteNameForTile(t)] || frameTextures.grass;
            if (tex) {
              const spr = new PIXI.Sprite(tex);
              spr.position.set(t.x * 16, t.y * 16);
              if (st.overlay === 'fertility') {
                const g = Math.floor(110 + (t.fertility_milli / 1000) * 145);
                spr.tint = t.biome === 'river' ? 0x66aaff : (0x60 << 16) | (g << 8) | 0x60;
              } else if (st.overlay === 'ownership') {
                spr.tint = t.owner_id ? 0xb484ec : t.settlement_id ? 0x9ad484 : 0xffffff;
              }
              terrainLayer.addChild(spr);
            } else {
              const gfx = new PIXI.Graphics();
              const col = BIOME_COLORS[t.biome] || '#6ab04c';
              gfx.rect(t.x * 16, t.y * 16, 16, 16).fill(col);
              terrainLayer.addChild(gfx);
            }
          }

          for (const s of st.structures) {
            if (s.x < minX || s.x > maxX || s.y < minY || s.y > maxY) continue;
            if (s.kind === 'road' || s.kind === 'bridge') continue;
            const tex = frameTextures[spriteNameForStructure(s)] || frameTextures.hut;
            if (tex) {
              const spr = new PIXI.Sprite(tex);
              spr.position.set(s.x * 16, s.y * 16);
              structLayer.addChild(spr);
            } else {
              const gfx = new PIXI.Graphics();
              gfx.rect(s.x * 16 + 1, s.y * 16 + 1, 14, 14).fill(STRUCT_COLORS[s.kind] || '#7e8898');
              structLayer.addChild(gfx);
            }
          }

          for (const c of st.citizens) {
            if (c.status === 'dead') continue;
            const p = st.displayPositions.get(c.id) || { x: c.x, y: c.y };
            if (p.x < minX || p.x > maxX || p.y < minY || p.y > maxY) continue;
            const tex = frameTextures[spriteNameForCitizen(c)];
            if (tex) {
              const spr = new PIXI.Sprite(tex);
              spr.position.set(p.x * 16, p.y * 16);
              citizenLayer.addChild(spr);
            } else {
              const gfx = new PIXI.Graphics();
              gfx.circle(p.x * 16 + 8, p.y * 16 + 8, 5).fill(c.reproductive_category === 'A' ? '#4a7be0' : '#d65e92');
              citizenLayer.addChild(gfx);
            }
            if (c.id === st.selectedCitizenId) {
              highlightGfx.circle(p.x * 16 + 8, p.y * 16 + 8, 9).stroke({ width: 1.5, color: 0xffe066 });
            }
          }
        };

        app.ticker.add(renderScene);
        onVisibility = () => {
          if (!pixiApp) return;
          if (document.hidden) pixiApp.ticker.stop();
          else pixiApp.ticker.start();
        };
        document.addEventListener('visibilitychange', onVisibility);
        renderScene();
      } catch {
        if (!disposed) setRenderMode('canvas2d');
      }
    })();

    return () => {
      disposed = true;
      if (onVisibility) document.removeEventListener('visibilitychange', onVisibility);
      for (const tex of Object.values(frameTextures)) {
        tex.destroy(false);
      }
      frameTextures = {};
      if (pixiApp) {
        pixiApp.destroy(true, { children: true, texture: false });
        pixiApp = null;
      }
      if (pixiHostRef.current) {
        pixiHostRef.current.innerHTML = '';
      }
    };
  }, [renderMode, atlasAssets]);

  // Canvas2D sprite-atlas fallback when WebGL is unavailable
  useEffect(() => {
    if (renderMode !== 'canvas2d') return;
    const canvas = canvas2dRef.current;
    const container = containerRef.current;
    if (!canvas || !container) return;

    let rafId = 0;
    let lastDraw = 0;
    const reducedMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false;

    const drawFrame = (ts: number) => {
      if (document.hidden) return;
      if (ts - lastDraw < (reducedMotion ? 250 : 33)) {
        rafId = requestAnimationFrame(drawFrame);
        return;
      }
      lastDraw = ts;
      const w = container.clientWidth || 800;
      const h = container.clientHeight || 540;
      if (canvas.width !== w || canvas.height !== h) {
        canvas.width = w;
        canvas.height = h;
      }
      const ctx = canvas.getContext('2d');
      if (!ctx) return;

      ctx.imageSmoothingEnabled = false;
      ctx.fillStyle = '#141e15';
      ctx.fillRect(0, 0, w, h);

      const tilePx = 16 * zoom;
      const minX = Math.max(0, Math.floor(-pan.x / tilePx) - 1);
      const maxX = Math.min(width - 1, Math.ceil((w - pan.x) / tilePx) + 1);
      const minY = Math.max(0, Math.floor(-pan.y / tilePx) - 1);
      const maxY = Math.min(height - 1, Math.ceil((h - pan.y) / tilePx) + 1);

      const drawAtlasSprite = (name: string, dx: number, dy: number, sz: number): boolean => {
        if (!atlasAssets) return false;
        const fr = atlasAssets.data.frames[name];
        if (!fr) return false;
        ctx.drawImage(atlasAssets.img, fr.x, fr.y, fr.w, fr.h, dx, dy, sz, sz);
        return true;
      };

      for (const t of tiles) {
        if (t.x < minX || t.x > maxX || t.y < minY || t.y > maxY) continue;
        const sx = Math.floor(pan.x + t.x * tilePx);
        const sy = Math.floor(pan.y + t.y * tilePx);
        const sz = Math.ceil(tilePx);

        if (overlay === 'fertility') {
          const g = Math.floor(60 + (t.fertility_milli / 1000) * 170);
          ctx.fillStyle = t.biome === 'river' ? '#3884ce' : `rgb(80, ${g}, 65)`;
          ctx.fillRect(sx, sy, sz, sz);
        } else if (overlay === 'ownership') {
          ctx.fillStyle = t.owner_id ? '#9e6ed6' : t.settlement_id ? '#6a9658' : BIOME_COLORS[t.biome] || '#6ab04c';
          ctx.fillRect(sx, sy, sz, sz);
        } else if (!drawAtlasSprite(spriteNameForTile(t), sx, sy, sz)) {
          ctx.fillStyle = t.has_bridge ? '#9c7048' : t.has_road ? '#b09470' : BIOME_COLORS[t.biome] || '#6ab04c';
          ctx.fillRect(sx, sy, sz, sz);
        }
      }

      for (const st of structures) {
        if (st.x < minX || st.x > maxX || st.y < minY || st.y > maxY) continue;
        if (st.kind === 'road' || st.kind === 'bridge') continue;
        const sx = Math.floor(pan.x + st.x * tilePx);
        const sy = Math.floor(pan.y + st.y * tilePx);
        const sz = Math.max(4, Math.floor(tilePx));
        if (!drawAtlasSprite(spriteNameForStructure(st), sx, sy, sz)) {
          ctx.fillStyle = st.status === 'ruined' ? '#6c6862' : STRUCT_COLORS[st.kind] || '#7e8898';
          ctx.fillRect(sx + 1, sy + 1, sz - 2, sz - 2);
          ctx.strokeStyle = '#241e18';
          ctx.lineWidth = 1;
          ctx.strokeRect(sx + 1, sy + 1, sz - 2, sz - 2);
        }
      }

      for (const c of citizens) {
        if (c.status === 'dead') continue;
        const p = displayPositions.get(c.id) || { x: c.x, y: c.y };
        if (p.x < minX || p.x > maxX || p.y < minY || p.y > maxY) continue;
        const sx = Math.floor(pan.x + p.x * tilePx);
        const sy = Math.floor(pan.y + p.y * tilePx);
        const sz = Math.max(6, Math.floor(tilePx));
        if (!drawAtlasSprite(spriteNameForCitizen(c), sx, sy, sz)) {
          const cx = Math.floor(pan.x + (p.x + 0.5) * tilePx);
          const cy = Math.floor(pan.y + (p.y + 0.5) * tilePx);
          const r = Math.max(3, Math.floor(tilePx * 0.34));
          ctx.beginPath();
          ctx.arc(cx, cy, r, 0, Math.PI * 2);
          ctx.fillStyle = c.reproductive_category === 'A' ? '#4a7be0' : '#d65e92';
          ctx.fill();
        }
        if (c.id === selectedCitizenId) {
          const cx = Math.floor(pan.x + (p.x + 0.5) * tilePx);
          const cy = Math.floor(pan.y + (p.y + 0.5) * tilePx);
          ctx.beginPath();
          ctx.arc(cx, cy, Math.max(6, Math.floor(tilePx * 0.55)), 0, Math.PI * 2);
          ctx.lineWidth = 2;
          ctx.strokeStyle = '#ffe066';
          ctx.stroke();
        }
      }
    };

    const onVisibility = () => {
      if (!document.hidden) {
        rafId = requestAnimationFrame(drawFrame);
      }
    };
    document.addEventListener('visibilitychange', onVisibility);
    rafId = requestAnimationFrame(drawFrame);
    return () => {
      cancelAnimationFrame(rafId);
      document.removeEventListener('visibilitychange', onVisibility);
    };
  }, [renderMode, atlasAssets, tiles, structures, citizens, displayPositions, overlay, selectedCitizenId, zoom, pan, width, height]);

  // Keyboard pan (WASD / Arrow keys)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement || e.target instanceof HTMLSelectElement) return;
      const step = 32;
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
    const fitZoom = Math.max(0.5, Math.min(4, Math.min(rect.width / (width * 16), rect.height / (height * 16))));
    setZoom(Number(fitZoom.toFixed(2)));
    setPan({ x: 0, y: 0 });
  };

  const handleClick = (e: React.MouseEvent<HTMLDivElement>) => {
    if (dragging) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const wx = Math.floor((e.clientX - rect.left - pan.x) / (16 * zoom));
    const wy = Math.floor((e.clientY - rect.top - pan.y) / (16 * zoom));
    if (wx < 0 || wy < 0 || wx >= width || wy >= height) return;

    const hitCitizen = citizens.find((c) => {
      if (c.status === 'dead') return false;
      const p = displayPositions.get(c.id) || { x: c.x, y: c.y };
      return p.x === wx && p.y === wy;
    });
    if (hitCitizen) {
      onSelectCitizen(hitCitizen.id);
    }
    onSelectTile({ x: wx, y: wy });
  };

  return (
    <div className="map-panel" ref={containerRef} data-render-mode={renderMode}>
      <div className="map-toolbar">
        <button type="button" onClick={() => setZoom((z) => Math.min(4, Number((z + 0.25).toFixed(2))))} aria-label="Zoom in">
          +
        </button>
        <button type="button" onClick={() => setZoom((z) => Math.max(0.5, Number((z - 0.25).toFixed(2))))} aria-label="Zoom out">
          -
        </button>
        <button type="button" onClick={handleFitWorld}>
          Fit
        </button>
        <span style={{ fontSize: 11, alignSelf: 'center', color: '#cfd4e6' }}>{zoom.toFixed(2)}x</span>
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
          const delta = e.deltaY < 0 ? 0.15 : -0.15;
          setZoom((z) => Math.max(0.5, Math.min(4, Number((z + delta).toFixed(2)))));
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
      </div>
    </div>
  );
};
