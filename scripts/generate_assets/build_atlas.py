"""Generate original deterministic pixel-art sprite atlas (16x16 tiles/sprites) for Genesis AI (§16)."""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageDraw

TILE = 16
COLS = 8

SPRITES = [
    "grass", "forest", "hill", "mountain", "river", "lake", "coast", "road",
    "bridge", "hut", "farm_plot", "well", "granary", "communal_store", "workshop", "market",
    "school", "clinic", "mill", "steam_plant", "factory", "generator", "comm_station", "solar_wind_array",
    "compute_lab", "observatory", "fusion_reactor", "habitat_dome", "ruin", "citizen_a", "citizen_b", "citizen_child",
]


def _draw_sprite(draw: ImageDraw.ImageDraw, ox: int, oy: int, name: str) -> None:
    def rect(x0: int, y0: int, x1: int, y1: int, color: tuple[int, int, int, int]) -> None:
        draw.rectangle([ox + x0, oy + y0, ox + x1, oy + y1], fill=color)

    def px(x: int, y: int, color: tuple[int, int, int, int]) -> None:
        draw.point((ox + x, oy + y), fill=color)

    if name == "grass":
        rect(0, 0, 15, 15, (106, 176, 76, 255))
        for x, y in ((2, 3), (7, 10), (12, 5), (5, 13)):
            px(x, y, (88, 156, 62, 255))
            px(x + 1, y - 1, (128, 198, 92, 255))
    elif name == "forest":
        rect(0, 0, 15, 15, (72, 138, 64, 255))
        rect(6, 10, 9, 14, (109, 76, 61, 255))
        rect(3, 4, 12, 10, (46, 110, 48, 255))
        rect(5, 2, 10, 6, (62, 134, 58, 255))
    elif name == "hill":
        rect(0, 0, 15, 15, (134, 158, 94, 255))
        rect(2, 8, 13, 13, (124, 114, 88, 255))
        rect(4, 5, 11, 8, (148, 136, 104, 255))
    elif name == "mountain":
        rect(0, 0, 15, 15, (104, 104, 112, 255))
        rect(2, 6, 13, 15, (84, 84, 94, 255))
        rect(5, 2, 10, 6, (226, 232, 240, 255))
    elif name in ("river", "lake"):
        rect(0, 0, 15, 15, (56, 132, 206, 255))
        for x, y in ((2, 4), (3, 4), (9, 10), (10, 10), (5, 13)):
            px(x, y, (146, 206, 248, 255))
    elif name == "coast":
        rect(0, 0, 15, 15, (218, 198, 138, 255))
    elif name == "road":
        rect(0, 0, 15, 15, (106, 176, 76, 255))
        rect(2, 2, 13, 13, (176, 148, 112, 255))
    elif name == "bridge":
        rect(0, 0, 15, 15, (56, 132, 206, 255))
        rect(0, 3, 15, 12, (156, 112, 72, 255))
        rect(0, 3, 15, 4, (112, 78, 48, 255))
        rect(0, 11, 15, 12, (112, 78, 48, 255))
    elif name == "hut":
        rect(2, 6, 13, 14, (222, 204, 176, 255))
        rect(1, 2, 14, 7, (196, 94, 66, 255))
        rect(6, 9, 9, 14, (110, 70, 44, 255))
    elif name == "farm_plot":
        rect(1, 1, 14, 14, (132, 92, 54, 255))
        for y in (3, 7, 11):
            rect(2, y, 13, y + 1, (226, 184, 62, 255))
    elif name == "well":
        rect(3, 5, 12, 13, (142, 148, 158, 255))
        rect(5, 6, 10, 10, (56, 132, 206, 255))
        rect(3, 2, 12, 3, (130, 88, 52, 255))
    elif name in ("granary", "communal_store"):
        rect(2, 5, 13, 14, (192, 152, 94, 255))
        rect(1, 2, 14, 5, (168, 82, 56, 255))
        rect(5, 8, 10, 14, (124, 86, 48, 255))
    elif name == "workshop":
        rect(1, 5, 14, 14, (166, 132, 98, 255))
        rect(1, 2, 14, 5, (128, 84, 74, 255))
        rect(11, 1, 13, 4, (92, 92, 98, 255))
    elif name == "market":
        rect(2, 7, 13, 14, (206, 174, 122, 255))
        rect(1, 3, 14, 6, (186, 68, 92, 255))
        rect(4, 3, 7, 6, (242, 232, 212, 255))
        rect(10, 3, 12, 6, (242, 232, 212, 255))
    elif name in ("school", "clinic"):
        color_roof = (82, 118, 176, 255) if name == "school" else (214, 78, 86, 255)
        rect(2, 5, 13, 14, (238, 232, 222, 255))
        rect(1, 2, 14, 5, color_roof)
        rect(6, 9, 9, 14, (108, 76, 54, 255))
    elif name in ("mill", "steam_plant", "factory", "generator", "comm_station", "solar_wind_array", "compute_lab", "observatory", "fusion_reactor", "habitat_dome"):
        rect(2, 4, 13, 14, (126, 136, 152, 255))
        accent = (88, 186, 224, 255) if name in ("compute_lab", "observatory", "fusion_reactor", "habitat_dome") else (218, 146, 68, 255)
        rect(4, 6, 11, 10, accent)
    elif name == "ruin":
        rect(2, 9, 6, 14, (122, 118, 112, 255))
        rect(9, 7, 13, 14, (106, 102, 98, 255))
    elif name.startswith("citizen"):
        tunic = (94, 128, 214, 255) if name == "citizen_a" else ((188, 98, 146, 255) if name == "citizen_b" else (228, 186, 78, 255))
        rect(5, 2, 10, 6, (236, 198, 164, 255))  # head
        rect(5, 1, 10, 3, (78, 54, 38, 255))     # hair
        rect(4, 7, 11, 12, tunic)                # body
        rect(5, 12, 7, 15, (64, 64, 76, 255))    # left leg
        rect(8, 12, 10, 15, (64, 64, 76, 255))   # right leg


def build_atlas(out_dir: Path) -> None:
    rows = (len(SPRITES) + COLS - 1) // COLS
    img = Image.new("RGBA", (COLS * TILE, rows * TILE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    frames: dict[str, dict[str, int]] = {}
    for idx, name in enumerate(SPRITES):
        cx = idx % COLS
        cy = idx // COLS
        ox, oy = cx * TILE, cy * TILE
        _draw_sprite(draw, ox, oy, name)
        frames[name] = {"x": ox, "y": oy, "w": TILE, "h": TILE}

    out_dir.mkdir(parents=True, exist_ok=True)
    img.save(out_dir / "atlas.png", format="PNG")
    (out_dir / "atlas.json").write_text(
        json.dumps({"tile_size": TILE, "frames": frames}, indent=2),
        encoding="utf-8",
    )


if __name__ == "__main__":
    repo_root = Path(__file__).resolve().parents[2]
    build_atlas(repo_root / "web" / "public" / "assets")
