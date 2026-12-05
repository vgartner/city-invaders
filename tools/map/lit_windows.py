#!/usr/bin/env python3
"""Windows that light up at night on the photographed facades.

The facade photos of a map are packed into atlas pages inside its .glb
(osm2gltf.py, materials atlas_<n>). This finds the windows in each page -
dark, compact patches in a daytime photo - and writes a picture of the
same layout with some of them lit: <map>.atlas_<n>.lit.jpg beside the
.glb. The game adds it to the page's material as its emission in a night
phase (open_world.gd, _photo_windows).

    tools/.venv/bin/python tools/map/lit_windows.py <map> [...]

osm2gltf.py calls write() itself when it builds a map; the command is for
maps built before, and for tuning. What it cannot see stays dark: panes
that mirror the sky, windows behind trees.
"""
import io
import json
import struct
import sys
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage

ROOT = Path(__file__).resolve().parents[2]
LIT_PX = 2048            # the written picture (a page is 4096: a window needs no more)
LIT_SHARE = 0.45         # of the windows found
# a lamp's yellow, a warmer one, a kitchen's white, a television's blue
GLOWS = [(255, 190, 110), (255, 205, 140), (240, 235, 210), (140, 175, 255)]


def pages_of(glb: Path) -> dict:
    """{n: PIL image} of the atlas pages inside a .glb."""
    with open(glb, "rb") as f:
        f.read(12)
        n, _ = struct.unpack("<II", f.read(8))
        doc = json.loads(f.read(n))
        m, _ = struct.unpack("<II", f.read(8))
        start = f.tell()
        out = {}
        for mat in doc["materials"]:
            name = mat.get("name", "")
            tex = mat.get("pbrMetallicRoughness", {}).get("baseColorTexture")
            if not name.startswith("atlas_") or tex is None:
                continue
            view = doc["bufferViews"][doc["images"][doc["textures"][tex["index"]]["source"]]["bufferView"]]
            f.seek(start + view.get("byteOffset", 0))
            out[int(name.split("_")[1])] = Image.open(io.BytesIO(f.read(view["byteLength"]))).convert("RGB")
    return out


def lit(page: Image.Image, seed: int = 0) -> Image.Image:
    """The page's windows, some of them lit, on black."""
    small = page.resize((LIT_PX, LIT_PX), Image.LANCZOS)
    rgb = np.asarray(small, np.float32) / 255.0
    luma = rgb @ np.array([0.299, 0.587, 0.114], np.float32)
    # darker than the wall round it (the wall: the bright side of the picture
    # blurred wide - the median would be the windows on a wall full of them)
    wall = ndimage.uniform_filter(ndimage.maximum_filter(luma, 9), 81)
    dark = (luma < wall * 0.74) & (luma < 0.62) & (wall > 0.2)
    dark = ndimage.binary_opening(dark, np.ones((3, 3), bool))
    dark = ndimage.binary_closing(dark, np.ones((5, 5), bool))     # the glazing bars of a sash
    labels, n = ndimage.label(dark)
    out = np.zeros((LIT_PX, LIT_PX, 3), np.float32)
    rng = np.random.default_rng(seed)
    found = 0
    for k, sl in enumerate(ndimage.find_objects(labels), 1):
        h, w = sl[0].stop - sl[0].start, sl[1].stop - sl[1].start
        if not (4 <= w <= 420 and 5 <= h <= 190 and 0.3 <= w / h <= 16.0):
            continue
        if (labels[sl] == k).sum() < 0.5 * w * h:     # a window is a filled rectangle; shadows and wires are not
            continue
        # a ribbon of windows is as many panes as it is wide
        panes = max(1, round(w / (1.4 * h))) if w / h > 2.6 else 1
        if panes == 1 and w > 150:
            continue
        for i in range(panes):
            x0, x1 = sl[1].start + w * i // panes, sl[1].start + w * (i + 1) // panes
            part = (sl[0], slice(x0 + (1 if panes > 1 else 0), x1))
            pw = part[1].stop - part[1].start
            if pw < 3:
                continue
            found += 1
            if rng.random() > LIT_SHARE:
                continue
            glow = np.array(GLOWS[rng.integers(len(GLOWS))], np.float32) / 255.0 * rng.uniform(0.45, 1.0)
            # brighter towards the lamp, somewhere in the upper half of the room
            yy, xx = np.mgrid[0:h, 0:pw]
            cx, cy = rng.uniform(0.25, 0.75) * pw, rng.uniform(0.1, 0.45) * h
            fall = 1.0 - 0.45 * np.clip(np.hypot((xx - cx) / pw, (yy - cy) / h), 0.0, 1.0)
            # the whole opening: what was darkest glows most, its bars and frame show as shades
            here = luma[part]
            pane = np.clip(1.3 - here / max(float(np.percentile(here, 75)), 0.05), 0.3, 1.0)
            out[part] += (fall * pane)[..., None] * glow
    out = ndimage.gaussian_filter(out, (0.7, 0.7, 0))
    lit.found = found
    return Image.fromarray((np.clip(out, 0.0, 1.0) * 255).astype(np.uint8))


def write(glb: Path, pages: dict | None = None) -> int:
    """<glb stem>.atlas_<n>.lit.jpg for each page (`pages`: {n: image}, else read from the .glb)."""
    glb = Path(glb)
    for old in glb.parent.glob(glb.stem + ".atlas_*.lit.jpg"):
        old.unlink()
    pages = pages_of(glb) if pages is None else pages
    total = 0
    for n, page in sorted(pages.items()):
        img = lit(page, seed=n)
        total += lit.found
        img.save(glb.parent / f"{glb.stem}.atlas_{n}.lit.jpg", quality=82)
    print(f"{glb.stem}: {total} windows found on {len(pages)} facade pages, {int(LIT_SHARE * 100)}% of them lit at night")
    return total


if __name__ == "__main__":
    for map_id in sys.argv[1:]:
        write(ROOT / "godot" / "city" / f"{map_id}.glb")
