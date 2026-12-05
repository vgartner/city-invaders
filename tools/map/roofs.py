#!/usr/bin/env python3
"""What every building's roof is, read from an aerial image: tiles, a flat
slab or sheet metal, and its colour - `maps/<map>/data/<osm stem>_roofs.json`,
which osm2gltf.py roofs the buildings with.

    tools/.venv/bin/python tools/map/roofs.py gasometro --download --cog <url of the image>
    tools/.venv/bin/python tools/map/roofs.py gasometro

`--download` fetches the part of a cloud-optimised GeoTIFF over the map's
OSM data (one request to a TiTiler server, which cuts it out) into
`maps/<map>/aerial/` - git-ignored: the image is only read, never a texture
and never in the repository. Maps that share an OSM file share the image
and the roofs file. Behind a TLS-inspecting proxy set `SSL_CERT_FILE` first.

Porto Alegre's is a Maxar scene of 2 February 2024 (30 cm, Open Data
Program, CC BY-NC 4.0, through OpenAerialMap): the roofs file made from it
is under that licence too (docs/LICENSING.md).

A satellite looks at the city from the side: a tower's roof lies metres
away from its footprint. The lean (metres of shift per metre of height) is
found here - the shift under which the tall buildings' footprints hold the
most even colour - and every footprint is read where its roof is.
"""
import argparse
import colorsys
import json
import math
import sys
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
import osmcity                                   # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
TITILER = "https://titiler.hotosm.org"
UA = {"User-Agent": "CityInvaders-map-tool/0.2 (open-source game; roofs)"}
M_PER_PX = 0.3
MARGIN_M = 60.0
INSET_M = 1.2                                    # the footprint's rim is wall, gutter and shadow
Image.MAX_IMAGE_PIXELS = None


def paths(map_id):
    src = json.loads((ROOT / "maps" / map_id / "build.json").read_text())
    osm = ROOT / src["osm"]
    aerial = osm.parent.parent / "aerial" / (osm.stem + ".jpg")
    return src, osm, aerial, osm.with_name(osm.stem + "_roofs.json")


def footprints(src, osm):
    """Every building of the data: id, polygon (metres, y north), height."""
    proj = osmcity.project(src["lat"], src["lon"])
    data = json.loads(osm.read_text())
    ways = {el["id"]: el for el in data["elements"] if el["type"] == "way"}
    out = []
    for el in data["elements"]:
        tags = el.get("tags", {})
        if "building" not in tags:
            continue
        if el["type"] == "relation":
            poly = osmcity.relation_polygon(el, ways, proj)
        elif el["type"] == "way":
            poly = osmcity.way_polygon(el, proj)
        else:
            continue
        for p in osmcity.parts(poly) if poly is not None else []:
            if p.area >= osmcity.MIN_AREA_M2:
                out.append((f"{el['type']}/{el['id']}", p, osmcity.building_height(tags, p.area)))
    return out


def download(src, osm, aerial, cog):
    # over every map built from this OSM file (an extract may reach far past them)
    boxes = []
    for f in sorted((ROOT / "maps").glob("*/build.json")):
        other = json.loads(f.read_text())
        if other.get("osm") == src["osm"] and not other.get("tile"):
            half = float(other.get("half", 150))
            boxes.append(other.get("bounds") or [-half, -half, half, half])
    b = np.array(boxes)
    ext = (b[:, 0].min() - MARGIN_M, b[:, 1].min() - MARGIN_M, b[:, 2].max() + MARGIN_M, b[:, 3].max() + MARGIN_M)
    kx = 111320.0 * math.cos(math.radians(src["lat"]))
    w, s = src["lon"] + ext[0] / kx, src["lat"] + ext[1] / 110540.0
    e, n = src["lon"] + ext[2] / kx, src["lat"] + ext[3] / 110540.0
    px = (int((ext[2] - ext[0]) / M_PER_PX), int((ext[3] - ext[1]) / M_PER_PX))
    url = (f"{TITILER}/cog/bbox/{w:.7f},{s:.7f},{e:.7f},{n:.7f}/{px[0]}x{px[1]}.jpg?"
           + urllib.parse.urlencode({"url": cog}))
    aerial.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=600) as r:
        aerial.write_bytes(r.read())
    aerial.with_suffix(".json").write_text(json.dumps({"cog": cog, "extent_m": ext, "px": px}, indent=1))
    print(f"{aerial.relative_to(ROOT)}: {px[0]} x {px[1]} px, {aerial.stat().st_size / 1e6:.1f} MB")


def kind_of(rgb):
    """A roof's pixels (n x 3, 0..1) -> kind and the colour of that kind's pixels."""
    mx, mn = rgb.max(1), rgb.min(1)
    sat = (mx - mn) / np.maximum(mx, 1e-3)
    lit = mx > 0.22                                # not in a neighbour's shadow
    if lit.sum() < 12:
        lit = np.ones(len(rgb), bool)
    r, g, b = rgb[:, 0], rgb[:, 1], rgb[:, 2]
    tile = lit & (r > g * 1.12) & (g >= b * 0.98) & (sat > 0.2)          # fired clay: red to orange
    metal = lit & (mx > 0.7) & (sat < 0.16)                             # sheet metal, white membrane
    n = float(lit.sum())
    if tile.sum() / n >= 0.38:
        kind, sel = "tile", tile
    elif metal.sum() / n >= 0.45:
        kind, sel = "metal", metal
    else:
        kind, sel = "flat", lit & ~tile
        if sel.sum() < 12:
            sel = lit
    return kind, np.median(rgb[sel], axis=0)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("map")
    ap.add_argument("--download", action="store_true", help="fetch the image over the map's data first")
    ap.add_argument("--cog", help="with --download: the URL of the cloud-optimised GeoTIFF")
    ap.add_argument("--source", default="Maxar Open Data Program, 2 February 2024 (30 cm), through OpenAerialMap")
    ap.add_argument("--licence", default="CC BY-NC 4.0")
    a = ap.parse_args()
    src, osm, aerial, out = paths(a.map)
    if a.download:
        if not a.cog:
            ap.error("--download needs --cog <url>")
        download(src, osm, aerial, a.cog)
    if not aerial.exists():
        sys.exit(f"no image at {aerial.relative_to(ROOT)}: run with --download --cog <url>")
    meta = json.loads(aerial.with_suffix(".json").read_text())
    x0, y0, x1, y1 = meta["extent_m"]
    img = np.asarray(Image.open(aerial).convert("RGB"), np.float32) / 255.0
    H, W = img.shape[:2]
    sx, sy = W / (x1 - x0), H / (y1 - y0)

    def pixels(poly):
        """Row and column of every pixel in the footprint, a little in from its rim."""
        inner = poly.buffer(-INSET_M)
        if inner.is_empty or inner.area < 6.0:
            inner = poly
        bx0, by0, bx1, by1 = inner.bounds
        c0, r0 = int((bx0 - x0) * sx), int((y1 - by1) * sy)
        w, h = int((bx1 - bx0) * sx) + 2, int((by1 - by0) * sy) + 2
        mask = Image.new("1", (w, h))
        draw = ImageDraw.Draw(mask)
        for g in osmcity.parts(inner):
            draw.polygon([((x - x0) * sx - c0, (y1 - y) * sy - r0) for x, y in g.exterior.coords], fill=1)
            for hole in g.interiors:
                draw.polygon([((x - x0) * sx - c0, (y1 - y) * sy - r0) for x, y in hole.coords], fill=0)
        rr, cc = np.nonzero(np.asarray(mask))
        return rr + r0, cc + c0

    def read(rr, cc, dx_m, dy_m):
        r, c = rr - int(round(dy_m * sy)), cc + int(round(dx_m * sx))
        ok = (r >= 0) & (r < H) & (c >= 0) & (c < W)
        return img[r[ok], c[ok]]

    fps = [(i, p, h, *pixels(p)) for i, p, h in footprints(src, osm)]
    fps = [f for f in fps if len(f[3]) >= 12]
    # the lean: the shift per metre of height under which tall roofs are most of one colour
    tall = [f for f in fps if f[2] >= 18.0 and f[1].area >= 150.0]
    lean = (0.0, 0.0)
    if len(tall) >= 8:
        best = None
        for lx in np.arange(-0.6, 0.601, 0.05):
            for ly in np.arange(-0.6, 0.601, 0.05):
                spread = [read(rr, cc, lx * h, ly * h) for _i, _p, h, rr, cc in tall]
                score = float(np.mean([s.std(0).mean() for s in spread if len(s) >= 12]))
                if best is None or score < best[0]:
                    best = (score, float(lx), float(ly))
        lean = (round(best[1], 2), round(best[2], 2))
    roofs, count = {}, {}
    for oid, _p, h, rr, cc in fps:
        px = read(rr, cc, lean[0] * h, lean[1] * h)
        if len(px) < 12 or px.max() < 0.02:        # outside the image
            continue
        kind, rgb = kind_of(px)
        count[kind] = count.get(kind, 0) + 1
        roofs[oid] = [kind, "%02x%02x%02x" % tuple(int(round(v * 255)) for v in rgb)]
    out.write_text(json.dumps({"meta": {
        "source": a.source, "licence": a.licence, "image": meta["cog"],
        "note": "read from the image as data: kind (tile, flat, metal) and the median colour of that kind's pixels",
        "lean_m_per_m": lean, "kinds": count}, "roofs": roofs}, separators=(",", ":")))
    print(f"{out.relative_to(ROOT)}: {len(roofs)} roofs {count}, lean {lean} from {len(tall)} tall buildings")


if __name__ == "__main__":
    main()
