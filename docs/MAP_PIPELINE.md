# Map pipeline: from a real city to a playable map

A map is generated from open data. The Porto Alegre maps are in the
repository (the generated `godot/city/` files and each map's sources in
`maps/<map>/`, the large ones through Git LFS), so a clone plays at once;
the photo downloads and build caches are not (`.gitignore`) and are made
again by a rebuild. A new city is built here, then committed if it should
ship with the game. For an AI agent doing the import, the step-by-step
recipe is in [AGENTS.md](../AGENTS.md#importing-a-new-city).

```
OpenStreetMap ──► osm.json ──┐
Mapillary photos ──► facades.json ──┤
Wikimedia Commons ──► facades_commons.json ──┼──► osm2gltf.py ──► godot/city/<map>.glb
City elevation grid / DEM ──► terrain.json ──┤                 + .props.json .roads.json
your photos / heights / models ──► user/ ──┘                 + .spawn.json .landmarks.json
```

## Requirements

- Python 3.12+ with `tools/.venv` (`python3 -m venv tools/.venv && tools/.venv/bin/pip install numpy shapely trimesh pillow scipy requests duckdb`)
- Optional, to clean people and cars out of facade photos: a second venv with
  `torch torchvision transformers` (`~/.local/share/city-invaders-ml` in the examples)
- A Mapillary access token in `.env`: `MAPILLARY_TOKEN="MLY|..."` (quote it)
- Blender 5.2 for the model scripts in `tools/blender/` (only to rebuild models)
- Behind a TLS-inspecting proxy set `SSL_CERT_FILE`, `REQUESTS_CA_BUNDLE`
  and `PIP_CERT` to your proxy's CA bundle

## Quick way: one command

```bash
tools/.venv/bin/python tools/map/new_city.py "Bielefeld, Altstadt" --name bielefeld --size 400 --phases 2
```

geocodes the place (Nominatim), downloads OpenStreetMap and fills missing
footprints from Overture, the terrain, the Mapillary listing (with
`MAPILLARY_TOKEN`), builds the facades and one map per phase (eastwards,
overlapping 60 m, each exit leading to the next), imports them into Godot
and lists them in `godot/city/maps.json`, which the menu reads. The in-game
editor's "Import a new city" runs the same tool. The steps below are what it
does, for doing them by hand.

## 1. Settings per map

Every map has `maps/<map>/build.json` with the export settings, e.g.:

```json
{"osm": "maps/gasometro/data/osm.json", "lat": -30.0341, "lon": -51.2411,
 "bounds": [-150, -200, 250, 200],
 "facades": ["maps/gasometro/facades/facades_clean.json", "maps/gasometro/facades/facades_commons_clean.json"],
 "terrain": "maps/terrain/porto_alegre.json", "textures": "maps/gasometro/out/gasometro_tex",
 "start": [-40, -20], "out": "godot/city/gasometro.glb"}
```

`"user": "maps/poa/user"` lets several maps cut from the same city data share
one folder of hand edits (the Centro phases do). `bounds` are metres from the centre (`[min_x, min_y, max_x, max_y]`, y north);
`half` makes a square instead. Keep maps around 400 x 400 m: bigger maps cost
frame rate.

`"tile": true` makes the map a tile of a larger city ([OPEN_WORLD.md](OPEN_WORLD.md)):
no free margin at its edge, a building is not cut there but belongs whole to
the tile its inner point is in (the same answer in the neighbouring tile,
which places its buildings among the same neighbours up to 80 m out), its
road graph runs to the very edge (a map's stops 4 m short), and it gets no
far view of its own (a map that is not a tile gets the city round it from
`far_view.py --map <id>`, which `rebuild` runs: `<id>_far_ring.glb`,
[OPEN_WORLD.md](OPEN_WORLD.md); run it once with `--download` so the ring has the real
buildings beyond the map's extract, kept in `<osm file>_far.json`). The neighbours' buildings that reach into the tile (`foreign`) are
not built but count: a wall facing one is blind, and no street furniture
or tree stands in one. `tools/map/tiles.py <map> --name <world> --bounds ...`
cuts an area of a map's data into a grid of such tiles and builds them;
`tools/map/far_view.py <world>` then makes the world's far view (each
tile's buildings as light blocks with window bays and simple roofs, and a
ring round the world).

A world's tiles draw mostly with the same images (the street surfaces, the
kit facades, the photos of a building two tiles share), and each glb used to
hold its own copy. `rebuild` of a tile (`"shared_textures": "<world>_tx"` in
its `build.json`, set by `tiles.py`) takes every image out of the glb
(`texture_imports.py --share <world>_tx`): it becomes
`godot/city/<world>_tx_<hash>.png`, one file for every tile that uses those
bytes, with the import settings that compress it for the GPU, and the glb
refers to it by name. `tiles.py` ends by removing the shared images no tile
uses any more (`texture_imports.py --prune <world>_tx`). These files are
sources of the world, not something Godot extracts: a world that goes into
the repository takes them along (`.gitignore` lets `*_tx_*.png` through).
Tiles built before this are converted without a rebuild:
`python3 tools/map/texture_imports.py --share <world>_tx godot/city/<world>_*_*.glb`,
then the import (twice, if the first reports `Unrecognized UID`: the scenes
still knew the removed images).

## 2. Data

```bash
# OpenStreetMap (bbox: west,south,east,north) and conversion to Overpass JSON
curl -o maps/<map>/data/osm.osm "https://api.openstreetmap.org/api/0.6/map?bbox=..."
tools/.venv/bin/python tools/map/osmxml2json.py maps/<map>/data/osm.osm maps/<map>/data/osm.json

# where OSM lacks footprints (small towns): Overture buildings
tools/.venv/bin/python tools/map/overture_buildings.py maps/<map>/data/osm.json --lat .. --lon .. --half 280 \
  --cache maps/<map>/data/overture_buildings.json --out maps/<map>/data/osm_plus.json

# ground heights (Copernicus GLO-30, bare-earth estimate)
tools/.venv/bin/python tools/map/terrain.py --lat .. --lon .. --bounds .. --out maps/<map>/data/terrain.json
```

### Shared Porto Alegre elevation

`maps/terrain/porto_alegre.json` is the authoritative ground grid for the
Porto Alegre phases, maps and world tiles within its coverage. `terrain` in
each `build.json` points to it. The former per-map terrain paths are small
compatibility links, so existing local tile settings resolve to the same
grid. Other cities can keep their existing local grids.

The `city-invaders.elevation/1` schema extends the pipeline's metre grid:

- `frame`: `lat`, `lon`, `axes: "east_north"`, `units: "metres"`.
- `x0`, `y0`, `step`, `nx`, `ny`: origin, spacing and dimensions. `h` holds
  floating-point metre heights, rows from south to north, columns west to east.
- `vertical`: a common `offset_m`, `water_m` and `datum`. The current datum
  is the game's local height reference, not a certified survey datum.

The coverage is the central Porto Alegre region (roughly 11 by 14 km),
not the whole municipality. Coverage is checked rather than extending the
border height silently. Missing data must be supplied before extending the
playable area beyond it. Ten-metre sampling is not a claim of survey accuracy.

`elevation.py` transforms each map's east/north coordinates through latitude
and longitude before sampling the shared grid. Crops keep source cells
intact; they do not renormalise heights or resample into another lattice.
A map at a different origin therefore gets the same raw elevation at the
same geographic point. Water uses the common `water_m` instead of the
minimum shoreline height of each individual map. Its common -1.4 m game
level preserves the existing boat and dock placements. Hand-placed props
with absolute heights are kept inside the configured map bounds even over
water, so the land filter does not discard boats or docks. Ground-relative
props still require land. Street and landmark lot
adjustments remain a separate build stage; they must also be checked at
world tile boundaries. A heightfield represents ground only; bridge decks
and underpasses still require separate geometry.

`new_city.py` reuses a shared grid when a new phase and its horizon fit its
coverage, including imports from local OSM files. `tiles.py` inherits the
source map's terrain path. Rebuild **all installed consumers**, including
locally generated world tiles, after editing the shared heights:

```bash
tools/.venv/bin/python tools/map/rebuild_elevation.py --list
tools/.venv/bin/python tools/map/rebuild_elevation.py
tools/.venv/bin/python tools/bench/test_elevation.py
godot --headless --path godot --import
```

When testing several maps, open a fresh test game for each and confirm
`eval expr="main.map_id"`: `start_solo` keeps an existing player's map.
For a cold streamed tile, wait for navigation and a successful ground ray
before placing the player down on it; otherwise a test teleport can fall
while its collision is still loading.

Rebuild regenerates ground, collision, roads, prop bases, building bases,
spawn points and far ground together, and invalidates the old navigation
cache. Explicit absolute `y` values in user props remain intentional and
need inspection when the ground changes; ground-relative props follow the
new terrain. User editor files are never rewritten by this operation.
The game continues to load generated GLBs and JSON scene metadata; the
city height grid is not queried per frame and the ground tessellation
budget is unchanged.

The initial rollout and the in-game checks are recorded in
[the shared elevation report](reports/2026-12-09-shared-elevation.json).

## 3. Facades

```bash
# street photos -> one texture per street-facing wall (fuses several views)
tools/.venv/bin/python tools/map/mapillary_facades.py maps/<map>/data/osm.json \
  --images maps/<map>/mapillary/images.json --lat .. --lon .. --bounds .. --outdir maps/<map>/facades
# optional: paint out people, cars and poles (SegFormer + LaMa)
~/.local/share/city-invaders-ml/bin/python tools/map/clean_facades.py maps/<map>/facades/facades.json
# landmarks with a Wikidata/Commons photo
tools/.venv/bin/python tools/map/commons_facades.py maps/<map>/data/osm.json --lat .. --lon .. --bounds .. --outdir maps/<map>/facades
~/.local/share/city-invaders-ml/bin/python tools/map/crop_landmarks.py maps/<map>/facades/facades_commons.json
~/.local/share/city-invaders-ml/bin/python tools/map/clean_facades.py maps/<map>/facades/facades_commons.json --name commons_clean
```

`images.json` is the Mapillary `images?bbox=...` listing of the area (several
tiles merged for bigger maps). A building tagged `mapillary=<image id>` in OSM
prefers that photo.

## 4. Your own changes: `maps/<map>/user/`

`tools/map/building_photo.py` keeps everything you add by hand:

```bash
tools/.venv/bin/python tools/map/building_photo.py pick <map> X Z              # which building/wall is at game x, z
tools/.venv/bin/python tools/map/building_photo.py photo <map> '<wall key>' photo.jpg \
    --corners 120,80 1890,140 1870,1300 100,1320 --height 22               # rectified onto the wall
tools/.venv/bin/python tools/map/building_photo.py height <map> way/123456 24
tools/.venv/bin/python tools/map/building_photo.py model <map> way/123456 res://assets/rio_grande_do_sul/landmarks/x.glb
tools/.venv/bin/python tools/map/building_photo.py rebuild <map>               # runs osm2gltf with build.json
```

In the game, design mode (F2) plus the DevAgent `pick_building` tool names
and outlines the wall under the crosshair. Only use photos you took yourself
or that have a free licence (Mapillary CC-BY-SA, Commons); Google Street View
and Google Maps images may not be used.

- `user/facades_user.json` – your rectified photos (override Mapillary)
- `user/buildings_user.json` – per OSM id: `"height"`, `"model"`; plus
  `"_props"`: `[{"model": "res://...", "x": .., "z": .., "yaw": deg, "solid": "box"|true|false}]` (optional `"y"`: an absolute height instead of the ground, e.g. a boat afloat; or `"y_offset"` above the ground, e.g. a musician on a stage - inside a piece listed before it, that piece's height is the base). On a slope a piece stands on the lowest ground under its footprint. OSM points with `amenity` = bicycle_parking / bicycle_rental, telephone, clock, fountain, recycling / waste_disposal become the Porto Alegre bike rack, orelhão, column clock, fountain and orange container (an orelhão at most one every 40 m, and on a promenade or a square against the nearest front, its back to the wall)
  and `"_asphalt"`: `[[x, z], ...]` game points; the generated paving piece
  (plaza or footway strip) under each point is laid as asphalt instead
  and `"_remove"`: `[[x, z], ...]`; a generated prop (tree, lamp, bench) within
  1 m of a point is left out (an OSM tree through a placed model)

## 5. Build and run

```bash
tools/.venv/bin/python tools/map/building_photo.py rebuild <map>
cd godot && godot --headless --path . --import        # import the new glb
./run-godot.sh
```

`rebuild` removes the navigation mesh the game kept for the old scene
(`godot/city/<map>.nav.res`, [OPEN_WORLD.md](OPEN_WORLD.md)); the game bakes a new one the first
time the map comes in, or `tools/.venv/bin/python tools/map/bake_nav.py <map or world>` does it
at once for a map or for every tile of a world, after the import. It also writes the map's images next to the glb
(`godot/city/<map>_<n>.png`, the files Godot would extract) with import
settings that compress them for the GPU (`tools/map/texture_imports.py`):
Godot's own default for an extracted image is lossless, four bytes a pixel
in video memory - over a gigabyte for one map - and only the editor, drawing
the texture in 3D, would change it. After a fresh clone run
`python3 tools/map/texture_imports.py` once before the first import.

Add the map to `MAPS` in `godot/scripts/main.gd` to make it a phase.

## What `osm2gltf.py` does

(`tools/map/osmcity.py` is the shared OSM loader: footprints, heights, water, wall keys.)

It also writes `<map>.buildings.json`: every building's OSM id, name,
address, height, base and footprint ring in game coordinates. The game uses
it to know which OSM building is where (map editor, DevAgent `selection`).


- buildings from OSM ways and multipolygons, heights from `height` /
  `building:levels` (untagged: two storeys downtown, one for a house or a
  garage; a kiosk or newsstand, or anything under 15 m², is 3 m); a footprint reaching into the lanes is cut back to the kerb, and a small one (under 60 m²) with nothing but `building=yes` in OSM - no name, address, shop or description - that stands in the lanes or on the kerb, leaving no room for the sidewalk, is left out (parking huts; newsstands become the banca model instead), eroded and de-overlapped; each wall gets its photo, a
  neighbouring wall's photo (short walls) or a tinted procedural facade
- solid infill between buildings so there are no see-through slits (never
  over a photographed facade or into a landmark)
- streets (asphalt, promenades for car-free streets, sidewalks with kerbs,
  zebra crossings, plazas), water with a quay, terrain
- **ground surfaces**: asphalt only on the carriageway - each car street as
  wide as OSM says (`width`, else `lanes` x 3.2 m, else a width by its
  kind, `CARRIAGEWAY_M`, narrower one-way) - and on surface car parks;
  a park's lawn stops at the asphalt (OSM often draws a park out to the
  centre line of the street beside it: half the carriageway was grass);
  paving on pedestrian ways, squares and pedestrian areas - small setts
  (`PavingStones138`), and large light concrete slabs (`PavingStones126A`)
  on a pedestrian street OSM tags `surface=paving_stones` (the Rua dos
  Andradas): that street is one flat surface from facade to facade, its
  12 m and every gap up to 10 m between that and a building within 16 m
  of its line, with no sidewalk or kerb along it (through a park, where no
  building is near, the 12 m strip alone); a raised sidewalk, of dark stone
  slabs in staggered rows (`PavingStones127`, Porto Alegre's basalt
  sidewalks), only where a building faces a street, behind a kerb of
  stone blocks 1 m long with a joint between them (a texture made by the
  pipeline, `_kerb_stone`): the kerb's face, and along a carriageway its
  top, 18 cm wide and 12 mm proud of the slabs, mitred at the corners. A
  kerb turns a corner in a curve of 1.2 m radius and a sidewalk between
  two streets meeting at a sharp angle ends in a round nose, not a spike:
  the blocks are opened by that radius and the corner bits it takes off
  along a carriageway (up to 8 m2 and 7 m long - more is a narrow strip of
  sidewalk, which stays) become asphalt; the asphalt is
  `Asphalt005`. The libraries' scans are of clean surfaces and, at their
  own roughness (about 0.5), shine in the sun: `LOOK` in `osm2gltf.py`
  says how a ground material is shown - the asphalt darkened to a tar
  near black with the stones of the mix showing (and about every 26 m
  along a street a piece of the carriageway in another tone of it: a
  mended patch, or a trench of pipe works along or across the street,
  blacker where new, paler where worn - cut out of the asphalt and laid at
  its level, placed by a fixed seed; the game adds wear, stains and
  cracks in a shader, see ARCHITECTURE.md), the sidewalks' stone
  lighter, flatter and matte, the slabs matte. A slab street of 28 m or
  more has a band of red-brown paving across it every 14 m and a yellow
  tactile strip 3.2 m to each side of its line (the slab material in those
  colours); OSM's ways of one street are joined first, so a strip runs
  through and stops only where another slab street crosses; everything else (gaps
  between buildings, backs of lots, verges, medians) is grass at the
  ground's own level. Generated buildings reaching into the carriageway are
  cut back to the kerb; OSM street furniture standing on it moves to the
  sidewalk or, without one, to the verge. Parked cars keep the traffic
  lanes free. A car parked in a car park (off the street) gets its way out
  in `.props.json` (`out`: points, `edge`: the street it joins): the
  shortest route over the asphalt - streets, service roads and car parks,
  less the buildings - on a 1 m grid, to within 3 m of a street of the road
  graph (OSM rarely maps the aisles, but the car park is asphalt). A car
  park with no asphalt way to a street (`no_way_out`) gets a car under a
  tarp instead of one you can drive. Street furniture with a front (bus stops, benches, newsstands:
  `faces` in their definition) turns it to its street or walk and keeps off
  the asphalt; nothing generated stands in a model placed by hand
- **road markings**: a two-way street has a double yellow line down its
  middle; a one-way street a white dashed line between its lanes - where
  OSM gives two or more (`lanes`). A one-way street of one lane, which is
  also what a one-way street without `lanes` is taken for, has no line.
  One-way is `oneway=yes` (`true`, `1`), a roundabout or a motorway;
  `oneway=-1` is the way turned round. The road graph's edges of a one-way
  street run the way the traffic does, also where the map's or a tile's
  edge cuts the street in pieces.
- zebra crossings where OSM has them (`highway=crossing` nodes on a car
  road, unless `crossing=unmarked`); only a map without that data gets one
  near every junction
- the elevation model (30 m, smoothed) slopes places that are level in
  reality: the lots of the hand-made landmarks (the Usina, the Mercado),
  squares, pitches, playgrounds and pedestrian areas become flat platforms
  at the median of the ground under them - a landmark's lot at the level of
  the car streets passing it (`Terrain.street_level`), so the asphalt stays
  flat and the lawn beyond takes the slope - meeting the natural slope over
  30 m (`Terrain.add_platforms`; parks and parking lots keep the slope).
  A tile levels the landmark lots of the whole OSM file, not only its own:
  a lot near the edge changes the ground (and the streets' heights) on both
  sides, and the two tiles must agree there. The lot of a landmark in parts
  (`site.json`) or laid out from pieces (`layout.json`) is open ground:
  its model is often smaller than the OSM outline (the Mercado Público at
  0.8) and stands on the ground round it. No street furniture is put on
  such a lot (`_street_props` `keep_off`, a tile's neighbours' lots too):
  a tree in that margin reached through the model's walls. A lot is
  levelled whole, its inner courtyards too (`_whole_lot`: the Mercado's
  relation has its courtyard as a hole, and only a band round the walls
  was flat). A landmark in parts has doors on every side at its floor: its
  platform reaches `LOT_APRON_M` (12 m) past the lot, so the pavements and
  streets round it meet the doors, and a square or pedestrian area that
  touches that apron is at the same level (the Largo Glênio Peres) - two
  flats side by side at their own levels left a 3.8 m cliff where they met.
  OSM's buildings inside such a lot are left to the model - not built, and
  no storefront module for the shops OSM maps on them: the Mercado's
  courtyard (a building of its own in OSM) put a blind wall and a shop box
  across the model's doors
- **streets are level from kerb to kerb and smooth along their length**
  (`Terrain.add_roads`): every street gets a height profile from the ground
  along its centre line (gaussian, sigma 12 m, ends padded so a street
  climbing away from a junction keeps the junction's height); streets that
  cross - or end a few metres short of one another - are bent to agree on
  the crossing's height, the busier street deciding (a footway crossing an
  avenue takes its height, never dents it); the two carriageways of an
  avenue (ways side by side within 22 m) share one height; the ground within 9 m of a centre line takes the
  streets' height (nearby streets blended by nearness), back to the
  terrain by 18 m. `TERRAIN_PROBE="x,z;x,z"` prints the ground there while
  building, to check a spot. OSM buildings follow the ground
  corner by corner; models (storefronts, walk-in shells, landmarks) stand
  at the level of the pavement in front of their door (`Terrain.front`)
- `"ring": true` in `build.json` (`--ring`, on for every map): of the
  blocks the car roads enclose, those well inside the map make the city;
  the traffic keeps inside their outer road loop, so no car route runs into
  the map border (all streets are still drawn). Where the loops cover less
  than a quarter of the map the traffic stays as it was - the map's bounds
  should then be widened to the next road loop out
- `"corridor": true` in `build.json` (`--corridor`, on for the four maps;
  `tiles.py` hands it on to a world's tiles): **street widths by the corridor rule**. Without it a
  street with no `width` in OSM is its `lanes` at 3.2 m, else a width by
  its kind, times 0.6 when one-way: measured on three maps the asphalt took
  about 30 % of the gap between the facades (a one-way residential street
  4.2 m in a 14 m corridor), with a 3 m pavement at the kerb, another round
  each building and lawn between the two. With it:
  - a street is its lanes (OSM's, else one each way; 3.0-3.4 m by kind;
    OSM's `lanes` do not count the cars parked at the kerb) plus what the
    buildings leave: the gap from facade to facade (rays every 10 m, the
    15th percentile, OSM's own footprints so every tile of a world agrees)
    less a 2.5 m pavement each side, never under the bare lanes nor over
    the lanes with cars parked along both kerbs (2.2 m a row);
  - no buildings facing each other: the lanes and one row of parked cars;
  - an avenue (primary, secondary: two one-way streets side by side in
    OSM) is its bare lanes, so the strip between the two stays;
  - the pavement fills the gap from kerb to wall where it is up to 9 m
    (`WALK_FILL_M`); wider gaps keep their grass. A paved pedestrian
    street counts as a street here: the strip between its paving and the
    facades along it was a lawn up to the doors;
  - a street stands in the middle of its corridor (`_centred_osm`): OSM
    draws the line 1-3 m off it, which made one pavement wide and the other
    narrow. Each street measured between facades is moved sideways by the
    median of what its samples say (not under 0.3 m, at most 4 m); a
    junction moves to where the moved streets meet and slides along a
    street that stays (an avenue, a driveway); footways and the nodes on a
    street (crossings, signals) follow the vertices they share. The build
    reads a moved copy of the OSM file, so the asphalt, the markings, the
    road graph and the terrain's street profiles all use the same lines;
    the file in `maps/<map>/data/` is not changed.

  On the Gasômetro: one-way residential 4.2 -> 6.7 m across, one-way
  tertiary 6.4 -> 10.5 m; 825 buildings instead of 828 (three more small
  ones stood in the wider lanes), the Centro 782 instead of 783, the
  Mercado and Porto Alegre as many as before. Centring moved 34 of the
  Gasômetro's 48 measured streets: 19 stood more than 1 m off the middle
  before, 4 after (those more than 4 m off, most with an open lot on one
  side), and nine of ten are now within 0.5 m (3.1 m before)
- paved paths across lawns and parks (OSM footways, paths, cycleways and steps that are not street sidewalks or dirt tracks) drawn as paving
- props from OSM nodes plus generated lamps (on the kerb side of sidewalks; no two lamps, OSM's own included, closer than 14 m; then along every named or pedestrian street that is still more than 19 m from a lamp - pedestrian streets and squares have no kerb - left and right in turn), trees where OSM has them,
  street name signs at corners, stalls and the tram on promenades
- the road graph for traffic, crowd points for pedestrians, a spawn point

## Street audit

`tools/map/street_audit.py <map>` opens a test instance of the game (DevAgent on
port 24691) and drives every street of the traffic graph in thought
(`audit_streets`): every 2 m along each lane, rays down find the surface
and anything on it. It lists, worst first, steps and dents in the asphalt,
too steep (over 14 %) or leaning streets, holes, and buildings, props or
landmarks on a lane, with the street's name and place; the report goes to
`maps/<map>/out/street_audit.json` and the exit code is 1 when a lane is
blocked or has a hole, or when street furniture with a front (`faces`,
docs/ENTITIES.md) turns its back on the street or stands on a lane. `tools/map/new_city.py` runs it after every build
(`--no-audit` to skip). Version 2 measures uniform horizontal arc length across input vertices,
including short endpoint intervals. Steps and dents compare the measured
surface against the planned road heights; natural grade is reported separately.
Use the actual sample spacing for slopes and weighted interpolation for dents.
A narrow ray miss with matching ground at four diagonal 2 cm probes remains
visible as `precision_edge`; a failed support check stays `hole`.
Version 1 sample counts and route metres must not be used as a precise baseline.
Steep findings on streets that really are steep
(the Centro's hills) are expected; a blocked lane is a hand-placed model to
move in the map editor or a generator rule to fix.

## Example: Lajeado

(The Lajeado map and the other cities outside Porto Alegre were taken out of the
repository on 2026-10-21 to save space; their files are in the git history,
commit before that date. The steps below still show how such a city is built.)

Lajeado is only partly mapped in OSM, so the footprints OSM lacks come from
Overture Maps (Google Open Buildings / Microsoft ML footprints, storeys
guessed where unknown):

```bash
curl -s -o maps/lajeado/data/osm_centro.osm \
  "https://api.openstreetmap.org/api/0.6/map?bbox=-51.96540,-29.47000,-51.95960,-29.46500"
tools/.venv/bin/python tools/map/osmxml2json.py maps/lajeado/data/osm_centro.osm maps/lajeado/data/osm_centro.json
tools/.venv/bin/python tools/map/overture_buildings.py maps/lajeado/data/osm_centro.json \
  --lat -29.4675 --lon -51.9625 --half 280 --cache maps/lajeado/data/overture_buildings.json \
  --out maps/lajeado/data/osm_centro_plus.json
tools/.venv/bin/python tools/map/mapillary_facades.py maps/lajeado/data/osm_centro_plus.json \
  --images maps/lajeado/mapillary/images.json --lat -29.4675 --lon -51.9625 --half 150 \
  --outdir maps/lajeado/facades
~/.local/share/city-invaders-ml/bin/python tools/map/clean_facades.py maps/lajeado/facades/facades.json
tools/.venv/bin/python tools/map/osm2gltf.py maps/lajeado/data/osm_centro_plus.json \
  --lat -29.4675 --lon -51.9625 --half 150 --facades maps/lajeado/facades/facades_clean.json \
  --textures maps/lajeado/out/lajeado_tex --materials godot/assets/materials \
  --start 0 0 --out godot/city/lajeado.glb
```

`images.json` merges the Mapillary `images?bbox=...` list queries of four
tiles (`maps/lajeado/mapillary/tiles/`). The menu offers every city whose
`godot/city/<id>.glb` exists; a joining client loads the host's city.

### Hand-made landmarks: fitting a model

A building's entry in `user/buildings_user.json` can carry a `"model"`
(the landmark that replaces it) and how it sits: `"scale"`, `"yaw_offset"`
(degrees, on top of the footprint's turn), or `"at": [x, z]` with `"yaw"`
(degrees) for a model built in map coordinates (the Usina do Gasômetro).
A model whose materials carry their own textures keeps them; untextured
`*_wall` / `*_base` / `*_brick` materials get the city's plaster and brick.

### Landmarks in parts (`site.json`)

A landmark can come as a set of parts sharing one origin (the plan's centre
on the ground, front -Z): `exterior`, `lod1`, `lod2`, `doors` (leaves with
`*_pivot` hinge markers), `interior_proxy` (a dark volume behind the glass)
and `interior_*` rooms, described by a `site.json` next to them (size,
entrance, each part's file, bounds, collision boxes and markers). The
`"model"` of a building or of a `_props` entry is then that `site.json`;
a `_props` entry of a square picks its parts with `"parts": ["monument"]`.
In the game `godot/scripts/landmark_site.gd` streams it: the silhouette
beyond 230 m, the volume within, the detailed exterior within 85 m; E at
the entrance loads the rooms in the background and opens the doors once
they are in, and walking 85 m away lets them go. The exterior's collision
boxes are there from the start (navmesh, robots, bullets).

The pipeline gives the landmark its real outline: generated buildings it
covers for the most part are cleared, the others trimmed back to its wall
(OSM often maps a porch or an annex as a building of its own), and nothing
generated (trees, benches, stalls) stands inside it.

`rio_grande_do_sul/landmarks/centro_historico/` holds the Centro's set
(CC0 pack): Theatro São Pedro, Casa de Cultura Mario Quintana, MARGS,
Memorial do RS, Paço Municipal, Fonte Talavera, Chalé da Praça XV, Praça da
Alfândega, Catedral Metropolitana, Palácio Piratini and Praça da Matriz -
placed on the centro (which reaches Praça da Matriz), mercado and poa maps -
and the Viaduto Otávio Rocha, not placed yet (a bridge 9 m above Av. Borges
needs the terrain to agree). While its rooms are not loaded a landmark's
windows are dark, nearly opaque glass (the pack's `interior_proxy` box is
not used: on sites with walls set back it covered the walls). The pack embedded one atlas in every
GLB; `tools/map/glb_shared_textures.py` points them all at one shared set in
`centro_historico/textures/` (57 MB instead of ~400 MB, one copy in video
memory).

### Kit facades

The generated buildings (no photo of their own) get facades baked
from the modular architecture kit instead of the painted ones: flat walls
whose maps - base colour, normal, height (parallax) and roughness - come
from the kit's real 3D panels (`godot/assets/common/facades_kit/`, made by
`tools/blender/bake_facades.py`). Nine styles, each a recipe over one of the
kit's three panel families: `antigo` (the old sobrado) and `ecletico` (arched
openings); `residencial` (a 1960s block with shutters) and `sacada` (flats
with balconies and air conditioners); `contemporaneo`, `comercial`
(tilting windows, steel shutters at the street), `faixa` (the slab-band
tower: a light band at every storey and a ribbon of windows between),
`persiana` (windows under roller-shutter boxes, the shutters part way down)
and `beiral` (a small red eave over every window) - the storeys of the last
three are built in the bake script from boxes, the kit has no such panels. A wall of at least 4 m with another building within
3 m in front of it (a side wall on a narrow gap, a party wall standing above
its neighbour; in a tile, a neighbouring tile's building too) is a blind one: the `cega_wall` tile, stained plaster in the
building's colour, no openings. Each has a street storey
with a door or a shop, storeys of windows, a cornice band at the roof line.
A map turns them on in its `build.json`: `"kit_facades": "all"` (the four
Porto Alegre maps) or `[x, z]` for only the road block round that point (how
they were first tried: the Casa de Cultura's block in the centro map,
`[-522, 120]`); on the command line `--kit-facades all` or `x,z`. Each wall gets a whole number of 3 m bays, the street storey (a
door or a shop), whole storeys of windows and the cornice band at the roof
line, all stretched a little to fit, so no window is cut at a corner and no
storey at the top. The style is drawn from the ones of the building's
height (`KIT_BY_HEIGHT`: up to 12 m mostly the old ones, with a few ribbon
windows and balconies, up to 24 m the blocks of flats, above the towers) and its wall colour from the style's few
(`KIT_COLOURS`): the base colour's alpha is the wall mask, so the wall takes
the colour while frames, glass, doors and trim stay as baked. The colours
are measured, not chosen: `tools/map/facade_colours.py <facades.json>` takes
the wall colour of every photographed facade of a map and groups them for
low and for tall buildings, leaving out walls in shade (Gasômetro: cream,
greys, sand, blue, dusty rose, khaki and brown on the tall ones; sage,
lavender white, blue-grey, pale green, mauve, peach and mint on the low). A
colour may come with a finish (`kit_finish`), drawn over the wall when it is
painted - its shade on the colour, its joints in the normal map, its
roughness: `pastilha` (5 cm ceramic tiles, on the 1960s-70s towers),
`tijolo` (exposed brick in running bond; the brick's colour is its own, not
a measured one) and `concreto` (board-marked concrete with tie holes). A
blind wall takes its building's colour and finish. A new style is
a recipe in `bake_facades.py` (`STYLES`) plus its storey height and colours
in `osm2gltf.py`. Buildings with kit facades and blind walls among them:
Gasômetro 823 and 1527, centro 754 and 1604, mercado 221 and 460, poa 403
and 896; no errors in a round on any of them. The
game gives the `kit_*` materials of storeys and shops the kit's shader
(`_kit_facades` in main.gd, `shaders/kit_wall.gdshader`): the tile's height
map as depth (steep parallax; `set_kit_parallax(0|1|2)` to compare), and a
room behind every pane of glass - see "Rooms behind the windows" below. The
roof line and the blind wall stay standard materials with the height map. Measured
with the simulation paused at full resolution: the parallax costs nothing
visible (145 fps, the cap, in every mode); the new materials add about 250
draw calls - per material, not per building. Balconies, canopies and air conditioners
- which a flat wall cannot show from the side - are meant to stand in front
as real kit pieces, drawn in batches and only near the player.

### Lit windows on photographed facades

A photographed facade is a flat picture: nothing says where its windows
are. `tools/map/lit_windows.py` looks for them in each atlas page of the
map - patches darker than the wall round them, compact (at least half of
their rectangle), window-sized; a long ribbon counts as several panes -
and writes a picture of the same layout with 45% of them lit, in a lamp's
yellow, a kitchen's white or a television's blue, brighter towards a lamp:
`godot/city/<map>.atlas_<n>.lit.jpg` (2048 px, under 100 KB each).
osm2gltf.py writes them with every build; `lit_windows.py <map>` makes
them for a map built before. In a night phase open_world.gd
(`_photo_windows`) sets the picture as the page material's emission. Found:
1,887 windows in Centro, 619 in Gasômetro, 465 in Mercado, 2,287 in the
whole Centro. Panes that mirror the sky, windows behind trees and facades
photographed small stay dark; a dark sign or doorway can light up as a
window.

## Rooms behind the windows

A kit wall is flat; its glass is where the tile's height map says so (the
bake sets every pane 0.18 m behind the wall: one grey level). Behind that
glass the shader shows a room without any geometry or texture (interior
mapping): the tile is a grid of rooms, a bay across and a storey up, and
the eye's ray is followed into the box of its room - 3 m across, a storey
high, 4.5 m deep (a shop 7 m) - to the wall, floor or ceiling it ends on.
The room has its own paint, a cupboard and a picture on the back wall,
boards on the floor; a shop has shelves with goods and a tiled floor.
Curtains hang from both sides, drawn as far as each room's number says;
some are shut. By day the pane is dark glass with the room dim behind it.
In a night phase, or as the sun goes down (`city_night`, a global shader
value main.gd and open_world.gd set together with the far windows) more than half of the rooms and the
shop windows have their lamp on: the room is lit from its ceiling lamp and
a drawn curtain glows. Which rooms are lit differs from wall to wall (a
number from the wall's plane) and is the same on every machine. Seen in
the Centro by day and with the sun under the horizon: no errors, 92 to 100
frames a second at the spot looked at (not compared with the build before). Photographed facades have no rooms: the
game does not know where their windows are.

### Roofs from an aerial image

`tools/map/roofs.py <map>` reads what every building's roof is from an
aerial image and writes `<osm file>_roofs.json` beside the map's OSM file:
`{"way/123": ["tile" | "flat" | "metal", "rrggbb"]}`. With `--download
--cog <url>` it first fetches the part of a cloud-optimised GeoTIFF over
the maps built from that OSM file (one request to a TiTiler server) into
`maps/<map>/aerial/`, which is git-ignored: the image is data, not a
texture. For each footprint, a little in from its rim, the pixels that are
not in shadow are sorted - fired clay (red to orange), bright and
colourless (sheet metal, a white membrane), the rest (a slab, fibre
cement) - and the roof is tiles from 38 % clay, metal from 45 % bright,
else flat; the colour is the median of that kind's pixels. A satellite
looks from the side, so a tower's roof lies metres from its footprint: the
tool finds the lean (metres of shift per metre of height) under which the
tall buildings' footprints hold the most even colour, and reads every roof
where it is (Porto Alegre's scene: 0.4 m west and 0.2 m north per metre).

`osm2gltf.py` roofs a building by that file (`ROOF_SHADES`: the kind picks
tiles or concrete, the colour the nearest of three, four or two shades - a
shade is a texture set, so there are few); without the file, or for a
building not in it, tiles on a building up to 6 m and a slab on the rest,
as before. Porto Alegre's image is a Maxar scene of 2 February 2024
(30 cm, CC BY-NC 4.0, [LICENSING.md](LICENSING.md)): 1,041 roofs round the
Gasômetro (106 tiles, 573 flat, 362 metal) and 1,712 in the Centro's data
(162, 831, 721). Not read yet: the ridge's direction (roofs are still
flat), and the far view's roofs.

### Places: what a building is

`godot/assets/place_kinds.json` says which OSM tags make a *place* - fuel
station, pharmacy, hospital, market, restaurant, repair shop - with its
label, the tablet's map pictogram, an item at its door (a role or item id),
a facade sign, and a hand-made model. At import `osm2gltf.py` writes
`<map>.places.json` ([{id, kind, name, at, door, yaw, building}]); a place
whose rule has a model gets it: a fuel station's forecourt (or its small
unnamed shop / canopy building) becomes the Charrua station, facing the
street. In the game the tablet's GPS shows the places, their items wait at
the doors (pharmacy: medicine, market: the small heal, restaurant: the big
one), pharmacies and hospitals get a green cross, and the map editor's
building panel says what the building is. New kinds: add a rule, rebuild.

### The import window (Studio)

Import in the Studio first opens a window with what the new city uses: its
collection (Rio Grande do Sul's for a town there), the item for each role,
an opening film (copied as `video/cities/<city>/intro.ogv`), which kinds of
places get their models and items, and facade photos (Mapillary) on or off.
The defaults are chosen. They go to `tools/map/new_city.py --setup <json>`, which
keeps them in the city's user edits (`_collection`, `_roles`,
`_place_kinds_off`) before the maps are built; the game and the map editor
read them there.

### Shops you can walk into, and captions

A small one-storey pharmacy, market or lancheria (25-260 m², up to 7.5 m;
`interior` in its place kind) becomes a *shell* (`<map>.shells.json`): the
game builds painted walls, a shop window with an open door on the street
side, a sign with the place's name, a light, and the furniture of the
interior set that fits inside.

Names on facades are captions: a model may carry empty nodes named
`caption_*` (where its sign is, facing out); the game writes the place's
name there (`caption` of the landmark: OSM's name, else the kind's
`caption` - FARMÁCIA, POSTO...). So a generic pharmacy or fuel station model
shows the real shop's name instead of a brand.

### Generic storefronts

`godot/assets/common/storefronts/` holds walk-in shops without brands
(pharmacy, market, bakery, bank; fronts of 6, 9 and 12 m, 12 m deep) and a
generic fuel station, all sharing one texture atlas. A place kind's
`storefront` rule puts the widest one that fits into a small shop building
(30-450 m², up to 9 m): on the side facing the street, the rest of the
footprint staying a building. The model's `caption_*` markers get the shop's
OSM name, `sign_cross` the green cross. Street-level modules (4-8 m) for
the ground floor of taller buildings go in front of the facade of a bigger
shop building (its front 0.25 m outside the wall; the building stays). A
storefront collides as one shape of its walls and floor plus a box per
large piece of furniture (a module: one box) - per-mesh collisions of 60
shops cost 20 ms of physics a frame. Beyond 70 m the LOD1 version shows;
a shell or a mech's cannon bursting by one swaps in its damaged version.

In the street a storefront is only its light outside (LOD1, one box). **E at
its door takes you inside**: the full model is built in a *pocket* 150 m
under the city (glass made opaque, a light, a floor) and you stand behind
its door; walking out through the door brings you back to the street. So
modules on a big building's ground floor are shops you enter too. A repair
shop (`shop=electronics|mobile_phone|computer|repair`) is a storefront like
the others (the bank's, with a counter): you trade parts at its counter
inside; a stall counter stands on the sidewalk only where OSM has the shop
without a building.

### The Studio and generated cities

The Studio opens on an empty screen with its menu: *File > Open city* (then
its phases: edit, rebuild, open the folder), *Import a city from
OpenStreetMap...* and *Generate a city...*, each followed by the import
window. A generated city is made-up OSM data from `tools/map/gen_city.py`
(a street grid with named streets and two avenues, a square, a park, lots
with buildings taller towards the centre, shops with names on some ground
floors, a fuel station), built by `tools/map/new_city.py --osm-file` exactly like
an imported town (flat ground, no photos).

## Raised streets and local road clearance

A city grid may have a sibling `<grid-stem>_roads.json`. Its `bridges`
entries identify OSM ways and set `span_m`, `deck_rise_m` (deck top above
local lower-street ground), `width_m`, `sidewalk_m`, `approach_m` and
`stairs_m`. These are build constraints in metres, not changes to the
city-wide height samples. `road_structures.py` keeps the bridge out of the
ground-street smoothing, generates a separate deck and underpass, fills
its approaches continuously and supplies pedestrian stairs and barriers.
The lower carriageway keeps its original ground height. The initial
registered crossing is the Otavio Rocha viaduct on Rua Duque de Caxias.

The road graph samples height every 2 m. Its `nodes`, like edge `pts`, are
`[x, z, height]`; readers still accept older `[x, z]` nodes. Nodes at the
same plan position but different heights stay separate, including when
world tiles join. The test driver's route admission and projection also
consider the road's elevation while reporting horizontal lane deviation.
Road and pavement surfaces use a 2 m tessellation; other ground keeps its
6 m budget. A steep natural street is not automatically flattened merely
because the street audit marks its grade above 14 percent.

Street-furniture `faces.footprint` is `[min_x, min_z, max_x, max_z]` in model
metres. The map builder tests the whole oriented footprint against paving
and the carriageway, searches nearby for a safe position and leaves a
generated piece out if none fits. OSM anchors retain this clearance rule.
Random construction barriers belong beside traffic, not across its lanes.
Authored user props remain intentional and are not relocated by this rule.

```bash
tools/.venv/bin/python tools/bench/test_road_levels.py
godot --headless --path godot ../tools/bench/test_road_path.tscn
```

A rebuild refreshes texture compression settings in place, including with
`--force`: existing texture UIDs, cache paths and dependencies must survive.
Finish the rebuild before running the Godot import.

Generated map scenes with a sibling road graph, and their `_collision` scenes,
are imported with `meshes/force_disable_compression=true`. Independent vertex
quantization otherwise shifts adjacent materials by different amounts, opening
physical cracks despite matching coordinates in the source GLB. This preserves
source positions and triangle budgets; PBR textures stay GPU-compressed. The
navigation stamp includes the surface-precision version, so old compressed-
geometry bakes are rebuilt once, including in packaged games. Run
`texture_imports.py` and then Godot import on existing checkouts to apply it.

Regression checks:

```bash
godot --headless --path godot ../tools/bench/test_road_audit.tscn
godot --headless --path godot ../tools/bench/test_map_surface.tscn
```

The second check casts 6,561 physics rays across the actual imported Maua
asphalt seam. It requires the generated Mercado scene and its textures imported.
