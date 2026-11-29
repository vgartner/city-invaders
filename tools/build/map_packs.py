#!/usr/bin/env python3
"""Export presets and the download catalog for a release with one package per map.

A released game is the game package and one maps/<id>.pck per map
(res://city/<id>*), so maps can be installed or added on their own
(docs/BUILDING.md). An open world (godot/city/<world>.world.json) is one
package with all its tiles, under the world's name. On Windows the installer fetches the maps; the macOS and
Linux packages carry the first phase inside the game and download the others
from the game's Maps screen.

  map_packs.py presets         rewrite godot/export_presets.cfg: the Windows
                               game preset leaves every map out, the macOS and
                               Linux ones keep the first phase, one "Map <id>"
                               preset per map; prints the map ids
  map_packs.py macos-template GODOT_MACOS_ZIP OUT_ZIP
                               a copy of Godot's macos.zip template whose
                               universal runtime is also there as x86_64
                               (see OTHER_GAME_PRESETS)
  map_packs.py release BUILD OUT VERSION
                               the release files in OUT, flat as a GitHub
                               release holds them: the game files from BUILD,
                               BUILD/maps/<id>.pck as CityInvaders-map-<id>.pck,
                               and the catalog (files, sizes, SHA-256, map
                               names): catalog.ini for the installer,
                               catalog.json for the game

Only the Python standard library.
"""
import functools
import hashlib
import json
import os
import zipfile
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GODOT = ROOT / "godot"
CITY = GODOT / "city"
PRESETS = GODOT / "export_presets.cfg"
BASE_EXCLUDE = "*.md, *.txt, *.blend, *.blend1"
# everything in the project outside city/
NOT_CITY = "assets/*, data/*, scripts/*, shaders/*, main.tscn"
# city/ files every map shares; they stay in the game package
SHARED = "city/maps.json, city/bark.png, city/leaves.png"
GAME_FILES = ["CityInvaders.exe", "CityInvaders.console.exe", "CityInvaders.pck"]


@functools.lru_cache(maxsize=None)
def worlds() -> dict:
    """The open worlds (docs/OPEN_WORLD.md): name -> its list (<name>.world.json)."""
    out = {}
    for p in sorted(CITY.glob("*.world.json")):
        data = json.loads(p.read_text())
        if data.get("tiles"):
            out[p.name.removesuffix(".world.json")] = data
    return out


def map_ids() -> list:
    """What gets a package of its own: every map, and every world with all
    its tiles (a tile is no map by itself)."""
    ws = worlds()
    tiles = {t["id"] for w in ws.values() for t in w["tiles"]}
    ids = sorted(p.stem for p in CITY.glob("*.glb")
                 if not p.stem.endswith(("_horizon", "_collision", "_far", "_far_ring"))
                 and p.stem not in tiles and not any(p.stem.startswith(w + "_") for w in ws))
    ids = sorted(ids + list(ws))
    for a in ids:
        for b in ids:
            # a map's own files are <a>.*, <a>_<number>.png, <a>_far_ring*, <a>_horizon*, <a>_collision*
            rest = b[len(a) + 1:]
            if a != b and b.startswith(a + "_") and a not in ws \
                    and (rest.startswith(("far_ring", "horizon", "collision")) or rest.isdigit()):
                sys.exit(f"map id {b!r} starts with {a!r}_: their files can't be told apart")
    return ids


def globs(mid: str) -> str:
    """The files of a map or a world in godot/city, as export filters."""
    if mid in worlds():
        # the list, the tiles (<world>_<column>_<row>*), the images they share
        # (<world>_tx_*), the far view
        return f"city/{mid}.*, city/{mid}_*"
    # a map: named one by one, so a world called <map>_... keeps its files
    numbered = ", ".join(f"city/{mid}_{'?' * n}.png*" for n in range(1, 5))
    return f"city/{mid}.*, {numbered}, city/{mid}_far_ring*, city/{mid}_horizon*, city/{mid}_collision*"


def json_globs(mid: str) -> str:
    """Its data files: no resources, so the export has to be told."""
    if mid in worlds():
        return f"city/{mid}.*.json, city/{mid}_*.json"
    return f"city/{mid}.*.json"


# The macOS and Linux game presets; their options not listed take Godot's defaults.
# macOS: Godot exports a universal / arm64 app only with ETC2/ASTC textures
# imported too, which would double the import and push the game package past
# 2 GiB. So the preset says x86_64 and its template (MACOS_TEMPLATE, made by
# `map_packs.py macos-template`) holds the universal runtime under that name:
# Apple Silicon runs it natively and reads the desktop (BC) textures, as the
# editor does there.
OTHER_GAME_PRESETS = [
    ("macOS", "macOS", "../build/macos/CityInvaders.zip", """binary_format/architecture="x86_64"
application/bundle_identifier="net.vgdata.cityinvaders"
application/name="City Invaders"
application/short_version="{version}"
application/version="{version}"
application/copyright="GPL-3.0-or-later"
codesign/codesign=1
custom_template/release="{macos_template}"
custom_template/debug="{macos_template}"
notarization/notarization=0
texture_format/s3tc_bptc=true
texture_format/etc2_astc=false"""),
    ("Linux", "Linux", "../build/linux/CityInvaders.x86_64", """binary_format/embed_pck=false
binary_format/architecture="x86_64"
texture_format/s3tc_bptc=true
texture_format/etc2_astc=false"""),
]


def first_phase(ids: list) -> str:
    """The map the macOS and Linux packages carry: the first in the menu."""
    return next((m for m in map_names() if m in ids), ids[0])


def preset(n: int, name: str, platform: str, path: str, include: str, exclude: str,
           options: str, runnable: str = "true") -> str:
    return f'''
[preset.{n}]

name="{name}"
platform="{platform}"
runnable={runnable}
advanced_options=false
dedicated_server=false
custom_features=""
export_filter="all_resources"
include_filter="{include}"
exclude_filter="{exclude}"
export_path="{path}"
patches=PackedStringArray()
encryption_include_filters=""
encryption_exclude_filters=""
seed=0
encrypt_pck=false
encrypt_directory=false
script_export_mode=2

[preset.{n}.options]
{options.strip()}
'''


def presets() -> None:
    ids = map_ids()
    text = PRESETS.read_text()
    first = re.split(r"\n(?=\[preset\.1\])", text)[0].rstrip() + "\n"
    options = first.split("[preset.0.options]", 1)[1]
    version = re.search(r'^application/file_version="([^"]*)"', options, re.M).group(1)
    game_exclude = ", ".join([BASE_EXCLUDE] + [globs(m) for m in ids])
    first = re.sub(r'^exclude_filter=".*"$', f'exclude_filter="{game_exclude}"', first, flags=re.M)
    out = [first]
    n = 1
    keep = first_phase(ids)
    for name, platform, path, opts in OTHER_GAME_PRESETS:
        exclude = ", ".join([BASE_EXCLUDE] + [globs(m) for m in ids if m != keep])
        opts = opts.format(version=version, macos_template=os.environ.get("MACOS_TEMPLATE", ""))
        out.append(preset(n, name, platform, path, "*.json", exclude, opts))
        n += 1
    for mid in ids:
        others = [globs(m) for m in ids if m != mid]
        exclude = ", ".join([BASE_EXCLUDE, NOT_CITY, SHARED] + others)
        out.append(preset(n, f"Map {mid}", "Windows Desktop", f"../build/windows/maps/{mid}.pck",
                          json_globs(mid), exclude, options, "false"))
        n += 1
    PRESETS.write_text("".join(out))
    print(" ".join(ids))


def map_names() -> dict:
    """Menu names: the built-in maps from main.gd, imported ones from maps.json."""
    names = {}
    src = (GODOT / "scripts" / "main.gd").read_text()
    block = src.split("const MAPS := [", 1)[1].split("\n]", 1)[0]
    for mid, label in re.findall(r'\["(\w+)", "([^"]*)"', block):
        names[mid] = label
    reg = CITY / "maps.json"
    if reg.exists():
        for m in json.loads(reg.read_text()):
            names[m[0]] = m[1]
    for w, data in worlds().items():          # as main.gd world_entry names it
        names[w] = data.get("label", f"{w.replace('_', ' ').title()} (open world, prototype)")
    return names


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def release(build_dir: str, out_dir: str, version: str) -> None:
    b, d = Path(build_dir), Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    names = map_names()
    game = [f for f in GAME_FILES if (b / f).exists()]
    built = sorted(p.stem for p in (b / "maps").glob("*.pck"))
    order = list(names)                       # the menu's order: phase 1, 2, 3, free play
    maps = sorted(built, key=lambda m: (order.index(m) if m in order else len(order), m))
    for f in game:
        (d / f).hardlink_to(b / f)
    for mid in maps:
        (d / f"CityInvaders-map-{mid}.pck").hardlink_to(b / "maps" / f"{mid}.pck")
    lines = ["; City Invaders download catalog, read by the installer.",
             "; Files are relative to this file's URL.",
             "[catalog]", f"version={version}", "game=" + ",".join(game), "maps=" + ",".join(maps)]
    for f in game:
        lines += ["", f"[file:{f}]", f"size={(d / f).stat().st_size}", f"sha256={sha256(d / f)}"]
    for mid in maps:
        f = d / f"CityInvaders-map-{mid}.pck"
        lines += ["", f"[map:{mid}]", f"name={names.get(mid, mid)}", f"file={f.name}",
                  f"size={f.stat().st_size}", f"sha256={sha256(f)}"]
    # UTF-16 with a BOM: Windows' INI reader (the installer's) reads it as Unicode
    (d / "catalog.ini").write_text("\r\n".join(lines) + "\r\n", encoding="utf-16")
    # the same maps for the game's Maps screen (scripts/map_store.gd)
    cat = {"version": version, "maps": []}
    for mid in maps:
        f = d / f"CityInvaders-map-{mid}.pck"
        cat["maps"].append({"id": mid, "name": names.get(mid, mid), "file": f.name,
                            "size": f.stat().st_size, "sha256": sha256(f)})
    (d / "catalog.json").write_text(json.dumps(cat, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print("\n".join(lines))


def macos_template(src: str, dst: str) -> None:
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            data = zin.read(info)
            zout.writestr(info, data)
            for kind in ("release", "debug"):
                if info.filename.endswith(f"godot_macos_{kind}.universal"):
                    alias = zipfile.ZipInfo(info.filename.replace(".universal", ".x86_64"), info.date_time)
                    alias.external_attr = info.external_attr       # keep it executable
                    alias.compress_type = zipfile.ZIP_DEFLATED
                    zout.writestr(alias, data)
                    print(f"{alias.filename} <- {info.filename}")


if __name__ == "__main__":
    if sys.argv[1:2] == ["presets"]:
        presets()
    elif sys.argv[1:2] == ["macos-template"] and len(sys.argv) == 4:
        macos_template(sys.argv[2], sys.argv[3])
    elif sys.argv[1:2] == ["release"] and len(sys.argv) == 5:
        release(sys.argv[2], sys.argv[3], sys.argv[4])
    else:
        sys.exit(__doc__)
