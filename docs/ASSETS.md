# Models and assets

All models are glTF binaries (`.glb`) in `godot/assets/<group>/`. A folder is
picked up automatically: drop a model that follows the conventions below into
it and it appears in the game.

## Collections

`godot/assets/collections.json` groups the asset folders into collections:
**Common** (generic, reusable by any city: Transport, People, Animals,
Furniture, Pickups, Weapons, Enemies) and regional ones such as **Rio Grande
do Sul** (Porto Alegre landmarks, gaúcho culture, local people and brands,
horses, Charrua and Fruki trucks, the tram, stalls, regional pickups, films).
The map editor's object picker is grouped by collection / category. A new
region gets its own collection; generic models go to Common.

Each collection is a folder:

```
godot/assets/
  common/              cars, buses, motoboys, cyclists, skaters, dogs, pigeons,
                       props (street furniture, bus shelter), enemies, weapons,
                       pickups/{ammo,medkit}, people (ped_01..15)
  rio_grande_do_sul/   landmarks, gaucho, horses, birds (quero-quero), trucks,
                       lorries, tram, war (harvester), stalls, vendors, police,
                       pickups/{churrasco,chimarrao,pala,fruki,laco},
                       weapons/laco, people (ped_16..20), video/cities/<map>
  audio/ ui/ materials/ kenney/   shared engine resources, outside collections
```

A new city reuses `common/` and adds its own folder (for example
`assets/santa_catarina/`) plus an entry in `collections.json`. Folder names
used below (`people/`, `cars/`...) are relative to their collection.

## Conventions

- Metres, +Y up, **front towards -Z**, origin on the ground at the centre
- Textures embedded, PBR (base colour, normal, metallic/roughness, emission)
- No lights, cameras or ground planes in the file
- Local brands are fine (see "Brands and trademarks" in LICENSING.md):
  credit the logo's source; no real police / military insignia
- Keep triangle counts reasonable: ~15-30k for characters and vehicles,
  more only for set pieces seen up close

**Textures are imported compressed for the GPU** (docs/PERFORMANCE.md):
after adding or changing a model, run
`godot --headless --path godot -s ../tools/build/texture_usage.gd` (it
lists the textures the models draw with and how, in
`tools/build/texture_imports.json`), then
`python3 tools/map/texture_imports.py` and the import again. An image that
must stay exact - one the interface shows, a height map - is simply not in
that list.

### People (`people/`, `vendors/`, `police/`, riders)

The pedestrians share one rig: the 52 `mixamorig:` bones of the MakeHuman
pedestrian pack (same names, hierarchy and rest translations). Clips are
in place (no root motion), looping ones marked so:

| Folder | Clips |
|---|---|
| `people/` | `idle`, `walk`, `sprint`, `die` |
| `vendors/` | `idle_selling`, `flee`, `die` |
| `police/` | `idle_alert`, `walk`, `run`, `aim`, `fire`, `reload`, `hit`, `die` |
| `skaters/` | `ride`, `push`, ... |
| `dogs/` | own rig: `idle`, `walk`, `run`, `die` |

**Everyone moves the same way.** At runtime every person on the shared rig
(pedestrians, police, vendors, the footballers at the pitches) takes `idle`, `walk` and `sprint` from one
model per sex (`PEOPLE_GAIT` in `scripts/civilian.gd`: `ped_10_student_man_20s`,
`ped_01_student_woman_20s`), retargeted to its skeleton. A model only adds
what its role needs: the police their `idle_alert`, `aim`, `fire`, `reload`
and `hit` (on the shared walk and sprint their arms keep the rifle-ready
pose of `idle_alert`), the vendors `idle_selling`, and each model its own
`die`. A new character therefore needs no walk or run of its own; a
better gait goes into the donor models and every person gets it.

The generated pedestrians needed fixes, done in place with these tools. **Run
them on every new character pack** (otherwise they slide and walk
splayed), in this order: `unshare_anim.py` (exporters share key arrays
between tracks; the in-place fixes need each track's own), `gait.py`,
`fix_stance.py [--clips=...]`, `fix_arms.py`, `arm_swing.py`. Check with
`fix_arms.py --measure`.

- `tools/assets/gait.py` – measures the ground speed of `walk` / `sprint` (stride)
- `tools/assets/fix_stance.py [--clips=...]` – brings splayed legs to the hip width
- `tools/assets/fix_arms.py` – arms closer to the body
- `tools/assets/arm_swing.py` – stronger arm swing in `sprint`
- `tools/assets/fix_cyclist_crank.py` – cyclists pedalling backwards
- `tools/assets/fix_car_lamps.py [--write]` – the traffic fleet (`assets/common/cars/car_*.glb`): seats tail lamps and headlamps, with their housings, on the body where they were modelled hanging past a rounded corner or the boot lid; a fixed file is marked and skipped
- `tools/assets/split_car_lamps.py [--write]` – the traffic fleet, after `fix_car_lamps.py`: takes `lights_front` / `lights_rear` apart into `lamp_brake`, `lamp_reverse`, `lamp_head`, `lamp_ind_l`, `lamp_ind_r` (told by their colour in the car's atlas), the nodes `car.gd` lights one by one. After changing a `.glb` that Godot failed to import once, delete its `.import` file: an import marked `valid=false` is not tried again
- `tools/assets/team_shirts.py <ped.glb> gremio|inter <out.glb>` – a fan in club colours

### Vehicles (`cars/`, `buses/`, `trucks/`, `motoboys/`, `cyclists/`, `horses/`)

Wheels are their own nodes `wheel_*` pivoting on the axle (roll about local
X); `lights_front` / `lights_rear` carry emissive materials. Riders of bikes
and motorbikes are a mesh named `rider_mesh` (hidden when they bail out). The
traffic share of each kind is in `KINDS` in `car.gd`.

### Placed models and landmarks

A mesh whose material name contains `flag` is a flag cloth: it waves in the
game (`godot/shaders/flag_wave.gdshader`), from the pole at its smallest
local X out along +X, more towards the free end. Meshes named
`*_ground_pad` are laid on the terrain, `*_island` and names ending in
`glass` get no collision, `lamp_*` and `pickup_<kind>` empties become lights
and pickups.

A landmark in parts - far, near and inside versions, doors on hinges - is
described by a `site.json` (docs/MAP_PIPELINE.md, "Landmarks in parts"):
`rio_grande_do_sul/landmarks/centro_historico/` (CC0, see its LICENSE.txt
and REFERENCES.txt).

### Robots (`enemies/`)

The URB-07 rig (also used by the mech at 2x). The robot mesh is segmented:
every plate follows one bone, which is how `wreck.gd` breaks it apart.
Clips: `idle`, `walk`, `run`, `shoot`, `hit`, `death` (mech: `fire_left`,
`fire_right`, `die`, ...).

### Weapons (`weapons/`)

A first-person model is the arms and the gun in one skinned mesh with bones
`Weapon`, `Magazine`, `SpareMagazine`, `Bolt` and the arm bones, and clips
`idle`, `fire`, `reload`, `draw`. The camera is at the origin. A world pickup
version (`<gun>_pickup.glb`) is the gun alone.

## Blender scripts (`tools/blender/`)

Everything there is procedural and reproducible:

```bash
/Applications/Blender.app/Contents/MacOS/Blender -b --factory-startup --python tools/blender/<script>.py -- <out> [what]
```

| Script | Builds |
|---|---|
| `pickups_gaucho.py` | costela on the espeto, chimarrão, pala on its stand, Fruki can (label from `tools/blender/ref/`) |
| `weapons_fp.py` | .38 revolver and double-barrel shotgun into the original arm rigs (`tools/blender/arms/`) |
| `weapons_fp2.py` | polymer 9 mm pistol and AR carbine, with magazine and bolt on their bones |
| `landmarks.py` | Mercado Público, Paço Municipal, Ed. Missões with Farmácias São João, Sulacap, Cine Imperial (a classical facade generator: windows, mouldings, pilasters, cornices, balustrades, pediments, mansards, galleries) |
| `gasometro.py` | Usina do Gasômetro and its chimney |
| `landmarks.py kiosk` | the newspaper kiosk (`stalls/prop_newspaper_kiosk.glb`): open counter, side door, covers inside; collides with its real walls, the vendor stands inside |
| `landmarks.py posto` | the first, simple Charrua station (superseded) |
| `brand_truck.py` + `tools/assets/truck_livery.py` | the trucks in use: an unbranded modular truck family (6x2 chassis-cab + tank or 6 m box, 4x2 tractor + 13.5 m semi-trailer) with 16 `livery_*` surfaces; `truck_livery.py <manifest> charrua|fruki` draws a livery, `brand_truck.py` puts it on an assembled truck. Flat livery UVs run right to left (art is mirrored going in); a new company = a new function in `truck_livery.py` |
| `brand_station.py` + `tools/assets/charrua_livery.py` | the station in use: an unbranded model delivery with 19 `brand_*` livery surfaces; `charrua_livery.py` draws the Charrua images from its branding manifest, `brand_station.py` puts them on and exports `landmarks/posto_charrua.glb`. Another distributor = another livery script |
| `vehicles.py` | the Charrua fuel tanker (`truck`), Fruki box truck and tractor-trailer (`fruki_box`, `fruki_trailer`), the armoured combine harvester (`harvester`, with a `reel` node that spins while driven) |
| `make_video.py` | the cinema trailer; converts any video to Ogg Theora (`convert in.mp4 out.ogv`) |
| `preview.py` | renders a quick look at any `.glb` |
| `bakeutil.py` | shared materials (wood, steel, meat, gourd, plaster, brick) and baking |

Godot plays video only as Ogg Theora: convert with `make_video.py convert in.mp4 out.ogv [width]`.

## Mercado shared materials

`tools/assets/mercado_materials.py` rebuilds the existing 2048 PBR atlas for
`landmarks/mercado_publico/`: mineral plaster variation, wood grain and board
joins, recessed floor grout, terracotta courses and painted-metal roughness.
It uses original procedural textures, not the TPS demo's art or external
Material Maker code. The caption cell is preserved pixel for pixel.

```bash
tools/.venv/bin/python tools/assets/mercado_materials.py \
  godot/assets/rio_grande_do_sul/landmarks/mercado_publico
```

Requires NumPy and Pillow. Use `--output <folder>` for a separate candidate
and `--report <file.json>` for geometry fingerprints and file sizes. An
in-place rebuild is deterministic. The script replaces only embedded PNG
buffer views and their external mirrors; vertices, UVs, indices, material
settings, node names, layout and marker positions stay unchanged. It does
not add triangles, materials or texture slots. PNG files may become larger;
unchanged texture dimensions are not a measured frame-rate improvement.
Keep both a facade and an eye-height interior comparison when revising it.

The first refinement was checked against the original binary payloads (all
non-image buffer views and scene/material definitions unchanged), with
pixel-identical caption art, Khronos validation of all eight GLBs (no
errors or warnings), and facade/interior captures on the Mercado map in
a separate Godot 4.7.2 session. This was a visual/import check, not an FPS
benchmark.

## Music

Tracks (mp3 or ogg) go in `assets/<collection>/music/<station>/`. Every
station folder is a car-radio station (key N while driving): `gaita/`,
`gaita_solo/` (accordion only - what the gaiteiro plays), `violao/` (what a
guitarist will play), `colheitadeira/` (where the harvester's radio starts),
`radio_campeira/`, `rock_gaucho/`; `loading/` plays on the loading screen and
is not a station. File names are plain ASCII; station names and song titles
as shown on the radio are in `scripts/music.gd`.

## Films per city

`godot/assets/rio_grande_do_sul/video/cities/<first map of the city>/` holds a city's films
(Porto Alegre: `cities/gasometro/`). `intro.ogv` is the opening cutscene
(full screen when the city starts at its first phase, skippable); every
`.ogv` there can be chosen for a cinema in the map editor (saved as `"film"`
on the building in `user/buildings_user.json`). 1280x720 is plenty.

## Credits

Every third-party asset and its licence is listed in
[`godot/assets/CREDITS.md`](../godot/assets/CREDITS.md). Add yours there when
you contribute a model.

## Fruki pickup can (21 October 2026)

`pickups/fruki/fruki.glb` is a single-mesh, single-material 350 ml can
(0.066 m diameter, 0.122 m height, 3,256 triangles). Its original path,
ground-centred origin and entity scale of 3.0 are unchanged. The closed
scored lid, rolled seams, domed underside, rivet and offset-hole pull-tab
are geometry. No lights, cameras, rig or animations are exported.

The old default cylinder UV used only half the label height. The new body
unwrap uses the complete wrap region, with upright wordmarks centred at
U=0.25 and U=0.75 (180 degrees apart). Base colour, OpenGL normal and
metallic/roughness maps are 2048 square and embedded. The upper atlas half
is printed packaging; the lower half is aluminium. Ink is rougher and less
metallic so reflections do not erase the logo. The two-sided layout is a
game adaptation, not an official packaging print master.

Build through `pickups_gaucho.py ... fruki` as before, or run
`Blender -b --python tools/blender/fruki_can.py -- OUTPUT_DIR
tools/blender/ref/fruki_can_v2 --previews`. The builder saves an editable
packed `.blend`, the GLB and a model report to OUTPUT_DIR. `--previews`
adds front/back/three-quarter/lid renders after saving the clean source.

The committed vector artwork and PNGs are under
`tools/blender/ref/fruki_can_v2/`. Optional label regeneration uses Node
with `sharp`: `node tools/assets/fruki_label.cjs OUTPUT_DIR
tools/blender/ref/fruki_logo_commons.jpg`. Only the existing public-domain
wordmark lettering is reused; retailer photographs were observed, not
incorporated into textures. See the asset credits for brand provenance.

Validation of the rebuild: Khronos Validator reported zero errors and zero
warnings; Godot imported the GLB and rendered both opposite faces through
the real pickup scene in Gasometro. The existing scale remained (3,3,3).
A real physics overlap removed the non-respawning pickup, healed 70 to 95
and activated the existing approximately 12-second adrenaline effect.
No pickup/player logic or entity definition was changed.

## URB-07 part-specific finish

`tools/assets/urb07_finish.py` rebuilds the trooper's 2048 PBR atlas from
`tools/blender/src/urb07_finish/robot_palette_source.glb`. Run it with the
repository Python environment; numpy and Pillow are required. The source is
retained so repeated builds do not accumulate resampling or wear.

This is a surface finish pass: original silhouette, triangle positions,
normals, rigid skin weights, 52-joint skeleton and all six animations are
preserved. UV seam splits increase vertices from 24,516 to 26,642; the budget
stays at 29,692 triangles and one material. Four embedded 2048 maps remain:
base colour, OpenGL tangent normal, metallic/roughness (G/B), and emission.
The atlas uses 1,068 projection charts across 178 rigid components. Original
markings and emission are resampled; panel joints, fasteners, selective vents
and edge wear are original procedural height fields. Paint is less metallic
than exposed steel. No TPS Demo geometry, textures or code are incorporated.

The generator asserts that reindexed triangle corners retain identical
positions, normals, joints and weights; node, skin, animation and material
JSON plus untouched buffer payloads must remain identical. Thus `wreck.gd`
keeps the same bone-group triangle assignments. A higher vertex count has a
small cost; this change is not a measured performance improvement.

Matching before/after previews and a packed editable `.blend` can be made:

```sh
blender --background --factory-startup --disable-autoexec \
  --python tools/blender/urb07_finish_preview.py -- --output <preview-folder>
```

The `.blend` is saved before preview lights and cameras are added. The GLB
contains no lights or cameras. Asset licence remains CC BY-SA 4.0; the build
and preview scripts follow the repository's GPL v3 licence.

Validation of this revision: Khronos reported zero errors and warnings.
Godot 4.7.2 loaded the trooper in Gasometro in a separate test session; all
six clips were played/seeked, damage triggered death and 29 rigid bodies
were created by the plate shatter. Runtime `errors` was empty. The map still
reports its existing navigation-radius rounding and excluded unreachable
Fruki-pickup warnings; those are outside this asset change.

## Branched trees and camera-local grass (vegetation study)

`vegetation_trees.gd` builds eight shared deterministic templates with
hierarchical branches and four original broadleaf twig cards. `props.gd`
keeps trunk colliders, crown hit areas, falling leaves and shudder references;
`batcher.gd` accepts an optional visibility-range beginning so near and far
meshes share the tree ID. Near/far meshes contain 1,694/566 triangles and
switch at 60 m by batch bounds (not individual instance distance). The prior 72-triangle template is retained for comparisons.

`grass_detail.gd` indexes the active map's grass triangles, budgeted across
frames. It follows the current camera with 12 m MultiMesh cells, a 28 m fade
and a 6,000-instance cap per map/tile. Blade geometry has no alpha, shadow or
collision. Ray queries accept only grass as the top world surface; roads,
paths and props are excluded. The local random generators leave the
simulation RNG alone. Cells and jobs are discarded when their tile is freed.
`main.gd` and `open_world.gd` attach grass to active city scenes; the visual
horizon receives the lawn material but no blades. Source transforms are
converted to world metres for sampling and back to the cell's parent frame.

The lawn shader retains the existing Grass004 base/normal textures, matte
response and UVs, with low-frequency world-space colour variation. The sole
added image is the original 1254-square transparent twig atlas (unchanged
from the built-in image tool). Prompt, provenance and licences live in
`assets/common/vegetation/`. No ProtonScatter asset/code is included.

Matching 1280 x 720 before/after captures:

```sh
VEGETATION_OUTPUT=/tmp/vegetation godot --path godot \
  res://../tools/bench/vegetation_preview.tscn
```

These are controlled visual comparisons, not a world FPS benchmark. Grass
`diagnostics` records instances, candidate/rejected placements and generation
step time; `audit_samples()` checks existing anchors against world surfaces.

Crown hit-sphere height/radius are derived from the actual leaf-card vertices,
so taller/narrower templates keep foliage-hit coverage. The preview audit
checks every leaf vertex across all eight templates and exercises the real
Props tree builder and falling-leaf call.
