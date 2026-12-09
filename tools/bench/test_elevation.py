"""Check shared heights, crops, map origins and legacy build compatibility."""
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/map'))
from elevation import ElevationGrid, metres_east, shared_grid_for


class ElevationTests(unittest.TestCase):
    def test_map_overlap_and_crops(self):
        shared = ROOT / 'maps/terrain/porto_alegre.json'
        full = ElevationGrid(shared, -30.03, -51.229)
        for path in sorted((ROOT / 'maps').glob('*/build.json')):
            cfg = json.loads(path.read_text())
            if 'porto_alegre' not in cfg.get('terrain', ''):
                continue
            half = cfg.get('half', 150)
            bounds = cfg.get('bounds', [-half, -half, half, half])
            crop = ElevationGrid(ROOT / cfg['terrain'], cfg['lat'], cfg['lon'], bounds)
            self.assertLess(crop.h.size, full.h.size)
            for f in (0, .17, .5, .83, 1):
                x = bounds[0] + f * (bounds[2] - bounds[0])
                y = bounds[1] + f * (bounds[3] - bounds[1])
                lon = cfg['lon'] + x / metres_east(cfg['lat'])
                lat = cfg['lat'] + y / 110540
                expected = full.sample((lon + 51.229) * metres_east(-30.03), (lat + 30.03) * 110540)
                self.assertAlmostEqual(crop.sample(x, y), expected, places=7)
            self.assertEqual(crop.water_m, full.water_m)

    def test_landmark_heights_and_vertical_reference(self):
        grid = ElevationGrid(ROOT / 'maps/terrain/porto_alegre.json', -30.03, -51.229)
        for lat, lon, expected in ((-30.0275279222,-51.2278688778,2.96),
                                   (-30.0280228094,-51.2286447531,2.95),
                                   (-30.0294336703,-51.2310475649,2.80),
                                   (-30.0331,-51.2297,33.54)):
            h = grid.sample((lon + 51.229) * metres_east(-30.03), (lat + 30.03) * 110540)
            self.assertAlmostEqual(h, expected, delta=.45)

    def test_legacy_paths_resolve_to_shared_grid(self):
        for name in ('poa', 'gasometro'):
            grid = ElevationGrid(ROOT / f'maps/{name}/data/terrain.json', -30.03,-51.229)
            self.assertTrue(grid.shared)
            self.assertEqual(grid.water_m, -1.4)

    def test_outside_coverage_rejected(self):
        grid = ElevationGrid(ROOT / 'maps/terrain/porto_alegre.json', -30.03, -51.229)
        with self.assertRaises(ValueError):
            grid.sample(-1000000, 0)
        with self.assertRaises(ValueError):
            ElevationGrid(ROOT / 'maps/terrain/porto_alegre.json', -30.03,-51.229, [-100000,0,1,1])

    def test_new_phases_share_city_grid(self):
        self.assertEqual(shared_grid_for(ROOT, -30.0341, -51.2411, [-150,-350,600,200]),
                         'maps/terrain/porto_alegre.json')
        self.assertIsNone(shared_grid_for(ROOT, 52, 13, [-150,-150,150,150]))

    def test_far_horizon_keeps_water_without_extrapolating_land(self):
        from far_view import ground
        from osm2gltf import Terrain
        from shapely.geometry import box
        class Model:
            def __init__(self):
                self.meshes = {}
            def add(self, name, _material, mesh):
                self.meshes[name] = mesh
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'grid.json'
            p.write_text(json.dumps(dict(schema='city-invaders.elevation/1',
                frame=dict(lat=0,lon=0,axes='east_north',units='metres'),
                vertical=dict(offset_m=0,water_m=0,datum='game'),
                x0=0,y0=0,step=10,nx=2,ny=2,h=[1,2,3,4])))
            terrain = Terrain(p, 0, 0)
            model = Model()
            ground(model, terrain, box(-20,-20,20,20), box(-20,-20,-5,20), 0, step=5)
            land = model.meshes['far_ground']
            self.assertGreaterEqual(land.bounds[0,0], 0)
            self.assertLessEqual(land.bounds[1,0], 10)
            self.assertIn('far_water', model.meshes)
            self.assertLess(model.meshes['far_water'].bounds[0,0], 0)

    def test_exported_lake_has_water_without_land_cover(self):
        import numpy as np
        import trimesh
        scene = trimesh.load(ROOT / 'godot/city/gasometro.glb', process=False, skip_materials=True)
        for x, z in ((-86., -105.), (-76., -152.)):
            wet = False
            for name, mesh in scene.geometry.items():
                if not any(k in name for k in ('water', 'grass', 'asphalt', 'paving', 'sidewalk')):
                    continue
                tri = mesh.triangles
                ax, az = tri[:,0,0], tri[:,0,2]
                bx, bz = tri[:,1,0], tri[:,1,2]
                cx, cz = tri[:,2,0], tri[:,2,2]
                den = (bz-cz)*(ax-cx)+(cx-bx)*(az-cz)
                valid = np.abs(den) > 1e-10
                den = np.where(valid, den, 1.)
                a = ((bz-cz)*(x-cx)+(cx-bx)*(z-cz))/den
                b = ((cz-az)*(x-cx)+(ax-cx)*(z-cz))/den
                hits = valid & (a >= 0) & (b >= 0) & (a+b <= 1)
                if not hits.any():
                    continue
                if 'water' in name:
                    wet = True
                    self.assertTrue(np.allclose(tri[hits,:,1], -1.4))
                else:
                    self.fail(f'Land surface covers the lake at {x}, {z}: {name}')
            self.assertTrue(wet)

    def test_waterfront_objects_keep_explicit_positions(self):
        user = json.loads((ROOT / 'maps/gasometro/user/buildings_user.json').read_text())
        exported = json.loads((ROOT / 'godot/city/gasometro.landmarks.json').read_text())
        for prop in user['_props']:
            if not any(key in prop.get('model', '') for key in ('catamara', 'barco_passeio', 'deck_modulo')):
                continue
            expected = [prop['x'], prop['y'], prop['z']]
            self.assertTrue(any(row['model'] == prop['model'] and row['pos'] == expected for row in exported),
                            f'Waterfront prop discarded: {prop["model"]} at {expected}')

    def test_bilinear_edges_and_legacy(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'grid.json'
            p.write_text(json.dumps(dict(x0=0,y0=0,step=10,nx=2,ny=2,h=[0,10,20,30])))
            grid = ElevationGrid(p)
            self.assertEqual(grid.sample(5,5),15)
            self.assertEqual(grid.sample(10,10),30)
            self.assertEqual(grid.sample(-1,-1),0)
            self.assertIsNone(grid.water_m)
            p.write_text(json.dumps(dict(x0=0,y0=0,step=10,nx=2,ny=2,h=[0,10,20,math.nan])))
            with self.assertRaises(ValueError):
                ElevationGrid(p)


if __name__ == '__main__':
    unittest.main()
