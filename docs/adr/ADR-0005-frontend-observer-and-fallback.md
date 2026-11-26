# ADR-0005: Desktop-Only English Observer UI (PixiJS + Canvas2D Fallback)

- **Status:** Accepted
- **Date:** 2026-11-26

## Context
Visitors need a responsive 2D pixel-art map, causal history explorer, and citizen inspector on static GitHub Pages without WebGL crashes or mobile/i18n overhead.

## Decision
1. Build a React + TypeScript + Vite static SPA using hash routing (`#/`, `#/citizens`, etc.) for zero-config GitHub Pages reload compatibility.
2. Render the 128×128 tile world with PixiJS (`roundPixels: true`, nearest-neighbor `scaleMode: 'nearest'`, 30 FPS cap, hidden-tab pause), with an automatic Canvas2D / accessible DOM tile fallback when WebGL is unavailable or `prefers-reduced-motion` is enabled.
3. Enforce desktop/laptop viewports (`>=1024×768`), English-only text, React auto-escaping (`textContent` only, zero `dangerouslySetInnerHTML`), and a read-only public data contract pinning a single `snapshot_id`.

## Consequences
- Lightweight initial bundle, reliable rendering across GPU/headless environments, and zero client-side secrets or AI calls.
