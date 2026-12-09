#!/usr/bin/env python3
"""The far view of an open world (docs/OPEN_WORLD.md): light models of the
city that stand in for the tiles that are not loaded, and for the city
beyond the world's edge.

    tools/.venv/bin/python tools/map/far_view.py centro_world
    tools/.venv/bin/python tools/map/far_view.py --map gasometro
    godot --headless --path godot --import

For every tile of `godot/city/<world>.world.json` it writes
`godot/city/<tile>_far.glb`: the tile's buildings as light blocks (footprint,
ground, height - the same OSM data and hand-set heights the tile is built
from), walls one colour each from a few city tones with window bays the game
textures, roofs tiled and hipped on low small buildings, flat and darker on the
others, on a coarse ground that follows
the terrain, and the water. A ring of `--ring` tiles round the world goes
into one `godot/city/<world>_far_ring.glb`. The world list gets "far": the
ring's file. The game shows a tile's far model while the tile is not in and
the ring all the time (open_world.gd).

A tile's far model is ~1 % of the tile's glb: no textures, no props, no
collision.

`--map <id>` makes the far view of a map of its own (a phase):
`godot/city/<id>_far_ring.glb`, the city for `--reach` metres round the
map's bounds, from the map's own OpenStreetMap data, and the bare ground
beyond. Where that data ends before the reach does (an extract is seldom
much larger than its map), the ring is filled with made-up blocks of the
same light kind, so the city does not stop at the edge of a download.
`building_photo.py rebuild` runs it after the map.

`--map <id> --download` first fetches what the ring needs and the map's
extract lacks - the building outlines and the open ground (parks, squares,
pitches) of the whole reach, from the Overpass API - into
`<the map's osm file>_far.json`, and the ring then shows those buildings
where they stand; made-up blocks are left only where OpenStreetMap has
neither a building nor open ground. Maps that share an OSM file share the
far file: each download adds to it. Behind a TLS-inspecting proxy set
`SSL_CERT_FILE` first.
"""
import argparse
import json
import math
import sys
import urllib.parse
import urllib.request
import zlib
from pathlib import Path

import numpy as np
import trimesh
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import split as shapely_split, unary_union
from shapely.geometry.polygon import orient
from shapely.prepared import prep
from shapely.strtree import STRtree

sys.path.insert(0, str(Path(__file__).resolve().parent))
import osmcity                                   # noqa: E402
from osm2gltf import Terrain, WATER_Y           # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
GROUND_STEP = 25.0                               # metres between the ground's vertices
RING_STEP = 12.5                                 # the same round a map of its own: it meets the map's ground
EDGE_STEP = 5.0                                  # metres between the heights read along a map's border
EDGE_BLEND_M = 150.0                             # over this distance the far ground returns to the bare terrain
CURTAIN_M = 8.0                                  # a wall this deep hangs under the map's border
SINK_M = 1.0                                     # far walls reach this far into the ground: none floats over a dip
SKIRT_M = 3000.0                                 # bare ground round the ring, out to the horizon
SKIRT_STEP = 250.0
# walls: weathered plaster, concrete, brick, cream, grey glass; roofs a shade darker
TONES = [(0.62, 0.58, 0.52), (0.55, 0.55, 0.53), (0.58, 0.42, 0.34), (0.72, 0.68, 0.58), (0.45, 0.49, 0.52)]
GROUND = (0.33, 0.33, 0.32)
WATER = (0.16, 0.27, 0.31)


def material(name, rgb):
    return trimesh.visual.material.PBRMaterial(name=name, baseColorFactor=[*rgb, 1.0],
                                               metallicFactor=0.0, roughnessFactor=0.95)


class Model:
    """Triangles by colour, one mesh per colour on export. The walls carry
    UVs in window bays (u along the wall, v up, BAY_M x FLOOR_M a unit): the
    game lays a window texture over them (open_world.gd, _far_windows)."""

    def __init__(self):
        self.parts = {}

    def add(self, name, rgb, mesh):
        self.tris(name, rgb, mesh.vertices, mesh.faces)

    def tris(self, name, rgb, verts, faces, uv=None):
        part = self.parts.setdefault(name, (rgb, [], [], [], [0]))
        part[1].append(np.asarray(verts, dtype=float))
        part[2].append(np.asarray(faces, dtype=np.int64) + part[4][0])
        if uv is not None:
            part[3].append(np.asarray(uv, dtype=float))
        part[4][0] += len(verts)

    def export(self, path):
        scene = trimesh.Scene()
        for name, (rgb, verts, faces, uvs, _n) in self.parts.items():
            m = trimesh.Trimesh(vertices=np.vstack(verts), faces=np.vstack(faces), process=False)
            m.visual = trimesh.visual.TextureVisuals(uv=np.vstack(uvs) if uvs else None,
                                                     material=material(name, rgb))
            scene.add_geometry(m, node_name=name, geom_name=name)
        path.parent.mkdir(parents=True, exist_ok=True)
        scene.export(path)


def to_godot(mesh):
    """trimesh's x, y, z (y north, z up) -> Godot's x, y up, z south."""
    v = mesh.vertices
    mesh.vertices = np.column_stack([v[:, 0], v[:, 2], -v[:, 1]])     # a rotation: faces keep their side
    return mesh


BAY_M = 3.6                    # a window bay along a wall
FLOOR_M = 3.2                  # a storey
PITCHED_MAX_H = 9.0            # a building this low and small gets a tiled hip roof
PITCHED_MAX_M2 = 450.0
TILE_ROOF = (0.50, 0.29, 0.21)
ROOF_COLOURS = {"grey": (0.42, 0.42, 0.42), "gray": (0.42, 0.42, 0.42), "dimgray": (0.33, 0.33, 0.33),
                "saddlebrown": (0.45, 0.27, 0.12), "red": TILE_ROOF, "darkred": (0.42, 0.18, 0.14)}


def _up(a, b, c):
    """The triangle's normal (Godot frame, y up)."""
    return np.cross(np.subtract(b, a), np.subtract(c, a))


GABLE_MIN_RATIO = 1.5          # a pitched building this long for its width gets a gable along it
GABLE_PITCH = 0.3              # the ridge's rise over the building's width
GABLE_MAX_RISE = 4.0
WALL_PLAIN_UV = (0.03, 0.03)   # a spot of the bay between the windows: a gable end has none


def gable(model, poly, top, k, roof_name, roof_rgb):
    """A gabled roof on a long building: the ridge along the long side of
    the outline's smallest rectangle, two slopes down to the eaves and the
    gable ends closed with wall. False when the outline is not long enough
    (it gets a hip to its middle)."""
    rect = poly.minimum_rotated_rectangle
    if rect.geom_type != "Polygon" or poly.interiors:
        return False
    r = list(rect.exterior.coords)[:4]
    sides = [(math.hypot(r[(i + 1) % 4][0] - r[i][0], r[(i + 1) % 4][1] - r[i][1]), i) for i in range(2)]
    (long_m, li), (short_m, _si) = max(sides), min(sides)
    if short_m < 2.0 or long_m / short_m < GABLE_MIN_RATIO:
        return False
    ax = np.subtract(r[(li + 1) % 4], r[li]) / long_m          # along the ridge
    mid = np.mean(r, axis=0)
    half = short_m / 2.0
    rise = min(GABLE_PITCH * short_m, GABLE_MAX_RISE)

    def off(x, y):                                            # across the ridge, signed
        return float((x - mid[0]) * -ax[1] + (y - mid[1]) * ax[0])

    def up(x, y):
        return top + rise * max(0.0, 1.0 - abs(off(x, y)) / half)

    reach = long_m + short_m
    ridge = LineString([mid - ax * reach, mid + ax * reach])
    halves = [g for g in shapely_split(poly, ridge).geoms if g.geom_type == "Polygon" and g.area > 0.05]
    if not halves:
        return False
    rv, rf, wv, wf, wuv = [], [], [], [], []
    for part in halves:
        verts2, faces = trimesh.creation.triangulate_polygon(part)
        n = len(rv)
        rv += [(x, up(x, y), -y) for x, y in verts2]
        for t in faces:
            a, b, c = (n + int(i) for i in t)
            rf.append((a, b, c) if _up(rv[a], rv[b], rv[c])[1] > 0 else (a, c, b))
        # the gable ends: wall from the eaves line up to the slope
        pts = list(orient(part).exterior.coords)
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            h0, h1 = up(x0, y0), up(x1, y1)
            if max(h0, h1) - top < 0.05 or max(abs(off(x0, y0)), abs(off(x1, y1))) < 1e-6:
                continue                                      # an eave, or the cut along the ridge
            m = len(wv)
            wv += [(x0, top, -y0), (x1, top, -y1), (x1, h1, -y1), (x0, h0, -y0)]
            wuv += [WALL_PLAIN_UV] * 4
            out = np.array([y1 - y0, 0.0, x1 - x0])
            for tri in ((m, m + 1, m + 2), (m, m + 2, m + 3)):
                nrm = _up(*(wv[i] for i in tri))
                if np.linalg.norm(nrm) < 1e-6:
                    continue                                  # the wall ends in a point at the eave
                wf.append(tri if np.dot(nrm, out) > 0 else (tri[0], tri[2], tri[1]))
    model.tris(roof_name, roof_rgb, rv, rf)
    if wf:
        model.tris(f"far_wall_{k}", TONES[k], wv, wf, wuv)
    return True


def building(model, poly, height, base, tag, tags=None):
    """Walls with window bays, and a roof: a hip of tiles on a low, small
    building (or one OSM says is pitched), else a flat one a shade darker."""
    tags = tags or {}
    poly = orient(poly.simplify(0.5))
    if poly.is_empty or poly.area < 2.0 or poly.geom_type != "Polygon":
        return False
    k = zlib.crc32(tag.encode()) % len(TONES)
    top = base + height
    c = poly.representative_point()
    cx, cy = c.x, c.y
    # walls: a quad per edge, facing away from the inside
    v, f, uv = [], [], []
    for ring in [poly.exterior, *poly.interiors]:
        pts = list(ring.coords)
        u = 0.0
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            L = math.hypot(x1 - x0, y1 - y0)
            if L < 0.05:
                continue
            n = len(v)
            v += [(x0, base, -y0), (x1, base, -y1), (x1, top, -y1), (x0, top, -y0)]
            uv += [(u / BAY_M, 0.0), ((u + L) / BAY_M, 0.0), ((u + L) / BAY_M, height / FLOOR_M), (u / BAY_M, height / FLOOR_M)]
            # outward: shapely's oriented exterior runs anticlockwise (y north),
            # so the outside is on the right of the way; holes run clockwise
            out = np.array([y1 - y0, 0.0, x1 - x0])        # right of (dx, dy), in the Godot frame (z = -y)
            tri = [(n, n + 1, n + 2), (n, n + 2, n + 3)]
            if np.dot(_up(v[n], v[n + 1], v[n + 2]), out) < 0:
                tri = [(a, cc, b) for a, b, cc in tri]
            f += tri
            u += L
    if not f:
        return False
    model.tris(f"far_wall_{k}", TONES[k], v, f, uv)
    # the roof
    shape = str(tags.get("roof:shape", ""))
    cname = str(tags.get("roof:colour", "")).lower()
    colour = ROOF_COLOURS.get(cname)
    pitched = shape in ("hipped", "gabled", "pyramidal", "half-hipped") or \
        (shape in ("", "None") and height <= PITCHED_MAX_H and poly.area <= PITCHED_MAX_M2 and not poly.interiors)
    if pitched and gable(model, poly, top, k, "far_roof_tile" if colour is None else f"far_roof_{cname}",
                         colour or TILE_ROOF):
        return True
    if pitched and poly.contains(c):
        rise = min(0.45 * math.sqrt(poly.area), 5.0) * 0.5
        apex = (cx, top + rise, -cy)
        pts = list(poly.exterior.coords)
        v, f = [apex], []
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            n = len(v)
            v += [(x0, top, -y0), (x1, top, -y1)]
            tri = (0, n, n + 1)
            if _up(v[0], v[n], v[n + 1])[1] < 0:
                tri = (0, n + 1, n)
            f.append(tri)
        model.tris("far_roof_tile" if colour is None else f"far_roof_{cname}", colour or TILE_ROOF, v, f)
        return True
    verts2, faces = trimesh.creation.triangulate_polygon(poly)
    v = [(x, top, -y) for x, y in verts2]
    faces = [tuple(t) if _up(v[t[0]], v[t[1]], v[t[2]])[1] > 0 else (t[0], t[2], t[1]) for t in faces]
    rgb = colour or tuple(x * 0.72 for x in TONES[k])
    model.tris(f"far_roof_{k}" if colour is None else f"far_roof_{cname}", rgb, v, faces)
    return True


def _triangles(glb):
    """Every triangle of a .glb, (n, 3, 3) in its own frame - the geometry
    alone, read from the file's buffer (a map's .glb is mostly pictures)."""
    import struct
    with open(glb, "rb") as f:
        f.read(12)
        n, _ = struct.unpack("<II", f.read(8))
        doc = json.loads(f.read(n))
        m, _ = struct.unpack("<II", f.read(8))
        start = f.tell()

        def read(acc_i, dtype, width):
            acc = doc["accessors"][acc_i]
            view = doc["bufferViews"][acc["bufferView"]]
            f.seek(start + view.get("byteOffset", 0) + acc.get("byteOffset", 0))
            raw = np.frombuffer(f.read(acc["count"] * width * np.dtype(dtype).itemsize), dtype=dtype)
            return raw.reshape(-1, width) if width > 1 else raw
        out = []
        for mesh in doc.get("meshes", []):
            for prim in mesh["primitives"]:
                if prim.get("mode", 4) != 4 or "POSITION" not in prim["attributes"]:
                    continue
                pos = read(prim["attributes"]["POSITION"], np.float32, 3)
                if "indices" in prim:
                    kind = {5121: np.uint8, 5123: np.uint16, 5125: np.uint32}[doc["accessors"][prim["indices"]]["componentType"]]
                    idx = read(prim["indices"], kind, 1).astype(np.int64)
                else:
                    idx = np.arange(len(pos))
                out.append(pos[idx[:len(idx) // 3 * 3].reshape(-1, 3)].astype(float))
    return np.concatenate(out) if out else np.zeros((0, 3, 3))


class EdgeTerrain:
    """The terrain round a map of its own, meeting the map at its border.

    The map's ground is not the bare terrain: its streets are level from kerb
    to kerb and climb smoothly, squares and lots are flat (osm2gltf.py). At
    the border the two differ by metres - the far ground stood over the end
    of a street, or left a gap beside it. Here the terrain is bent to the
    map's own ground along the border (read from the map's models every
    EDGE_STEP metres) and returns to the bare terrain over EDGE_BLEND_M."""

    def __init__(self, terrain, map_box, models):
        self.terrain = terrain
        self.water_m = terrain.water_m
        self.coverage = terrain.coverage
        self.box = map_box.bounds
        x0, y0, x1, y1 = self.box
        pts = []
        for x in np.arange(x0, x1, EDGE_STEP):
            pts += [(x, y0), (x, y1)]
        for y in np.arange(y0, y1, EDGE_STEP):
            pts += [(x0, y), (x1, y)]
        pts += [(x1, y1)]
        self.pts = np.array(pts)
        tri = np.concatenate([_triangles(m) for m in models])     # Godot frame: x, up, -y
        n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        tri = tri[n[:, 1] > 0.5 * np.linalg.norm(n, axis=1) + 1e-9]        # what one stands on
        strip = (np.abs(tri[:, :, 0] - x0).min(1) < 4) | (np.abs(tri[:, :, 0] - x1).min(1) < 4) \
            | (np.abs(-tri[:, :, 2] - y0).min(1) < 4) | (np.abs(-tri[:, :, 2] - y1).min(1) < 4)
        tri = tri[strip]
        ax, az, bx, bz, cx, cz = tri[:, 0, 0], tri[:, 0, 2], tri[:, 1, 0], tri[:, 1, 2], tri[:, 2, 0], tri[:, 2, 2]
        den = (bz - cz) * (ax - cx) + (cx - bx) * (az - cz)
        den = np.where(np.abs(den) < 1e-12, 1e-12, den)
        dh = np.full(len(pts), np.nan)
        for k, (x, y) in enumerate(pts):
            # a little inside the map: the border itself is the edge of its triangles
            px = min(max(x, x0 + 0.6), x1 - 0.6)
            pz = -min(max(y, y0 + 0.6), y1 - 0.6)
            u = ((bz - cz) * (px - cx) + (cx - bx) * (pz - cz)) / den
            w = ((cz - az) * (px - cx) + (ax - cx) * (pz - cz)) / den
            hit = (u >= -1e-6) & (w >= -1e-6) & (u + w <= 1 + 1e-6)
            if hit.any():
                hs = u[hit] * tri[hit, 0, 1] + w[hit] * tri[hit, 1, 1] + (1 - u[hit] - w[hit]) * tri[hit, 2, 1]
                dh[k] = hs.min() - terrain._raw(x, y)                 # the lowest: the ground, not a roof
        self.found = int(np.isfinite(dh).sum())
        self.dh = np.where(np.isfinite(dh), dh, 0.0)

    def _raw(self, x, y):
        h = self.terrain._raw(x, y)
        x0, y0, x1, y1 = self.box
        d = math.hypot(x - min(max(x, x0), x1), y - min(max(y, y0), y1))
        if d >= EDGE_BLEND_M:
            return h
        near = np.hypot(self.pts[:, 0] - x, self.pts[:, 1] - y)
        # the border points about as near as the nearest, by nearness: no step between two of them
        wgt = 1.0 / (near - near.min() + 1.0) ** 2
        t = d / EDGE_BLEND_M
        return h + float((self.dh * wgt).sum() / wgt.sum()) * (1.0 - t * t * (3 - 2 * t))

    def curtain(self, model):
        """A wall under the map's border, in the ground's colour: where the two
        grounds still miss each other by a little, no sky shows under the map."""
        x0, y0, x1, y1 = self.box
        ring = [(x, y0) for x in np.arange(x0, x1, EDGE_STEP)] + [(x1, y) for y in np.arange(y0, y1, EDGE_STEP)] \
            + [(x, y1) for x in np.arange(x1, x0, -EDGE_STEP)] + [(x0, y) for y in np.arange(y1, y0, -EDGE_STEP)]
        v, f = [], []
        for (xa, ya), (xb, yb) in zip(ring, ring[1:] + ring[:1]):
            ha, hb = self._raw(xa, ya), self._raw(xb, yb)
            n = len(v)
            v += [(xa, ha - CURTAIN_M, -ya), (xb, hb - CURTAIN_M, -yb), (xb, hb - 0.05, -yb), (xa, ha - 0.05, -ya)]
            f += [(n, n + 1, n + 2), (n, n + 2, n + 3), (n, n + 2, n + 1), (n, n + 3, n + 2)]      # seen from both sides
        model.tris("far_ground", GROUND, v, f)


def ground(model, terrain, cell, water, level, step=GROUND_STEP, lines=None):
    """`lines`: (xs, ys) the grid must pass through - a map's border, so that
    no cell lies half inside the map and is left out."""
    wet = prep(water) if water is not None and not water.is_empty else None
    if wet:
        for piece in osmcity.parts(water.intersection(cell)):
            try:
                m = trimesh.creation.extrude_polygon(piece, 0.05)
            except (ValueError, IndexError):
                continue
            m.apply_translation([0, 0, level - 0.05])
            model.add("far_water", WATER, to_godot(m))
    # The visual horizon can extend beyond the measured land grid. Keep
    # water at its common level; omit land where no elevation is available.
    if terrain and terrain.coverage is not None:
        cell = cell.intersection(box(*terrain.coverage))
        if cell.is_empty:
            return
    x0, y0, x1, y1 = cell.bounds
    nx = max(1, int(math.ceil((x1 - x0) / step)))
    ny = max(1, int(math.ceil((y1 - y0) / step)))
    xs = np.linspace(x0, x1, nx + 1)
    ys = np.linspace(y0, y1, ny + 1)
    if lines:
        xs = np.unique(np.concatenate([xs, [x for x in lines[0] if x0 < x < x1]]))
        ys = np.unique(np.concatenate([ys, [y for y in lines[1] if y0 < y < y1]]))
        nx, ny = len(xs) - 1, len(ys) - 1
    wet = prep(water) if water is not None and not water.is_empty else None
    v, f = [], []
    for j, y in enumerate(ys):
        for i, x in enumerate(xs):
            v.append((x, -0.3 + (terrain._raw(x, y) if terrain else 0.0), -y))   # Godot frame; under the kerbs
    for j in range(ny):
        for i in range(nx):
            mid = Point((xs[i] + xs[i + 1]) / 2, (ys[j] + ys[j + 1]) / 2)
            if (wet and wet.contains(mid)) or not cell.contains(mid):
                continue
            a, b, c, d = j * (nx + 1) + i, j * (nx + 1) + i + 1, (j + 1) * (nx + 1) + i + 1, (j + 1) * (nx + 1) + i
            f += [(a, b, c), (a, c, d)]                    # counter-clockwise from above
    if f:
        model.add("far_ground", GROUND, trimesh.Trimesh(vertices=np.array(v), faces=np.array(f), process=False))


def user_heights(src, map_id):
    """The hand-set heights and the buildings taken away (buildings_user.json)."""
    heights, gone = {}, set()
    user = ROOT / src.get("user", f"maps/{map_id}/user") / "buildings_user.json"
    if user.exists():
        for k, v in json.loads(user.read_text()).items():
            if k.startswith("_"):
                continue
            if v.get("height"):
                heights[k] = v["height"]
            if v.get("model") == "@gone":
                gone.add(k)
    return heights, gone


FILL_CELL_M = 46.0                               # made-up blocks: one lot a cell
FILL_DATA_M = 90.0                               # this far from the data's last buildings the made-up ones begin


def fill(model, zone, terrain, seed):
    """Made-up buildings over `zone`, where the map's data has none: lots on
    a street grid turned by a few degrees, three in four built, mostly low
    with a tower now and then - the same from one build to the next."""
    if zone.is_empty:
        return 0
    rng = np.random.default_rng(zlib.crc32(seed.encode()))
    rot = rng.uniform(-0.35, 0.35)
    ca, sa = math.cos(rot), math.sin(rot)
    x0, y0, x1, y1 = zone.bounds
    r = math.hypot(x1 - x0, y1 - y0) / 2 + FILL_CELL_M
    mx, my = (x0 + x1) / 2, (y0 + y1) / 2
    inside = prep(zone)
    n = 0
    steps = int(r // FILL_CELL_M)
    for i in range(-steps, steps + 1):
        for j in range(-steps, steps + 1):
            w, d = rng.uniform(16, 34), rng.uniform(16, 34)
            h = float(rng.choice([rng.uniform(7, 22), rng.uniform(22, 48), rng.uniform(48, 80)], p=[0.62, 0.3, 0.08]))
            built = rng.random() < 0.75
            u, v = i * FILL_CELL_M, j * FILL_CELL_M
            cx, cy = mx + u * ca - v * sa, my + u * sa + v * ca
            if not built or not inside.contains(Point(cx, cy)):
                continue
            lot = orient(box(-w / 2, -d / 2, w / 2, d / 2))
            pts = [(cx + px * ca - py * sa, cy + px * sa + py * ca) for px, py in lot.exterior.coords]
            poly = Polygon(pts)
            if not inside.contains(poly):
                continue
            base = min(terrain._raw(px, py) for px, py in pts) - SINK_M if terrain else 0.0
            if building(model, poly, h, base, f"fill/{i}/{j}"):
                n += 1
    return n


# public Overpass servers, tried in turn: any of them may be busy
OVERPASS = ["https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter",
            "https://maps.mail.ru/osm/tools/overpass/api/interpreter"]
UA = {"User-Agent": "CityInvaders-map-tool/0.2 (open-source game; far view)"}
OPEN_GROUND = {"leisure": ("park", "pitch", "stadium", "garden", "playground", "track"),
               "place": ("square",), "landuse": ("cemetery", "railway", "grass", "recreation_ground"),
               "amenity": ("parking",), "natural": ("water", "wood", "beach")}


def far_file(src):
    """Beside the map's OSM file: the buildings and open ground round it."""
    osm = ROOT / src["osm"]
    return osm.with_name(osm.stem + "_far.json")


def download(src, ext):
    """The building outlines and the open ground of `ext` (metres, y north)
    from the Overpass API, added to the map's far file."""
    kx = 111320.0 * math.cos(math.radians(src["lat"]))
    s, w = src["lat"] + ext[1] / 110540.0, src["lon"] + ext[0] / kx
    n, e = src["lat"] + ext[3] / 110540.0, src["lon"] + ext[2] / kx
    b = f"{s:.6f},{w:.6f},{n:.6f},{e:.6f}"
    ground = "".join(f'way["{k}"~"^({"|".join(v)})$"]({b});' for k, v in OPEN_GROUND.items())
    query = (f'[out:json][timeout:180];rel["building"]({b})->.r;'
             f'(way["building"]({b});.r;way(r.r);{ground});out geom;')
    got, failed = None, []
    for url in OVERPASS * 2:
        try:
            req = urllib.request.Request(url, data=urllib.parse.urlencode({"data": query}).encode(), headers=UA)
            with urllib.request.urlopen(req, timeout=300) as r:
                got = json.loads(r.read())["elements"]
            break
        except (OSError, ValueError, KeyError) as e:
            failed.append(f"{url}: {e}")
    if got is None:
        sys.exit("no Overpass server answered:\n  " + "\n  ".join(failed))
    path = far_file(src)
    have = json.loads(path.read_text())["elements"] if path.exists() else []
    seen = {(el["type"], el["id"]) for el in have}
    have += [el for el in got if (el["type"], el["id"]) not in seen]
    have.sort(key=lambda el: (el["type"], el["id"]))
    for el in have:
        for k in ("bounds", "nodes"):
            el.pop(k, None)
        for m in el.get("members", []):
            m.pop("geometry", None)
    path.write_text(json.dumps({"elements": have}, separators=(",", ":")))
    print(f"{path.relative_to(ROOT)}: {len(got)} elements downloaded, {len(have)} in the file, {path.stat().st_size / 1e6:.1f} MB")


def far_data(src, proj, ext, placed, heights):
    """From the map's far file: the buildings the map's own data has not
    (footprint, height, tags), and the open ground no made-up block goes on."""
    path = far_file(src)
    if not path.exists():
        return [], []
    els = json.loads(path.read_text())["elements"]
    ways = {el["id"]: el for el in els if el["type"] == "way"}
    own = {tags.get("@id") for _p, _h, tags in placed}
    tree = STRtree([p for p, _h, _t in placed]) if placed else None
    area = box(*ext)
    more, open_ground = [], []
    for el in els:
        tags = el.get("tags", {})
        oid = f"{el['type']}/{el['id']}"
        if el["type"] == "relation":
            poly = osmcity.relation_polygon(el, ways, proj) if "building" in tags else None
        else:
            poly = osmcity.way_polygon(el, proj)
        if poly is None or not poly.intersects(area):
            continue
        if "building" not in tags:
            if any(tags.get(k) in v for k, v in OPEN_GROUND.items()):
                open_ground.append(poly)
            continue
        if oid in own:
            continue
        for p in osmcity.parts(poly):
            p = Polygon(p.exterior)
            # the map's own data comes first: its buildings are placed with their gaps
            if p.area < osmcity.MIN_AREA_M2 or (tree is not None and any(
                    placed[i][0].intersection(p).area > 0.3 * p.area for i in tree.query(p))):
                continue
            h = heights.get(oid) or osmcity.building_height(tags, p.area)
            more.append((p, float(h), dict(tags, **{"@id": oid})))
    return more, open_ground


def far_of_map(map_id, reach, fetch=False):
    """The far view of a map of its own: godot/city/<map>_far_ring.glb."""
    src = json.loads((ROOT / "maps" / map_id / "build.json").read_text())
    half = float(src.get("half", 150))
    b = src.get("bounds") or [-half, -half, half, half]
    map_box = box(*b)
    ext = (b[0] - reach, b[1] - reach, b[2] + reach, b[3] + reach)
    heights, gone = user_heights(src, map_id)
    _area, placed, _parks, _streets = osmcity.load(ROOT / src["osm"], src["lat"], src["lon"], 0, ext, heights, whole=True)
    placed = placed + list(osmcity.load.foreign)
    terrain = Terrain(ROOT / src["terrain"], src["lat"], src["lon"]) if src.get("terrain") else None
    models = [m for m in (ROOT / "godot" / "city" / f"{map_id}.glb", ROOT / "godot" / "city" / f"{map_id}_collision.glb")
              if m.exists()]
    edge = None
    if terrain and models:
        edge = terrain = EdgeTerrain(terrain, map_box, models)
        print(f"the map's ground along its border: {edge.found} of {len(edge.pts)} points, "
              f"{np.abs(edge.dh).max():.1f} m from the bare terrain at most, {np.abs(edge.dh).mean():.1f} m on average")
    proj = osmcity.project(src["lat"], src["lon"])
    osm = json.loads((ROOT / src["osm"]).read_text())
    water = osmcity.water_polygon(osm, proj, box(*ext))
    wet = water is not None and not water.is_empty
    level = WATER_Y
    if wet and terrain:
        level = terrain.water_m if terrain.water_m is not None else min(terrain._raw(*c) for g in osmcity.parts(water) for c in g.exterior.coords) + WATER_Y
    if fetch:
        download(src, ext)
    more, open_ground = far_data(src, proj, ext, placed, heights)
    if wet:
        more = [b for b in more if not b[0].representative_point().within(water)]
    own = len(placed)
    placed = placed + more

    def base_of(poly):
        if not terrain:
            return 0.0
        pts = [poly.centroid.coords[0]]
        line = poly.exterior
        pts += [line.interpolate(d).coords[0] for d in np.arange(0.0, line.length, 6.0)]
        return min(terrain._raw(x, y) for x, y in pts) - SINK_M

    model = Model()
    n = 0
    real = []
    for poly, h, tags in placed:
        real.append(poly)
        if tags.get("@id") in gone:
            continue
        # what stands inside the map is the map's; a building over the edge shows its outer part
        for part in osmcity.parts(poly.difference(map_box)):
            if part.area >= 4.0 and building(model, part, float(h), base_of(part), tags.get("@id", ""), tags):
                n += 1
    # where the data ends: everything further than FILL_DATA_M from a building
    # of the data, the map and the water left out
    known = unary_union([p.buffer(FILL_DATA_M, resolution=2) for p in real]) if real else None
    zone = box(*ext).difference(map_box.buffer(FILL_DATA_M / 2))
    if known is not None:
        zone = zone.difference(known)
    if wet:
        zone = zone.difference(water.buffer(20.0))
    if open_ground:
        zone = zone.difference(unary_union(open_ground).buffer(10.0))
    made = fill(model, zone, terrain, map_id)
    ring = box(*ext).difference(map_box)
    for piece in osmcity.parts(ring):
        ground(model, terrain, piece, water, level, RING_STEP, ([b[0], b[2]], [b[1], b[3]]))
    if edge:
        edge.curtain(model)
    skirt = box(ext[0] - SKIRT_M, ext[1] - SKIRT_M, ext[2] + SKIRT_M, ext[3] + SKIRT_M).difference(box(*ext))
    ground(model, terrain, skirt, osmcity.water_polygon(osm, proj, skirt.envelope), level, SKIRT_STEP)
    out = ROOT / "godot" / "city" / f"{map_id}_far_ring.glb"
    model.export(out)
    print(f"{out.relative_to(ROOT)}: {n} buildings ({len(more)} of {own + len(more)} footprints from the far file), "
          f"{made} made up, {out.stat().st_size / 1e3:.0f} kB")
    print("next: godot --headless --path godot --import")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("world", nargs="?", help="godot/city/<world>.world.json")
    ap.add_argument("--ring", type=int, default=2, help="tiles of far view round the world (default 2)")
    ap.add_argument("--map", help="a map of its own (maps/<id>/build.json): the city round it")
    ap.add_argument("--reach", type=float, default=600.0, help="with --map: metres of city round the map (default 600)")
    ap.add_argument("--download", action="store_true",
                    help="with --map: fetch the buildings and open ground of the reach from OpenStreetMap first")
    a = ap.parse_args()
    if a.map:
        return far_of_map(a.map, a.reach, a.download)
    if not a.world:
        ap.error("a world, or --map <id>")

    wpath = ROOT / "godot" / "city" / f"{a.world}.world.json"
    world = json.loads(wpath.read_text())
    src = json.loads((ROOT / "maps" / world["source"] / "build.json").read_text())
    size = float(world["size"])
    # the world's extent in metres, y north (tile bounds are Godot x0, x1, z0, z1)
    wx0 = min(t["bounds"][0] for t in world["tiles"])
    wx1 = max(t["bounds"][1] for t in world["tiles"])
    wy0 = min(-t["bounds"][3] for t in world["tiles"])
    wy1 = max(-t["bounds"][2] for t in world["tiles"])
    m = a.ring * size
    ext = (wx0 - m, wy0 - m, wx1 + m, wy1 + m)

    heights, gone = user_heights(src, world["source"])
    _area, placed, _parks, _streets = osmcity.load(ROOT / src["osm"], src["lat"], src["lon"], 0, ext, heights, whole=True)
    placed = placed + list(osmcity.load.foreign)
    terrain = Terrain(ROOT / src["terrain"], src["lat"], src["lon"]) if src.get("terrain") else None
    proj = osmcity.project(src["lat"], src["lon"])
    osm = json.loads((ROOT / src["osm"]).read_text())
    water = osmcity.water_polygon(osm, proj, box(*ext))
    level = WATER_Y
    if water is not None and not water.is_empty and terrain:
        level = terrain.water_m if terrain.water_m is not None else min(terrain._raw(*c) for g in osmcity.parts(water) for c in g.exterior.coords) + WATER_Y

    def base_of(poly):
        if not terrain:
            return 0.0
        pts = [poly.centroid.coords[0]] + list(poly.exterior.coords)
        return min(terrain._raw(x, y) for x, y in pts)

    cells = {}                                   # tile id or "ring" -> (model, cell box)
    for t in world["tiles"]:
        b = t["bounds"]
        cells[t["id"]] = (Model(), box(b[0], -b[3], b[1], -b[2]))
    world_box = box(wx0, wy0, wx1, wy1)
    ring_box = box(*ext).difference(world_box)
    cells["ring"] = (Model(), ring_box)

    counts = {k: 0 for k in cells}
    for poly, h, tags in placed:
        if tags.get("@id") in gone:
            continue
        p = poly.representative_point()
        for k, (model, cell) in cells.items():
            if cell.contains(p) or (k != "ring" and cell.touches(p)):
                if building(model, poly, float(h), base_of(poly), tags.get("@id", ""), tags):
                    counts[k] += 1
                break
    for k, (model, cell) in cells.items():
        if k == "ring":
            for piece in osmcity.parts(cell):
                ground(model, terrain, piece, water, level)
            # beyond the ring, bare ground (and the water) to the horizon: no gap
            # between the city and the sky seen from a roof
            skirt = box(ext[0] - SKIRT_M, ext[1] - SKIRT_M, ext[2] + SKIRT_M, ext[3] + SKIRT_M).difference(box(*ext))
            far_water = osmcity.water_polygon(osm, proj, skirt.envelope)
            ground(model, terrain, skirt, far_water, level, SKIRT_STEP)
            out = ROOT / "godot" / "city" / f"{a.world}_far_ring.glb"
        else:
            ground(model, terrain, cell, water, level)
            out = ROOT / "godot" / "city" / f"{k}_far.glb"
        model.export(out)
        print(f"{out.relative_to(ROOT)}: {counts[k]} buildings, {out.stat().st_size / 1e3:.0f} kB", flush=True)
    world["far"] = f"{a.world}_far_ring"
    wpath.write_text(json.dumps(world, indent=1) + "\n")
    print("next: godot --headless --path godot --import")


if __name__ == "__main__":
    main()
