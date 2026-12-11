"""Raised road surfaces independent of the ground below them."""
import json
import math
from pathlib import Path

import numpy as np
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import substring

from elevation import grid_path


def settings(terrain_path):
    if not terrain_path:
        return []
    source = grid_path(terrain_path)
    path = source.with_name(source.stem + '_roads.json')
    return json.loads(path.read_text()).get('bridges', []) if path.exists() else []


def _outward(line, endpoint):
    cs = list(line.coords)
    if Point(cs[-1]).distance(endpoint) < Point(cs[0]).distance(endpoint):
        cs.reverse()
    return LineString(cs)


class Deck:
    def __init__(self, cfg, ways, project, ground):
        self.id = int(cfg['way'])
        self.ground = ground
        self.width = float(cfg.get('width_m', 9.5))
        self.walk = float(cfg.get('sidewalk_m', 1.5))
        self.stairs = float(cfg.get('stairs_m', 40))
        el = ways[self.id]
        core = LineString([project(p['lat'], p['lon']) for p in el['geometry']])
        self.original = core
        self.centre = core.interpolate(.5, normalized=True)
        self.span = max(core.length, float(cfg.get('span_m', core.length)))
        extra = (self.span - core.length) / 2
        reach = float(cfg.get('approach_m', 60)) + extra
        ends = []
        for end in (Point(core.coords[0]), Point(core.coords[-1])):
            options = []
            for other in ways.values():
                if other['id'] == self.id or other.get('tags', {}).get('name') != el['tags'].get('name'):
                    continue
                line = LineString([project(p['lat'], p['lon']) for p in other['geometry']])
                if min(Point(line.coords[0]).distance(end), Point(line.coords[-1]).distance(end)) < .75:
                    options.append(_outward(line, end))
            if not options:
                raise ValueError(f'Bridge {self.id} has no connected approach')
            line = max(options, key=lambda ln: ln.length)
            ends.append(substring(line, 0, min(reach, line.length)))
        self.line = LineString(list(ends[0].coords)[::-1] + list(core.coords)[1:] + list(ends[1].coords)[1:])
        self.a = ends[0].length - extra
        self.b = self.a + self.span
        self.deck_y = ground(self.centre.x, self.centre.y) + float(cfg['deck_rise_m'])
        self.h0 = ground(*self.line.coords[0])
        self.h1 = ground(*self.line.coords[-1])
        self.area = self.line.buffer(self.width / 2 + self.walk, cap_style=2, join_style=2)

    def at(self, distance):
        if distance < self.a:
            t = max(0., distance / self.a)
            return self.h0 + (self.deck_y-self.h0) * t*t*(3-2*t)
        if distance > self.b:
            t = min(1., (distance-self.b) / max(.01, self.line.length-self.b))
            return self.deck_y + (self.h1-self.deck_y) * t*t*(3-2*t)
        return self.deck_y

    def height(self, x, y):
        return self.at(self.line.project(Point(x, y)))

    def matches(self, line):
        # Compare tangents where the two lines are closest, not their bounding boxes.
        along = line.project(self.centre)
        p = line.interpolate(along)
        d = self.line.project(p)
        if p.distance(self.line) > 1.5:
            return False
        u = np.subtract(line.interpolate(min(line.length, along+2)).coords[0],
                        line.interpolate(max(0, along-2)).coords[0])
        v = np.subtract(self.line.interpolate(min(self.line.length, d+2)).coords[0],
                        self.line.interpolate(max(0, d-2)).coords[0])
        return abs(np.dot(u,v)) > .8 * np.linalg.norm(u) * np.linalg.norm(v)


class Structures:
    def __init__(self, cfg, osm, project, ground):
        ways = {e['id']: e for e in osm if e['type']=='way' and len(e.get('geometry', []))>=2 and e.get('tags',{}).get('highway')}
        self.decks = [Deck(c, ways, project, ground) for c in cfg if c['way'] in ways]

    def for_line(self, line):
        return next((d for d in self.decks if d.matches(line)), None)

    def height(self, deck, x, y, ground):
        if deck is not None:
            distance = deck.line.project(Point(x,y))
            if deck.a <= distance <= deck.b and deck.area.buffer(.01).covers(Point(x,y)):
                return deck.deck_y
            if deck.area.buffer(.01).covers(Point(x,y)):
                return max(deck.height(x,y), deck.ground(x,y))
        return ground(x,y)

    def ground_height(self, x, y, height):
        p = Point(x,y)
        for deck in self.decks:
            along = deck.line.project(p)
            if deck.a <= along <= deck.b:
                continue
            distance = deck.line.distance(p)
            half = deck.width/2 + deck.walk
            if distance >= half + 12:
                continue
            t = max(0., (distance-half)/12)
            weight = 1-t*t*(3-2*t)
            height = max(height, height+(deck.at(along)-height)*weight)
        return height


def _box(batch, key, centre, size, direction=(1.,0.)):
    dx,dy=direction
    length=math.hypot(dx,dy);dx,dy=dx/length,dy/length
    ax=np.array([dx,0,-dy]);az=np.array([dy,0,dx]);up=np.array([0,1,0])
    c=np.array(centre)
    v=[c+ax*size[0]/2*i+up*size[1]/2*j+az*size[2]/2*k
       for i,j,k in ((-1,-1,-1),(1,-1,-1),(1,1,-1),(-1,1,-1),(-1,-1,1),(1,-1,1),(1,1,1),(-1,1,1))]
    for face in ((0,3,2,1),(4,5,6,7),(0,4,7,3),(1,2,6,5),(3,7,6,2),(0,1,5,4)):
        a,b,c,d=[tuple(v[k]) for k in face]
        w,h=math.dist(a,b)/3,math.dist(b,c)/3
        batch.quad(key,a,b,c,d,(0,0),(w,0),(w,h),(0,h))


def emit(structures, batch, asphalt, concrete, bounds, grid_pieces):
    """Decks, retaining walls, balustrades and pedestrian stair flights."""
    for d in structures.decks:
        if not d.area.intersects(bounds):
            continue
        core = substring(d.line,d.a,d.b)
        full=core.buffer(d.width/2+d.walk,cap_style=2,join_style=2).intersection(bounds)
        if full.is_empty:
            continue
        road = d.line.buffer(d.width/2, cap_style=2, join_style=2).intersection(bounds)
        walkway = d.area.intersection(bounds).difference(road)
        def surface(x,y):
            at = d.line.project(Point(x,y))
            return d.deck_y if d.a <= at <= d.b else max(d.height(x,y), d.ground(x,y))
        for poly in grid_pieces(road,2.):
            batch._polygon(asphalt,poly,surface,5.,True)
        for poly in grid_pieces(walkway,2.):
            batch._polygon(concrete,poly,lambda x,y:surface(x,y)+.15,3.,True)
        for poly in grid_pieces(full,2.):
            first = len(batch.f[concrete])
            batch._polygon(concrete,poly,lambda x,y:d.height(x,y)-.6,3.,True)
            batch.f[concrete][first:] = [(a,c,b) for a,b,c in batch.f[concrete][first:]]
        half=d.width/2+d.walk
        for distance in np.arange(d.a,d.b,2.):
            end=min(distance+2,d.b)
            a=d.line.interpolate(distance);b=d.line.interpolate(end)
            dx,dy=b.x-a.x,b.y-a.y;length=math.hypot(dx,dy)
            if length<.01:continue
            nx,ny=-dy/length,dx/length
            middle=(distance+end)/2
            for side in (-1,1):
                x=(a.x+b.x)/2+nx*half*side;y=(a.y+b.y)/2+ny*half*side
                if not bounds.covers(Point(x,y)):continue
                top=d.at(middle)
                bottom=top-.6 if d.a<=middle<=d.b else min(top-.6,d.ground(x,y)-.3)
                _box(batch,concrete,(x,(top+bottom)/2,-y),(length+.02,top-bottom,.3),(dx,dy))
                _box(batch,concrete,(x,top+.5,-y),(.18,1.,.18),(dx,dy))
                _box(batch,concrete,(x,top+1.,-y),(length+.02,.18,.22),(dx,dy))
        # Arch ribs beside the carriageway, leaving the lower street open.
        tangent=np.subtract(d.original.coords[-1],d.original.coords[0]);tangent=tangent/np.linalg.norm(tangent)
        normal=np.array([-tangent[1],tangent[0]])
        cx,cy=d.centre.x,d.centre.y
        for side in (-1,1):
            for u in np.linspace(-d.span/2,d.span/2,25)[:-1]:
                v=u+d.span/24
                def arch(t):return d.deck_y-.7-7.*(1-math.sqrt(max(0.,1-(t/(d.span/2))**2)))
                aa=np.array([cx,cy])+tangent*u+normal*(d.width/2+.7)*side
                bb=np.array([cx,cy])+tangent*v+normal*(d.width/2+.7)*side
                if not bounds.covers(Point(*(aa+bb)/2)):continue
                # Closed vertical rib segments up to the deck's soffit.
                low=min(arch(u),arch(v));top=d.deck_y-.5
                _box(batch,concrete,((aa[0]+bb[0])/2,(top+low)/2,-(aa[1]+bb[1])/2),(d.span/24+.02,max(.2,top-low),.45),tuple(tangent))
        for along in (-1,1):
            for across in (-1,1):
                xy=np.array([cx,cy])+tangent*(d.span/2-.8)*along+normal*(d.width/2+.7)*across
                if not bounds.covers(Point(*xy)):continue
                foot=d.ground(*xy)-.5;top=d.deck_y-.5
                _box(batch,concrete,(xy[0],(top+foot)/2,-xy[1]),(1.6,top-foot,1.6),tuple(tangent))
        for end in (d.a,d.b):
            p=d.line.interpolate(end)
            foot=d.ground(p.x,p.y)-.5
            _box(batch,concrete,(p.x,(d.deck_y+foot)/2,-p.y),(.6,d.deck_y-foot,d.width+2*d.walk),tuple(tangent))
        if d.stairs<=0:continue
        for along in (-1,1):
            for across in (-1,1):
                start=np.array([cx,cy])+tangent*(d.span/2-.8)*along+normal*(half-.7)*across
                finish=start+normal*across*d.stairs
                bottom=d.ground(*finish)+.15;top=d.deck_y+.15
                n=max(1,math.ceil((top-bottom)/.17))
                for k in range(n):
                    xy=start+(finish-start)*(k+.5)/n
                    if not bounds.covers(Point(*xy)):continue
                    h=top-(top-bottom)*k/n
                    foot=min(h-.17,d.ground(*xy)-.25)
                    _box(batch,concrete,(xy[0],(h+foot)/2,-xy[1]),(d.stairs/n+.01,h-foot,1.4),tuple(normal*across))
