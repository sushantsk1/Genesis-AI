import type { StructureItem } from '../types/genesis';
import { isoProject, tileHash, type IsoPainter } from './isoDraw';

export interface AmbientParticle {
  x: number;
  y: number;
  vx: number;
  vy: number;
  life: number;
  maxLife: number;
  size: number;
  color: number;
  alpha: number;
  kind: 'burst' | 'smoke' | 'spark';
}

export function spawnEventBurst(
  list: AmbientParticle[],
  gx: number,
  gy: number,
  kind: 'dust' | 'gold' | 'leaf' | 'spark' | 'water' | 'heart' | 'wood',
): void {
  if (list.length > 140) return;
  const { x: ox, y: oy } = isoProject(gx, gy);
  const count = kind === 'gold' || kind === 'spark' ? 7 : 5;
  const palette: Record<typeof kind, number[]> = {
    dust: [0xdccaa4, 0xc4b088],
    gold: [0xffe066, 0xf2b73f, 0xfff5c0],
    leaf: [0x78b856, 0x5c9440, 0x9fd06e],
    spark: [0x82d4ff, 0xffe680, 0xffffff],
    water: [0x7cd4f0, 0xc2effc, 0x4ca6cc],
    heart: [0xf27999, 0xffa6bc, 0xffe0e8],
    wood: [0xc48b52, 0x966638, 0xe0b67a],
  };
  const colors = palette[kind];
  for (let i = 0; i < count; i++) {
    const angle = (Math.PI * 2 * i) / count + (Math.random() - 0.5) * 0.5;
    const speed = kind === 'heart' ? 10 + Math.random() * 10 : 14 + Math.random() * 20;
    list.push({
      x: ox + (Math.random() - 0.5) * 8,
      y: oy - 12 - Math.random() * 8,
      vx: Math.cos(angle) * speed * (kind === 'heart' ? 0.5 : 1),
      vy: Math.sin(angle) * speed * 0.55 - (kind === 'heart' ? 22 : 18),
      life: 0,
      maxLife: 0.7 + Math.random() * 0.45,
      size: kind === 'gold' || kind === 'spark' ? 2.4 : 2.1,
      color: colors[i % colors.length],
      alpha: 0.95,
      kind: 'burst',
    });
  }
}

export function stepParticles(list: AmbientParticle[], dt: number): void {
  for (let i = list.length - 1; i >= 0; i--) {
    const p = list[i];
    p.life += dt;
    if (p.life >= p.maxLife) {
      list.splice(i, 1);
      continue;
    }
    p.x += p.vx * dt;
    p.y += p.vy * dt;
    if (p.kind === 'burst') {
      p.vy += 32 * dt; // gentle gravity
      p.vx *= 0.96;
    } else if (p.kind === 'smoke') {
      p.vx += 2.2 * dt;
      p.size += 3.2 * dt;
    }
  }
}

export function drawParticles(p: IsoPainter, list: AmbientParticle[]): void {
  for (const pt of list) {
    const t = pt.life / pt.maxLife;
    const fade = pt.kind === 'smoke' ? (1 - t) * (1 - t) * pt.alpha : (1 - t) * pt.alpha;
    if (fade <= 0.02) continue;
    p.circle(pt.x, pt.y, pt.size, pt.color, fade);
  }
}

/** Draw soft deterministic chimney smoke directly from time (zero GC allocations). */
export function drawChimneySmoke(
  p: IsoPainter,
  structures: StructureItem[],
  animTime: number,
  bounds: { minX: number; maxX: number; minY: number; maxY: number },
  intensity = 1,
): void {
  for (const s of structures) {
    if (s.status !== 'active') continue;
    if (s.x < bounds.minX - 1 || s.x > bounds.maxX + 1 || s.y < bounds.minY - 1 || s.y > bounds.maxY + 1) continue;
    if (s.kind !== 'hut' && s.kind !== 'workshop' && s.kind !== 'mill' && s.kind !== 'clinic' && s.kind !== 'school') {
      continue;
    }
    const { x: ox, y: oy } = isoProject(s.x, s.y);
    const seed = tileHash(s.x, s.y);
    const cx = s.kind === 'workshop' || s.kind === 'mill' ? ox + 12 : ox + 11.5;
    const cy = s.kind === 'school' || s.kind === 'clinic' ? oy - 38 : oy - 34;

    const puffs = s.kind === 'workshop' || s.kind === 'mill' ? 4 : 3;
    for (let i = 0; i < puffs; i++) {
      const cycle = ((animTime * 0.42 + i / puffs + (seed % 97) / 97) % 1);
      const px = cx + Math.sin(animTime * 1.1 + i + seed) * 2.5 + cycle * 11;
      const py = cy - cycle * 26;
      const radius = 2.6 + cycle * 5.2;
      const alpha = Math.sin(cycle * Math.PI) * 0.36 * intensity;
      if (alpha > 0.02) {
        p.circle(px, py, radius, s.kind === 'workshop' ? 0xd9d6d0 : 0xf4f0e6, alpha);
      }
    }
  }
}

/** Soft drifting cloud shadows lazily moving across the world layer. */
export function drawCloudShadows(
  p: IsoPainter,
  centerWorldX: number,
  centerWorldY: number,
  viewRadius: number,
  animTime: number,
  weather: string,
): void {
  const wLower = (weather || '').toLowerCase();
  const isCloudy = wLower.includes('cloud') || wLower.includes('rain') || wLower.includes('storm') || wLower.includes('fog');
  const count = isCloudy ? 5 : 2;
  const span = Math.max(900, viewRadius * 2.2);

  for (let i = 0; i < count; i++) {
    const speed = 14 + (i % 3) * 5;
    const ox = ((animTime * speed + i * 310) % span) - span / 2 + centerWorldX;
    const oy = ((i * 217) % (span * 0.6)) - span * 0.3 + centerWorldY + Math.sin(animTime * 0.1 + i) * 18;
    const rx = 110 + (i % 3) * 42;
    const ry = 46 + (i % 2) * 18;
    const alpha = isCloudy ? 0.095 : 0.045;
    p.ellipse(ox, oy, rx, ry, 0x162426, alpha);
    p.ellipse(ox + rx * 0.35, oy - 6, rx * 0.6, ry * 0.72, 0x162426, alpha * 0.7);
  }
}

/** Ambient birds soaring lazily in high arcs (purely decorative diorama life). */
export function drawAmbientBirds(
  p: IsoPainter,
  centerWorldX: number,
  centerWorldY: number,
  animTime: number,
  isNight: boolean,
): void {
  if (isNight) return;
  for (let i = 0; i < 4; i++) {
    const t = animTime * (0.28 + i * 0.04) + i * 1.7;
    const x = centerWorldX + Math.sin(t) * (240 + i * 45) + ((t * 16) % 360) - 180;
    const y = centerWorldY - 90 + Math.cos(t * 0.8 + i) * 85;
    const wing = Math.sin(animTime * 7 + i * 2.1) * 3;
    // Soft ground shadow
    p.ellipse(x + 12, y + 48, 3.2, 1.3, 0x16241d, 0.14);
    // Tiny V-silhouette bird
    p.line([x - 4, y + wing, x, y, x + 4, y + wing], 0x2a312c, 1.3, 0.7);
  }
}

/** Gentle glowing fireflies drifting near the village at Golden Hour / Night. */
export function drawFireflies(
  p: IsoPainter,
  centerWorldX: number,
  centerWorldY: number,
  animTime: number,
): void {
  for (let i = 0; i < 16; i++) {
    const seed = i * 137.5;
    const x = centerWorldX + Math.sin(animTime * 0.45 + seed) * (120 + (i % 5) * 48) + Math.cos(seed) * 90;
    const y = centerWorldY + Math.cos(animTime * 0.38 + seed * 1.3) * (65 + (i % 4) * 32) + Math.sin(seed) * 55;
    const pulse = (Math.sin(animTime * 2.6 + seed) + 1) * 0.5;
    if (pulse < 0.25) continue;
    p.circle(x, y, 4.5, 0xffe484, pulse * 0.18);
    p.circle(x, y, 1.5, 0xfff5b8, pulse * 0.82);
  }
}

/** Weather screen-space overlay (rain streaks, snow, mist, warm sun motes). */
export function drawWeatherScreenEffect(
  p: IsoPainter,
  cw: number,
  ch: number,
  animTime: number,
  weather: string,
  isNight: boolean,
): void {
  const wLower = (weather || '').toLowerCase();

  if (wLower.includes('rain') || wLower.includes('storm') || wLower.includes('drizzle')) {
    const drops = wLower.includes('storm') ? 58 : 34;
    for (let i = 0; i < drops; i++) {
      const seed = i * 73.1;
      const x = ((seed * 37 + animTime * 190) % (cw + 120)) - 60;
      const y = ((seed * 53 + animTime * 520) % (ch + 80)) - 40;
      p.line([x, y, x - 6, y + 16], 0xbfe2f5, wLower.includes('storm') ? 1.4 : 1.0, 0.42);
    }
    p.poly([0, 0, cw, 0, cw, ch, 0, ch], 0x1f3445, wLower.includes('storm') ? 0.14 : 0.08);
    return;
  }

  if (wLower.includes('snow') || wLower.includes('frost') || wLower.includes('cold')) {
    for (let i = 0; i < 42; i++) {
      const seed = i * 91.7;
      const x = ((seed * 41 + animTime * (18 + (i % 4) * 5) + Math.sin(animTime + i) * 14) % (cw + 40)) - 20;
      const y = ((seed * 29 + animTime * (34 + (i % 3) * 10)) % (ch + 40)) - 20;
      p.circle(x, y, 1.3 + (i % 3) * 0.6, 0xf2f7fa, 0.55);
    }
    return;
  }

  if (wLower.includes('fog') || wLower.includes('mist')) {
    for (let i = 0; i < 3; i++) {
      const x = ((animTime * 12 + i * 320) % (cw + 420)) - 210;
      p.ellipse(x, ch * (0.28 + i * 0.24), 260, 68, 0xe8eee9, 0.1);
    }
    return;
  }

  // Clear / cloudy daytime floating warm sun motes
  if (!isNight) {
    const motes = wLower.includes('cloud') ? 8 : 14;
    for (let i = 0; i < motes; i++) {
      const seed = i * 53.3;
      const x = ((seed * 31 + animTime * (8 + (i % 3) * 3)) % cw);
      const y = ((seed * 47 + Math.sin(animTime * 0.6 + i) * 18) % ch + ch) % ch;
      const alpha = (Math.sin(animTime * 1.4 + seed) + 1) * 0.14;
      p.circle(x, y, 1.8, 0xfff4cf, alpha);
    }
  }
}
