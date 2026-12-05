#!/usr/bin/env python3
"""Give each lamp of the generated traffic fleet a node of its own.

The fleet (godot/assets/common/cars/car_*.glb) has all its front lamps in one
mesh, `lights_front`, and all its rear lamps in another, `lights_rear`. The
game lights them one by one - brake lights, indicators, reversing lights,
headlamps (car.gd) - so this takes the pieces apart by what they are, told by
their colour in the car's texture atlas and where they sit:

    lamp_brake     red, at the rear, above the bumper
    lamp_reverse   white, at the rear
    lamp_head      white, at the front
    lamp_ind_l     amber, vehicle-left (x < 0): front, side repeater and rear
    lamp_ind_r     amber, vehicle-right

The bumper's red reflectors stay in `lights_rear`. No vertex is added or
moved: each new node's mesh reads the old vertices through an index list of
its own.

    tools/.venv/bin/python tools/assets/split_car_lamps.py            # report only
    tools/.venv/bin/python tools/assets/split_car_lamps.py --write

Run it after fix_car_lamps.py (which finds the lamps by the old names). A
file already taken apart is marked (`asset.extras.lamps_split`) and skipped.
"""
import argparse
import glob
import io
import os

import numpy as np
from PIL import Image

from fix_car_lamps import CARS, Positions, read_glb, write_glb

INDEX_TYPES = {5121: "<u1", 5123: "<u2", 5125: "<u4"}


def colour_of(rgb):
    r, g, b = (int(c) for c in rgb)
    if r > 120 and g < 60 and b < 60:
        return "red"
    if r > 150 and 70 < g < 190 and b < 90:
        return "amber"
    if min(r, g, b) > 150:
        return "white"
    return ""


def split(path, write):
    gltf, chunks = read_glb(path)
    if gltf["asset"].get("extras", {}).get("lamps_split"):
        return ["already split"]
    buf = chunks[1][1]
    images = {}

    def atlas(material):
        tex = gltf["materials"][material]["pbrMetallicRoughness"]["baseColorTexture"]["index"]
        src = gltf["textures"][tex]["source"]
        if src not in images:
            view = gltf["bufferViews"][gltf["images"][src]["bufferView"]]
            at = view.get("byteOffset", 0)
            images[src] = np.asarray(Image.open(io.BytesIO(bytes(buf[at:at + view["byteLength"]]))).convert("RGB"))
        return images[src]

    roles = {}                       # role -> the new mesh's primitives
    translation = None
    parents = set()
    notes = []
    for ni, node in enumerate(gltf["nodes"]):
        name = node.get("name", "")
        if not name.startswith("lights_") or "mesh" not in node:
            continue
        rear = name == "lights_rear"
        here = node.get("translation", [0, 0, 0])
        assert translation in (None, here), "the lamp nodes sit at different places"
        translation = here
        parents.add(next((i for i, n in enumerate(gltf["nodes"]) if ni in n.get("children", [])), -1))
        for prim in gltf["meshes"][node["mesh"]]["primitives"]:
            pos = Positions(gltf, buf, prim, np.array(here, dtype=np.float64))
            acc = gltf["accessors"][prim["attributes"]["TEXCOORD_0"]]
            view = gltf["bufferViews"][acc["bufferView"]]
            uv = np.ndarray((acc["count"], 2), dtype="<f4", buffer=buf,
                            offset=view.get("byteOffset", 0) + acc.get("byteOffset", 0),
                            strides=(view.get("byteStride", 8), 4))
            img = atlas(prim["material"])
            role_of = np.full(len(pos.v), "", dtype=object)
            for comp in pos.components():
                u = uv[comp].mean(0) % 1.0
                rgb = img[min(int(u[1] * img.shape[0]), img.shape[0] - 1), min(int(u[0] * img.shape[1]), img.shape[1] - 1)]
                colour = colour_of(rgb)
                v = pos.v[comp]
                left = v[:, 0].mean() < 0
                role = ""
                if colour == "amber":
                    role = "lamp_ind_l" if left else "lamp_ind_r"
                elif colour == "white":
                    role = "lamp_reverse" if rear else "lamp_head"
                elif colour == "red" and rear and v[:, 1].mean() > 0.5:
                    role = "lamp_brake"
                role_of[comp] = role
            face_role = role_of[pos.faces[:, 0]]
            iacc = gltf["accessors"][prim["indices"]]
            dtype = INDEX_TYPES[iacc["componentType"]]
            for role in sorted(set(face_role) - {""}):
                faces = pos.faces[face_role == role].astype(dtype)
                raw = faces.tobytes()
                while len(buf) % 4:
                    buf.append(0)
                gltf["bufferViews"].append({"buffer": 0, "byteOffset": len(buf), "byteLength": len(raw), "target": 34963})
                buf.extend(raw)
                gltf["accessors"].append({"bufferView": len(gltf["bufferViews"]) - 1, "componentType": iacc["componentType"],
                                          "count": int(faces.size), "type": "SCALAR"})
                new = dict(prim)
                new["indices"] = len(gltf["accessors"]) - 1
                roles.setdefault(role, []).append(new)
            # what stays: written over the start of the old index list
            keep = pos.faces[face_role == ""].astype(dtype)
            iview = gltf["bufferViews"][iacc["bufferView"]]
            at = iview.get("byteOffset", 0) + iacc.get("byteOffset", 0)
            if keep.size:                          # (an emptied list stays as it was: its mesh is dropped)
                buf[at:at + keep.size * keep.itemsize] = keep.tobytes()
                iacc["count"] = int(keep.size)
            prim["_empty"] = keep.size == 0
        prims = gltf["meshes"][node["mesh"]]["primitives"]
        left_over = [p for p in prims if not p.pop("_empty")]
        if left_over:
            gltf["meshes"][node["mesh"]]["primitives"] = left_over
        else:
            node.pop("mesh")                      # nothing left in it: an empty node
    if not roles:
        return ["no lamps found"]
    assert len(parents) == 1, "the lamp nodes have different parents"
    parent = parents.pop()
    for role in sorted(roles):
        gltf["meshes"].append({"name": role, "primitives": roles[role]})
        new = {"name": role, "mesh": len(gltf["meshes"]) - 1}
        if any(translation):
            new["translation"] = translation
        gltf["nodes"].append(new)
        if parent >= 0:
            gltf["nodes"][parent]["children"].append(len(gltf["nodes"]) - 1)
        else:
            gltf["scenes"][gltf.get("scene", 0)]["nodes"].append(len(gltf["nodes"]) - 1)
        notes.append("%s: %d triangles" % (role, sum(gltf["accessors"][p["indices"]]["count"] for p in roles[role]) // 3))
    while len(buf) % 4:
        buf.append(0)
    gltf["buffers"][0]["byteLength"] = len(buf)
    if write:
        gltf["asset"].setdefault("extras", {})["lamps_split"] = True
        write_glb(path, gltf, chunks)
    return notes


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("files", nargs="*", help="the cars to take apart (default: the whole fleet)")
    ap.add_argument("--write", action="store_true", help="change the files (without it: report only)")
    args = ap.parse_args()
    for path in sorted(args.files or glob.glob(CARS)):
        print(os.path.basename(path), "-", "; ".join(split(path, args.write)))


if __name__ == "__main__":
    main()
