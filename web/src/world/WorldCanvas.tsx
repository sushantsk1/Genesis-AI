import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { ActivityEvent, CitizenSummary, StructureItem, TileChunkItem } from '../types/genesis';
import {
  computeReplaySnapshot,
  formatActivityLine,
  getPhaseLighting,
  resolveActivityMeta,
  type FloatingCallout,
} from './activityReplay';
import {
  drawAmbientBirds,
  drawChimneySmoke,
  drawCloudShadows,
  drawFireflies,
  drawParticles,
  drawWeatherScreenEffect,
  spawnEventBurst,
  stepParticles,
  type AmbientParticle,
} from './ambientEffects';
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
import { MiniMap } from './MiniMap';

interface WorldCanvasProps {
  width: number;
  height: number;
  tiles: TileChunkItem[];
  structures: StructureItem[];
  citizens: CitizenSummary[];
  activity: ActivityEvent[];
  worldPhase: string;
  weatherPattern: string;
  replayIndex: number;
  replayPlaying?: boolean;
  overlay: 'terrain' | 'fertility' | 'ownership';
  onOverlayChange?: (overlay: 'terrain' | 'fertility' | 'ownership') => void;
  selectedCitizenId: string | null;
  selectedStructureId?: string | null;
  selectedTile?: { x: number; y: number } | null;
  followCitizenId?: string | null;
  forceDaylight?: boolean;
  onToggleForceDaylight?: () => void;
  settlementName?: string;
  onSelectCitizen: (id: string | null) => void;
  onSelectStructure?: (id: string | null) => void;
  onSelectTile: (pos: { x: number; y: number }) => void;
  onFollowCitizen?: (id: string | null) => void;
}

declare global {
  interface Window {
    __GENESIS_DISABLE_WEBGL__?: boolean;
  }
}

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
    rect(x, y, w, h, fill, alpha = 1) {
      gfx.rect(x, y, w, h).fill({ color: fill, alpha });
    },
    roundRect(x, y, w, h, r, fill, alpha = 1) {
      gfx.roundRect(x, y, w, h, r).fill({ color: fill, alpha });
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

interface SmoothCitizenTrack {
  x: number;
  y: number;
  facingX: number;
  moving: boolean;
}

export const WorldCanvas: React.FC<WorldCanvasProps> = ({
  width,
  height,
  tiles,
  structures,
  citizens,
  activity,
  worldPhase,
  weatherPattern,
  replayIndex,
  replayPlaying = false,
  overlay,
  onOverlayChange,
  selectedCitizenId,
  selectedStructureId = null,
  selectedTile = null,
  followCitizenId = null,
  forceDaylight = false,
  onToggleForceDaylight,
  settlementName,
  onSelectCitizen,
  onSelectStructure,
  onSelectTile,
  onFollowCitizen,
}) => {
  const containerRef = useRef<HTMLDivElement>(null);
  const pixiHostRef = useRef<HTMLDivElement>(null);
  const canvas2dRef = useRef<HTMLCanvasElement>(null);
  const [zoom, setZoom] = useState(1.25);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [containerSize, setContainerSize] = useState({ cw: 880, ch: 560 });
  const [renderMode, setRenderMode] = useState<'pixi' | 'canvas2d'>(() =>
    canUseWebGL() ? 'pixi' : 'canvas2d',
  );
  const [dragging, setDragging] = useState(false);
  const dragStartRef = useRef<{ x: number; y: number; px: number; py: number } | null>(null);
  const [centeredOnce, setCenteredOnce] = useState(false);
  const [hoverInfo, setHoverInfo] = useState<{
    left: number;
    top: number;
    title: string;
    subtitle: string;
    gx: number;
    gy: number;
    citizenId?: string;
  } | null>(null);
  const [callouts, setCallouts] = useState<Array<{
    id: string;
    left: number;
    top: number;
    icon: string;
    label: string;
    color: string;
    opacity: number;
  }>>([]);

  // Continuous animation state (kept in refs for 0 React re-render overhead during frame ticks)
  const smoothPosRef = useRef<Map<string, SmoothCitizenTrack>>(new Map());
  const particlesRef = useRef<AmbientParticle[]>([]);
  const calloutListRef = useRef<FloatingCallout[]>([]);
  const lastProcessedIdxRef = useRef<number>(-1);
  const animClockRef = useRef(0);
  const panTargetRef = useRef<{ x: number; y: number } | null>(null);
  const viewRef = useRef({ zoom, pan });
  viewRef.current = { zoom, pan };

  const citizenNames = useMemo(() => {
    const m = new Map<string, string>();
    for (const c of citizens) m.set(c.id, c.name);
    return m;
  }, [citizens]);

  const tileLookup = useMemo(() => {
    const map = new Map<string, TileChunkItem>();
    for (const t of tiles) map.set(`${t.x},${t.y}`, t);
    return map;
  }, [tiles]);

  const structureLookup = useMemo(() => {
    const map = new Map<string, StructureItem>();
    for (const s of structures) {
      if (s.kind !== 'road' && s.kind !== 'bridge') map.set(`${s.x},${s.y}`, s);
    }
    return map;
  }, [structures]);

  // Real replay snapshot (strictly derived from recorded events)
  const replaySnap = useMemo(
    () => computeReplaySnapshot(citizens, activity, replayIndex),
    [citizens, activity, replayIndex],
  );

  const effectivePhase = replayPlaying && replaySnap.activePhase ? replaySnap.activePhase : worldPhase;
  const lighting = useMemo(
    () => getPhaseLighting(effectivePhase, forceDaylight),
    [effectivePhase, forceDaylight],
  );

  const liveTickerText = useMemo(
    () => formatActivityLine(replaySnap.currentEvent, citizenNames),
    [replaySnap.currentEvent, citizenNames],
  );

  const applyZoom = useCallback((nextZoom: number, anchorX?: number, anchorY?: number) => {
    panTargetRef.current = null;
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
  }, []);

  const jumpToGrid = useCallback((gx: number, gy: number, instant = false) => {
    const rect = containerRef.current?.getBoundingClientRect();
    const cw = rect?.width || 880;
    const ch = rect?.height || 560;
    const p = isoProject(gx, gy);
    const z = viewRef.current.zoom;
    const nextPan = {
      x: Math.round(cw / 2 - p.x * z),
      y: Math.round(ch / 2 - p.y * z),
    };
    if (instant) {
      panTargetRef.current = null;
      setPan(nextPan);
    } else {
      panTargetRef.current = nextPan;
    }
  }, []);

  // Measure container cleanly for minimap & overlays
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const updateSize = () => {
      setContainerSize({ cw: el.clientWidth || 880, ch: el.clientHeight || 560 });
    };
    updateSize();
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(updateSize) : null;
    ro?.observe(el);
    window.addEventListener('resize', updateSize);
    return () => {
      ro?.disconnect();
      window.removeEventListener('resize', updateSize);
    };
  }, []);

  // Center tightly on settlement core on initial load
  useEffect(() => {
    if (!centeredOnce && structures.length > 0 && containerRef.current) {
      const rect = containerRef.current.getBoundingClientRect();
      const s = structures.find((x) => x.kind === 'market' || x.kind === 'well') || structures[0];
      const p = isoProject(s.x, s.y);
      setPan({
        x: Math.round((rect.width || 880) / 2 - p.x * zoom),
        y: Math.round((rect.height || 560) / 2 - p.y * zoom),
      });
      setCenteredOnce(true);
    }
  }, [structures, centeredOnce, zoom]);

  // Listen for Chronicle/Gazette "focus tile" requests
  useEffect(() => {
    const onFocusTile = (e: Event) => {
      const ce = e as CustomEvent<{ x: number; y: number }>;
      if (ce.detail && typeof ce.detail.x === 'number' && typeof ce.detail.y === 'number') {
        jumpToGrid(ce.detail.x, ce.detail.y, false);
      }
    };
    window.addEventListener('genesis:focus-tile', onFocusTile);
    return () => window.removeEventListener('genesis:focus-tile', onFocusTile);
  }, [jumpToGrid]);

  // Trigger real particle bursts & floating callout pills when replayIndex steps onto a new real event
  useEffect(() => {
    if (activity.length === 0) return;
    const prev = lastProcessedIdxRef.current;
    lastProcessedIdxRef.current = replayIndex;
    if (prev === -1 || Math.abs(replayIndex - prev) > 6) {
      // On large scrub jumps or initial load, snap smooth citizen tracks to avoid zooming across map
      for (const c of citizens) {
        const tp = replaySnap.positions.get(c.id) || { x: c.x, y: c.y };
        const existing = smoothPosRef.current.get(c.id);
        smoothPosRef.current.set(c.id, {
          x: tp.x,
          y: tp.y,
          facingX: existing?.facingX ?? 1,
          moving: false,
        });
      }
      return;
    }

    const start = Math.min(prev + 1, replayIndex);
    for (let i = start; i <= replayIndex; i++) {
      const ev = activity[i];
      if (!ev) continue;
      const meta = resolveActivityMeta(ev);
      if (!meta || meta.pose === 'walking' || meta.priority < 2) continue;

      const actorPos = (ev.actor_id && replaySnap.positions.get(ev.actor_id)) || null;
      const gx = ev.tile ? ev.tile[0] : actorPos?.x;
      const gy = ev.tile ? ev.tile[1] : actorPos?.y;
      if (gx === undefined || gy === undefined) continue;

      if (meta.burstKind) {
        spawnEventBurst(particlesRef.current, gx, gy, meta.burstKind);
      }
      calloutListRef.current.push({
        id: `${ev.id}-${i}`,
        actorId: ev.actor_id,
        gx,
        gy,
        label: meta.label,
        icon: meta.icon,
        color: meta.color,
        age: 0,
        duration: 2.3,
      });
      if (calloutListRef.current.length > 10) {
        calloutListRef.current.shift();
      }
    }
  }, [replayIndex, activity, citizens, replaySnap.positions]);

  const sceneStateRef = useRef({
    tiles,
    tileLookup,
    structureLookup,
    structures,
    citizens,
    replaySnap,
    lighting,
    effectivePhase,
    weatherPattern,
    overlay,
    selectedCitizenId,
    selectedStructureId,
    selectedTile,
    followCitizenId,
    hoveredTile: null as { gx: number; gy: number } | null,
    hoveredCitizenId: null as string | null,
    replayPlaying,
    zoom,
    pan,
    width,
    height,
  });
  sceneStateRef.current = {
    tiles,
    tileLookup,
    structureLookup,
    structures,
    citizens,
    replaySnap,
    lighting,
    effectivePhase,
    weatherPattern,
    overlay,
    selectedCitizenId,
    selectedStructureId,
    selectedTile,
    followCitizenId,
    hoveredTile: hoverInfo ? { gx: hoverInfo.gx, gy: hoverInfo.gy } : null,
    hoveredCitizenId: hoverInfo?.citizenId ?? null,
    replayPlaying,
    zoom,
    pan,
    width,
    height,
  };

  // Shared helper advancing smooth citizen positions, particles, callouts, and camera follow/glide
  const stepDynamicState = (dtRaw: number) => {
    const dt = Math.min(0.08, Math.max(0.001, dtRaw));
    const st = sceneStateRef.current;
    animClockRef.current += dt;

    // 1. Smooth tile-to-tile walking interpolation (no snap teleporting!)
    const lerpSpeed = st.replayPlaying ? 5.2 : 8.5;
    const blend = 1 - Math.exp(-lerpSpeed * dt);
    for (const c of st.citizens) {
      if (c.status === 'dead') continue;
      const target = st.replaySnap.positions.get(c.id) || { x: c.x, y: c.y };
      const cur = smoothPosRef.current.get(c.id);
      if (!cur) {
        smoothPosRef.current.set(c.id, { x: target.x, y: target.y, facingX: 1, moving: false });
        continue;
      }
      const dx = target.x - cur.x;
      const dy = target.y - cur.y;
      const dist = Math.hypot(dx, dy);
      if (dist < 0.025) {
        cur.x = target.x;
        cur.y = target.y;
        cur.moving = false;
      } else {
        const screenDx = dx - dy;
        if (Math.abs(screenDx) > 0.01) cur.facingX = screenDx >= 0 ? 1 : -1;
        cur.x += dx * blend;
        cur.y += dy * blend;
        cur.moving = true;
      }
    }

    // 2. Step event particle bursts
    stepParticles(particlesRef.current, dt);

    // 3. Step floating world-space callouts & push lightweight overlay positions
    if (calloutListRef.current.length > 0) {
      for (let i = calloutListRef.current.length - 1; i >= 0; i--) {
        const co = calloutListRef.current[i];
        co.age += dt;
        if (co.age >= co.duration) calloutListRef.current.splice(i, 1);
      }
    }

    // 4. Camera follow / smooth pan-to-event
    const { zoom: curZ, pan: curPan } = viewRef.current;
    if (st.followCitizenId) {
      const track = smoothPosRef.current.get(st.followCitizenId);
      if (track && containerRef.current) {
        const sp = isoProject(track.x, track.y);
        const targetPanX = containerRef.current.clientWidth / 2 - sp.x * curZ;
        const targetPanY = containerRef.current.clientHeight / 2 - sp.y * curZ;
        if (Math.hypot(targetPanX - curPan.x, targetPanY - curPan.y) > 1.5) {
          setPan({
            x: curPan.x + (targetPanX - curPan.x) * Math.min(1, dt * 6),
            y: curPan.y + (targetPanY - curPan.y) * Math.min(1, dt * 6),
          });
        }
      }
    } else if (panTargetRef.current) {
      const tgt = panTargetRef.current;
      const dist = Math.hypot(tgt.x - curPan.x, tgt.y - curPan.y);
      if (dist < 2) {
        panTargetRef.current = null;
        setPan(tgt);
      } else {
        setPan({
          x: curPan.x + (tgt.x - curPan.x) * Math.min(1, dt * 7),
          y: curPan.y + (tgt.y - curPan.y) * Math.min(1, dt * 7),
        });
      }
    }

    return dt;
  };

  // Sync floating callouts cleanly at ~15Hz (only when non-empty)
  useEffect(() => {
    const id = window.setInterval(() => {
      if (calloutListRef.current.length === 0) {
        setCallouts((prev) => (prev.length === 0 ? prev : []));
        return;
      }
      const { pan: curPan, zoom: curZoom } = viewRef.current;
      const next = calloutListRef.current.map((co) => {
        const track = co.actorId ? smoothPosRef.current.get(co.actorId) : null;
        const sp = isoProject(track ? track.x : co.gx, track ? track.y : co.gy);
        const t = co.age / co.duration;
        const floatY = -50 - t * 24;
        const opacity = t < 0.15 ? t / 0.15 : t > 0.72 ? (1 - t) / 0.28 : 1;
        return {
          id: co.id,
          left: curPan.x + sp.x * curZoom,
          top: curPan.y + (sp.y + floatY) * curZoom,
          icon: co.icon,
          label: co.label,
          color: co.color,
          opacity: Math.max(0, Math.min(1, opacity)),
        };
      });
      setCallouts(next);
    }, 66);
    return () => window.clearInterval(id);
  }, []);

  // Core shared frame drawing routine (identical visuals for PixiJS WebGL & Canvas2D!)
  const drawFrame = (
    terrainPainter: IsoPainter,
    objectPainter: IsoPainter,
    screenPainter: IsoPainter,
    cw: number,
    ch: number,
    reducedMotion: boolean,
  ) => {
    const st = sceneStateRef.current;
    const animT = reducedMotion ? 0 : animClockRef.current;
    const bounds = visibleIsoGridBounds(cw, ch, st.pan, st.zoom, st.width, st.height);
    const isNight = st.effectivePhase === 'NIGHT';

    // Painter's diagonal order for seamless isometric ground tiles
    const objects: Array<{ sortY: number; draw: () => void }> = [];
    for (let sum = bounds.minX + bounds.minY; sum <= bounds.maxX + bounds.maxY; sum++) {
      for (let gx = bounds.minX; gx <= bounds.maxX; gx++) {
        const gy = sum - gx;
        if (gy < bounds.minY || gy > bounds.maxY) continue;
        const t = st.tileLookup.get(`${gx},${gy}`);
        if (!t) continue;
        drawIsoTerrainTile(
          terrainPainter,
          t,
          st.overlay,
          {
            n: st.tileLookup.get(`${gx},${gy - 1}`),
            s: st.tileLookup.get(`${gx},${gy + 1}`),
            e: st.tileLookup.get(`${gx + 1},${gy}`),
            w: st.tileLookup.get(`${gx - 1},${gy}`),
            ne: st.tileLookup.get(`${gx + 1},${gy - 1}`),
            nw: st.tileLookup.get(`${gx - 1},${gy - 1}`),
            se: st.tileLookup.get(`${gx + 1},${gy + 1}`),
            sw: st.tileLookup.get(`${gx - 1},${gy + 1}`),
          },
          animT,
        );
        if (st.overlay === 'terrain' && !st.structureLookup.has(`${gx},${gy}`)) {
          if (t.biome === 'forest') {
            objects.push({
              sortY: isoProject(gx, gy).y,
              draw: () => drawIsoTree(objectPainter, gx, gy, animT, st.lighting),
            });
          } else if (t.biome === 'mountain') {
            objects.push({
              sortY: isoProject(gx, gy).y,
              draw: () => drawIsoMountain(objectPainter, gx, gy),
            });
          }
        }
      }
    }

    // Hover & selected tile highlights
    if (st.hoveredTile && !st.hoveredCitizenId) {
      const hp = isoProject(st.hoveredTile.gx, st.hoveredTile.gy);
      terrainPainter.polyStroke(
        [hp.x, hp.y - ISO_TH / 2, hp.x + ISO_TW / 2, hp.y, hp.x, hp.y + ISO_TH / 2, hp.x - ISO_TW / 2, hp.y],
        0xffffff,
        1.4,
        0.55,
      );
    }
    if (st.selectedTile) {
      const sp = isoProject(st.selectedTile.x, st.selectedTile.y);
      terrainPainter.polyStroke(
        [sp.x, sp.y - ISO_TH / 2, sp.x + ISO_TW / 2, sp.y, sp.x, sp.y + ISO_TH / 2, sp.x - ISO_TW / 2, sp.y],
        0xfff099,
        2,
        0.92,
      );
    }

    // Structures
    for (const s of st.structures) {
      if (s.x < bounds.minX - 1 || s.x > bounds.maxX + 1 || s.y < bounds.minY - 1 || s.y > bounds.maxY + 1) continue;
      if (s.kind === 'road' || s.kind === 'bridge') continue;
      objects.push({
        sortY: isoProject(s.x, s.y).y + 0.2,
        draw: () =>
          drawIsoStructure(objectPainter, s, animT, st.lighting, s.id === st.selectedStructureId),
      });
    }

    // Living citizens with smooth positions, facing, and real action tool animations
    for (const c of st.citizens) {
      if (c.status === 'dead') continue;
      const track = smoothPosRef.current.get(c.id);
      const fallback = st.replaySnap.positions.get(c.id) || { x: c.x, y: c.y };
      const px = track ? track.x : fallback.x;
      const py = track ? track.y : fallback.y;
      if (px < bounds.minX - 1 || px > bounds.maxX + 1 || py < bounds.minY - 1 || py > bounds.maxY + 1) continue;
      const badgeEntry = st.replaySnap.badges.get(c.id);
      const isMoving = !reducedMotion && Boolean(track?.moving);
      objects.push({
        sortY: isoProject(px, py).y + 0.5,
        draw: () =>
          drawIsoCitizen(objectPainter, c, px, py, isMoving, animT, c.id === st.selectedCitizenId, {
            pose: badgeEntry?.meta.pose ?? 'idle',
            facingX: track?.facingX ?? 1,
            hovered: c.id === st.hoveredCitizenId,
            lighting: st.lighting,
          }),
      });
    }

    objects.sort((a, b) => a.sortY - b.sortY);
    for (const obj of objects) obj.draw();

    // World-space ambient life (smoke, particles, cloud shadows, birds, fireflies)
    const centerWorldX = (cw / 2 - st.pan.x) / st.zoom;
    const centerWorldY = (ch / 2 - st.pan.y) / st.zoom;
    if (!reducedMotion) {
      drawChimneySmoke(objectPainter, st.structures, animT, bounds, isNight ? 1.25 : 0.95);
      drawParticles(objectPainter, particlesRef.current);
      drawCloudShadows(objectPainter, centerWorldX, centerWorldY, Math.max(cw, ch) / st.zoom, animT, st.weatherPattern);
      drawAmbientBirds(objectPainter, centerWorldX, centerWorldY, animT, isNight);
      if (st.lighting.fireflies) {
        drawFireflies(objectPainter, centerWorldX, centerWorldY, animT);
      }
    }

    // Screen-space time-of-day atmospheric tint + weather particles
    if (st.lighting.tintAlpha > 0.01) {
      screenPainter.poly([0, 0, cw, 0, cw, ch, 0, ch], st.lighting.tintColor, st.lighting.tintAlpha);
    }
    if (!reducedMotion) {
      drawWeatherScreenEffect(screenPainter, cw, ch, animT, st.weatherPattern, isNight);
    }
  };

  // Primary PixiJS WebGL living isometric renderer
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
          background: 0x20332e,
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
        const screenGfx = new PIXI.Graphics();
        worldLayer.addChild(terrainGfx, objectGfx);
        app.stage.addChild(worldLayer, screenGfx);

        const terrainPainter = makePixiPainter(terrainGfx);
        const objectPainter = makePixiPainter(objectGfx);
        const screenPainter = makePixiPainter(screenGfx);

        const reducedMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false;
        let lastStaticKey = '';

        const renderScene = (deltaSeconds: number) => {
          if (disposed || document.hidden || !pixiApp) return;
          const cw = container.clientWidth || 880;
          const ch = container.clientHeight || 560;
          if (app.renderer.width !== cw || app.renderer.height !== ch) {
            app.renderer.resize(cw, ch);
          }

          stepDynamicState(deltaSeconds);

          const st = sceneStateRef.current;
          worldLayer.position.set(st.pan.x, st.pan.y);
          worldLayer.scale.set(st.zoom);

          if (reducedMotion) {
            const key = `${cw},${ch},${st.pan.x},${st.pan.y},${st.zoom.toFixed(2)},${st.overlay},${st.selectedCitizenId},${st.selectedStructureId},${st.selectedTile?.x ?? -1},${st.selectedTile?.y ?? -1},${st.replaySnap.currentEvent?.seq ?? -1},${st.effectivePhase}`;
            if (key === lastStaticKey) return;
            lastStaticKey = key;
          }

          terrainGfx.clear();
          objectGfx.clear();
          screenGfx.clear();

          drawFrame(terrainPainter, objectPainter, screenPainter, cw, ch, reducedMotion);
        };

        app.ticker.add((ticker) => renderScene(ticker.deltaMS / 1000));
        onVisibility = () => {
          if (!pixiApp) return;
          if (document.hidden) pixiApp.ticker.stop();
          else pixiApp.ticker.start();
        };
        document.addEventListener('visibilitychange', onVisibility);
        renderScene(0.016);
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
      if (pixiHostRef.current) pixiHostRef.current.innerHTML = '';
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [renderMode]);

  // Shared Canvas2D living isometric fallback (identical animated visuals when WebGL is disabled)
  useEffect(() => {
    if (renderMode !== 'canvas2d') return;
    const canvas = canvas2dRef.current;
    const container = containerRef.current;
    if (!canvas || !container) return;

    const reducedMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false;
    let rafId = 0;
    let lastTs = performance.now();
    let disposed = false;

    const renderLoop = (now: number) => {
      if (disposed) return;
      const dt = (now - lastTs) / 1000;
      lastTs = now;

      if (!document.hidden) {
        const w = container.clientWidth || 880;
        const h = container.clientHeight || 560;
        if (canvas.width !== w || canvas.height !== h) {
          canvas.width = w;
          canvas.height = h;
        }
        const ctx = canvas.getContext('2d');
        if (ctx) {
          stepDynamicState(dt);
          const st = sceneStateRef.current;
          ctx.fillStyle = '#20332e';
          ctx.fillRect(0, 0, w, h);

          const painter = makeCanvas2DPainter(ctx);
          ctx.save();
          ctx.translate(st.pan.x, st.pan.y);
          ctx.scale(st.zoom, st.zoom);

          // Screen painter runs without transform below
          const noopScreen: IsoPainter = {
            poly() {}, polyStroke() {}, ellipse() {}, circle() {}, rect() {}, roundRect() {}, line() {},
          };
          drawFrame(painter, painter, noopScreen, w, h, reducedMotion);
          ctx.restore();

          if (st.lighting.tintAlpha > 0.01) {
            painter.poly([0, 0, w, 0, w, h, 0, h], st.lighting.tintColor, st.lighting.tintAlpha);
          }
          if (!reducedMotion) {
            drawWeatherScreenEffect(painter, w, h, animClockRef.current, st.weatherPattern, st.effectivePhase === 'NIGHT');
          }
        }
      }

      if (!reducedMotion) {
        rafId = window.requestAnimationFrame(renderLoop);
      }
    };

    rafId = window.requestAnimationFrame(renderLoop);
    return () => {
      disposed = true;
      window.cancelAnimationFrame(rafId);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [renderMode, replayIndex, overlay, selectedCitizenId, selectedStructureId, selectedTile, zoom, pan, forceDaylight]);

  // Keyboard pan (WASD / Arrow keys)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement || e.target instanceof HTMLSelectElement) return;
      const step = 36;
      if (e.key === 'ArrowUp' || e.key === 'w') {
        panTargetRef.current = null;
        onFollowCitizen?.(null);
        setPan((p) => ({ ...p, y: p.y + step }));
      } else if (e.key === 'ArrowDown' || e.key === 's') {
        panTargetRef.current = null;
        onFollowCitizen?.(null);
        setPan((p) => ({ ...p, y: p.y - step }));
      } else if (e.key === 'ArrowLeft' || e.key === 'a') {
        panTargetRef.current = null;
        onFollowCitizen?.(null);
        setPan((p) => ({ ...p, x: p.x + step }));
      } else if (e.key === 'ArrowRight' || e.key === 'd') {
        panTargetRef.current = null;
        onFollowCitizen?.(null);
        setPan((p) => ({ ...p, x: p.x - step }));
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onFollowCitizen]);

  const handleFitWorld = () => {
    panTargetRef.current = null;
    onFollowCitizen?.(null);
    const rect = containerRef.current?.getBoundingClientRect();
    if (!rect) return;
    if (structures.length > 0) {
      const s = structures.find((x) => x.kind === 'market' || x.kind === 'well') || structures[0];
      const p = isoProject(s.x, s.y);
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

  const findCitizenAt = (wx: number, wy: number): CitizenSummary | undefined =>
    citizens.find((c) => {
      if (c.status === 'dead') return false;
      const tr = smoothPosRef.current.get(c.id);
      const p = tr || replaySnap.positions.get(c.id) || { x: c.x, y: c.y };
      const sp = isoProject(p.x, p.y);
      return Math.abs(wx - sp.x) <= 13 && wy >= sp.y - 26 && wy <= sp.y + 6;
    });

  const handleClick = (e: React.MouseEvent<HTMLDivElement>) => {
    if (dragging) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const wx = (e.clientX - rect.left - pan.x) / zoom;
    const wy = (e.clientY - rect.top - pan.y) / zoom;

    const hitCitizen = findCitizenAt(wx, wy);
    if (hitCitizen) {
      onSelectCitizen(hitCitizen.id);
      onSelectTile({ x: hitCitizen.x, y: hitCitizen.y });
      return;
    }

    const { gx, gy } = isoUnproject(wx, wy);
    if (gx < 0 || gy < 0 || gx >= width || gy >= height) return;

    const hitStruct = structureLookup.get(`${gx},${gy}`);
    if (hitStruct && onSelectStructure) {
      onSelectStructure(hitStruct.id);
      onSelectTile({ x: gx, y: gy });
      return;
    }

    const tileCitizen = citizens.find((c) => {
      if (c.status === 'dead') return false;
      const p = replaySnap.positions.get(c.id) || { x: c.x, y: c.y };
      return p.x === gx && p.y === gy;
    });
    if (tileCitizen) onSelectCitizen(tileCitizen.id);
    else if (onSelectStructure) onSelectStructure(null);
    onSelectTile({ x: gx, y: gy });
  };

  const handleDoubleClick = (e: React.MouseEvent<HTMLDivElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const wx = (e.clientX - rect.left - pan.x) / zoom;
    const wy = (e.clientY - rect.top - pan.y) / zoom;
    const hitCitizen = findCitizenAt(wx, wy);
    if (hitCitizen && onFollowCitizen) {
      onSelectCitizen(hitCitizen.id);
      onFollowCitizen(followCitizenId === hitCitizen.id ? null : hitCitizen.id);
    }
  };

  const handleHoverMove = (e: React.MouseEvent<HTMLDivElement>) => {
    if (dragStartRef.current) {
      const dx = e.clientX - dragStartRef.current.x;
      const dy = e.clientY - dragStartRef.current.y;
      if (Math.abs(dx) > 4 || Math.abs(dy) > 4) {
        setDragging(true);
        panTargetRef.current = null;
        onFollowCitizen?.(null);
      }
      setPan({ x: dragStartRef.current.px + dx, y: dragStartRef.current.py + dy });
      setHoverInfo(null);
      return;
    }

    const rect = e.currentTarget.getBoundingClientRect();
    const lx = e.clientX - rect.left;
    const ly = e.clientY - rect.top;
    const wx = (lx - pan.x) / zoom;
    const wy = (ly - pan.y) / zoom;

    const hitCitizen = findCitizenAt(wx, wy);
    if (hitCitizen) {
      const badge = replaySnap.badges.get(hitCitizen.id)?.meta;
      setHoverInfo({
        left: lx + 14,
        top: ly - 10,
        title: hitCitizen.name,
        subtitle: `${hitCitizen.job || 'Citizen'}${badge ? ` · ${badge.icon} ${badge.label}` : ''}`,
        gx: hitCitizen.x,
        gy: hitCitizen.y,
        citizenId: hitCitizen.id,
      });
      return;
    }

    const { gx, gy } = isoUnproject(wx, wy);
    if (gx < 0 || gy < 0 || gx >= width || gy >= height) {
      setHoverInfo(null);
      return;
    }
    const struct = structureLookup.get(`${gx},${gy}`);
    const tile = tileLookup.get(`${gx},${gy}`);
    if (struct) {
      setHoverInfo({
        left: lx + 14,
        top: ly - 10,
        title: struct.kind.replace(/_/g, ' ').replace(/\b\w/g, (m) => m.toUpperCase()),
        subtitle: `${struct.status} · ${Math.round(struct.condition_bp / 100)}% condition · (${gx},${gy})`,
        gx,
        gy,
      });
    } else if (tile) {
      setHoverInfo({
        left: lx + 14,
        top: ly - 10,
        title: tile.biome.replace(/\b\w/g, (m) => m.toUpperCase()),
        subtitle: `Fertility ${Math.round(tile.fertility_milli / 10)}% · (${gx},${gy})`,
        gx,
        gy,
      });
    } else {
      setHoverInfo(null);
    }
  };

  const visibleNameplates = useMemo(() => {
    if (zoom < 0.78) return [];
    const { cw, ch } = containerSize;
    const out: Array<{
      id: string;
      firstName: string;
      left: number;
      top: number;
      selected: boolean;
      icon: string | undefined;
      color: string | undefined;
    }> = [];
    for (const c of citizens) {
      if (c.status === 'dead') continue;
      const p = smoothPosRef.current.get(c.id) || replaySnap.positions.get(c.id) || { x: c.x, y: c.y };
      const sp = isoProject(p.x, p.y);
      const left = pan.x + sp.x * zoom;
      const top = pan.y + (sp.y - 29) * zoom;
      if (left < -40 || left > cw + 40 || top < -24 || top > ch + 24) continue;
      const badge = replaySnap.badges.get(c.id)?.meta;
      out.push({
        id: c.id,
        firstName: c.name.split(' ')[0] || c.name,
        left,
        top,
        selected: c.id === selectedCitizenId,
        icon: badge?.icon,
        color: badge?.color,
      });
      if (out.length >= 26) break;
    }
    return out;
  }, [citizens, replaySnap, pan, zoom, selectedCitizenId, containerSize]);

  return (
    <div className="map-panel" ref={containerRef} data-render-mode={renderMode}>
      {settlementName && (
        <div className="map-settlement-banner" aria-label={`Settlement: ${settlementName}`}>
          <span className="map-settlement-crest" aria-hidden="true">🏘</span>
          <span>{settlementName}</span>
          <span className="phase-pill" title="Current simulated phase lighting">
            {effectivePhase === 'NIGHT' ? '🌙' : effectivePhase === 'DAWN' ? '🌅' : effectivePhase === 'SOCIAL' ? '🌇' : '☀'} {lighting.label}
          </span>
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
        {onToggleForceDaylight && (
          <button
            type="button"
            onClick={onToggleForceDaylight}
            title="Toggle between phase lighting and bright daylight"
          >
            {forceDaylight ? 'Auto Light' : 'Daylight'}
          </button>
        )}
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
        onMouseMove={handleHoverMove}
        onMouseUp={() => {
          dragStartRef.current = null;
          setTimeout(() => setDragging(false), 30);
        }}
        onMouseLeave={() => {
          dragStartRef.current = null;
          setHoverInfo(null);
        }}
        onClick={handleClick}
        onDoubleClick={handleDoubleClick}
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
                {np.color && <span className="nameplate-dot" style={{ background: np.color }} />}
                <span>{np.firstName}</span>
                {np.icon && np.icon !== '•' && <span className="nameplate-icon">{np.icon}</span>}
              </div>
            ))}
          </div>
        )}

        {callouts.length > 0 && (
          <div className="map-callouts" aria-hidden="true">
            {callouts.map((co) => (
              <div
                key={co.id}
                className="map-callout-pill"
                style={{
                  transform: `translate(${co.left}px, ${co.top}px) translate(-50%, -100%)`,
                  opacity: co.opacity,
                  borderColor: co.color,
                }}
              >
                <span>{co.icon}</span>
                <span>{co.label}</span>
              </div>
            ))}
          </div>
        )}

        {hoverInfo && !dragging && (
          <div
            className="map-hover-tooltip"
            style={{
              left: Math.min(containerSize.cw - 190, Math.max(8, hoverInfo.left)),
              top: Math.min(containerSize.ch - 60, Math.max(8, hoverInfo.top)),
            }}
          >
            <div className="map-hover-title">{hoverInfo.title}</div>
            <div className="map-hover-sub">{hoverInfo.subtitle}</div>
          </div>
        )}

        {activity.length > 0 && (
          <div className="map-live-ticker" aria-live="polite">
            <span className={`live-dot ${replayPlaying ? 'is-playing' : ''}`} />
            <span>{liveTickerText}</span>
            {followCitizenId && (
              <button
                type="button"
                className="ticker-unfollow"
                onClick={(e) => {
                  e.stopPropagation();
                  onFollowCitizen?.(null);
                }}
              >
                Unfollow
              </button>
            )}
          </div>
        )}

        <MiniMap
          width={width}
          height={height}
          tiles={tiles}
          structures={structures}
          citizens={citizens}
          displayPositions={replaySnap.positions}
          selectedCitizenId={selectedCitizenId}
          viewport={{ cw: containerSize.cw, ch: containerSize.ch, panX: pan.x, panY: pan.y, zoom }}
          onJumpToGrid={(gx, gy) => {
            onFollowCitizen?.(null);
            jumpToGrid(gx, gy, true);
          }}
        />
      </div>
    </div>
  );
};
