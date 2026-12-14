"""Road elevation, bridge clearance and street-furniture regression checks."""
import math
import json
import tempfile
from pathlib import Path
import sys
import unittest

import numpy as np
from shapely.geometry import LineString, Point, box, Polygon
from shapely.prepared import prep

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tools/map'))
import osm2gltf as city
from road_structures import Structures, emit
import texture_imports


def structures():
    def way(i,coords):return dict(type='way',id=i,tags=dict(highway='tertiary',name='Upper'),geometry=[dict(lon=x,lat=y) for x,y in coords])
    ways=[way(1,[(-10,0),(0,0),(10,0)]),way(2,[(-80,0),(-10,0)]),way(3,[(10,0),(80,0)])]
    return Structures([dict(way=1,span_m=20,deck_rise_m=8,width_m=6,approach_m=60,stairs_m=8)],ways,lambda lat,lon:(lon,lat),lambda x,y:0.)


class RoadTests(unittest.TestCase):
    def setUp(self):self.original=city.TERRAIN;city.TERRAIN=lambda x,y:0.
    def tearDown(self):city.TERRAIN=self.original

    def test_crossing_keeps_two_levels(self):
        s=structures();upper=LineString([(-10,0),(0,0),(10,0)]);lower=LineString([(0,-10),(0,0),(0,10)])
        self.assertIsNotNone(s.for_line(upper));self.assertIsNone(s.for_line(lower))
        graph=city._road_graph([(False,upper),(False,lower)],box(-100,-100,100,100),structures=s)
        crossing=[(i,n[2]) for i,n in enumerate(graph['nodes']) if n[:2]==[0.,0.]]
        self.assertEqual(sorted(h for _,h in crossing),[0.,8.])
        self.assertNotEqual(crossing[0][0],crossing[1][0])
        for edge in graph['edges']:
            hs=[p[2] for p in edge['pts']]
            self.assertTrue(all(h==0 for h in hs) or all(h==8 for h in hs))

    def test_approaches_meet_ground_and_deck_continuously(self):
        d=structures().decks[0]
        self.assertEqual(d.at(0),0);self.assertEqual(d.at(d.line.length),0)
        self.assertEqual(d.at(d.a),8);self.assertEqual(d.at(d.b),8)
        for p in (d.a,d.b):self.assertLess(abs(d.at(p-.01)-d.at(p+.01)),.001)
        self.assertIsNone(structures().for_line(LineString([(-10,8),(10,8)])))

    def test_route_stays_on_deck_at_approach_boundary(self):
        s=structures();d=s.decks[0]
        for along in (d.a-.1, d.a, d.a+.1, d.b-.1, d.b, d.b+.1):
            p=d.line.interpolate(along)
            self.assertAlmostEqual(s.height(d,p.x,p.y,lambda x,y:0),8,delta=.001)

    def test_ground_ramps_stop_at_underpass(self):
        s=structures();d=s.decks[0]
        self.assertEqual(s.ground_height(0,0,0),0)
        self.assertGreater(s.ground_height(-15,0,0),5)
        self.assertEqual(s.ground_height(-15,80,0),0)
        self.assertEqual(s.ground_height(*d.line.coords[0],0),0)

    def test_terrain_fills_approach_without_raising_lower_street(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'terrain.json'
            path.write_text(json.dumps(dict(x0=-100,y0=-100,step=10,nx=21,ny=21,h=[0]*441)))
            terrain=city.Terrain(path)
            s=structures()
            terrain.structures=s
            self.assertEqual(terrain(0,0),0)
            self.assertGreater(terrain(-15,0),5)
            self.assertEqual(terrain(-15,80),0)

    def test_road_graph_tracks_curved_height_profile(self):
        city.TERRAIN=lambda x,y:math.sin(x/5)
        graph=city._road_graph([(False,LineString([(0,0),(40,0)]))],box(-5,-5,45,5))
        pts=graph['edges'][0]['pts'];self.assertGreater(len(pts),15)
        for a,b in zip(pts,pts[1:]):self.assertLessEqual(math.hypot(b[0]-a[0],b[1]-a[1]),2.01)
        for x,z,h in pts:self.assertAlmostEqual(h,math.sin(x/5),delta=.006)

    def test_emitted_bridge_leaves_lower_carriageway_open(self):
        batch=city.Batch();emit(structures(),batch,'asphalt','bridge_concrete',box(-100,-100,100,100),city._grid_pieces)
        hits=[]
        for key,vertices in batch.v.items():
            tri=np.asarray(vertices)[np.asarray(batch.f[key])]
            a,b,c=tri[:,0],tri[:,1],tri[:,2]
            den=(b[:,2]-c[:,2])*(a[:,0]-c[:,0])+(c[:,0]-b[:,0])*(a[:,2]-c[:,2]);valid=np.abs(den)>1e-9;den=np.where(valid,den,1)
            u=((b[:,2]-c[:,2])*(-c[:,0])+(c[:,0]-b[:,0])*(-c[:,2]))/den
            v=((c[:,2]-a[:,2])*(-c[:,0])+(a[:,0]-c[:,0])*(-c[:,2]))/den
            mask=valid&(u>=-1e-7)&(v>=-1e-7)&(u+v<=1+1e-7)
            hits.extend((u[mask]*a[mask,1]+v[mask]*b[mask,1]+(1-u[mask]-v[mask])*c[mask,1]).tolist())
        self.assertTrue(hits);self.assertGreaterEqual(min(hits),7.39);self.assertAlmostEqual(max(hits),8)

    def test_absolute_surface_height_survives_tessellation(self):
        city.TERRAIN=lambda x,y:5.
        batch=city.Batch()
        batch.polygon('asphalt',box(0,0,8,8),lambda x,y:10.,5,absolute=True,cell=2)
        self.assertTrue(all(v[1]==10 for v in batch.v['asphalt']))

    def test_kiosk_whole_roof_clears_traffic(self):
        road=box(-30,-3,30,3);allowed=box(-30,3,30,15)
        rule=dict(front='-z',footprint=[-1.71,-1.64,1.71,1.15],gap=2.2)
        x,y,yaw=city._face(rule,0,0,LineString([(-30,0),(30,0)]),road,prep(road),prep(Polygon()),allowed)
        self.assertIsNotNone(yaw);c,s=math.cos(yaw),math.sin(yaw)
        body=Polygon([(x+a*c+b*s,y+a*s-b*c) for a,b in ((-1.71,-1.64),(1.71,-1.64),(1.71,1.15),(-1.71,1.15))])
        self.assertTrue(allowed.covers(body));self.assertFalse(road.buffer(.2).intersects(body))
        self.assertLess(math.hypot(x,y),25)

    def test_generated_map_import_keeps_full_precision_only_for_map_meshes(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            (folder/'city.roads.json').write_text('{}')
            for name in ('city','city_collision'):
                glb=folder/(name+'.glb')
                target=Path(str(glb)+'.import')
                target.write_text('[remap]\nuid="uid://keep"\n[params]\nmeshes/force_disable_compression=false\n')
                self.assertTrue(texture_imports.city_mesh_import(glb))
                self.assertIn('uid="uid://keep"',target.read_text())
                self.assertIn('meshes/force_disable_compression=true',target.read_text())
                self.assertFalse(texture_imports.city_mesh_import(glb))
            self.assertFalse(texture_imports.city_mesh_import(folder/'car.glb'))
            self.assertFalse((folder/'car.glb.import').exists())

    def test_rebuild_texture_settings_preserve_import_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            image=Path(tmp)/'map.png'
            target=Path(str(image)+'.import')
            target.write_text('[remap]\nuid="uid://existing"\npath="res://cached.ctex"\n[deps]\nsource_file="res://map.png"\n[params]\ncompress/mode=0\n')
            self.assertTrue(texture_imports.write(image,True,force=True))
            text=target.read_text()
            self.assertIn('uid="uid://existing"',text)
            self.assertIn('path="res://cached.ctex"',text)
            self.assertIn('compress/normal_map=1',text)
            self.assertIn('compress/mode=2',text)
            self.assertFalse(texture_imports.write(image,True,force=True))

    def test_unplaceable_kiosk_is_reported(self):
        road=box(-30,-3,30,3)
        r=city._face(dict(front='-z',footprint=[-1,-1,1,1]),0,0,LineString([(-30,0),(30,0)]),road,prep(road),prep(Polygon()),Polygon())
        self.assertIsNone(r[2])


if __name__=='__main__':unittest.main()
