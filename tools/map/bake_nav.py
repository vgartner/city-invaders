#!/usr/bin/env python3
"""Bake and keep the navigation meshes of a map or of every tile of a world.

A tile's navigation mesh is baked the first time the tile comes in after a
rebuild and kept next to it (godot/city/<id>.nav.res, read back from then
on - docs/OPEN_WORLD.md, Navigation). This does that first visit for every
tile at once, so that nobody playing meets the bake and a release package
brings every mesh along:

    tools/.venv/bin/python tools/map/bake_nav.py centro_world      # a world: all its tiles
    tools/.venv/bin/python tools/map/bake_nav.py gasometro         # a map of its own

It starts a game of its own with the DevAgent on a free port (never the
player's 24690), starts a round, goes to each tile's middle, waits for the
tile's mesh and quits. Tiles whose kept mesh is still good are read back,
not baked again. Only the Python standard library.
"""
import argparse
import json
import os
import socket
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CITY = ROOT / "godot" / "city"


def free_port():
    for port in range(24695, 24720):
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.3).close()
        except OSError:
            return port
    sys.exit("no free DevAgent port between 24695 and 24719")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("name", help="a world (godot/city/<name>.world.json) or a map (godot/city/<name>.glb)")
    ap.add_argument("--wait", type=float, default=180.0, help="seconds to wait for one tile (default 180)")
    a = ap.parse_args()

    world = CITY / f"{a.name}.world.json"
    if world.exists():
        tiles = [(t["id"], t["bounds"]) for t in json.loads(world.read_text())["tiles"]]
    elif (CITY / f"{a.name}.glb").exists():
        tiles = [(a.name, None)]
    else:
        sys.exit(f"no world and no map called {a.name} in godot/city")

    os.environ["DEVAGENT_PORT"] = str(free_port())
    sys.path.insert(0, str(ROOT / "tools" / "devagent"))
    import devagent                                             # reads DEVAGENT_PORT

    def ask(method, timeout=30, **params):
        return devagent.DevAgent(timeout=timeout).call(method, **params)

    def nav_of(tile):
        r = ask("eval", expr='main.open_world_node.tiles["%s"]["nav"] if main.open_world_node.tiles.has("%s") else false' % (tile, tile))
        return str(r.get("value")) == "true"

    print(f"game on port {os.environ['DEVAGENT_PORT']}: {devagent.launch()}", flush=True)
    failed = []
    try:
        ask("start_solo", timeout=300, map=tiles[0][0])
        ask("set_director", enabled=False)
        ask("set_god", enabled=True)
        for tile, b in tiles:
            before = (CITY / f"{tile}.nav.res").stat().st_mtime if (CITY / f"{tile}.nav.res").exists() else 0
            t0 = time.time()
            done = False
            while time.time() - t0 < a.wait:
                if b:                                           # stay over its middle while it comes in
                    ask("teleport", x=(b[0] + b[1]) / 2, y=120.0, z=(b[2] + b[3]) / 2)
                if nav_of(tile):
                    done = True
                    break
                time.sleep(0.5)
            kept = CITY / f"{tile}.nav.res"
            if not done or not kept.exists():
                failed.append(tile)
                print(f"{tile}: no mesh after {time.time() - t0:.0f} s", flush=True)
            else:
                how = "baked" if kept.stat().st_mtime > before else "kept one still good"
                print(f"{tile}: {how}, {kept.stat().st_size / 1e3:.0f} kB, {time.time() - t0:.0f} s", flush=True)
        errors = ask("errors")
        if errors.get("errors") or errors.get("count"):
            print("the game reported errors:", json.dumps(errors)[:600], flush=True)
    finally:
        try:
            ask("quit", timeout=5)
        except Exception:
            pass
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
