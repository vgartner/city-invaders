#!/usr/bin/env python3
"""Seat the lamps of the generated traffic fleet on the car's body.

The fleet (godot/assets/common/cars/car_*.glb) was modelled with its lamps -
the emissive pieces of `lights_rear` / `lights_front` and the dark housings
behind them - laid out on the car's bounding box. Where the painted shell
rounds off towards a corner or the boot lid, a lamp hangs in the air past the
body. This moves each lamp, with its housing, the least it takes for the
body to be behind all of it, and then lays it on the body.

    tools/.venv/bin/python tools/assets/fix_car_lamps.py            # report only
    tools/.venv/bin/python tools/assets/fix_car_lamps.py --write    # change the files

Only vertex positions change (in place in the file's buffer): materials,
textures, nodes and the vertex count stay as they were. A fixed file is
marked (`asset.extras.lamps_seated`) and left alone by a second run. The
vans' headlamps (cars 12 and 13) sit on a face the search can't follow and
stay as modelled.
"""
import argparse
import glob
import json
import os
import struct

import numpy as np

CARS = "godot/assets/common/cars/car_*.glb"
STEP = 0.01          # the search grid for a lamp's new place, metres
REACH_IN = 0.24      # how far a lamp may move towards the car's middle
REACH_DOWN = 0.16    # and down
SLANT = 0.13         # the shell may fall this far back across one lamp
SINK = 0.004         # a seated lamp sits this deep in the shell
HOUSING_M = 0.75     # a piece larger than this is not a lamp's housing
MIN_FACE = 0.06      # only lamps facing the car's end are seated: this much wider/higher than deep


def read_glb(path):
    with open(path, "rb") as f:
        data = f.read()
    magic, _version, _length = struct.unpack_from("<III", data, 0)
    assert magic == 0x46546C67, path
    off = 12
    chunks = []
    while off < len(data):
        n, kind = struct.unpack_from("<II", data, off)
        chunks.append([kind, bytearray(data[off + 8:off + 8 + n])])
        off += 8 + n
    assert chunks[0][0] == 0x4E4F534A and chunks[1][0] == 0x004E4942, path
    return json.loads(bytes(chunks[0][1])), chunks


def write_glb(path, gltf, chunks):
    js = json.dumps(gltf, separators=(",", ":")).encode()
    js += b" " * (-len(js) % 4)
    chunks[0][1] = bytearray(js)
    body = b"".join(struct.pack("<II", len(c), k) + bytes(c) for k, c in chunks)
    with open(path, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, 12 + len(body)) + body)


class Positions:
    """One primitive's vertex positions, a view into the file's buffer."""

    def __init__(self, gltf, buf, prim, offset):
        acc = gltf["accessors"][prim["attributes"]["POSITION"]]
        view = gltf["bufferViews"][acc["bufferView"]]
        assert acc["componentType"] == 5126 and acc["type"] == "VEC3"
        start = view.get("byteOffset", 0) + acc.get("byteOffset", 0)
        stride = view.get("byteStride", 12)
        self.acc = acc
        self.local = np.ndarray((acc["count"], 3), dtype="<f4", buffer=buf, offset=start, strides=(stride, 4))
        self.offset = offset                                  # the node's place in the car
        self.v = self.local.astype(np.float64) + offset
        iacc = gltf["accessors"][prim["indices"]]
        iview = gltf["bufferViews"][iacc["bufferView"]]
        dt = {5121: "<u1", 5123: "<u2", 5125: "<u4"}[iacc["componentType"]]
        self.faces = np.frombuffer(buf, dtype=dt, count=iacc["count"],
                                   offset=iview.get("byteOffset", 0) + iacc.get("byteOffset", 0)).reshape(-1, 3).astype(np.int64)
        self.material = gltf["materials"][prim["material"]]["name"] if "material" in prim else ""

    def components(self):
        """Vertex index sets of the connected pieces (vertices at one spot count as one)."""
        _, same = np.unique(np.round(self.v, 4), axis=0, return_inverse=True)
        same = same.reshape(-1)
        parent = np.arange(same.max() + 1)

        def find(a):
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a
        for a, b, c in same[self.faces]:
            ra, rb, rc = find(a), find(b), find(c)
            parent[rb] = ra
            parent[find(rc)] = ra
        roots = np.array([find(a) for a in same])
        return [np.nonzero(roots == r)[0] for r in np.unique(roots)]

    def store(self):
        self.local[:] = (self.v - self.offset).astype("<f4")
        self.acc["min"] = [float(x) for x in self.local.min(0)]
        self.acc["max"] = [float(x) for x in self.local.max(0)]


def primitives(gltf, buf):
    """Every primitive of the car: (node name, Positions)."""
    out = []

    def walk(i, offset):
        node = gltf["nodes"][i]
        assert "rotation" not in node and "scale" not in node and "matrix" not in node, node.get("name")
        here = offset + np.array(node.get("translation", [0, 0, 0]), dtype=np.float64)
        if "mesh" in node:
            for prim in gltf["meshes"][node["mesh"]]["primitives"]:
                out.append((node.get("name", ""), Positions(gltf, buf, prim, here)))
        for c in node.get("children", []):
            walk(c, here)
    for root in gltf["scenes"][gltf.get("scene", 0)]["nodes"]:
        walk(root, np.zeros(3))
    return out


class Shell:
    """The painted body seen from one end: how far out it reaches at (x, y)."""

    def __init__(self, tris, end):
        t = tris.copy()
        t[:, :, 2] *= end                 # the end looked at is always +z here
        self.a, self.b, self.c = t[:, 0], t[:, 1], t[:, 2]
        self.d = (self.b[:, 1] - self.c[:, 1]) * (self.a[:, 0] - self.c[:, 0]) \
            + (self.c[:, 0] - self.b[:, 0]) * (self.a[:, 1] - self.c[:, 1])
        self.ok = np.abs(self.d) > 1e-12
        self.lo = t[:, :, :2].min(1)
        self.hi = t[:, :, :2].max(1)

    def z(self, x, y):
        m = self.ok & (self.lo[:, 0] <= x) & (self.hi[:, 0] >= x) & (self.lo[:, 1] <= y) & (self.hi[:, 1] >= y)
        if not m.any():
            return np.nan
        a, b, c, d = self.a[m], self.b[m], self.c[m], self.d[m]
        u = ((b[:, 1] - c[:, 1]) * (x - c[:, 0]) + (c[:, 0] - b[:, 0]) * (y - c[:, 1])) / d
        v = ((c[:, 1] - a[:, 1]) * (x - c[:, 0]) + (a[:, 0] - c[:, 0]) * (y - c[:, 1])) / d
        w = 1 - u - v
        inside = (u >= -1e-9) & (v >= -1e-9) & (w >= -1e-9)
        if not inside.any():
            return np.nan
        return float((u * a[:, 2] + v * b[:, 2] + w * c[:, 2])[inside].max())


def fix(path, write):
    gltf, chunks = read_glb(path)
    if gltf["asset"].get("extras", {}).get("lamps_seated"):
        return ["already seated"]
    prims = primitives(gltf, chunks[1][1])
    paint = [p for n, p in prims if n.startswith("body") and p.material == "paint"]
    if not paint:
        return ["no painted shell"]
    half_len = max(np.abs(p.v[:, 2]).max() for p in paint)
    # what a lamp sits on: the painted shell and the large pieces of trim (bumpers,
    # the grille); what rides along with it: the small pieces round it (its housing, its lens)
    support = [p.v[p.faces] for p in paint]
    riders = []
    for n, p in prims:
        if p in paint or n.startswith("wheel") or n.startswith("lights") or n.startswith("interior"):
            continue
        big = np.zeros(len(p.v), dtype=bool)
        for comp in p.components():
            if np.linalg.norm(np.ptp(p.v[comp], axis=0)) < HOUSING_M:
                riders.append((p, comp))
            else:
                big[comp] = True
        if n.startswith("body") and big.any():
            f = p.faces[big[p.faces].all(1)]
            if len(f):
                support.append(p.v[f])
    tris = np.vstack(support)
    # the lamps: the emissive pieces at one end and one side that lie together are one lamp
    pieces = []
    for name, lamps in prims:
        if not name.startswith("lights"):
            continue
        for comp in lamps.components():
            v = lamps.v[comp]
            lo, hi = v.min(0), v.max(0)
            if max(abs(lo[2]), abs(hi[2])) < half_len - 0.35:
                continue                                    # a side repeater, not at the car's end
            pieces.append([name, lamps, comp, lo, hi])
    lamps_of = []
    for piece in pieces:
        for group in lamps_of:
            if any(q[0] == piece[0] and (q[3] - 0.05 <= piece[4]).all() and (q[4] + 0.05 >= piece[3]).all()
                   and (q[3][0] + q[4][0]) * (piece[3][0] + piece[4][0]) > 0 for q in group):
                group.append(piece)
                break
        else:
            lamps_of.append([piece])
    notes = []
    touched = set()
    taken = set()
    for lamp in lamps_of:
        name = lamp[0][0]
        lo = np.min([q[3] for q in lamp], axis=0)
        hi = np.max([q[4] for q in lamp], axis=0)
        if max(hi[0] - lo[0], hi[1] - lo[1]) < MIN_FACE:
            continue
        end = 1.0 if (lo[2] + hi[2]) > 0 else -1.0
        side = 1.0 if (lo[0] + hi[0]) > 0 else -1.0
        shell = Shell(tris, end)
        group = [(q[1], q[2]) for q in lamp]
        glo, ghi = lo - 0.03, hi + 0.03
        for i, (p, c) in enumerate(riders):
            if i in taken:
                continue
            rlo, rhi = p.v[c].min(0), p.v[c].max(0)
            if (rlo <= ghi).all() and (rhi >= glo).all() and (rlo[0] + rhi[0]) * side >= 0:
                group.append((p, c))
                taken.add(i)
        allv = np.vstack([p.v[c] for p, c in group])
        blo, bhi = allv.min(0), allv.max(0)
        xs = np.linspace(blo[0] + 0.005, bhi[0] - 0.005, 6)
        ys = np.linspace(blo[1] + 0.005, bhi[1] - 0.005, 4)

        def depths(dx, dy):
            return np.array([[shell.z(x + dx, y + dy) for y in ys] for x in xs])
        here = depths(0.0, 0.0)
        if np.isnan(here).all():
            continue
        face = np.nanmax(here)

        def held(z, slack=0.0):
            return not np.isnan(z).any() and z.min() >= face - SLANT - slack
        best = None
        if held(here, 0.03):                               # (a lamp this script seated stays where it is)
            best = (0.0, 0.0)
        else:
            steps_in = int(REACH_IN / STEP) + 1
            steps_down = int(REACH_DOWN / STEP) + 1
            for _, i, j in sorted((i + j, i, j) for i in range(steps_in) for j in range(steps_down)):
                if held(depths(-side * i * STEP, -j * STEP)):
                    best = (-side * i * STEP, -j * STEP)
                    break
        if best is None:
            notes.append("%s at x %.2f y %.2f: no place on the body within reach" % (name, (lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2))
            continue
        dx, dy = best
        # lay it on the body: every point keeps its height over the lamp's own
        # back, and that back follows the body across the lamp's width (a lamp
        # made for a rounded corner would otherwise stand off a flat boot lid)
        cols = np.linspace(blo[0], bhi[0], 7)
        mids = (cols[:-1] + cols[1:]) / 2
        back = np.full(6, np.nan)
        under = np.full(6, np.nan)
        which = np.clip(np.searchsorted(cols, allv[:, 0]) - 1, 0, 5)
        for b in range(6):
            if (which == b).any():
                back[b] = (allv[which == b, 2] * end).min()
            zs = [shell.z(mids[b] + dx, y + dy) for y in ys]
            if not np.isnan(zs).all():
                under[b] = np.nanmedian(zs)
        ok = ~np.isnan(back) & ~np.isnan(under)
        if not ok.any():
            continue
        lift = under[ok] - SINK - back[ok]                 # how far each column's back is from the body
        worst = 0.0
        for p, c in group:
            dz = np.interp(p.v[c][:, 0], mids[ok], lift) * end
            worst = max(worst, float(np.abs(dz).max()))
        if abs(dx) < 1e-6 and abs(dy) < 1e-6 and worst < 0.006:
            continue
        for p, c in group:
            dz = np.interp(p.v[c][:, 0], mids[ok], lift) * end
            p.v[c] += np.column_stack([np.full(len(c), dx), np.full(len(c), dy), dz])
            touched.add(id(p))
        dz = worst
        notes.append("%s %s %s (%d pieces): %+.2f across, %+.2f up, up to %.3f along" % (
            name, "left" if side < 0 else "right", "top" if (lo[1] + hi[1]) / 2 > 0.5 else "low", len(group), dx, dy, dz))
    if write and touched:
        for _n, p in prims:
            if id(p) in touched:
                p.store()
        gltf["asset"].setdefault("extras", {})["lamps_seated"] = True
        write_glb(path, gltf, chunks)
    return notes


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("files", nargs="*", help="the cars to fix (default: the whole fleet)")
    ap.add_argument("--write", action="store_true", help="change the files (without it: report only)")
    args = ap.parse_args()
    for path in sorted(args.files or glob.glob(CARS)):
        notes = fix(path, args.write)
        print(os.path.basename(path))
        for n in notes or ["nothing to move"]:
            print("   ", n)


if __name__ == "__main__":
    main()
