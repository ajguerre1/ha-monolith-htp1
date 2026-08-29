#!/usr/bin/env python3
"""Generate the Monolith HTP-1 brand assets.

    python scripts/make_brand_assets.py

## Why the icon is keyed rather than tiled

A custom integration's icon comes from ``custom_components/<domain>/brand/`` -- since Home
Assistant 2026.3 the frontend fetches it through ``/api/brands/integration/{domain}/{image}``, and
a local ``brand/`` directory takes priority over the brands CDN. Nothing is submitted anywhere;
``home-assistant/brands`` refuses pull requests for custom components.

Home Assistant serves ``icon``, ``logo``, their ``@2x`` variants, and a ``dark_`` prefixed version
of each, choosing the ``dark_`` one on a dark theme.

**This used to ship one opaque tile.** The mark was composited onto a dark rounded tile, which is
self-contained and therefore readable on both themes -- but it is still a dark tile on a light
one, where a logo would read better than a badge.

The mark is monochrome -- white artwork on near-black, 119 distinct opaque colours and almost all
of those anti-aliasing -- so it can simply be keyed instead. The background comes off, and the ink is
recoloured per theme: white for dark, near-black for light. Nothing is composited onto a tile, so
nothing has to read against a background it was not drawn for.

The original was passed to the old script as ``sys.argv[1]`` and never committed, so the source
here is the 512 px asset that shipped -- now committed, so this is reproducible rather than
dependent on a file that happened to be on someone's disk. 1:1 for ``@2x``, a downscale for the
rest.

## No logo

``home-assistant/brands`` treats logo as optional and falls back to the icon, and it rejects
images with empty space at the edges. A "logo" that is just this square mark centred on a wide
canvas is all padding: it would be rejected, and it would add nothing over the fallback. That
reasoning predates this rewrite and still holds.

Pillow and NumPy are development dependencies only. ``manifest.json`` stays at
``requirements: []``.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[1]
SOURCE = REPO_ROOT / "assets" / "monolith-htp1.png"
BRAND_DIR = REPO_ROOT / "custom_components" / "ha_monolith_htp1" / "brand"

#: How far a pixel must sit from the artwork's own background before it counts as ink, summed
#: across the channels. Well above the anti-aliasing around the glyph edges and far below the 700
#: that separates this artwork's near-black ground from its white ink.
INK_DISTANCE = 90

#: Ink colour per variant. The empty prefix is the light theme, which needs dark ink; ``dark_``
#: keeps the artwork's own white.
INK = {"": (17, 17, 17), "dark_": (255, 255, 255)}

ICON_SIZE = 256


def keyed(path: Path) -> np.ndarray:
    """Load the artwork and return an alpha mask with the tile removed.

    The background is the **most common opaque colour**, not the corner pixel. This artwork sits
    on a *rounded* tile, so its corners are already transparent -- reading one would key against
    nothing and mark the entire tile as ink.
    """
    image = Image.open(path).convert("RGBA")
    rgb = np.array(image.convert("RGB")).astype(np.int16)
    opaque = np.array(image)[:, :, 3] > 200

    flat = rgb[opaque].reshape(-1, 3)
    colours, counts = np.unique(flat, axis=0, return_counts=True)
    tile = colours[counts.argmax()]

    distance = np.abs(rgb - tile).sum(axis=2)
    return np.where(opaque & (distance > INK_DISTANCE), 255, 0).astype(np.uint8)


def bounds(alpha: np.ndarray) -> tuple[int, int, int, int]:
    """Inclusive bounding box of everything opaque."""
    ys, xs = np.where(alpha > 0)
    return int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())


def resized(alpha: np.ndarray, box: tuple[int, int, int, int], size: tuple[int, int]) -> np.ndarray:
    """Crop a coverage mask and scale it.

    Only coverage is interpolated -- the ink is a flat colour applied afterwards -- so there is no
    premultiply/divide round trip to do. The clamp still matters: Lanczos overshoots, and an alpha
    above 255 or below 0 wraps when cast.
    """
    left, top, right, bottom = box
    crop = Image.fromarray(alpha[top : bottom + 1, left : right + 1], "L")
    scaled = np.array(crop.resize(size, Image.LANCZOS)).astype(np.float64)
    return np.clip(scaled, 0, 255).round().astype(np.uint8)


def inked(coverage: np.ndarray, colour: tuple[int, int, int]) -> Image.Image:
    """Paint a flat ink colour through a coverage mask onto transparency."""
    rgb = np.zeros((*coverage.shape, 3), dtype=np.uint8)
    rgb[:] = colour
    return Image.fromarray(np.dstack([rgb, coverage]), "RGBA")


def centred(art: Image.Image, size: tuple[int, int]) -> Image.Image:
    """Place art on a transparent canvas of the given size."""
    canvas = Image.new("RGBA", size, (0, 0, 0, 0))
    canvas.paste(art, ((size[0] - art.width) // 2, (size[1] - art.height) // 2), art)
    return canvas


def check_trimmed(path: Path) -> str:
    """``home-assistant/brands`` requires minimal empty space at the edges.

    The mark spans the canvas in its **longer** dimension, not both. An earlier version of this
    check demanded both, which is only satisfiable by a mark that is exactly square -- and the
    obvious way to satisfy it is to scale to fill, which silently stretches the logo. This ink is
    456x428, so filling a square canvas distorts it by 6.5%. The check now asserts what "minimal
    empty space" actually means: touching the edges it can touch.
    """
    with Image.open(path) as image:
        width, height = image.size
        bbox = image.convert("RGBA").getbbox()
        if bbox is None:
            return "EMPTY"
        spans_x = bbox[0] == 0 and bbox[2] == width
        spans_y = bbox[1] == 0 and bbox[3] == height
        if spans_x or spans_y:
            return "trimmed"
        return f"NOT TRIMMED - content bbox {bbox} inside {image.size}"


def main() -> int:
    if not SOURCE.exists():
        print(f"{SOURCE} is missing; the brand images are generated from it")
        return 1

    alpha = keyed(SOURCE)
    box = bounds(alpha)
    mark_w, mark_h = box[2] - box[0] + 1, box[3] - box[1] + 1

    BRAND_DIR.mkdir(parents=True, exist_ok=True)
    for stale in ("logo.png", "logo@2x.png"):
        (BRAND_DIR / stale).unlink(missing_ok=True)

    written: list[Path] = []
    for prefix, colour in INK.items():
        for scale, suffix in ((1, ""), (2, "@2x")):
            side = ICON_SIZE * scale
            # Fit the longer edge and centre, rather than scaling to fill: this ink is 456x428,
            # and filling a square canvas would stretch the logo vertically by 6.5%.
            fit_w = side if mark_w >= mark_h else round(side * mark_w / mark_h)
            fit_h = side if mark_h > mark_w else round(side * mark_h / mark_w)
            art = centred(inked(resized(alpha, box, (fit_w, fit_h)), colour), (side, side))
            path = BRAND_DIR / f"{prefix}icon{suffix}.png"
            art.save(path, "PNG", optimize=True)
            written.append(path)

    print(f"{SOURCE.name}: mark {mark_w}x{mark_h}")
    for path in sorted(written):
        with Image.open(path) as check:
            size = f"{check.size[0]}x{check.size[1]}"
        print(f"  {path.name:<18} {size:<10} {check_trimmed(path)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
