import type { CitizenSummary, StructureItem, TileChunkItem } from '../types/genesis';
import type { CitizenActionPose, PhaseLighting } from './activityReplay';

export const ISO_TW = 64;
export const ISO_TH = 32;

export interface IsoPoint {
  x: number;
  y: number;
}

export function isoProject(gx: number, gy: number): IsoPoint {
  return {
    x: (gx - gy) * (ISO_TW / 2),
    y: (gx + gy) * (ISO_TH / 2),
  };
}

export function isoUnproject(wx: number, wy: number): { gx: number; gy: number } {
  const u = wx / (ISO_TW / 2);
  const v = wy / (ISO_TH / 2);
  return {
    gx: Math.round((u + v) / 2),
    gy: Math.round((v - u) / 2),
  };
}

/** Deterministic integer hash for subtle per-tile natural variation. */
export function tileHash(x: number, y: number): number {
  let h = (x * 374761393 + y * 668265263) ^ 0x5bf03635;
  h = Math.imul(h ^ (h >>> 13), 1274126177);
  return (h ^ (h >>> 16)) >>> 0;
}

/** Minimal vector drawing surface implemented cleanly for both PixiJS v8 and Canvas2D. */
export interface IsoPainter {
  poly(points: number[], fill: number, alpha?: number): void;
  polyStroke(points: number[], color: number, width?: number, alpha?: number): void;
  ellipse(cx: number, cy: number, rx: number, ry: number, fill: number, alpha?: number): void;
  circle(cx: number, cy: number, r: number, fill: number, alpha?: number): void;
  rect(x: number, y: number, w: number, h: number, fill: number, alpha?: number): void;
  roundRect(x: number, y: number, w: number, h: number, r: number, fill: number, alpha?: number): void;
  line(points: number[], color: number, width?: number, alpha?: number): void;
}

export function hexCss(color: number, alpha = 1): string {
  const hex = (color >>> 0).toString(16).padStart(6, '0');
  if (alpha >= 1) return `#${hex}`;
  const r = (color >> 16) & 255;
  const g = (color >> 8) & 255;
  const b = color & 255;
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

export function makeCanvas2DPainter(ctx: CanvasRenderingContext2D): IsoPainter {
  return {
    poly(pts, fill, alpha = 1) {
      if (pts.length < 4) return;
      ctx.save();
      if (alpha < 1) ctx.globalAlpha *= alpha;
      ctx.beginPath();
      ctx.moveTo(pts[0], pts[1]);
      for (let i = 2; i < pts.length; i += 2) ctx.lineTo(pts[i], pts[i + 1]);
      ctx.closePath();
      ctx.fillStyle = hexCss(fill);
      ctx.fill();
      ctx.restore();
    },
    polyStroke(pts, color, width = 1.5, alpha = 1) {
      if (pts.length < 4) return;
      ctx.save();
      if (alpha < 1) ctx.globalAlpha *= alpha;
      ctx.beginPath();
      ctx.moveTo(pts[0], pts[1]);
      for (let i = 2; i < pts.length; i += 2) ctx.lineTo(pts[i], pts[i + 1]);
      ctx.closePath();
      ctx.strokeStyle = hexCss(color);
      ctx.lineWidth = width;
      ctx.stroke();
      ctx.restore();
    },
    ellipse(cx, cy, rx, ry, fill, alpha = 1) {
      ctx.save();
      if (alpha < 1) ctx.globalAlpha *= alpha;
      ctx.beginPath();
      ctx.ellipse(cx, cy, Math.max(0.5, rx), Math.max(0.5, ry), 0, 0, Math.PI * 2);
      ctx.fillStyle = hexCss(fill);
      ctx.fill();
      ctx.restore();
    },
    circle(cx, cy, r, fill, alpha = 1) {
      ctx.save();
      if (alpha < 1) ctx.globalAlpha *= alpha;
      ctx.beginPath();
      ctx.arc(cx, cy, Math.max(0.5, r), 0, Math.PI * 2);
      ctx.fillStyle = hexCss(fill);
      ctx.fill();
      ctx.restore();
    },
    rect(x, y, w, h, fill, alpha = 1) {
      if (alpha < 1) {
        ctx.save();
        ctx.globalAlpha *= alpha;
        ctx.fillStyle = hexCss(fill);
        ctx.fillRect(x, y, w, h);
        ctx.restore();
        return;
      }
      ctx.fillStyle = hexCss(fill);
      ctx.fillRect(x, y, w, h);
    },
    roundRect(x, y, w, h, r, fill, alpha = 1) {
      ctx.save();
      if (alpha < 1) ctx.globalAlpha *= alpha;
      ctx.beginPath();
      if (typeof ctx.roundRect === 'function') {
        ctx.roundRect(x, y, w, h, r);
      } else {
        ctx.rect(x, y, w, h);
      }
      ctx.fillStyle = hexCss(fill);
      ctx.fill();
      ctx.restore();
    },
    line(pts, color, width = 1, alpha = 1) {
      if (pts.length < 4) return;
      ctx.save();
      if (alpha < 1) ctx.globalAlpha *= alpha;
      ctx.beginPath();
      ctx.moveTo(pts[0], pts[1]);
      for (let i = 2; i < pts.length; i += 2) ctx.lineTo(pts[i], pts[i + 1]);
      ctx.strokeStyle = hexCss(color);
      ctx.lineWidth = width;
      ctx.lineCap = 'round';
      ctx.stroke();
      ctx.restore();
    },
  };
}

const DEFAULT_LIGHTING: PhaseLighting = {
  tintColor: 0xffffff,
  tintAlpha: 0,
  shadowDx: 3,
  shadowDy: 4,
  shadowAlpha: 0.28,
  windowGlowAlpha: 0.14,
  lanternGlowAlpha: 0,
  fireflies: false,
  label: 'Day',
};

const GRASS_PALETTE = [0x7ba553, 0x82ac58, 0x769f50, 0x88b15d];

function isoDiamond(p: IsoPainter, ox: number, oy: number, a: number, b: number, z: number, fill: number, alpha = 1): void {
  p.poly([ox, oy - b - z, ox + a, oy - z, ox, oy + b - z, ox - a, oy - z], fill, alpha);
}

function isoBlock(
  p: IsoPainter,
  ox: number,
  oy: number,
  a: number,
  b: number,
  h: number,
  z: number,
  topColor: number,
  leftColor: number,
  rightColor: number,
): void {
  p.poly([ox - a, oy - z, ox, oy + b - z, ox, oy + b - h - z, ox - a, oy - h - z], leftColor);
  p.poly([ox, oy + b - z, ox + a, oy - z, ox + a, oy - h - z, ox, oy + b - h - z], rightColor);
  isoDiamond(p, ox, oy, a, b, h + z, topColor);
}

function isoRoof(p: IsoPainter, ox: number, oy: number, a: number, b: number, z: number, h: number, c1: number, c2: number): void {
  // Back slope hint
  p.poly([ox - a, oy - z, ox, oy - b - z - h, ox + a, oy - z, ox, oy + b - z], c1);
  // Right shaded slope
  p.poly([ox, oy - b - z - h, ox + a, oy - z, ox, oy + b - z, ox, oy - h - z], c2);
  // Left sunlit slope
  p.poly([ox - a, oy - z, ox, oy + b - z, ox, oy - h - z], c1);
  // Shingle / tile horizontal seams
  for (let i = 1; i <= 3; i++) {
    const t = i / 4;
    p.line(
      [ox - a * (1 - t), oy - z - h * t, ox, oy + b * (1 - t) - z - h * t, ox + a * (1 - t), oy - z - h * t],
      0x4e2d23,
      1,
      0.48,
    );
  }
  // Roof ridge highlight
  p.line([ox - 2, oy - b - z - h + 1, ox + 2, oy - b - z - h + 1], 0xe6c8a2, 1.4, 0.45);
}

function drawWarmGlow(p: IsoPainter, cx: number, cy: number, r: number, alpha: number): void {
  if (alpha <= 0.03) return;
  p.circle(cx, cy, r * 1.9, 0xffb84d, alpha * 0.14);
  p.circle(cx, cy, r, 0xffdc7d, alpha * 0.28);
  p.circle(cx, cy, r * 0.42, 0xfff5c8, alpha * 0.72);
}

export function drawIsoTerrainTile(
  p: IsoPainter,
  t: TileChunkItem,
  overlay: 'terrain' | 'fertility' | 'ownership',
  neighbors?: {
    n?: TileChunkItem;
    s?: TileChunkItem;
    e?: TileChunkItem;
    w?: TileChunkItem;
    ne?: TileChunkItem;
    nw?: TileChunkItem;
    se?: TileChunkItem;
    sw?: TileChunkItem;
  },
  animTime = 0,
): void {
  const { x: ox, y: oy } = isoProject(t.x, t.y);
  const hw = ISO_TW / 2;
  const hh = ISO_TH / 2;
  const h = tileHash(t.x, t.y);
  const isWater = (tile?: TileChunkItem) => tile?.biome === 'river' || tile?.biome === 'lake';

  let baseColor = GRASS_PALETTE[h % GRASS_PALETTE.length];
  if (t.biome === 'forest') baseColor = h % 2 === 0 ? 0x659047 : 0x6e9a4e;
  else if (t.biome === 'hill') baseColor = 0x8ea45c;
  else if (t.biome === 'mountain') baseColor = 0x7a8077;
  else if (isWater(t)) baseColor = h % 2 === 0 ? 0x377a96 : 0x3f84a1;
  else if (t.biome === 'coast') baseColor = 0xd6c184;

  if (overlay === 'fertility') {
    if (isWater(t)) {
      baseColor = 0x3b84b8;
    } else {
      const g = Math.floor(82 + (t.fertility_milli / 1000) * 140);
      baseColor = (0x4a << 16) | (g << 8) | 0x4a;
    }
  } else if (overlay === 'ownership') {
    baseColor = t.owner_id ? 0x9970c8 : t.settlement_id ? 0x7aa85e : baseColor;
  }

  // Slight elevation shelf on hills (adds crisp AoE diorama depth)
  if (overlay === 'terrain' && t.biome === 'hill') {
    isoBlock(p, ox, oy, hw, hh, 6, 0, baseColor, 0x728447, 0x586637);
    if (h % 4 === 0) {
      p.ellipse(ox - 8, oy - 7, 4, 2.2, 0x9c9e95, 0.85);
      p.ellipse(ox - 5, oy - 6, 2.5, 1.5, 0xbabcb2, 0.8);
    }
  } else if (isWater(t)) {
    isoDiamond(p, ox, oy, hw + 0.7, hh + 0.5, 0, baseColor);
    const shoreColor = 0x91805a;
    const foamColor = 0xd5eff5;
    if (!isWater(neighbors?.n)) {
      p.line([ox, oy - hh, ox + hw, oy], shoreColor, 2.6);
      const foam = 0.28 + Math.sin(animTime * 2.2 + h) * 0.14;
      p.line([ox + 2, oy - hh + 2, ox + hw - 2, oy - 1], foamColor, 1.2, foam);
    }
    if (!isWater(neighbors?.w)) {
      p.line([ox - hw, oy, ox, oy - hh], shoreColor, 2.6);
      const foam = 0.28 + Math.sin(animTime * 2.2 + h + 1) * 0.14;
      p.line([ox - hw + 2, oy - 1, ox - 2, oy - hh + 2], foamColor, 1.2, foam);
    }
    if (!isWater(neighbors?.s)) p.line([ox - hw, oy, ox, oy + hh], shoreColor, 1.5, 0.78);
    if (!isWater(neighbors?.e)) p.line([ox, oy + hh, ox + hw, oy], shoreColor, 1.5, 0.78);

    // Bridge diagonal river bends seamlessly
    if (isWater(neighbors?.se) && !isWater(neighbors?.s) && !isWater(neighbors?.e)) {
      isoDiamond(p, ox, oy + hh, hw * 0.44, hh * 0.44, 0, baseColor);
    }
    if (isWater(neighbors?.ne) && !isWater(neighbors?.n) && !isWater(neighbors?.e)) {
      isoDiamond(p, ox + hw, oy, hw * 0.44, hh * 0.44, 0, baseColor);
    }

    // Animated flowing water shimmer
    const shift = Math.sin(animTime * 1.9 + (t.x + t.y) * 0.7) * 5;
    const shimmerAlpha = 0.35 + (Math.sin(animTime * 2.8 + h * 0.01) + 1) * 0.18;
    if (h % 2 === 0) {
      p.line([ox - 9 + shift, oy + 1, ox + shift, oy - 1.5, ox + 9 + shift, oy + 1], 0x9cd6e3, 1.2, shimmerAlpha);
    }
    if (h % 5 === 0) {
      p.circle(ox - shift * 0.8, oy - 3, 1.1, 0xe8faff, shimmerAlpha * 0.85);
    }
  } else {
    isoDiamond(p, ox, oy, hw + 0.6, hh + 0.4, 0, baseColor);
    // Subtle dark-edge diorama lip on south/east border if adjacent to water
    if (isWater(neighbors?.s)) p.poly([ox - hw, oy, ox, oy + hh, ox, oy + hh + 3.5, ox - hw, oy + 3.5], 0x6f5e3e);
    if (isWater(neighbors?.e)) p.poly([ox, oy + hh, ox + hw, oy, ox + hw, oy + 3.5, ox, oy + hh + 3.5], 0x56482f);
  }

  if (overlay !== 'terrain') return;

  // Roads: smooth warm packed earth connected toward adjacent road tiles with border pebbles
  if (t.has_road) {
    isoDiamond(p, ox, oy, hw * 0.66, hh * 0.66, 0, 0xc7aa78);
    isoDiamond(p, ox, oy, hw * 0.56, hh * 0.56, 0, 0xcfb484, 0.7);
    if (neighbors?.n?.has_road) {
      p.poly([ox - 7, oy - 3, ox + 9, oy - 11, ox + 17, oy - 7, ox + 1, oy + 1], 0xc7aa78);
    }
    if (neighbors?.s?.has_road) {
      p.poly([ox - 17, oy + 7, ox - 1, oy - 1, ox + 7, oy + 3, ox - 9, oy + 11], 0xc7aa78);
    }
    if (neighbors?.e?.has_road) {
      p.poly([ox - 1, oy - 1, ox + 15, oy + 7, ox + 7, oy + 11, ox - 9, oy + 3], 0xc7aa78);
    }
    if (neighbors?.w?.has_road) {
      p.poly([ox - 15, oy - 7, ox + 1, oy + 1, ox - 7, oy + 5, ox - 21, oy - 3], 0xc7aa78);
    }
    // Cobblestone specks
    p.ellipse(ox + ((h % 7) - 3) * 2.2, oy + (((h >> 3) % 5) - 2), 1.9, 1.0, 0xa88f62, 0.85);
    if (h % 2 === 0) {
      p.ellipse(ox - ((h % 5) - 2) * 2.5, oy + 2, 1.4, 0.8, 0xdcc498, 0.8);
    }
  } else if (t.has_bridge) {
    isoDiamond(p, ox, oy, hw * 0.76, hh * 0.76, 2, 0x9b6e44);
    for (let i = -10; i <= 10; i += 5) {
      p.line([ox + i, oy - 6, ox + i, oy + 6], 0x734e2e, 1.1, 0.65);
    }
    p.line([ox - 16, oy - 3, ox + 16, oy - 3], 0xc99a67, 2.2);
    p.line([ox - 16, oy + 3.5, ox + 16, oy + 3.5], 0x734e2e, 1.8);
  } else if (t.biome === 'grass') {
    const dx = ((h % 19) - 9) * 1.6;
    const dy = (((h >> 5) % 9) - 4) * 1.1;
    const sway = Math.sin(animTime * 2.1 + h * 0.03) * 1.1;
    p.line([ox + dx, oy + dy, ox + dx - 1.5 + sway, oy + dy - 3.5, ox + dx + 1.5 + sway, oy + dy - 3], 0x5c8942, 1, 0.78);
    if (h % 8 === 0) {
      p.circle(ox - dx * 0.7 + sway * 0.4, oy - dy * 0.5, 1.5, h % 16 === 0 ? 0xf5d46e : 0xf4eee0, 0.88);
    }
    if (h % 23 === 0) {
      // Tiny meadow boulder for natural clutter
      p.ellipse(ox + 6, oy + 3, 4.5, 2.5, 0x7b8278, 0.85);
      p.ellipse(ox + 5, oy + 2, 2.8, 1.5, 0xa2a99f, 0.85);
    }
  }
}

export function drawIsoTree(
  p: IsoPainter,
  gx: number,
  gy: number,
  animTime = 0,
  lighting: PhaseLighting = DEFAULT_LIGHTING,
): void {
  const { x: ox, y: oy } = isoProject(gx, gy);
  const h = tileHash(gx, gy);
  const sway = Math.sin(animTime * 1.6 + (h % 61) * 0.19) * 1.9;
  const sway2 = sway * 0.55;

  // Dynamic sun-angle shadow
  p.ellipse(ox + lighting.shadowDx * 1.4, oy + lighting.shadowDy * 0.8, 16, 7.2, 0x1a2f1d, lighting.shadowAlpha);

  if (h % 3 === 0) {
    // Layered evergreen pine with soft wind sway
    p.rect(ox - 2.5, oy - 16, 5, 16, 0x6b4730);
    p.poly([ox - 14 + sway2 * 0.4, oy - 10, ox + sway2, oy - 30, ox + 14 + sway2 * 0.4, oy - 10], 0x2c5936);
    p.poly([ox - 11 + sway2 * 0.6, oy - 20, ox + sway * 0.8, oy - 38, ox + 11 + sway2 * 0.6, oy - 20], 0x397041);
    p.poly([ox - 8 + sway, oy - 29, ox + sway * 1.15, oy - 45, ox + 8 + sway, oy - 29], 0x4f8e4f);
    p.poly([ox - 3 + sway, oy - 33, ox + sway * 1.15, oy - 45, ox + 1 + sway, oy - 33], 0x6da85d, 0.7);
  } else {
    // Rounded oak / meadow tree with lush layered foliage
    p.roundRect(ox - 3, oy - 24, 6, 25, 2, 0x764f36);
    p.rect(ox + 0.5, oy - 22, 2.5, 20, 0x523727);
    p.circle(ox - 8 + sway2, oy - 24, 11.2, 0x34663c);
    p.circle(ox + 8 + sway2, oy - 22, 10.6, 0x275432);
    p.circle(ox + sway, oy - 33, 13.4, 0x427c44);
    p.circle(ox - 5 + sway, oy - 34, 8.2, 0x5f9a4d);
    p.circle(ox + 6 + sway, oy - 31, 7.2, 0x4c8647);
    p.circle(ox - 2 + sway * 1.1, oy - 40, 5.8, 0x7cb05b);
    if (h % 7 === 0) {
      // Subtle wild fruit/berry dots
      p.circle(ox - 6 + sway, oy - 27, 1.3, 0xd95f52, 0.9);
      p.circle(ox + 5 + sway, oy - 35, 1.2, 0xd95f52, 0.9);
    }
  }
}

export function drawIsoMountain(p: IsoPainter, gx: number, gy: number): void {
  const { x: ox, y: oy } = isoProject(gx, gy);
  const h = tileHash(gx, gy);
  const peak = 34 + (h % 13);
  p.ellipse(ox + 3, oy + 5, 26, 11, 0x212925, 0.3);
  // Secondary ridge behind
  p.poly([ox - 28, oy + 2, ox - 12, oy - peak + 10, ox - 2, oy + 8], 0x82887f);
  // Main sunlit left face + shaded right cliff
  p.poly([ox - 25, oy + 3, ox, oy - peak, ox + 3, oy + 12, ox - 2, oy + 15], 0xa3a99f);
  p.poly([ox, oy - peak, ox + 26, oy + 3, ox + 2, oy + 15], 0x676f6a);
  // Rock facet lines
  p.line([ox - 12, oy - peak * 0.35, ox - 4, oy + 8], 0x7f857c, 1, 0.45);
  // Snow crown
  p.poly([ox - 9, oy - peak + 12, ox, oy - peak, ox + 2, oy - peak + 13], 0xf0f2ec);
  p.poly([ox, oy - peak, ox + 9, oy - peak + 12, ox + 2, oy - peak + 13], 0xcbd2d0);
}

function drawScaffolding(p: IsoPainter, ox: number, oy: number, a: number, h: number): void {
  p.line([ox - a, oy + 2, ox - a, oy - h - 4], 0x8c6239, 2.1);
  p.line([ox + a, oy + 2, ox + a, oy - h - 4], 0x8c6239, 2.1);
  p.line([ox - a - 2, oy - h * 0.45, ox + a + 2, oy - h * 0.45], 0xc49a6c, 2.0);
  p.line([ox - a - 2, oy - h * 0.85, ox + a + 2, oy - h * 0.85], 0xc49a6c, 2.0);
  p.line([ox - a, oy, ox + a, oy - h * 0.45], 0x9e7144, 1.1, 0.85);
}

export function drawIsoStructure(
  p: IsoPainter,
  st: StructureItem,
  animTime = 0,
  lighting: PhaseLighting = DEFAULT_LIGHTING,
  selected = false,
): void {
  const { x: ox, y: oy } = isoProject(st.x, st.y);

  if (selected) {
    const pulse = 0.25 + (Math.sin(animTime * 4) + 1) * 0.08;
    isoDiamond(p, ox, oy, 33, 16.5, 0, 0xffe066, pulse);
    p.polyStroke([ox, oy - 16.5, ox + 33, oy, ox, oy + 16.5, ox - 33, oy], 0xffe066, 2.2, 0.95);
  }

  if (st.status === 'ruined') {
    p.ellipse(ox + 2, oy + 3, 21, 9.5, 0x20221e, 0.28);
    isoBlock(p, ox - 7, oy + 2, 10, 5, 8, 0, 0x9c988c, 0x7b786e, 0x636158);
    isoBlock(p, ox + 9, oy - 1, 8, 4, 5, 0, 0x8e8a7e, 0x6e6b62, 0x57554e);
    return;
  }

  // Dynamic sun-angle building shadow
  p.ellipse(ox + lighting.shadowDx * 1.4, oy + lighting.shadowDy * 0.95, 25, 10.5, 0x192c1c, lighting.shadowAlpha);

  if (st.kind === 'farm_plot') {
    isoDiamond(p, ox, oy, 29, 14, 0, 0x744c31);
    isoDiamond(p, ox, oy, 26, 12, 0, 0x8f643a);
    // Low rustic wooden fence corners
    for (const [fx, fy] of [[0, -13.5], [27, 0], [0, 13.5], [-27, 0]]) {
      p.rect(ox + fx - 1.2, oy + fy - 5, 2.4, 5.5, 0x6d482b);
    }
    p.line([ox - 27, oy - 3, ox, oy - 16.5, ox + 27, oy - 3], 0x9c6e42, 1.3, 0.9);
    // Swaying golden wheat stalks
    const sway = Math.sin(animTime * 2.2 + (st.x * 3 + st.y) * 0.4) * 1.8;
    for (let i = -2; i <= 2; i++) {
      for (let j = -2; j <= 2; j++) {
        const sp = isoProject(i * 0.145, j * 0.145);
        const phase = (i + j) * 0.45;
        const ls = sway * (0.7 + Math.sin(animTime * 1.5 + phase) * 0.3);
        p.line([ox + sp.x, oy + sp.y, ox + sp.x + ls, oy + sp.y - 7.5], 0x607036, 1.6);
        p.ellipse(ox + sp.x + ls, oy + sp.y - 8, 2.0, 3.4, 0xebc65e);
      }
    }
    // Small grain sack prop
    p.ellipse(ox - 17, oy + 5, 4, 2.7, 0xd8c392);
    p.circle(ox - 17, oy + 2.5, 1.6, 0x8a6d43);
  } else if (st.kind === 'well') {
    isoDiamond(p, ox, oy, 18, 9, 0, 0xb0a690);
    p.ellipse(ox, oy - 2, 11.5, 6.8, 0x878277);
    p.ellipse(ox, oy - 4.2, 11.5, 6.8, 0xbdb7a9);
    p.ellipse(ox, oy - 4.5, 7.6, 4.1, 0x32759c);
    // Animated water ring inside well
    const rr = 2 + ((animTime * 2.2) % 4.6);
    const ra = Math.max(0, 1 - rr / 6.6) * 0.7;
    p.ellipse(ox, oy - 4.5, rr, rr * 0.55, 0x9ce2f2, ra);
    // Wooden frame & hanging rope
    p.rect(ox - 8.5, oy - 20, 2.6, 16, 0x6e4b30);
    p.rect(ox + 5.9, oy - 20, 2.6, 16, 0x6e4b30);
    p.line([ox, oy - 18, ox, oy - 9], 0xd4c298, 1.1);
    p.roundRect(ox - 2.3, oy - 10, 4.6, 4, 1, 0x7d5736);
    isoRoof(p, ox, oy - 17.5, 14, 7, 0, 9.5, 0xa85f42, 0x7f442f);
    drawWarmGlow(p, ox - 8, oy - 12, 7, lighting.lanternGlowAlpha * 0.85);
  } else if (st.kind === 'market') {
    isoDiamond(p, ox, oy, 29, 14.5, 0, 0xc3b79d);
    isoDiamond(p, ox, oy, 23, 11.5, 0, 0xb0a388, 0.5);
    // Produce crates
    isoBlock(p, ox - 9, oy + 2, 7, 3.5, 6, 1, 0xdf9e48, 0xa67948, 0x855e36);
    isoBlock(p, ox + 9, oy + 1, 7, 3.5, 6, 1, 0x7fb354, 0x9a7243, 0x7b5632);
    // Poles
    p.rect(ox - 16.5, oy - 21, 2.6, 21, 0x6d482c);
    p.rect(ox + 13.9, oy - 21, 2.6, 21, 0x6d482c);
    // Striped terracotta & cream canopy
    isoRoof(p, ox, oy, 25, 12.5, 20, 12.5, 0xc64d44, 0x9b3730);
    p.poly([ox - 12, oy - 23, ox, oy - 29, ox + 12, oy - 23, ox, oy - 17], 0xf4ead1, 0.88);
    // Flapping pennant banner (classic AoE/CoC liveliness!)
    const flap = Math.sin(animTime * 4.5 + st.x) * 2.4;
    p.line([ox + 16, oy - 2, ox + 16, oy - 34], 0x5c3e26, 2.0);
    p.poly([ox + 16, oy - 34, ox + 29, oy - 30 + flap, ox + 16, oy - 25], 0xe8b941);
    drawWarmGlow(p, ox - 14, oy - 14, 11, lighting.lanternGlowAlpha);
    drawWarmGlow(p, ox + 14, oy - 14, 11, lighting.lanternGlowAlpha);
  } else if (st.kind === 'workshop' || st.kind === 'mill') {
    const a = 18.5;
    const b = 9.2;
    const h = 17.5;
    isoBlock(p, ox, oy, a + 1.5, b + 1, 3.5, 0, 0xc4b49a, 0x8f8572, 0x797262);
    isoBlock(p, ox, oy, a, b, h, 3.5, 0xebd0a3, 0xcda775, 0xab865b);
    p.line([ox - a, oy - 4, ox - a, oy - h - 3.5, ox, oy + b - h - 3.5, ox + a, oy - h - 3.5, ox + a, oy - 4], 0x7c553b, 1.8);
    p.line([ox, oy + b - 3.5, ox, oy + b - h - 3.5], 0x7c553b, 1.8);
    p.roundRect(ox - 4.5, oy - 10, 9, 17, 3.5, 0x644532);
    // Warm glowing forge window
    const flicker = 0.8 + Math.sin(animTime * 9 + st.x) * 0.2;
    p.rect(ox - 12, oy - 13, 5, 5, lighting.windowGlowAlpha > 0.35 ? 0xffb84d : 0xd49b56);
    drawWarmGlow(p, ox - 9.5, oy - 10.5, 9, Math.max(0.25, lighting.windowGlowAlpha) * flicker);
    isoRoof(p, ox, oy, a + 3.5, b + 2.5, h + 3.5, 13.5, 0x856a46, 0x5f4f36);
    // Stone chimney
    p.rect(ox + 9.5, oy - h - 18, 5.5, 9.5, 0x8c8170);
    p.rect(ox + 8, oy - h - 20, 8.5, 2.5, 0xb5a892);
    // Stacked logs
    for (let i = 0; i < 3; i++) {
      p.roundRect(ox + 9 + i * 1.5, oy - i * 2.5, 12, 4, 1.5, 0x835a36);
      p.circle(ox + 10 + i * 1.5, oy + 2 - i * 2.5, 2, 0xd4a66e);
    }
  } else if (st.kind === 'granary' || st.kind === 'communal_store') {
    const a = 20;
    const b = 10;
    const h = 18.5;
    isoBlock(p, ox, oy, a + 1.5, b + 1, 3.5, 0, 0xc2b298, 0x8f8572, 0x797262);
    isoBlock(p, ox, oy, a, b, h, 3.5, 0xe8cd9e, 0xcba470, 0xa88258);
    p.roundRect(ox - 5.5, oy - 11.5, 11, 18.5, 3, 0x6b4b34);
    p.line([ox, oy - 11.5, ox, oy + 7], 0x4a3222, 1.2);
    isoRoof(p, ox, oy, a + 3.5, b + 2.5, h + 3.5, 14.5, 0xa16c46, 0x764c30);
    // Hoist beam & grain sacks
    p.line([ox - 8, oy - 22, ox - 16, oy - 22], 0x6f4d30, 2.2);
    p.line([ox - 15, oy - 22, ox - 15, oy - 14], 0xd4c298, 1.1);
    p.ellipse(ox - 14, oy + 2, 4.2, 2.7, 0xd8c395);
    p.ellipse(ox - 10, oy + 4.8, 4.2, 2.7, 0xc9b181);
    drawWarmGlow(p, ox - 6, oy - 12, 8, lighting.lanternGlowAlpha * 0.75);
  } else {
    // hut, school, clinic, town hall, etc.
    const isCivic = st.kind === 'school' || st.kind === 'clinic';
    const a = isCivic ? 20.5 : 17;
    const b = isCivic ? 10.2 : 8.5;
    const h = isCivic ? 19.5 : 15.5;
    const wallTop = st.kind === 'clinic' ? 0xf5f1e8 : 0xf2d5a7;
    const wallL = st.kind === 'clinic' ? 0xdcd7ca : 0xd6ae7a;
    const wallR = st.kind === 'clinic' ? 0xbeb8ab : 0xb38b60;
    const roof1 = st.kind === 'clinic' ? 0x438e79 : st.kind === 'school' ? 0x4f71a1 : 0xb95f42;
    const roof2 = st.kind === 'clinic' ? 0x2f6657 : st.kind === 'school' ? 0x385278 : 0x8e4433;

    isoBlock(p, ox, oy, a + 1.5, b + 1, 3.5, 0, 0xc2b298, 0x8f8572, 0x797262);
    isoBlock(p, ox, oy, a, b, h, 3.5, wallTop, wallL, wallR);
    p.line([ox - a, oy - 4, ox - a, oy - h - 3.5, ox, oy + b - h - 3.5, ox + a, oy - h - 3.5, ox + a, oy - 4], 0x7c553b, 1.8);
    p.line([ox, oy + b - 3.5, ox, oy + b - h - 3.5], 0x7c553b, 1.8);
    // Door
    p.roundRect(ox - 4, oy - 10, 8, 16, 3, 0x694b37);
    p.roundRect(ox - 2.5, oy - 8, 5, 13, 2, 0x946f4a);
    // Warm windows (glow at Dawn/Golden Hour/Night!)
    const winColor = lighting.windowGlowAlpha > 0.35 ? 0xffdc78 : 0xead191;
    for (const wx of [-10, 9.5]) {
      p.roundRect(ox + wx - 3, oy - h + 3, 6, 7, 1.2, 0x77563e);
      p.rect(ox + wx - 2, oy - h + 4.5, 4, 4.5, winColor);
      if (lighting.windowGlowAlpha > 0.3) {
        drawWarmGlow(p, ox + wx, oy - h + 6.5, 6.5, lighting.windowGlowAlpha * 0.72);
      }
    }
    isoRoof(p, ox, oy, a + 3.5, b + 2.5, h + 3.5, isCivic ? 14.5 : 12, roof1, roof2);
    // Chimney
    p.rect(ox + 9, oy - h - 18.5, 5, 8.8, 0x968975);
    p.rect(ox + 7.5, oy - h - 20, 8, 2.5, 0xb8aa90);
    // Subtle garden bush beside hut
    if (!isCivic) {
      p.circle(ox - 17, oy + 4, 4.2, 0x457c43);
      p.circle(ox - 15, oy + 2.5, 3, 0x619a4f);
    }
  }

  // Condition wear hint if damaged below 70%
  if (st.condition_bp < 7000 && st.status === 'active') {
    p.poly([ox - 6, oy - 8, ox - 2, oy - 5, ox - 5, oy - 2], 0x5c4f41, 0.55);
  }

  // Active construction scaffolding if not active yet
  if (st.status !== 'active') {
    drawScaffolding(p, ox, oy, 20, 22);
    p.polyStroke([ox, oy - 14, ox + 26, oy, ox, oy + 14, ox - 26, oy], 0xf0c65d, 2, 0.9);
  }
}

const JOB_COLORS: Record<string, number> = {
  farmer: 0x4b8f4f,
  crafter: 0xb85e42,
  trader: 0x74569e,
  healer: 0x3b8f7a,
  researcher: 0x436a9c,
  gatherer: 0x8c6d42,
  laborer: 0x5c7591,
};

const SKIN_HEX = [0xf2cbb0, 0xe4b28f, 0xce946c, 0xa56c49, 0x7b4c31];

export function drawIsoCitizen(
  p: IsoPainter,
  c: CitizenSummary,
  gx: number,
  gy: number,
  isMoving: boolean,
  animTime: number,
  selected: boolean,
  options?: {
    pose?: CitizenActionPose;
    facingX?: number;
    hovered?: boolean;
    lighting?: PhaseLighting;
  },
): void {
  const { x: ox, y: oy } = isoProject(gx, gy);
  const phase = (c.appearance_seed || 0) % 13;
  const pose: CitizenActionPose = isMoving ? 'walking' : options?.pose ?? 'idle';
  const facing = options?.facingX ?? 1;
  const lighting = options?.lighting ?? DEFAULT_LIGHTING;
  const scale = c.age_years < 13 ? 0.78 : 1;

  // Gentle breathing even when idle so the village feels alive!
  const breath = Math.sin(animTime * 2.4 + phase) * 0.6;
  const walkCycle = Math.sin(animTime * 12 + phase);
  const workSwing = Math.sin(animTime * 8.5 + phase);
  const bob = isMoving ? Math.abs(walkCycle) * -2.2 : breath;
  const stride = isMoving ? walkCycle * 2.6 : 0;

  if (selected) {
    const pulse = 0.22 + (Math.sin(animTime * 5) + 1) * 0.08;
    isoDiamond(p, ox, oy, 17, 8.5, 0, 0xffe066, pulse);
    p.polyStroke([ox, oy - 8.5, ox + 17, oy, ox, oy + 8.5, ox - 17, oy], 0xffe066, 2.2, 0.96);
  } else if (options?.hovered) {
    isoDiamond(p, ox, oy, 15, 7.5, 0, 0xffffff, 0.16);
    p.polyStroke([ox, oy - 7.5, ox + 15, oy, ox, oy + 7.5, ox - 15, oy], 0xffffff, 1.4, 0.85);
  }

  // Soft grounded shadow
  p.ellipse(ox + lighting.shadowDx * 0.45, oy + 2.1, 7.8 * scale, 3.4 * scale, 0x192a1e, lighting.shadowAlpha);

  // Legs
  p.line([ox - 2 * scale, oy - 4 * scale, ox - 2.5 * scale + stride, oy], 0x4b4034, 2.4);
  p.line([ox + 2 * scale, oy - 4 * scale, ox + 2.5 * scale - stride, oy], 0x4b4034, 2.4);

  const tunic =
    (c.job && JOB_COLORS[c.job]) || (c.reproductive_category === 'A' ? 0x4c7894 : 0xb86284);
  const skin = SKIN_HEX[Math.abs(c.appearance_seed || 0) % SKIN_HEX.length];
  const hair = c.age_years >= 62 ? 0xd9d6ce : 0x5d412d;

  // Body tunic + belt accent
  p.roundRect(ox - 5 * scale, oy - 14.2 * scale + bob, 10 * scale, 11 * scale, 3, tunic);
  p.rect(ox - 4.8 * scale, oy - 7.8 * scale + bob, 9.6 * scale, 1.6 * scale, 0x4f3825, 0.85);

  // Head
  p.circle(ox, oy - 18.2 * scale + bob, 4.9 * scale, skin);

  // Tiny directional eyes so facing reads clearly
  p.circle(ox + facing * 1.8 * scale, oy - 18.2 * scale + bob, 0.8 * scale, 0x29211a);

  // Hat / Hair
  if (c.job === 'farmer') {
    p.ellipse(ox, oy - 21.8 * scale + bob, 7.8 * scale, 2.6 * scale, 0xd8b45c);
    p.ellipse(ox, oy - 23.1 * scale + bob, 4.6 * scale, 2.2 * scale, 0xc39c44);
  } else if (c.job === 'researcher') {
    p.ellipse(ox, oy - 21.8 * scale + bob, 5.4 * scale, 2.8 * scale, 0x324f78);
  } else {
    p.ellipse(ox, oy - 21.2 * scale + bob, 4.9 * scale, 2.6 * scale, hair);
  }

  // Action tool / prop silhouette matching the citizen's REAL latest recorded action
  const tx = ox + facing * 6.5 * scale;
  const ty = oy - 10 * scale + bob;
  if (pose === 'farming' || pose === 'gathering' || pose === 'building' || pose === 'crafting') {
    const swingAngle = workSwing * 4.2;
    const tipX = tx + facing * 6.5 * scale;
    const tipY = ty - 6 + swingAngle;
    p.line([tx - facing * 1.5, ty + 1, tipX, tipY], 0x734b2c, 2.0);
    if (pose === 'building' || pose === 'crafting') {
      p.roundRect(tipX - 2.2, tipY - 2.2, 4.4, 3.6, 0.8, 0x8d969e);
    } else if (pose === 'farming') {
      p.line([tipX, tipY, tipX + facing * 3.2, tipY + 2.5], 0xaab4bc, 1.9);
    } else {
      // gathering axe/pick head
      p.poly([tipX, tipY - 2, tipX + facing * 3.6, tipY, tipX, tipY + 2], 0xaab4bc);
    }
  } else if (pose === 'researching') {
    // Open scroll / book
    p.roundRect(tx - 2.5, ty - 3, 5, 4.5, 0.8, 0xf2e8cf);
    p.line([tx, ty - 3, tx, ty + 1.5], 0x8a6d43, 0.9);
  } else if (pose === 'trading') {
    // Gold coin pouch
    p.circle(tx, ty + 1, 2.8, 0xd8a83c);
    p.circle(tx, ty - 1.4, 1.1, 0x7a5c22);
  } else if (pose === 'water') {
    // Water bucket
    p.roundRect(tx - 2.2, ty - 0.5, 4.4, 4.6, 0.8, 0x8c6239);
    p.ellipse(tx, ty - 0.5, 2.0, 1.0, 0x4aa3cc);
  } else if (pose === 'hunting') {
    p.line([tx, ty - 8, tx + facing * 2.5, ty + 4], 0x6e4729, 1.6);
    p.circle(tx + facing * 2, ty - 6, 1.2, 0xc9d0d6);
  } else if (pose === 'socializing') {
    // Soft warm chat ripple pulse
    const pulse = (Math.sin(animTime * 4 + phase) + 1) * 0.5;
    p.circle(ox + facing * 6, oy - 24 * scale + bob, 2.6 + pulse * 1.4, 0xf5a2bd, 0.35 + pulse * 0.25);
  }

  // Carry a subtle lantern glow when outdoors during NIGHT
  if (lighting.lanternGlowAlpha > 0.4 && pose !== 'resting') {
    drawWarmGlow(p, ox + facing * 5, oy - 11 * scale + bob, 5.5, lighting.lanternGlowAlpha * 0.6);
  }
}
