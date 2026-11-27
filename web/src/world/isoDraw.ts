import type { CitizenSummary, StructureItem, TileChunkItem } from '../types/genesis';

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
  rect(x: number, y: number, w: number, h: number, fill: number): void;
  roundRect(x: number, y: number, w: number, h: number, r: number, fill: number): void;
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
    rect(x, y, w, h, fill) {
      ctx.fillStyle = hexCss(fill);
      ctx.fillRect(x, y, w, h);
    },
    roundRect(x, y, w, h, r, fill) {
      ctx.beginPath();
      if (typeof ctx.roundRect === 'function') {
        ctx.roundRect(x, y, w, h, r);
      } else {
        ctx.rect(x, y, w, h);
      }
      ctx.fillStyle = hexCss(fill);
      ctx.fill();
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

const GRASS_PALETTE = [0x7ba553, 0x81ab57, 0x769f50, 0x86af5b];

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
  p.poly([ox - a, oy - z, ox, oy - b - z - h, ox + a, oy - z, ox, oy + b - z], c1);
  p.poly([ox, oy - b - z - h, ox + a, oy - z, ox, oy + b - z, ox, oy - h - z], c2);
  p.poly([ox - a, oy - z, ox, oy + b - z, ox, oy - h - z], c1);
  for (let i = 1; i <= 3; i++) {
    const t = i / 4;
    p.line(
      [ox - a * (1 - t), oy - z - h * t, ox, oy + b * (1 - t) - z - h * t, ox + a * (1 - t), oy - z - h * t],
      0x5e3429,
      1,
      0.55,
    );
  }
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
): void {
  const { x: ox, y: oy } = isoProject(t.x, t.y);
  const hw = ISO_TW / 2;
  const hh = ISO_TH / 2;
  const h = tileHash(t.x, t.y);
  const isWater = (tile?: TileChunkItem) => tile?.biome === 'river' || tile?.biome === 'lake';

  let baseColor = GRASS_PALETTE[h % GRASS_PALETTE.length];
  if (t.biome === 'forest') baseColor = h % 2 === 0 ? 0x679349 : 0x6e9a4e;
  else if (t.biome === 'hill') baseColor = 0x8ea45c;
  else if (t.biome === 'mountain') baseColor = 0x7a8077;
  else if (isWater(t)) baseColor = h % 2 === 0 ? 0x3b7b96 : 0x4284a0;
  else if (t.biome === 'coast') baseColor = 0xd2be82;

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

  // Slight elevation shelf on hills
  if (overlay === 'terrain' && t.biome === 'hill') {
    isoBlock(p, ox, oy, hw, hh, 5, 0, baseColor, 0x738448, 0x5c6b3a);
  } else if (isWater(t)) {
    // Seamless flowing water diamond; only draw shoreline bank along dry neighbors
    isoDiamond(p, ox, oy, hw + 0.6, hh + 0.4, 0, baseColor);
    const shoreColor = 0x8f7e58;
    if (!isWater(neighbors?.n)) p.line([ox, oy - hh, ox + hw, oy], shoreColor, 2.2);
    if (!isWater(neighbors?.w)) p.line([ox - hw, oy, ox, oy - hh], shoreColor, 2.2);
    if (!isWater(neighbors?.s)) p.line([ox - hw, oy, ox, oy + hh], shoreColor, 1.4, 0.7);
    if (!isWater(neighbors?.e)) p.line([ox, oy + hh, ox + hw, oy], shoreColor, 1.4, 0.7);

    // Bridge diagonal river bends seamlessly
    if (isWater(neighbors?.se) && !isWater(neighbors?.s) && !isWater(neighbors?.e)) {
      isoDiamond(p, ox, oy + hh, hw * 0.42, hh * 0.42, 0, baseColor);
    }
    if (isWater(neighbors?.ne) && !isWater(neighbors?.n) && !isWater(neighbors?.e)) {
      isoDiamond(p, ox + hw, oy, hw * 0.42, hh * 0.42, 0, baseColor);
    }
    if (h % 3 === 0) {
      p.line([ox - 8, oy + 1, ox, oy - 1, ox + 8, oy + 1], 0x92cad8, 1.2, 0.65);
    }
  } else {
    isoDiamond(p, ox, oy, hw + 0.5, hh + 0.3, 0, baseColor);
  }

  if (overlay !== 'terrain') return;

  // Roads: smooth warm packed earth connected toward adjacent road tiles
  if (t.has_road) {
    isoDiamond(p, ox, oy, hw * 0.64, hh * 0.64, 0, 0xc3a877);
    if (neighbors?.n?.has_road) {
      p.poly([ox - 7, oy - 3, ox + 9, oy - 11, ox + 17, oy - 7, ox + 1, oy + 1], 0xc3a877);
    }
    if (neighbors?.s?.has_road) {
      p.poly([ox - 17, oy + 7, ox - 1, oy - 1, ox + 7, oy + 3, ox - 9, oy + 11], 0xc3a877);
    }
    if (neighbors?.e?.has_road) {
      p.poly([ox - 1, oy - 1, ox + 15, oy + 7, ox + 7, oy + 11, ox - 9, oy + 3], 0xc3a877);
    }
    if (neighbors?.w?.has_road) {
      p.poly([ox - 15, oy - 7, ox + 1, oy + 1, ox - 7, oy + 5, ox - 21, oy - 3], 0xc3a877);
    }
    p.ellipse(ox + ((h % 7) - 3) * 2, oy + (((h >> 3) % 5) - 2), 1.6, 0.9, 0xa38b5d);
  } else if (t.has_bridge) {
    isoDiamond(p, ox, oy, hw * 0.72, hh * 0.72, 2, 0x9a6d43);
    p.line([ox - 14, oy - 2, ox + 14, oy - 2], 0xc0905e, 2);
    p.line([ox - 14, oy + 3, ox + 14, oy + 3], 0x734e2e, 1.5);
  } else if (t.biome === 'grass') {
    // Subtle grass tufts & tiny meadow clover
    const dx = ((h % 19) - 9) * 1.6;
    const dy = (((h >> 5) % 9) - 4) * 1.1;
    p.line([ox + dx, oy + dy, ox + dx - 1.5, oy + dy - 3, ox + dx + 1.5, oy + dy - 2.5], 0x5d8944, 1, 0.75);
    if (h % 9 === 0) {
      p.circle(ox - dx * 0.7, oy - dy * 0.5, 1.4, 0xf2ebd2, 0.85);
    }
  }
}

export function drawIsoTree(p: IsoPainter, gx: number, gy: number): void {
  const { x: ox, y: oy } = isoProject(gx, gy);
  const h = tileHash(gx, gy);
  p.ellipse(ox + 3, oy + 3, 15, 7, 0x1c311f, 0.28);

  if (h % 3 === 0) {
    // Layered evergreen pine
    p.rect(ox - 2.5, oy - 16, 5, 16, 0x6b4730);
    p.poly([ox - 14, oy - 10, ox, oy - 30, ox + 14, oy - 10], 0x2f5e39);
    p.poly([ox - 11, oy - 20, ox, oy - 38, ox + 11, oy - 20], 0x3b7343);
    p.poly([ox - 8, oy - 29, ox, oy - 44, ox + 8, oy - 29], 0x4f8c4e);
  } else {
    // Rounded meadow/oak tree
    p.roundRect(ox - 3, oy - 24, 6, 25, 2, 0x764f36);
    p.rect(ox + 0.5, oy - 22, 2.5, 20, 0x523727);
    p.circle(ox - 8, oy - 24, 11, 0x366a3f);
    p.circle(ox + 8, oy - 22, 10.5, 0x295936);
    p.circle(ox, oy - 33, 13, 0x447f45);
    p.circle(ox - 5, oy - 34, 8, 0x619a4f);
    p.circle(ox + 6, oy - 31, 7, 0x4f8949);
    p.circle(ox - 2, oy - 40, 5.5, 0x78aa58);
  }
}

export function drawIsoMountain(p: IsoPainter, gx: number, gy: number): void {
  const { x: ox, y: oy } = isoProject(gx, gy);
  const h = tileHash(gx, gy);
  const peak = 32 + (h % 11);
  p.ellipse(ox + 2, oy + 4, 24, 10, 0x242c28, 0.28);
  // Left sunlit face + right cliff shadow face
  p.poly([ox - 26, oy + 2, ox, oy - peak, ox + 3, oy + 12, ox - 2, oy + 14], 0x9fa49a);
  p.poly([ox, oy - peak, ox + 26, oy + 2, ox + 2, oy + 14], 0x69716c);
  // Snow crown
  p.poly([ox - 8, oy - peak + 11, ox, oy - peak, ox + 2, oy - peak + 12], 0xeceee8);
  p.poly([ox, oy - peak, ox + 8, oy - peak + 11, ox + 2, oy - peak + 12], 0xcbd2cf);
}

export function drawIsoStructure(p: IsoPainter, st: StructureItem): void {
  const { x: ox, y: oy } = isoProject(st.x, st.y);

  if (st.status === 'ruined') {
    p.ellipse(ox + 2, oy + 3, 20, 9, 0x20221e, 0.25);
    isoBlock(p, ox - 7, oy + 2, 10, 5, 8, 0, 0x9c988c, 0x7b786e, 0x636158);
    isoBlock(p, ox + 9, oy - 1, 8, 4, 5, 0, 0x8e8a7e, 0x6e6b62, 0x57554e);
    return;
  }

  p.ellipse(ox + 3, oy + 4, 24, 10, 0x1b2f1e, 0.28);

  if (st.kind === 'farm_plot') {
    isoDiamond(p, ox, oy, 28, 13.5, 0, 0x7c5338);
    isoDiamond(p, ox, oy, 25, 11.5, 0, 0x966b41);
    for (let i = -2; i <= 2; i++) {
      for (let j = -2; j <= 2; j++) {
        const sp = isoProject(i * 0.14, j * 0.14);
        p.line([ox + sp.x, oy + sp.y, ox + sp.x, oy + sp.y - 7], 0x5e6e36, 1.6);
        p.ellipse(ox + sp.x, oy + sp.y - 7.5, 2.0, 3.3, 0xe8c45f);
      }
    }
  } else if (st.kind === 'well') {
    isoDiamond(p, ox, oy, 16, 8, 0, 0xa89f8b);
    p.ellipse(ox, oy - 2, 11, 6.5, 0x8c877c);
    p.ellipse(ox, oy - 4, 11, 6.5, 0xbab4a7);
    p.ellipse(ox, oy - 4.5, 7.5, 4, 0x3b7da3);
    p.rect(ox - 8, oy - 19, 2.5, 15, 0x6e4b30);
    p.rect(ox + 5.5, oy - 19, 2.5, 15, 0x6e4b30);
    isoRoof(p, ox, oy - 17, 13, 6.5, 0, 9, 0xa56145, 0x804732);
  } else if (st.kind === 'market') {
    isoDiamond(p, ox, oy, 27, 13.5, 0, 0xbeb39b);
    isoBlock(p, ox - 8, oy + 2, 7, 3.5, 6, 1, 0xd8b179, 0xa67948, 0x855e36);
    isoBlock(p, ox + 9, oy + 1, 7, 3.5, 6, 1, 0x82ad58, 0x9a7243, 0x7b5632);
    // Wooden awning poles
    p.rect(ox - 16, oy - 20, 2.5, 20, 0x6f4a2e);
    p.rect(ox + 13, oy - 20, 2.5, 20, 0x6f4a2e);
    // Terracotta & cream canopy
    isoRoof(p, ox, oy, 24, 12, 19, 12, 0xc34f46, 0x9c3b34);
    p.poly([ox - 12, oy - 22, ox, oy - 28, ox + 12, oy - 22, ox, oy - 16], 0xf2e8cf, 0.85);
  } else if (st.kind === 'workshop' || st.kind === 'mill') {
    const a = 18;
    const b = 9;
    const h = 17;
    isoBlock(p, ox, oy, a + 1.5, b + 1, 3.5, 0, 0xc2b298, 0x8f8572, 0x797262);
    isoBlock(p, ox, oy, a, b, h, 3.5, 0xebd0a3, 0xcda775, 0xab865b);
    p.line([ox - a, oy - 4, ox - a, oy - h - 3.5, ox, oy + b - h - 3.5, ox + a, oy - h - 3.5, ox + a, oy - 4], 0x7c553b, 1.8);
    p.line([ox, oy + b - 3.5, ox, oy + b - h - 3.5], 0x7c553b, 1.8);
    p.roundRect(ox - 4.5, oy - 10, 9, 17, 3.5, 0x644532);
    isoRoof(p, ox, oy, a + 3.5, b + 2.5, h + 3.5, 13, 0x8a704a, 0x63543a);
    // Log stack beside mill/workshop
    for (let i = 0; i < 3; i++) {
      p.roundRect(ox + 9 + i * 1.5, oy - i * 2.5, 12, 4, 1.5, 0x835a36);
      p.circle(ox + 10 + i * 1.5, oy + 2 - i * 2.5, 2, 0xd0a36a);
    }
  } else if (st.kind === 'granary' || st.kind === 'communal_store') {
    const a = 19.5;
    const b = 9.8;
    const h = 18;
    isoBlock(p, ox, oy, a + 1.5, b + 1, 3.5, 0, 0xc2b298, 0x8f8572, 0x797262);
    isoBlock(p, ox, oy, a, b, h, 3.5, 0xe8cd9e, 0xcba470, 0xa88258);
    p.roundRect(ox - 5, oy - 11, 9.5, 18, 2.5, 0x6b4b34);
    isoRoof(p, ox, oy, a + 3.5, b + 2.5, h + 3.5, 14, 0x9f6b47, 0x784e32);
    p.ellipse(ox - 14, oy + 2, 4, 2.5, 0xd8c395);
    p.ellipse(ox - 10, oy + 4.5, 4, 2.5, 0xc9b181);
  } else {
    // hut, school, clinic, town hall, etc.
    const isCivic = st.kind === 'school' || st.kind === 'clinic';
    const a = isCivic ? 20 : 16.5;
    const b = isCivic ? 10 : 8.2;
    const h = isCivic ? 19 : 15;
    const wallTop = st.kind === 'clinic' ? 0xf5f1e8 : 0xf0d3a3;
    const wallL = st.kind === 'clinic' ? 0xdcd7ca : 0xd4ad79;
    const wallR = st.kind === 'clinic' ? 0xbeb8ab : 0xb38b60;
    const roof1 = st.kind === 'clinic' ? 0x458b77 : st.kind === 'school' ? 0x52719c : 0xb65e43;
    const roof2 = st.kind === 'clinic' ? 0x316657 : st.kind === 'school' ? 0x3c5477 : 0x8e4636;

    isoBlock(p, ox, oy, a + 1.5, b + 1, 3.5, 0, 0xc2b298, 0x8f8572, 0x797262);
    isoBlock(p, ox, oy, a, b, h, 3.5, wallTop, wallL, wallR);
    p.line([ox - a, oy - 4, ox - a, oy - h - 3.5, ox, oy + b - h - 3.5, ox + a, oy - h - 3.5, ox + a, oy - 4], 0x7c553b, 1.8);
    p.line([ox, oy + b - 3.5, ox, oy + b - h - 3.5], 0x7c553b, 1.8);
    // Door + warm windows
    p.roundRect(ox - 4, oy - 10, 8, 16, 3, 0x694b37);
    p.roundRect(ox - 2.5, oy - 8, 5, 13, 2, 0x946f4a);
    for (const wx of [-10, 9.5]) {
      p.roundRect(ox + wx - 3, oy - h + 3, 6, 7, 1.2, 0x77563e);
      p.rect(ox + wx - 2, oy - h + 4.5, 4, 4.5, 0xefd28c);
    }
    isoRoof(p, ox, oy, a + 3.5, b + 2.5, h + 3.5, isCivic ? 14 : 11.5, roof1, roof2);
    // Chimney
    p.rect(ox + 9, oy - h - 18, 5, 8.5, 0x968975);
    p.rect(ox + 7.5, oy - h - 19.5, 8, 2.5, 0xb8aa90);
  }

  if (st.status !== 'active') {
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
): void {
  const { x: ox, y: oy } = isoProject(gx, gy);
  const bob = isMoving ? Math.sin(animTime * 10 + (c.appearance_seed % 7)) * 1.4 : 0;
  const stride = isMoving ? Math.sin(animTime * 10 + (c.appearance_seed % 7)) * 1.8 : 0;
  const scale = c.age_years < 13 ? 0.78 : 1;

  if (selected) {
    isoDiamond(p, ox, oy, 16, 8, 0, 0xffe066, 0.22);
    p.polyStroke([ox, oy - 8, ox + 16, oy, ox, oy + 8, ox - 16, oy], 0xffe066, 2, 0.95);
  }

  p.ellipse(ox + 1, oy + 2, 7.5 * scale, 3.3 * scale, 0x1d2e22, 0.32);
  // Legs
  p.line([ox - 2 * scale, oy - 4 * scale, ox - 2.5 * scale + stride, oy], 0x4e4337, 2.3);
  p.line([ox + 2 * scale, oy - 4 * scale, ox + 2.5 * scale - stride, oy], 0x4e4337, 2.3);

  const tunic =
    (c.job && JOB_COLORS[c.job]) || (c.reproductive_category === 'A' ? 0x4c7894 : 0xb86284);
  const skin = SKIN_HEX[Math.abs(c.appearance_seed || 0) % SKIN_HEX.length];
  const hair = c.age_years >= 62 ? 0xd9d6ce : 0x5d412d;

  p.roundRect(ox - 5 * scale, oy - 14 * scale + bob, 10 * scale, 11 * scale, 3, tunic);
  p.circle(ox, oy - 18 * scale + bob, 4.8 * scale, skin);

  if (c.job === 'farmer') {
    p.ellipse(ox, oy - 21.5 * scale + bob, 7.5 * scale, 2.5 * scale, 0xd8b45c);
    p.ellipse(ox, oy - 22.8 * scale + bob, 4.5 * scale, 2.2 * scale, 0xc39c44);
  } else {
    p.ellipse(ox, oy - 21 * scale + bob, 4.8 * scale, 2.6 * scale, hair);
  }
}
