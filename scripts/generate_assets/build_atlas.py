"""Generate original deterministic 32x32 shaded pixel-art sprite atlas for Genesis AI (§16)."""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageDraw

TILE = 32
COLS = 8

SPRITES = [
    "grass", "forest", "hill", "mountain", "river", "lake", "coast", "road",
    "bridge", "hut", "farm_plot", "well", "granary", "communal_store", "workshop", "market",
    "school", "clinic", "mill", "steam_plant", "factory", "generator", "comm_station", "solar_wind_array",
    "compute_lab", "observatory", "fusion_reactor", "habitat_dome", "ruin",
    "citizen_a", "citizen_b", "citizen_child",
    "citizen_farmer", "citizen_crafter", "citizen_trader", "citizen_healer", "citizen_gatherer", "citizen_laborer",
]

OUTLINE = (36, 28, 24, 255)


def _draw_sprite(draw: ImageDraw.ImageDraw, ox: int, oy: int, name: str) -> None:
    def r(x0: int, y0: int, x1: int, y1: int, col: tuple[int, int, int, int]) -> None:
        draw.rectangle([ox + x0, oy + y0, ox + x1, oy + y1], fill=col)

    def box(x0: int, y0: int, x1: int, y1: int, fill: tuple[int, int, int, int], edge: tuple[int, int, int, int] = OUTLINE) -> None:
        draw.rectangle([ox + x0, oy + y0, ox + x1, oy + y1], fill=fill, outline=edge)

    def px(x: int, y: int, col: tuple[int, int, int, int]) -> None:
        draw.point((ox + x, oy + y), fill=col)

    def circ(x0: int, y0: int, x1: int, y1: int, fill: tuple[int, int, int, int], edge: tuple[int, int, int, int] | None = None) -> None:
        draw.ellipse([ox + x0, oy + y0, ox + x1, oy + y1], fill=fill, outline=edge)

    def poly(pts: list[tuple[int, int]], fill: tuple[int, int, int, int], edge: tuple[int, int, int, int] | None = OUTLINE) -> None:
        draw.polygon([(ox + x, oy + y) for x, y in pts], fill=fill, outline=edge)

    if name == "grass":
        r(0, 0, 31, 31, (108, 178, 76, 255))
        for gx, gy in ((4, 6), (18, 9), (9, 23), (25, 20), (14, 15)):
            r(gx, gy, gx + 1, gy + 1, (90, 158, 60, 255))
            px(gx + 1, gy - 1, (134, 204, 96, 255))
        px(24, 6, (246, 224, 94, 255))  # tiny wildflower
        px(7, 17, (250, 248, 236, 255))

    elif name == "forest":
        r(0, 0, 31, 31, (82, 150, 62, 255))
        circ(4, 20, 27, 29, (52, 108, 44, 255))  # canopy shadow
        box(13, 18, 18, 28, (112, 74, 48, 255))  # trunk
        circ(4, 6, 27, 22, (42, 104, 46, 255), OUTLINE)
        circ(6, 4, 25, 18, (64, 138, 58, 255))
        circ(9, 6, 20, 13, (96, 172, 74, 255))  # sunlit crown

    elif name == "hill":
        r(0, 0, 31, 31, (124, 168, 78, 255))
        poly([(2, 26), (9, 12), (22, 11), (29, 26)], (152, 134, 96, 255))
        poly([(9, 12), (22, 11), (25, 17), (7, 17)], (126, 172, 80, 255), None)
        r(10, 20, 14, 22, (124, 110, 82, 255))
        r(20, 21, 24, 24, (132, 126, 116, 255))

    elif name == "mountain":
        r(0, 0, 31, 31, (108, 128, 92, 255))
        poly([(1, 30), (14, 4), (21, 14), (25, 10), (31, 30)], (104, 108, 120, 255))
        poly([(14, 4), (21, 14), (17, 30), (31, 30), (25, 10)], (78, 82, 94, 255), OUTLINE)
        poly([(14, 4), (10, 12), (14, 11), (18, 13)], (236, 242, 248, 255), OUTLINE)
        poly([(25, 10), (22, 15), (27, 15)], (228, 234, 242, 255), None)

    elif name in ("river", "lake"):
        r(0, 0, 31, 31, (54, 134, 208, 255))
        r(0, 0, 31, 2, (74, 154, 224, 255))
        for rx, ry in ((4, 7), (17, 12), (8, 20), (21, 25)):
            r(rx, ry, rx + 5, ry + 1, (148, 212, 252, 255))
            r(rx + 1, ry - 1, rx + 3, ry - 1, (206, 238, 255, 255))

    elif name == "coast":
        r(0, 0, 31, 31, (226, 202, 138, 255))
        for sx, sy in ((5, 8), (18, 6), (12, 22), (25, 18)):
            r(sx, sy, sx + 1, sy, (202, 174, 114, 255))
            px(sx + 3, sy + 2, (242, 224, 170, 255))

    elif name == "road":
        r(0, 0, 31, 31, (108, 178, 76, 255))
        r(4, 0, 27, 31, (194, 158, 110, 255))
        r(0, 4, 31, 27, (194, 158, 110, 255))
        for px0, py0 in ((8, 8), (19, 10), (12, 21), (22, 20)):
            r(px0, py0, px0 + 2, py0 + 1, (170, 134, 88, 255))

    elif name == "bridge":
        r(0, 0, 31, 31, (54, 134, 208, 255))
        box(0, 6, 31, 25, (164, 114, 68, 255))
        r(0, 6, 31, 8, (120, 78, 42, 255))
        r(0, 23, 31, 25, (120, 78, 42, 255))
        for x in range(3, 31, 5):
            r(x, 9, x, 22, (132, 88, 48, 255))

    elif name == "hut":
        r(0, 0, 31, 31, (108, 178, 76, 255))
        box(5, 14, 26, 29, (236, 218, 184, 255))  # cream plaster walls
        r(5, 25, 26, 29, (144, 132, 118, 255))    # stone base
        r(13, 19, 18, 29, (116, 74, 42, 255))     # timber door
        box(7, 17, 11, 21, (250, 206, 104, 255))  # warm lit window
        box(20, 17, 24, 21, (250, 206, 104, 255))
        box(21, 3, 25, 10, (136, 130, 128, 255))  # chimney
        poly([(2, 15), (16, 4), (29, 15)], (224, 178, 80, 255))  # golden thatched roof
        poly([(16, 4), (29, 15), (16, 15)], (196, 148, 58, 255), None)

    elif name == "farm_plot":
        r(0, 0, 31, 31, (108, 178, 76, 255))
        box(2, 2, 29, 29, (128, 86, 48, 255))
        for y in (5, 11, 17, 23):
            r(4, y, 27, y + 3, (98, 162, 56, 255))
            r(5, y, 26, y + 1, (232, 196, 68, 255))  # golden wheat tops

    elif name == "well":
        r(0, 0, 31, 31, (186, 156, 112, 255))
        circ(6, 13, 25, 29, (148, 154, 166, 255), OUTLINE)
        circ(9, 15, 22, 23, (52, 136, 212, 255), OUTLINE)
        r(7, 7, 9, 19, (124, 82, 46, 255))
        r(22, 7, 24, 19, (124, 82, 46, 255))
        poly([(5, 9), (16, 3), (26, 9)], (156, 86, 56, 255))

    elif name in ("granary", "communal_store"):
        r(0, 0, 31, 31, (176, 148, 108, 255))
        box(4, 12, 27, 29, (188, 142, 86, 255))
        r(12, 18, 19, 29, (108, 68, 38, 255))
        r(6, 23, 10, 28, (226, 206, 158, 255))  # grain sack
        roof = (176, 82, 56, 255) if name == "granary" else (142, 92, 62, 255)
        poly([(2, 13), (16, 3), (29, 13)], roof)

    elif name == "workshop":
        r(0, 0, 31, 31, (176, 148, 108, 255))
        box(3, 13, 27, 29, (162, 126, 92, 255))
        box(21, 3, 26, 12, (112, 112, 120, 255))  # forge chimney
        box(11, 18, 20, 29, (64, 62, 68, 255))    # open smithy hearth
        r(13, 21, 18, 25, (242, 136, 48, 255))    # forge glow
        poly([(2, 14), (15, 5), (28, 14)], (126, 78, 68, 255))

    elif name == "market":
        r(0, 0, 31, 31, (186, 156, 112, 255))
        box(4, 15, 27, 29, (198, 162, 106, 255))
        r(6, 20, 12, 26, (108, 174, 74, 255))   # produce crate
        r(18, 20, 25, 26, (232, 178, 64, 255))  # grain crate
        box(2, 6, 29, 15, (198, 58, 72, 255))
        for x in (6, 14, 22):
            r(x, 7, x + 3, 14, (248, 240, 220, 255))

    elif name in ("school", "clinic"):
        r(0, 0, 31, 31, (176, 148, 108, 255))
        box(4, 13, 27, 29, (242, 236, 224, 255))
        roof = (68, 112, 178, 255) if name == "school" else (214, 72, 80, 255)
        poly([(2, 14), (16, 3), (29, 14)], roof)
        r(13, 20, 18, 29, (108, 74, 52, 255))
        if name == "clinic":
            r(14, 15, 17, 19, (214, 72, 80, 255))
            r(13, 16, 18, 18, (214, 72, 80, 255))

    elif name in ("mill", "steam_plant", "factory", "generator", "comm_station", "solar_wind_array", "compute_lab", "observatory", "fusion_reactor", "habitat_dome"):
        r(0, 0, 31, 31, (148, 152, 144, 255))
        futuristic = name in ("compute_lab", "observatory", "fusion_reactor", "habitat_dome", "solar_wind_array")
        wall = (196, 212, 228, 255) if futuristic else (142, 136, 132, 255)
        accent = (68, 196, 236, 255) if futuristic else (228, 142, 58, 255)
        box(5, 10, 26, 29, wall)
        r(9, 14, 22, 22, accent)
        if name == "mill":
            draw.line([(ox + 4, oy + 4), (ox + 27, oy + 27)], fill=(236, 222, 186, 255), width=2)
            draw.line([(ox + 27, oy + 4), (ox + 4, oy + 27)], fill=(236, 222, 186, 255), width=2)

    elif name == "ruin":
        r(0, 0, 31, 31, (108, 178, 76, 255))
        box(5, 16, 13, 28, (124, 120, 114, 255))
        box(17, 13, 26, 28, (108, 104, 98, 255))
        r(7, 19, 10, 22, (82, 146, 62, 255))

    elif name.startswith("citizen"):
        # Distinct shaded 32x32 citizen sprite with crisp outline
        tunics = {
            "citizen_a": (78, 124, 214, 255),
            "citizen_b": (196, 94, 144, 255),
            "citizen_child": (236, 192, 68, 255),
            "citizen_farmer": (92, 156, 78, 255),
            "citizen_crafter": (184, 104, 58, 255),
            "citizen_trader": (146, 88, 186, 255),
            "citizen_healer": (228, 234, 240, 255),
            "citizen_gatherer": (122, 148, 74, 255),
            "citizen_laborer": (78, 124, 214, 255),
        }
        tunic = tunics.get(name, (94, 128, 214, 255))
        is_child = name == "citizen_child"
        top = 7 if is_child else 4
        # Ground shadow
        circ(9, 26, 22, 30, (24, 30, 24, 110))
        # Legs
        box(11, 21, 14, 27, (64, 58, 68, 255))
        box(17, 21, 20, 27, (64, 58, 68, 255))
        # Torso / tunic
        box(9, top + 9, 22, 22, tunic)
        # Head
        box(10, top + 1, 21, top + 10, (240, 200, 166, 255))
        # Hair / Hat
        if name == "citizen_farmer":
            box(7, top, 24, top + 3, (226, 188, 86, 255))
            box(10, top - 2, 21, top + 1, (206, 166, 68, 255))
        elif name == "citizen_healer":
            box(10, top - 1, 21, top + 3, (196, 68, 78, 255))
        else:
            box(10, top - 1, 21, top + 3, (82, 54, 38, 255))
        # Eyes
        px(13, top + 6, OUTLINE)
        px(18, top + 6, OUTLINE)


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
