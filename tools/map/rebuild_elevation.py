#!/usr/bin/env python3
"""Rebuild every installed map/phase that uses a shared city elevation grid.

    tools/.venv/bin/python tools/map/rebuild_elevation.py --list
    tools/.venv/bin/python tools/map/rebuild_elevation.py

Includes locally generated world tiles. Each rebuild refreshes visual meshes,
collision, roads, spawn, props and far ground, and invalidates stale navigation.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys

from elevation import grid_path

ROOT = Path(__file__).resolve().parents[2]


def maps_for(source):
    result = []
    for path in sorted((ROOT / 'maps').glob('*/build.json')):
        cfg = json.loads(path.read_text())
        if not cfg.get('terrain'):
            continue
        terrain = grid_path(ROOT / cfg["terrain"])
        if terrain.resolve() == source.resolve():
            result.append(path.parent.name)
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--source', type=Path, default=ROOT / 'maps/terrain/porto_alegre.json')
    ap.add_argument('--list', action='store_true')
    ap.add_argument('--jobs', type=int, default=1, help='parallel map builds (each uses memory)')
    ap.add_argument('--skip', nargs='*', default=[])
    a = ap.parse_args()
    selected = [name for name in maps_for(a.source) if name not in a.skip]
    def build(name):
        print(name, flush=True)
        if not a.list:
            subprocess.run([sys.executable, str(ROOT / 'tools/map/building_photo.py'), 'rebuild', name],
                           cwd=ROOT, check=True)
    with ThreadPoolExecutor(max_workers=max(1, a.jobs)) as pool:
        list(pool.map(build, selected))
    if not a.list:
        # Worlds have a far view in addition to each tile's geometry.
        for path in sorted((ROOT / 'godot/city').glob('*.world.json')):
            world = json.loads(path.read_text())
            if any(t['id'] in selected for t in world.get('tiles', [])):
                subprocess.run([sys.executable, str(ROOT / 'tools/map/far_view.py'), path.name.removesuffix('.world.json')],
                               cwd=ROOT, check=True)


if __name__ == '__main__':
    main()
