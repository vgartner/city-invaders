# Architecture

City Invaders is a Godot 4.7 project in `godot/`. Everything in the world is
built at run time from files the map pipeline generates (`godot/city/<map>.*`,
see [MAP_PIPELINE.md](MAP_PIPELINE.md)) plus the models in `godot/assets/`.
There are no hand-made scenes: `main.tscn` only holds `main.gd`.

## Scripts (`godot/scripts/`)

| Script | What it does |
|---|---|
| `main.gd` | Menu, loading, phases, networking (ENet host/join), the round (start, goals, score, exit), spawners (pedestrians, traffic, robots, pickups, dropships), status broadcast to the HUDs, design mode, how a landmark is built, cinema screens, pause and settings menus. The city itself is `open_world.gd`'s |
| `player.gd` | First-person player: movement, mouse look, weapons and view models, health / pala armour, pickups, vehicles (enter, drive, chase camera), score display |
| `tablet.gd` | Field tablet apps and video UI; video titles refresh on list entry, with retained pictograms for draw callbacks |
| `hud.gd` | The Doom-style status bar (health, weapon, ammo, robots, civilians, threat, score), objective banner, prompts |
| `civilian.gd` | Pedestrians, skaters, street dogs, vendors and Brigada Militar officers: wander / flee AI, police combat, death. Calm people walk by the pedestrians' navigation map (pavements, zebras, corners - [OPEN_WORLD.md](OPEN_WORLD.md)), the rest by the world's |
| `enemy.gd` | URB-07 trooper and URB-H9 mech: patrol, hunt civilians, chase players in flank slots, vandalise props, shoot; break apart when destroyed (`wreck.gd`) |
| `drone.gd` | URB-D3 flying drone: patrols above the street, circles and shoots players, calls idle robots |
| `dropship.gd` | Brings reinforcements: flies in, hovers, lowers robots on a beam |
| `director.gd` | AI director (Left 4 Dead style): intensity per player, BUILD_UP / PEAK / RELAX phases, waves, breather drops |
| `bus_routes.gd` | Graph-owned, bounded reverse-distance cache shared by buses; reverse adjacency preserves existing route choices; invalidated by tile road changes |
| `car.gd` | Traffic: cars, buses, the Charrua tanker, motorcycle couriers, cyclists, horsemen, and the parked armoured harvester. Follows the road graph; drivers bail out when shot; player-driven arcade handling |
| `engine_sound.gd` | `EngineSound`: a vehicle's engine from loops by engine speed, throttle open and shut (see Vehicle sound below) |
| `vegetation_trees.gd`, `grass_detail.gd` | Shared branched tree templates and camera-local, budgeted MultiMesh grass on actual lawn surfaces; active city/tile ownership |
| `props.gd` | Street furniture from `<map>.props.json`: trees (with shot-able crowns), lamps, signals, bins, stalls, the tram, parked cars, street name signs; destructible props |
| `pickup.gd` | Pickups: churrasco, chimarrão, remédio, Fruki, pala, ammo, weapons |
| `pigeon.gd` | Local (per peer) pigeon flocks that scatter at gunshots |
| `wreck.gd` | Splits a robot's skinned mesh into per-bone plates once, throws visible, nonsingular pieces as rigid bodies on death |
| `step.gd` | Step-up over kerbs for character bodies |
| `studio.gd` | Studio (title screen): cities and phases, import a city, rebuild a phase, open a phase for editing |
| `editor_tools.gd` | Design-mode tools panel for the current phase: place models (saved as `_props`) |
| `map_editor.gd` | In-game map editor panel (design mode): building identity from `<map>.buildings.json`, height ghost, save to `user/`, JOSM remote control, rebuild |
| `editor_tools.gd` | Design mode palette (left): groups, thumbnails, search; placing models, sets and item spots; saving, removing and editing placed models in `user/` |
| `inspector.gd` | Design mode Object Inspector (right): map properties (roles, bus line) or the selected object(s), editable for hand-placed models |
| `editor_menu.gd` | Design mode menu bar: open phase, rebuild, undo, remove, view, help |
| `thumbs.gd` | Offscreen thumbnail renderer for the palette (cached in `user://thumbs/`) |
| `edits.gd` | Where a map's user edits live (repository `maps/<map>/user/` or `user://maps/<map>/`) and whether the map pipeline is there |
| `photos.gd` | Photos on walls shown at once: fit to a building side, moved and sized from the inspector, kept in `_photos` |
| `tune.gd` | Autoload `Tune`: gameplay tuning values (vehicle tilt limits, horn interval, pigeon spook radius, police range, robot sight, poncho absorption, Fruki effect) read live - the DevAgent `tune` changes them in a running game |
| `settings.gd` | Autoload: key bindings, mute, friendly fire, steering sensitivity, player name (`user://settings.cfg`) |
| `packs.gd` | Autoload `Packs` (first): in a released game, loads each map package `maps/<id>.pck` (from next to the executable and `user://map_packs/`), refusing any with game code ([BUILDING.md](BUILDING.md)) |
| `open_world.gd` | The city: every map is a tile, streamed in and out round the players (meshes, collision, street furniture, landmarks, a navigation mesh linked across the edge, streets joined to the road graph, who and what the tile brings); a world's tiles, or a map of its own as a world of one ([OPEN_WORLD.md](OPEN_WORLD.md)) |
| `map_store.gd` | The title screen's Maps screen: reads the release's `catalog.json`, downloads a map into `user://map_packs/`, checks its SHA-256 and loads it ([BUILDING.md](BUILDING.md)) |
| `controls_menu.gd` | Key rebinding UI |
| `sfx.gd` | Autoload: sound cues |
| `autoplay_metrics.gd` | Per-run observed player/vehicle travel and activity coverage; separates bot relocations and external discontinuities |
| `autoplay.gd` | DevAgent-driven player bot: normal inputs, semi-auto trigger edges, confirmed shot/reload/vehicle tracking, blocked-shop/capsule-safe recovery, stale-vehicle and stalled-combat recovery; lane projection and filtered steering feedback |
| `road_path.gd` | Horizontal road projection, arc-length pursuit targets, curve speed limits and normal-key steering feedback for autoplay |
| `dev_agent.gd` | Autoload: JSON-RPC test interface and opt-in frame/pipeline/scene diagnostics (see [DEVAGENT.md](DEVAGENT.md)) |
| `batcher.gd` | Draw-call batching: copies of a mesh become one MultiMesh per 64 m cell (see [PERFORMANCE.md](PERFORMANCE.md)) |
| `gps.gd` | The corner map while driving (round, heading up) and the tablet's GPS app (a rectangle): streets from the road graph, places, robots, the route. On the round one every street and the route are cut at the rim and a pictogram is drawn only where it fits inside; what must always show (a Coletor with a captive, antennas, containers, the exit) is pinned to the rim |
| `mesh_lock.gd` | `MeshLock`: one thread at a time reads a mesh's triangles (`create_trimesh_shape`, `create_trimesh_collision`, `get_faces`). A Mesh caches them and is shared by every copy of a model, so two threads on the same one crash the engine. Worker threads `lock()`/`unlock()`; the main thread `take()`/`give()`, which keeps serving the rendering server while it waits (the worker holding the lock waits for that) |
| `texture_sharing.gd` | Loading-time sharing of byte-identical imported texture payloads in retained scenes and live meshes; the files hashed on worker threads and remembered in `user://texture_hashes.json`; weak caches, no pixel or import changes |
| `model_library.gd` | Lists the `.glb` models of a folder |

## The city is tiles, the round is main's

`main.gd` builds no city. Every map is a tile of the open world
(`open_world.gd`, [OPEN_WORLD.md](OPEN_WORLD.md)): a world's tile with the
others round it, or a map of its own as a world of one. The open world
reads, builds, furnishes, populates and frees the tiles; `main` keeps the
round (`_load_city`: start, bounds, goals, score, exit; an empty road graph
the tiles join their streets to). Code that asks about "the map" asks
about areas: `in_world`, `world_areas`, `area_of`, `area_node`, `props_at`,
`all_props`, `all_places`, `trade_counters`, `reach_from`.

## Networking

Server-authoritative ENet (port 24680). The host simulates robots, pedestrians,
traffic, pickups and scoring; `MultiplayerSpawner`s replicate them and
`MultiplayerSynchronizer`s their position, rotation and health. Each player is
the authority of their own body: they move locally and send shots
(`server_shoot`) and vehicle controls (`drive_input`) to the server. Visual
effects (shots, explosions, robot wrecks, leaves) run on every peer.

Two rules for nodes owned by a player's peer (`player.gd`): a node made in
code after the authority is set belongs to the server unless it is given
the player's authority too, and it needs a fixed name (the synchroniser is
`Sync`) - an automatic name differs between peers and its packets go
nowhere. The server's calls on a player (`set_score`, `entered_vehicle`,
`left_vehicle`, `burned`, `got_drone`) are `any_peer` and check that they
come from the server (`_from_server()`): an `authority` RPC on a node the
client owns refuses the server. The player spawn carries the server's start
(`"at"`), which a client never works out itself.

Nodes every peer makes itself on a server's RPC (the people containers,
`new_container`) take no `MultiplayerSynchronizer`: a peer still loading the
map when the node came never confirms the synchroniser's path, and Godot then
sends that peer nothing more of it. The server sends a container's position
by RPC (which falls back to the full path) to the peers that have the map
(`main.container_peers`). A player who joins asks for what is already there
(`want_containers`, `want_antennas`): the containers with who is inside, and
the relay antennas the server placed, those brought down or spotted as they
are, and the street furniture brought down this round (`want_props_down`).
The server sends a container's moves to a player only after that player
has confirmed its containers (`have_containers`): an unreliable move can
overtake the reliable list.

Day and night: `main._clock_tick` (every frame, paused or not) works out
`day_hour` - a phase's `START_HOUR` when `enter_map` began plus the wall
clock since, `DAY_MINUTES` a day; or the hour the menu's `time_mode` holds
(`HELD_HOUR`, sent by the host with `host_map` together with its hour now);
or `set_hour` - and from it the sun's direction (`sun_dir_at`: east, over
the north at `NOON_HEIGHT`, west) and `sun_height`. The sun's light turns
every frame; `_apply_light` redoes the sky, the ambient light, the haze, the
stars and the clouds' colours twice a second from the `LIGHT` table (rows
by the sun's height: night, twilight, horizon, late afternoon, day; mixed
in between), greyed by the cloud cover. Under -4 degrees the one
directional light becomes the moon and `night` is true; when `night`
changes `_night_switch` turns the players' torches, the street lamps
(`props.gd` `set_lamps`: a lamp's light is made the first time it is lit, a
few a frame) and the vehicles' lamps (`car.gd` `_show_lamps`, which makes
the headlights at a vehicle's first dusk). The windows follow the sun's
height by themselves (`open_world._far_lights`, the `city_night` shader
global). Lamp lights and headlights are in the group `night_lights`.

Traffic lights: `traffic_lights.gd` (`TrafficLights`, static). A signal
prop (`props.gd` `_signal`) binds to the street-graph node within 34 m and
marks it in `road_graph["signals"]` (keyed by the node's place, as node
indices differ between peers); the state of an approach is a function of
the wall clock, the junction's place and the phase (along or across the
junction's axis), so nothing is sent over the network. `car.gd` asks
`TrafficLights.approach` within 45 m of the end of its edge and holds
`at_light`; a car queueing behind one does not count as gridlocked.

Vehicle lamps: `car.gd` `lamps` is a bit field the server sets and the
synchronizer carries (left / right indicator, brake, reverse; both
indicators are the hazard lights); every peer lights the model's `lamp_*`
nodes from it in `_show_lamps` (a lit material per base material and level,
shared). The AI picks its way out of a junction `SIGNAL_M` before it
(`_plan_turn`) so that it can indicate; `alarm()` is the bump.
A model without `lamp_*` nodes gets plain ones (`_plain_lamps`), and at
night glowing head and tail lamps (`_headlights`): wanted at the corners of
its bounding box, each is put where the bodywork really is at that height
and side (`_on_body`, from the model's vertices, read once a model file) -
a rounded bonnet ends short of the box.

Vehicle finish (`car.gd` `_finish`): clearcoat on every material named
`paint` (Godot's glTF import drops `KHR_materials_clearcoat`), a contact
shadow quad, a pivot above each front wheel. Steering angle, roll and pitch
are worked out in `_process` from how the vehicle moved, so they need no
network state.

Vehicle sound (`car.gd` `_process`, also from how the vehicle moved): the
engine's speed climbs through each gear (`GEAR_TOP`, shorter gears for heavy
vehicles) and falls back at the change up. `engine_sound.gd` (`EngineSound`)
plays it: loops of a modelled engine at five speeds, throttle open ("on")
and shut ("off"), made by `tools/assets/gen_engine.py` for a car's four
cylinders, a heavy diesel six and a motorbike's single. The two loops next
to the engine's speed play, each pitched to it and crossfaded at equal
power; the vehicle the player drives also crossfades on against off with
the throttle (`_foot`, from `drive_input`), the traffic plays the on loops
only. A second player,
`_tyres`, loops the synthesised tyre noise (`tools/assets/gen_tyres.py`),
silent at walking pace, louder and higher with speed and on a wet street.
A driven vehicle whose tyres slide - the server decides in `_drive`: the
brake held on at speed, or too much sideways pull - gets the bit
`TYRES_SLIDE` in the synced `lamps`, and every peer plays `tyre_skid.wav`
on it. `_drive` also reads `main.wet`: less acceleration, braking and
steering lock at speed. On a wet street each moving vehicle gets a small
`GPUParticles3D` at its rear wheels (`_spray_tick`, made when first
needed). A collision in `_drive` with a vehicle or anything solid calls
`crashed.rpc(at, force)`: the `crash` cue of `sfx.gd`
(`tools/assets/gen_crash.py`).
Levels: `Tune.engine_*`, `Tune.tyre_*`.

The sun's glare: `main._setup_sun_glare` adds a quad over the whole view
with `shaders/sun_glare.gdshader` (added to the picture before tone mapping,
so the glow blooms): core, glow, veil, a star of rays and three lens
reflections round the sun's place on screen, which the shader works out from
`sun_dir`. `_sun_glare_tick` casts five rays from the camera at the sun's
disc (world, vehicles, roofs) every frame; the part that gets through, times
what the clouds and the rain leave, is the shader's `amount`. The haze
glows towards the sun through the environment's `fog_sun_scatter`.

Clouds and weather: `main._setup_clouds` adds one quad pinned to the far
plane with `shaders/clouds.gdshader` - a drifting sheet of cloud read from a
noise texture along the view's ray, drawn over the sky and behind the city
(the sky itself stays a static `ProceduralSkyMaterial`, so its radiance map
is not redone every frame). `main.set_weather("clear" | "fair" | "cloudy" |
"overcast" or 0..1)` sets `cloud_cover`; from 0.55 up the sun weakens and
the sky and haze go grey, at 1 the clouds are a closed deck. `set_night`
works the colours out for both.

The carriageway: `main._road_surface(city)` (called by `open_world.gd` when
a map tile comes in) puts `shaders/asphalt.gdshader` on the map's
`asphalt*` meshes in place of their plain material, keeping its textures.
The shader breaks the tile's repeat (the same texture read again, turned
and larger) and adds, placed by world position from one noise texture,
lighter and darker stretches, stains and cracks. The global shader uniform
`city_wet` (0 dry .. 1, `main.set_wet`) darkens the tar and fills the low
places with water that mirrors the sky.

Rain (`main._weather_tick`): `main.shower_at(unix time)` says how hard it
rains and how far the clouds have closed - a pure function of the wall
clock (blocks of `SHOWER_BLOCK_S`, one in four with a shower), so, like
the traffic lights, nothing is sent over the network. The tick moves
`rain` towards it, raises `cloud_cover` over the round's weather in steps
(`set_night(night, false)` redoes the light), wets and dries the streets,
keeps one `GPUParticles3D` box of streaks above and ahead of the camera
(off while a ray up from the camera hits a roof) and plays
`amb_rain.wav` (`tools/assets/gen_rain.py`). `set_rain` holds an amount
for tests. The asphalt shader draws the puddles and, from the global
uniform `city_rain`, the rings of drops in them; the other ground
(`main.WET_GROUND`: sidewalks, setts, kerbs, the quay) keeps its
`StandardMaterial3D` and `set_wet` lowers its roughness and darkens it.
Walls stay as they are. A second particle box, `_rain_splash`, puts the
landing drops on the ground under the camera (a ray down finds it). Under
a closed sky the sun's `light_specular` goes to 0: it has nothing to glint
in the puddles.

Traffic wear: `_road_surface` also puts `shaders/road_paint.gdshader` on
the `paint_*` meshes (flaked, uneven paint, alpha-scissored), and
`main._road_wear(city, id)` builds one mesh, `RoadWear`, from the map's
`<id>.roads.json`: ribbons for the two wheel paths of every lane (the
lanes of `car.gd`, `LANE_*`) and oil patches before the junctions. Every
station of a ribbon is laid on the street with a ray (the graph's heights
are a few centimetres off the surface), 500 rays a frame.

The driven vehicle (`car.gd` `_drive`) moves with `move_and_collide` and takes
its height from the ground under its two ends. Its box rides above the
ground (`set_driven`: 0.25 m, more for the big-wheeled ones) and a
collision with the ground itself from below (normal mostly up, a map mesh)
is no wall: the move goes on - a long box otherwise dug its ends into the
ground of a dip and bounced for ever. Against a prop `Props.crush` decides
by mass and speed; `_push_s` counts the time the throttle is held against
one, and past `LEAN_S` the prop gives way without speed (`LEAN_SPEED`,
`LEAN_MASS`).

Street furniture (`props.gd`) makes no network calls of its own: a lamp
shot out or a bin run over is the scene's call (`main.prop_down`, by the
tile's id), so it reaches a peer whether or
not that peer has the area loaded.

## Collision layers

| Layer | Bit | Used by |
|---|---|---|
| World (buildings, ground, props, landmarks) | 1 | everything |
| Robots | 2 | shots, vehicles |
| Players | 4 | pickups |
| Map edge walls | 8 | players, driven vehicles |
| Vehicles | 16 | shots, driven vehicles |
| Pedestrians | 32 | robots' shots, driven vehicles, friendly fire |
| Roofs | 64 | kept out of the street navmesh |
| Tree crowns (areas) | 128 | shots only (leaves) |

The navmesh is baked at load time from the static colliders on layer 1 inside
the map bounds; robots, pedestrians and pickups use it.
After the bake, islands nobody can walk to (the top of a newsstand or a
wall: joined polygons under 150 m2 away from the map's edge) are dropped
(`OpenWorld.drop_islands`), so nobody is born and no goal is picked on one.

## Phases and maps

`MAPS` in `main.gd` lists the maps: `[id, label, next phase, robot goal]`.
Destroying the goal (which grows by one per two civilians lost) opens a green
exit beacon; walking in loads the next map in place, keeping health and
weapons. The last phase ends in victory.

## Landmarks and interiors

A building listed in `maps/<map>/user/buildings_user.json` with a `"model"` is
left out of the generated city and replaced by that model (exported in
`<map>.landmarks.json` with its position and yaw). Models can carry marker
nodes the game reads:

- `lamp_*` – an interior light
- `pickup_<kind>` – a fixed pickup that comes back in the same spot (the
  pharmacy's `remedio`; `pickup_counter` is a can of Fruki on a shop counter).
  It must be reachable on foot from the round's start: a marker inside the
  walls (most shop models' counters) is moved to where that path ends, the
  pavement in front, if that is within 8 m, else left out with a warning. Items
  at OSM shop doors get the same check (no walkable island cut off from the
  streets).
- meshes ending in `_screen` – a cinema screen playing `godot/assets/rio_grande_do_sul/video/cinema.ogv`
- materials ending in `_wall`, `_base`, `_brick` – textured in game with the
  city's PBR scans (triplanar), tinted with the model's colour

`"_props"` in the same file places free-standing models (monuments, the
farroupilha camp) with box colliders.

Native profiler capture tools live in `tools/devagent/profiler_capture.gd` and
`profile_report.py` (see DEVAGENT.md). Map preparation keeps model resources
in a path-keyed `_warm` cache, including the weapon view models, drone, swarm, people-container model and
all existing pickup models (legacy fallbacks and definition-driven drops/gadgets),
so their first disk read is performed behind the loading screen.

Player impact particles share two immutable sphere meshes/materials (dust and
metal). The actual CPUParticles draw modes are rendered briefly behind the
loading screen, alongside view-model preparation, to avoid repeated DRAW
pipeline creation during combat. Mesh tessellation and particle settings are
unchanged. Headless servers skip this rendering warm-up.

DevAgent autoplay exposes read-only `autoplay_status` with unique run IDs.
F5 records low-rate engine memory/render counters and incremental effect-node
populations; `tools/bench/autoplay_bench.py` bundles these with macOS per-process
footprint and disk I/O from `process_metrics.py`. GPU zero timestamps are
unavailable. Server vehicle entry verifies that `take()` accepted ownership
before sending `entered_vehicle`; the test bot separately repairs stale
associations inherited from an old wreck.

People-container loading warm-up instantiates only the cached imported GLB
geometry in the camera view behind the loading screen for two rendered frames.
It does not instantiate the PeopleContainer gameplay script, physics, captives,
network replication or group membership. Headless instances skip it.

The drone PackedScene is retained even after the last live drone disappears.
Otherwise the weak resource cache can evict it and the next reinforcement
synchronously rebuilds it in `_ready` (180-196 ms in native reproduction).
The same unchanged model is now requested during threaded loading and kept
in `_warm`, like the other robot resources.

HUD refresh preserves all health/threat/ammunition colours and the exit pulse,
but only applies font colour/size overrides when the effective value changes.
This avoids repeated theme/layout notifications on identical state. The tablet
keeps a title snapshot and header pictogram outside draw callbacks; video-list
re-entry refreshes title edits from disk.

### Swarm unit collisions

`swarm.gd` gives each unit a swept `CharacterBody3D` sphere. Server movement
collides with world layer 1 and roof layer 64; replicas receive the same
`positions`/`alive_mask` and avoid smoothing through walls. Death disables the
unit collision immediately. The swarm's single `died` signal advances the
director without duplicating per-unit score. Cannon splash uses unit positions.
Autoplay targets live units at their actual centres rather than skipping swarms.

Regression fixture: `godot --headless --path godot ../tools/bench/test_swarm.tscn`.
It exercises real weapon rays, death/score accounting, wall/roof sweeps, cover,
spawn placement and cannon splash.


### Controlled drone shot visuals

`Player.server_shoot` broadcasts `drone_shot_fx` only for the drone weapon, using
its authoritative hitscan endpoint. The RPC accepts the server as remote sender;
`call_local` also draws it for a solo host. The owning client does not predict a
second tracer. `drone_shot.gd` shares one emissive/unshaded cylinder and material,
scales it between a camera-relative muzzle offset and the hit, and removes the
visual after 0.10 s. Short/zero-distance and vertical shots are handled without
invalid orientations. It allocates no lights, colliders or imported resources.
This changes visual feedback only; hit masks, damage and impact particles stay
on the existing paths.

Regression: `tools/bench/test_drone_shot.tscn` drives `_drone_fire` through the
real RPC/damage path, checks hit/wall endpoints, cooldown and cleanup. Run the
same scene in two headless processes with `-- --network --host` and
`-- --network` on isolated port 24693 to verify server/client FX exactly once
and server-only damage. Start the host first.


DevAgent frame recordings qualify render comparisons with window drawability
at both interval endpoints. This avoids reporting process-only frames from an
occluded/minimized window as rendered throughput. Headless is always excluded;
older captures without the field remain unverified. The opt-in stage timer and
F5 preserve all intervals and label invalid captures rather than filtering away
hitches. This instrumentation does not change normal game rendering settings.


### Staged video rehearsals

DevAgent lazily creates `video_stage.gd` only on an explicit stage/take command
or a `--devagent --video-stage=...` startup request. Presets are data in
`godot/data/video_scenes.json`; the standalone `tools/devagent/stage.py` client
protects the owner's default port. Setup is separate from taking footage.
A take runs before player physics, using opt-in `scripted_control/scripted_move`
analog input through the existing movement/collision path. Normal keyboard
movement is unchanged when the flag is false. Quintic ramps and shortest-arc
camera easing are sampled on the game clock; no wall-clock RPC loop drives the
motion. Per-tick take logs and movie frame markers support encoded-video QA.
The original walking fixture remains a regression test; `video_actions.gd` and
`tools/video/presentation.json` extend it into the complete scripted edit.

The Usina video take now continues through two physical pickup approaches.
Stage-owned item positions are remembered after their removal; approach cues
steer ordinary analog input in world space with eased starts and braking.
Collection telemetry observes the pickup signal after its own handler, rather
than calling `give`; `missing_pickups` distinguishes a finished timeline from
a successful interaction rehearsal. The player's Fruki speed multiplier applies
normally: staging never cancels
the booster. The 14 s take uses normal walking pace and gains 40% speed after
the can, with shorter pauses and distance-based braking near each item.


The full presentation adds `video_actions.gd`, a dev-only child of the stage,
created only for a preset with `take.presentation`. It dispatches sorted actions
on physics time, aims gradually and sends the ordinary virtual fire/drive/fly
inputs. Native gameplay handles all damage, grenades, lasso capture, drone rays,
vehicle physics and container release. Container interaction checks normal player
reach; the player begins outside the combine's collision volume. Cinematic shots
use a separate camera with eased position/look-target keys and hide HUD layers
only for that shot. Cleanup releases virtual actions and restores the player
camera/HUD; final offline capture preserves its last visual frame until quit.
`tools/video/presentation.json` is the exact 180 s edit; `render_presentation.py`
and native `media.swift` create independent clips and validate the joined MP4.


Presentation encounters are now setup-time actors, not timed spawns. The stage
holds their physics/group membership during the unrecorded settle, restores both
at take start, and logs their count. Combat shots include walking approaches and
separate locations; the action dispatcher cannot create enemies mid-take. Native
assembly uses a 60 fps video composition with in-shot 0.3 s opacity ramps and audio
ramps, preserving total duration. Ordinary game spawn rules remain unchanged.

Presentation-only `loot`, `grenade_aim` and extended `fly` cues steer ordinary
player inputs to collect natural drops, aim real grenade arcs, and climb clear
of the Usina before crossing it. The action director observes normal outcomes;
it never grants circuit pickups or applies combat damage itself. Per-tick logs
include drone paths and far-side target health. The offline renderer requires
these interaction outcomes before accepting the revised encounter clips and
allows an alternate isolated port when the default test game is occupied.
