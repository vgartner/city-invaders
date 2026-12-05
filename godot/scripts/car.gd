extends AnimatableBody3D
## Traffic vehicle: car, bus, motorcycle courier or cyclist. The server
## drives it along the road graph (right-hand lane, one-way streets
## respected), picks a random continuation at every junction and brakes for
## anything in front of it. Clients mirror position/rotation.

const BusRoutes := preload("res://scripts/bus_routes.gd")
const Library := preload("res://scripts/model_library.gd")
const PropsScript := preload("res://scripts/props.gd")
## kind -> folder, share of the traffic, cruise speed (m/s), extra offset to
## the right of the lane, riding clip and the ground speed it was animated at
const KINDS := {
	"car": {"dir": "res://assets/common/cars", "dirs": ["res://assets/rio_grande_do_sul/cars"], "share": 0.41, "speed": 8.5, "kerb": 0.0},
	"bus": {"dir": "res://assets/common/buses", "dirs": ["res://assets/rio_grande_do_sul/buses"], "share": 0.12, "speed": 7.0, "kerb": 0.2},
	# the armoured combine harvester (never in the traffic: parked by main)
	"harvester": {"dir": "res://assets/rio_grande_do_sul/war", "share": 0.0, "speed": 0.0, "kerb": 0.0},
	# delivery lorries (Fruki box truck, Fruki tractor-trailer on long avenues)
	"lorry": {"dir": "res://assets/rio_grande_do_sul/lorries", "dirs": ["res://assets/rio_grande_do_sul/service"], "share": 0.04, "speed": 7.5, "kerb": 0.3},
	# fuel tanker: explodes when shot to pieces
	"truck": {"dir": "res://assets/rio_grande_do_sul/trucks", "share": 0.04, "speed": 7.0, "kerb": 0.3},
	"motoboy": {"dir": "res://assets/common/motoboys", "share": 0.18, "speed": 8.44, "kerb": 0.6,
			"clip": "ride", "stop_clip": "idle_stopped", "clip_speed": 8.44},
	"cyclist": {"dir": "res://assets/common/cyclists", "share": 0.15, "speed": 4.976, "kerb": 1.5,
			"clip": "ride", "stop_clip": "idle_on_bike", "clip_speed": 4.976},
	# a gaúcho on horseback trotting through town; walk / canter by speed
	"horse": {"dir": "res://assets/rio_grande_do_sul/horses", "share": 0.06, "speed": 2.3, "kerb": 1.2,
			"clip": "trot", "stop_clip": "idle", "clip_speed": 2.1},
}
static var MODELS: PackedStringArray = _all_models()
const CRUISE := 8.5            # m/s (~30 km/h downtown)
const LANE_TWO_WAY := 1.7      # offset to the right of the centre line
const LANE_ONE_WAY := 0.9
const LENGTH := 4.4

@export var model_idx := 0
var kind := "car"
var _cruise := CRUISE
var _anim: AnimationPlayer
var graph: Dictionary          # {"nodes": [...], "edges": [...], "out": {node: [[edge, forward], ...]}}
var _path: PackedVector3Array = PackedVector3Array()
var _i := 0
var _speed := 0.0
var _node := -1
var _box: BoxShape3D
var _length := LENGTH
var _wheels: Array = []
var _wheel_radius := 0.3
var _last_pos := Vector3.ZERO
var _blocked_time := 0.0
## someone at the wheel / on the saddle. Shot at, they get out and run; the
## vehicle stays where it stopped (players can take it later)
@export var driver_idx := -1          # car/bus driver's pedestrian model, set by the server
var occupied := true
var _driver: Node3D
var _rider: Node3D                    # cyclists / motoboys: the rider mesh in the model
var _fall_tween: Tween                # the bike falling over when its rider bails
var _rider_parts: Array = []          # horseman: rider mesh, hat and scarf
var _box_centre := Vector3.ZERO
var _cs: CollisionShape3D
var _reel: Node3D                     # harvester: the spinning shredder
var _engine: EngineSound             # engine_sound.gd: loops by engine speed, throttle on and off
var _revs := 0.0                     # the engine's speed now, rpm
var _foot := 0.0                     # the local driver's throttle (drive_input)
var _engine_db := -12.0              # this kind's base level (Tune.engine_* on top)
var _gear := 0                       # the engine note climbs through each gear and drops at the change
var _gear_top := GEAR_TOP            # m/s at which this kind changes up from each gear
const GEAR_TOP: Array[float] = [6.5, 12.0, 18.5, 26.0, 60.0]
var _tyres: AudioStreamPlayer3D      # tyres rolling on the street (tools/assets/gen_tyres.py)
## a player at the controls (peer id; 0 = AI traffic or parked)
var driver_peer := 0
var _input := Vector3.ZERO            # throttle, steer, handbrake from the driver
## kind -> top speed m/s, acceleration m/s2, max steering angle (rad)
const DRIVE := {"car": [24.0, 7.0, 0.55], "bus": [15.0, 3.5, 0.5],
		"motoboy": [22.0, 8.0, 0.6], "cyclist": [9.0, 3.0, 0.6], "horse": [7.5, 4.0, 0.7],     # horse: the canter clip at 2.2x
		"truck": [17.0, 3.0, 0.45], "harvester": [12.0, 3.5, 0.5], "lorry": [18.0, 3.2, 0.48]}


func _ready() -> void:
	# drawn between physics steps, so driving looks smooth at any frame rate
	physics_interpolation_mode = Node.PHYSICS_INTERPOLATION_MODE_ON
	reset_physics_interpolation.call_deferred()
	collision_layer = 16
	collision_mask = 0
	sync_to_physics = false
	_build_visual()
	var sync := MultiplayerSynchronizer.new()
	var cfg := SceneReplicationConfig.new()
	cfg.add_property(NodePath(".:position"))
	cfg.add_property(NodePath(".:rotation"))
	cfg.add_property(NodePath(".:_hp"))          # the driver's HUD shows the vehicle's state
	cfg.add_property(NodePath(".:lamps"))
	sync.replication_config = cfg
	add_child(sync)
	set_physics_process(multiplayer.is_server())


## The lamps a vehicle shows, set by the server and seen by every peer: its
## brake lights (slowing down or held at a stop), an indicator before a turn
## at a junction, both of them - the hazard lights - for a while after it was
## hit, the reversing lights of a driven one. The fleet's cars have a node
## for each lamp (tools/assets/split_car_lamps.py): its material gets an
## emission of its own while it is on. After dark the headlamps are on and
## the brake lights glow as tail lamps.
const TYRE_ROLL := preload("res://assets/audio/tyre_roll.wav")
static var _tyre_loop: AudioStreamWAV
const TYRE_SKID := preload("res://assets/audio/tyre_skid.wav")
static var _skid_loop: AudioStreamWAV
var _skid: AudioStreamPlayer3D       # made the first time this vehicle slides
var _spray: GPUParticles3D           # water thrown up behind it on a wet street; made when first needed
var _slide := 0.0                    # 0..1: the tyres slide (full brake at speed, a bend taken too fast)
const TYRES_SLIDE := 16              # a bit of `lamps`, so that it reaches every peer with them
const LAMP_LEFT := 1
const LAMP_RIGHT := 2
const LAMP_HAZARD := 3
const LAMP_BRAKE := 4
const LAMP_REVERSE := 8
const LAMP_ROLES := ["lamp_brake", "lamp_reverse", "lamp_head", "lamp_ind_l", "lamp_ind_r"]
const BLINK_MS := 760                 # an indicator's on and off
const SIGNAL_M := 32.0                # it comes on this far before the junction
const HAZARD_MS := 12000              # hazard lights after a bump
const STUN_MS := 4500                 # and how long the driver stays put
var lamps := 0
var _lamp_nodes := {}                 # role -> MeshInstance3D
var _lamp_state := -1
var _hazard_until := 0
var _stun_until := 0
var at_light := false                 # held at a red light, or queueing behind one that is
var _planned: Variant = null          # the way out of the next junction, picked ahead: [edge, forward]
var _turn_bits := 0
var _turn_hold := 0.0
static var _lamp_mats := {}           # "<material id>:<level>" -> the lit material


var _beam_box := AABB()               # where the headlights go (size 0: this kind has none)
var _beams: Array = []                # the headlights, tail lamps and beam of the night (_headlights)
var _beams_on := false
func _show_lamps() -> void:
	var night: bool = get_tree().current_scene.get("night") == true and not _wrecked
	if night != _beams_on and _beam_box.size != Vector3.ZERO:
		_beams_on = night
		if night and _beams.is_empty():
			var before := get_child_count()
			_headlights(_beam_box)
			_beams = get_children().slice(before)
		for n in _beams:
			(n as Node3D).visible = night
	if _lamp_nodes.is_empty():
		return
	var state := 0 if _wrecked else (lamps & (LAMP_BRAKE | LAMP_REVERSE))
	if not _wrecked and (Time.get_ticks_msec() % BLINK_MS) < BLINK_MS / 2:
		state |= lamps & LAMP_HAZARD
	if night:
		state |= 16
	if state == _lamp_state:
		return
	_lamp_state = state
	_lamp("lamp_brake", 12.0 if state & LAMP_BRAKE else (1.6 if night else 0.0))
	_lamp("lamp_reverse", 7.0 if state & LAMP_REVERSE else 0.0)
	_lamp("lamp_ind_l", 14.0 if state & LAMP_LEFT else 0.0)
	_lamp("lamp_ind_r", 14.0 if state & LAMP_RIGHT else 0.0)
	_lamp("lamp_head", 8.0 if night else 0.0)


func _lamp(role: String, level: float) -> void:
	var mi: MeshInstance3D = _lamp_nodes.get(role)
	if mi == null:
		return
	if mi.has_meta("glow"):
		mi.visible = level >= 5.0          # (after dark the tail lamps are _headlights' own)
		return
	if level <= 0.0:
		mi.material_override = null
		return
	var base := mi.mesh.surface_get_material(0) as BaseMaterial3D
	if base == null:
		return
	var key := "%d:%.1f" % [base.get_instance_id(), level]
	if not _lamp_mats.has(key):
		var m := base.duplicate() as BaseMaterial3D
		m.emission_enabled = true
		m.emission = Color.WHITE
		m.emission_operator = BaseMaterial3D.EMISSION_OP_MULTIPLY
		m.emission_energy_multiplier = level
		_lamp_mats[key] = m
	mi.material_override = _lamp_mats[key]


## Buses, trucks, lorries and the fallback cars have no lamp nodes in their
## models: they get plain ones - an amber lamp at each corner, two red brake
## lamps at the back - that show only while they are on.
static var _glow_mesh: BoxMesh
static var _glow_mats := {}
func _plain_lamps(box: AABB) -> void:
	if _glow_mesh == null:
		_glow_mesh = BoxMesh.new()
		_glow_mesh.size = Vector3(0.22, 0.14, 0.06)
		for c in [Color(1.0, 0.55, 0.05), Color(1.0, 0.08, 0.04)]:
			var m := StandardMaterial3D.new()
			m.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
			m.albedo_color = c
			m.emission_enabled = true
			m.emission = c
			m.emission_energy_multiplier = 7.0
			_glow_mats[c] = m
	var c0 := box.get_center()
	var y: float = box.position.y + clampf(box.size.y * 0.3, 0.6, 1.1)
	var front := c0.z - box.size.z / 2.0 - 0.03
	var back := c0.z + box.size.z / 2.0 + 0.03
	var half: float = box.size.x / 2.0
	var spots := {
		"lamp_ind_l": [Vector3(c0.x - half + 0.14, y, front), Vector3(c0.x - half + 0.14, y, back)],
		"lamp_ind_r": [Vector3(c0.x + half - 0.14, y, front), Vector3(c0.x + half - 0.14, y, back)],
		"lamp_brake": [Vector3(c0.x - half + 0.42, y, back), Vector3(c0.x + half - 0.42, y, back)],
	}
	# the corners of the box are not the body's: a rounded bonnet or tail ends short of them and the
	# lamp would hang in the air - each one goes back onto the bodywork that is there at its height
	for role in spots:
		for i in (spots[role] as Array).size():
			spots[role][i] = _on_body(spots[role][i], spots[role][i].z < c0.z, 0.03)
	for role in spots:
		if _lamp_nodes.has(role):
			continue
		var group := MeshInstance3D.new()
		group.name = role
		group.set_meta("glow", true)
		group.visible = false
		for at in spots[role]:
			var lamp := MeshInstance3D.new()
			lamp.mesh = _glow_mesh
			lamp.material_override = _glow_mats[Color(1.0, 0.08, 0.04) if role == "lamp_brake" else Color(1.0, 0.55, 0.05)]
			lamp.position = at
			lamp.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
			lamp.visibility_range_end = 200.0
			group.add_child(lamp)
		add_child(group)
		_lamp_nodes[role] = group


## Where a lamp wanted at `want` (a place on the model's bounding box) meets
## the bodywork: the model's foremost (or rearmost) point near that height and
## that side, `out` metres proud of it. `want` itself where the model has nothing.
var _shell := PackedVector3Array()
func _on_body(want: Vector3, to_front: bool, out: float) -> Vector3:
	var found := false
	var z := 0.0
	for v in _shell:
		if absf(v.y - want.y) < 0.14 and absf(v.x - want.x) < 0.16 and (not found or (v.z < z if to_front else v.z > z)):
			z = v.z
			found = true
	return Vector3(want.x, want.y, z + (-out if to_front else out)) if found else want


## The model's vertices in this vehicle's own space, read once a model file.
static var _body_cache := {}
func _body_points(model: Node3D, path: String) -> PackedVector3Array:
	if _body_cache.has(path):
		return _body_cache[path]
	var out := PackedVector3Array()
	for mi in model.find_children("*", "MeshInstance3D", true, false):
		var mesh: Mesh = (mi as MeshInstance3D).mesh
		if mesh == null:
			continue
		var rel: Transform3D = (mi as Node3D).transform
		var up := mi.get_parent()
		while up != null and up != self:
			if up is Node3D:
				rel = (up as Node3D).transform * rel
			up = up.get_parent()
		MeshLock.take()
		var faces := mesh.get_faces()
		MeshLock.give()
		for v in faces:
			out.append(rel * v)
	_body_cache[path] = out
	return out


## Server: hit by another vehicle - hazard lights on, the driver stays put a moment.
func alarm() -> void:
	var now := Time.get_ticks_msec()
	_hazard_until = now + HAZARD_MS
	_stun_until = now + STUN_MS


## Server: the way out of the junction ahead, picked before the car is there,
## and the indicator that goes with it (none where the street only bends).
func _plan_turn() -> void:
	_turn_bits = 0
	var options: Array = graph["out"].get(_node, [])
	if options.is_empty() or _path.size() < 2:
		_planned = []
		return
	var route: Variant = _bus_pick(options)
	_planned = route if route != null else options.pick_random()
	if options.size() < 2:
		return
	var pts: Array = graph["edges"][_planned[0]]["pts"]
	var n := pts.size()
	var a: Array = pts[0] if _planned[1] else pts[n - 1]
	var b: Array = pts[mini(2, n - 1)] if _planned[1] else pts[maxi(n - 3, 0)]
	var out := Vector2(b[0] - a[0], b[1] - a[1]).normalized()
	var k := _path.size()
	var into := Vector2(_path[k - 1].x - _path[k - 2].x, _path[k - 1].z - _path[k - 2].z).normalized()
	var cross := into.x * out.y - into.y * out.x
	if into.dot(out) < 0.8 and absf(cross) > 0.35:
		_turn_bits = LAMP_RIGHT if cross > 0.0 else LAMP_LEFT


## After dark: one beam ahead of the vehicle (no shadow, fading out with
## distance), the two lamps it comes from and two red tail lamps - a
## motorbike has one of each.
static var _beam_mesh: SphereMesh
static var _beam_mat: StandardMaterial3D
static var _tail_mat: StandardMaterial3D
func _headlights(box: AABB) -> void:
	if _beam_mesh == null:
		_beam_mesh = SphereMesh.new()
		_beam_mesh.radius = 0.09
		_beam_mesh.height = 0.18
		_beam_mesh.radial_segments = 8
		_beam_mesh.rings = 4
		_beam_mat = StandardMaterial3D.new()
		_beam_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
		_beam_mat.albedo_color = Color(1.0, 0.97, 0.88)
		_beam_mat.emission_enabled = true
		_beam_mat.emission = Color(1.0, 0.95, 0.82)
		_beam_mat.emission_energy_multiplier = 6.0
	var c := box.get_center()
	var front := c.z - box.size.z / 2.0
	var y: float = box.position.y + minf(box.size.y * 0.42, 0.95)
	var side: float = 0.0 if kind == "motoboy" else box.size.x * 0.36
	for sx in ([] if _lamp_nodes.has("lamp_head") else [0.0] if kind == "motoboy" else [-1.0, 1.0]):
		var lamp := MeshInstance3D.new()
		lamp.mesh = _beam_mesh
		lamp.material_override = _beam_mat
		lamp.position = _on_body(Vector3(c.x + sx * side, y, front), true, 0.02)
		lamp.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
		lamp.visibility_range_end = 250.0
		add_child(lamp)
	# tail lamps: what shows a vehicle seen from behind
	if _tail_mat == null:
		_tail_mat = _beam_mat.duplicate()
		_tail_mat.albedo_color = Color(1.0, 0.12, 0.08)
		_tail_mat.emission = Color(1.0, 0.08, 0.05)
		_tail_mat.emission_energy_multiplier = 3.5
	for sx in ([] if _lamp_nodes.has("lamp_brake") and not (_lamp_nodes["lamp_brake"] as Node).has_meta("glow") else [0.0] if kind == "motoboy" else [-1.0, 1.0]):
		var tail := MeshInstance3D.new()
		tail.mesh = _beam_mesh
		tail.material_override = _tail_mat
		tail.position = _on_body(Vector3(c.x + sx * side, y, c.z + box.size.z / 2.0), false, 0.02)
		tail.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
		tail.visibility_range_end = 250.0
		add_child(tail)
	var beam := SpotLight3D.new()
	beam.position = Vector3(c.x, y, front - 0.1)
	beam.rotation_degrees.x = -4.0
	beam.light_color = Color(1.0, 0.95, 0.84)
	beam.light_energy = 14.0
	beam.spot_range = 45.0
	beam.spot_angle = 38.0
	beam.spot_attenuation = 0.5
	beam.spot_angle_attenuation = 0.7
	beam.light_specular = 0.2
	beam.distance_fade_enabled = true
	beam.distance_fade_begin = 55.0
	beam.distance_fade_length = 15.0
	beam.add_to_group("night_lights")
	add_child(beam)


## A kind's folders: its main one plus the collections' ("dirs").
static func _dirs(k: String) -> Array:
	return [KINDS[k]["dir"]] + KINDS[k].get("dirs", [])


static func _all_models() -> PackedStringArray:
	var out := PackedStringArray()
	for k in KINDS:
		out.append_array(Library.models(KINDS[k]["dir"], "res://assets/kenney/cars" if k == "car" else ""))
		for d in KINDS[k].get("dirs", []):
			out.append_array(Library._list(d))
	return out


static func kind_of(path: String) -> String:
	for k in KINDS:
		for d in _dirs(k):
			if path.begins_with(d + "/"):
				return k
	return "car"


## A model index for a new vehicle: the kind by its share, then any model of it.
static func pick() -> int:
	var r := randf()
	for k in KINDS:
		r -= KINDS[k]["share"]
		var of_kind := []
		for i in MODELS.size():
			if kind_of(MODELS[i]) == k:
				of_kind.append(i)
		if r <= 0.0 and not of_kind.is_empty():
			return of_kind.pick_random()
	return randi() % MODELS.size()


func _build_visual() -> void:
	var path: String = MODELS[model_idx % MODELS.size()]
	kind = kind_of(path)
	_cruise = KINDS[kind]["speed"]
	var model: Node3D = (load(path) as PackedScene).instantiate()
	add_child(model)
	for role in LAMP_ROLES:
		var lamp := model.find_child(role, true, false) as MeshInstance3D
		if lamp != null:
			_lamp_nodes[role] = lamp
	for mi in model.find_children("*", "MeshInstance3D", true, false):
		(mi as MeshInstance3D).visibility_range_end = 160.0      # far traffic isn't drawn
		(mi as MeshInstance3D).visibility_range_end_margin = 10.0
	var kenney := path.begins_with("res://assets/kenney/")
	if kenney:
		# fallback set: toy-scale, facing +Z
		var raw := _bounds(model)
		var long: float = max(raw.size.x, raw.size.z)
		if long > 0.01:
			model.scale = Vector3.ONE * (LENGTH / long)
		if raw.size.x > raw.size.z:
			model.rotation.y = PI / 2
		model.rotation.y += PI
	# generated fleet: real size, front -Z, ground at y=0 - used as authored
	var box := _bounds(model)
	var cs := CollisionShape3D.new()
	_cs = cs
	_box = BoxShape3D.new()
	_box.size = Vector3(box.size.x, box.size.y, box.size.z) if not kenney \
			else Vector3(min(box.size.x, box.size.z), box.size.y, max(box.size.x, box.size.z))
	cs.shape = _box
	cs.position = box.get_center()
	add_child(cs)
	_length = _box.size.z
	_box_centre = box.get_center()
	if kind in ["car", "bus", "truck", "motoboy", "lorry"]:
		_shell = _body_points(model, path)
	if kind in ["car", "bus", "truck", "lorry"]:
		_plain_lamps(box)                  # (the fleet's cars have their own: nothing is added)
	if kind in ["car", "bus", "truck", "motoboy", "lorry"]:
		_beam_box = box                    # (the headlights are made at the first dusk: _show_lamps)
		_show_lamps.call_deferred()
	if kind in ["car", "bus", "truck", "motoboy", "harvester", "lorry"]:
		# the engine: a modelled one, its loops crossfaded by its speed (engine_sound.gd);
		# a diesel six for the heavy ones, a single for the motorbike; only heard close by
		_engine = EngineSound.new()
		_engine.engine = "heavy" if kind in ["bus", "truck", "lorry", "harvester"] else ("moto" if kind == "motoboy" else "car")
		_engine.tone = {"harvester": 0.85, "truck": 0.93, "lorry": 0.97}.get(kind, 1.0) * (0.95 + 0.1 * fposmod(float(get_instance_id()) * 0.618, 1.0))
		_engine_db = {"bus": -1.0, "truck": 0.0, "harvester": 2.0, "motoboy": -5.0}.get(kind, -7.0)
		_revs = _engine.idle_rpm()
		add_child(_engine)
		if kind in ["bus", "truck", "lorry", "harvester"]:       # heavy: short gears
			_gear_top = [4.0, 8.0, 12.5, 18.0, 60.0]
	if kind in ["car", "bus", "truck", "motoboy", "lorry"]:
		_tyres = AudioStreamPlayer3D.new()
		if _tyre_loop == null:
			_tyre_loop = TYRE_ROLL.duplicate()
			_tyre_loop.loop_mode = AudioStreamWAV.LOOP_FORWARD
			_tyre_loop.loop_end = _tyre_loop.data.size() / 2
		_tyres.stream = _tyre_loop
		_tyres.volume_db = -60.0
		_tyres.unit_size = 5.0
		_tyres.max_distance = 70.0
		add_child(_tyres)
	if kind in ["car", "bus", "truck", "lorry"]:
		_seat_driver(box)
	if KINDS[kind].has("clip"):
		# riders: the clip pedals / steers and turns the wheels itself
		var players := model.find_children("*", "AnimationPlayer", true, false)
		if players.size() > 0:
			_anim = players[0]
			for c in [KINDS[kind]["clip"], KINDS[kind]["stop_clip"], "walk", "canter"]:
				if _anim.has_animation(c):
					_anim.get_animation(c).loop_mode = Animation.LOOP_LINEAR
			_anim.play(KINDS[kind]["clip"])
		var r := model.find_child("rider_mesh", true, false)
		if r:
			_rider = r
		if kind == "horse":
			# the rider: the pedestrian mesh with hat and scarf; the horse stays
			for mi in model.find_children("*", "MeshInstance3D", true, false):
				if not String(mi.name).begins_with("cavalo") and not String(mi.name).begins_with("horse"):
					_rider_parts.append(mi)
			if randf() < 0.5:
				_saddlebag(model)
		return
	_reel = model.find_child("reel", true, false) as Node3D
	for w in model.find_children("wheel_*", "Node3D", true, false):
		_wheels.append(w)
		var wb := _bounds(w)
		_wheel_radius = max(_wheel_radius, wb.size.y / 2.0)
	_finish(model, box, kenney)


## What makes a vehicle sit in the street: a varnish on the paint (the sky in
## it), a soft shadow under it, front wheels that turn into the bend and a
## body that leans out of it and dips when it brakes (_process).
static var _varnished := {}
static var _shadow_mat: StandardMaterial3D
var _body: Node3D                      # the model, leaning on its springs (the fleet's cars)
var _steer_pivots: Array[Node3D] = []
var _steer := 0.0
var _last_yaw := 0.0
var _last_v := 0.0
var _lean := Vector2.ZERO              # roll, pitch
func _finish(model: Node3D, box: AABB, kenney: bool) -> void:
	if kind not in ["car", "bus", "truck", "lorry"]:
		return
	for mi in model.find_children("*", "MeshInstance3D", true, false):
		var mesh := (mi as MeshInstance3D).mesh
		for k in (mesh.get_surface_count() if mesh != null else 0):
			var m := mesh.surface_get_material(k) as BaseMaterial3D
			if m != null and m.resource_name == "paint" and not _varnished.has(m.get_instance_id()):
				_varnished[m.get_instance_id()] = true
				m.clearcoat_enabled = true
				m.clearcoat = 1.0
				m.clearcoat_roughness = 0.08
	if _shadow_mat == null:
		# dark under the middle of the car, gone at its outline
		var img := Image.create(64, 64, false, Image.FORMAT_RGBA8)
		for y in 64:
			for x in 64:
				var d := Vector2(absf(x - 31.5) / 31.5, absf(y - 31.5) / 31.5)
				var edge: float = maxf(d.x, d.y)
				img.set_pixel(x, y, Color(0, 0, 0, 0.62 * smoothstep(1.0, 0.55, edge) * smoothstep(1.4, 0.9, d.length())))
		_shadow_mat = StandardMaterial3D.new()
		_shadow_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
		_shadow_mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
		_shadow_mat.albedo_texture = ImageTexture.create_from_image(img)
		_shadow_mat.disable_receive_shadows = true
		_shadow_mat.render_priority = -1
	var quad := QuadMesh.new()
	quad.size = Vector2(box.size.x + 0.5, box.size.z + 0.6)
	quad.orientation = PlaneMesh.FACE_Y
	var shadow := MeshInstance3D.new()
	shadow.mesh = quad
	shadow.material_override = _shadow_mat
	shadow.position = Vector3(box.get_center().x, box.position.y + 0.035, box.get_center().z)
	shadow.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	shadow.visibility_range_end = 120.0
	add_child(shadow)
	if kenney:
		return
	_body = model
	for w in _wheels:
		var wheel := w as Node3D
		if String(wheel.name) in ["wheel_fl", "wheel_fr"]:
			var pivot := Node3D.new()
			pivot.name = String(wheel.name) + "_steer"
			var parent := wheel.get_parent()
			parent.add_child(pivot)
			pivot.transform = wheel.transform
			wheel.reparent(pivot, false)
			wheel.transform = Transform3D.IDENTITY
			_steer_pivots.append(pivot)


## Half the horses carry a mala de garupa behind the saddle: modelled in the
## horse's own coordinates (rio_grande_do_sul/gaucho/mala_garupa), it rides
## on the Pelvis bone so it follows the trot.
const SADDLEBAG := "res://assets/rio_grande_do_sul/gaucho/mala_garupa/mala_garupa_cavalo.glb"
func _saddlebag(model: Node3D) -> void:
	if not ResourceLoader.exists(SADDLEBAG):
		return
	var sk := model.find_children("*", "Skeleton3D", true, false)
	if sk.is_empty():
		return
	var skel: Skeleton3D = sk[0]
	var bone := skel.find_bone("Pelvis")
	if bone < 0:
		return
	var att := BoneAttachment3D.new()
	att.bone_name = "Pelvis"
	skel.add_child(att)
	var bag: Node3D = (load(SADDLEBAG) as PackedScene).instantiate()
	att.add_child(bag)
	# in the bone's frame, the bag sits where it was modelled on the horse
	var bone_in_model: Transform3D = (model.global_transform.affine_inverse() * skel.global_transform) * skel.get_bone_global_rest(bone)
	bag.transform = bone_in_model.affine_inverse()


## A pedestrian sitting at the wheel (left seat; the bus driver up front):
## the walker's skeleton bent at hips and knees, hands forward on the wheel.
func _seat_driver(box: AABB) -> void:
	const Civ := preload("res://scripts/civilian.gd")
	var models: PackedStringArray = Civ.MODELS
	var idx: int = driver_idx if driver_idx >= 0 else (abs(hash(str(name))) % models.size())
	var path: String = models[idx % models.size()]
	if not path.begins_with("res://assets/common/people/"):
		for m in models:
			if m.begins_with("res://assets/common/people/"):
				path = m
				break
	var d: Node3D = (load(path) as PackedScene).instantiate()
	add_child(d)
	for mi in d.find_children("*", "MeshInstance3D", true, false):
		(mi as MeshInstance3D).visibility_range_end = 60.0
	var skels := d.find_children("*", "Skeleton3D", true, false)
	if skels.is_empty():
		d.queue_free()
		return
	var sk: Skeleton3D = skels[0]
	# bend: deltas in skeleton space applied over the rest pose, parents first
	# thighs forward and knees bent back down: the shins went straight through the floor and out
	var bend := {"LeftUpLeg": Basis(Vector3.RIGHT, deg_to_rad(85)), "RightUpLeg": Basis(Vector3.RIGHT, deg_to_rad(85)),
			"LeftLeg": Basis(Vector3.RIGHT, deg_to_rad(-80)), "RightLeg": Basis(Vector3.RIGHT, deg_to_rad(-80)),
			"LeftArm": Basis(Vector3.RIGHT, deg_to_rad(55)), "RightArm": Basis(Vector3.RIGHT, deg_to_rad(55)),
			"LeftForeArm": Basis(Vector3.RIGHT, deg_to_rad(80)), "RightForeArm": Basis(Vector3.RIGHT, deg_to_rad(80)),
			"LeftHand": Basis(Vector3.RIGHT, deg_to_rad(80)), "RightHand": Basis(Vector3.RIGHT, deg_to_rad(80))}
	var glob := {}
	for b in sk.get_bone_count():
		var parent := sk.get_bone_parent(b)
		var rest := sk.get_bone_global_rest(b)
		var key := sk.get_bone_name(b).trim_prefix("mixamorig:").trim_prefix("mixamorig_")
		var g := Transform3D((bend[key] if bend.has(key) else Basis()) * rest.basis, rest.origin)
		if parent >= 0:
			# keep the joint where the (moved) parent puts it
			var pg: Transform3D = glob[parent]
			g.origin = pg * (sk.get_bone_global_rest(parent).affine_inverse() * rest.origin)
			var local := pg.affine_inverse() * g
			sk.set_bone_pose_rotation(b, local.basis.get_rotation_quaternion())
		glob[b] = g
	var hips := sk.find_bone("mixamorig:Hips")
	if hips < 0:
		hips = sk.find_bone("mixamorig_Hips")
	var hip_y: float = (sk.global_transform * sk.get_bone_global_rest(max(hips, 0)).origin).y - global_position.y if is_inside_tree() \
			else sk.get_bone_global_rest(max(hips, 0)).origin.y * 1.0
	var seat_y: float = box.position.y + {"bus": 1.15, "truck": 1.55, "lorry": 1.45}.get(kind, 0.48)
	var x := box.position.x + box.size.x * (0.3 if kind == "car" else 0.25)
	var z: float = box.position.z + {"bus": 1.0, "truck": 0.95, "lorry": 0.9}.get(kind, box.size.z * 0.5)
	d.position = Vector3(x, seat_y - hip_y, z)
	_driver = d


## motor vehicles have hit points: shot to pieces they explode (the tanker
## sooner, the armoured harvester much later); bikes and horses don't
const HP := {"car": 150, "bus": 300, "truck": 100, "motoboy": 60, "harvester": 900, "lorry": 250}
var _hp := 0
var _wrecked := false


## Server: a shot hit this vehicle. Whoever is aboard gets out and runs;
## a fuel tanker shot to pieces explodes.
func apply_damage(_amount: int, attacker: Node3D = null) -> void:
	if not multiplayer.is_server():
		return
	if HP.has(kind) and not _wrecked:
		if _hp == 0:
			_hp = HP[kind]
		_hp -= _amount
		if _hp <= 0:
			_explode(attacker)
			return
	if not occupied:
		return
	occupied = false
	_cruise = 0.0
	_speed = 0.0
	var threat: Vector3 = attacker.global_position if attacker else global_position
	bail.rpc()
	# the person comes out on the kerb side, away from the shooter
	var side := global_transform.basis.x * (_box.size.x / 2 + 0.6) * (-1.0 if kind in ["car", "bus"] else 1.0)
	var main := get_tree().current_scene
	if main.has_method("spawn_fleeing"):
		main.spawn_fleeing(global_position + side, threat, driver_idx if kind in ["car", "bus"] else -1)


## Server: the tanker blows up - everyone and everything within 12 m is hurt,
## robots most of all; the wreck stays, burnt out.
func _explode(by: Node3D) -> void:
	_wrecked = true
	_cruise = 0.0
	_speed = 0.0
	var burnt_peer := driver_peer
	if driver_peer != 0:
		var drv: Node = get_tree().current_scene.players_root.get_node_or_null(str(driver_peer))
		if drv:
			drv.burned.rpc_id(driver_peer)      # trapped inside: burnt to death
		driver_peer = 0
		set_driven.rpc(0)
	var at := global_position + Vector3(0, 1.5, 0)
	var big := kind in ["truck", "harvester"]     # a tank of fuel / diesel: the big blast
	for group in ["robots", "civilians", "players"]:
		for n in get_tree().get_nodes_in_group(group):
			var d: float = (n as Node3D).global_position.distance_to(at)
			var radius := 12.0 if big else 6.0
			if d > radius:
				continue
			var dmg := int(lerp(140.0 if big else 90.0, 20.0, d / radius))
			if group == "players":
				n.hurt.rpc_id(n.get_multiplayer_authority(), int(dmg * 0.6), at)
			elif n.has_method("apply_damage"):
				n.apply_damage(dmg, by)
	explode_fx.rpc(burnt_peer != 0)
	get_tree().create_timer(WRECK_KEEP_S).timeout.connect(_clear_wreck)


## Server: a burnt-out wreck is towed away once no player is looking at it.
const WRECK_KEEP_S := 30.0
func _clear_wreck() -> void:
	if not is_inside_tree():
		return
	for pl in get_tree().get_nodes_in_group("players"):
		if _seen_by(pl):
			get_tree().create_timer(3.0).timeout.connect(_clear_wreck)
			return
	queue_free()


func _seen_by(pl: Node3D) -> bool:
	var eye: Vector3 = pl.camera.global_position if "camera" in pl and pl.camera else pl.global_position + Vector3(0, 1.6, 0)
	var to := global_position + Vector3(0, 1.0, 0) - eye
	if to.length() > 160.0:
		return false
	var fwd: Vector3 = -pl.global_transform.basis.z
	fwd.y = 0
	var flat := Vector3(to.x, 0, to.z)
	if flat.length() > 4.0 and fwd.normalized().angle_to(flat.normalized()) > deg_to_rad(70):
		return false                 # outside the view (the camera shows about 55 degrees either side)
	var q := PhysicsRayQueryParameters3D.create(eye, global_position + Vector3(0, 1.0, 0), 1 | 64)
	return get_world_3d().direct_space_state.intersect_ray(q).is_empty()


## Harvester grain gun: corn and soy blasted out of the unloading auger.
const GRAIN_DAMAGE := 22             # one corn cob
@rpc("any_peer", "call_local", "unreliable")
func grain_fire(dir: Vector3) -> void:
	var sender := multiplayer.get_remote_sender_id()
	if not multiplayer.is_server() or kind != "harvester" or (sender if sender != 0 else 1) != driver_peer:
		return
	var tip := find_child("muzzle_auger", true, false) as Node3D
	var from: Vector3 = tip.global_position if tip else global_position + Vector3(0, 4.5, 0)
	var driver := get_tree().current_scene.players_root.get_node_or_null(str(driver_peer)) as Node3D
	var ends := []
	for k in 1:
		var d := (dir + Vector3(randf_range(-1, 1), randf_range(-0.5, 1), randf_range(-1, 1)) * 0.01).normalized()
		var q := PhysicsRayQueryParameters3D.create(from, from + d * 90.0, 1 | 2 | 16 | (32 if Settings.friendly_fire else 0))
		q.exclude = [get_rid()]
		var hit := get_world_3d().direct_space_state.intersect_ray(q)
		var to: Vector3 = hit.position if hit else from + d * 90.0
		if hit and hit.collider.has_method("apply_damage") and hit.collider != self:
			hit.collider.apply_damage(GRAIN_DAMAGE, driver)
		ends.append(to)
	for e in get_tree().get_nodes_in_group("robots"):
		e.heard(from)
	grain_fx.rpc(from, ends)


@rpc("authority", "call_local", "unreliable")
func grain_fx(from: Vector3, ends: Array) -> void:
	Sfx.play_at("machinegun", from, -10.0, 60.0)
	for to in ends:
		# a corn cob, tumbling as it flies (tools/blender/corn_cob.py)
		var g: Node3D = COB.instantiate()
		g.scale = Vector3.ONE * 2.5             # a big cob, so it reads from the chase camera
		get_tree().current_scene.add_child(g)
		g.global_position = from
		if from.distance_to(to) > 0.1:
			g.look_at(to, Vector3.UP)
		var tw := g.create_tween().set_parallel()
		var t: float = from.distance_to(to) / 55.0
		tw.tween_property(g, "global_position", to, t)
		tw.tween_property(g, "rotation:z", g.rotation.z + TAU * 2.0, t)
		tw.chain().tween_callback(g.queue_free)
		tw.chain().tween_callback(_cob_burst.bind(to))


## Where a cob lands: kernels and bits of cob bounce off and scatter.
func _cob_burst(at: Vector3) -> void:
	var bits: Node3D = GRAINS.instantiate()
	get_tree().current_scene.add_child(bits)
	bits.global_position = at
	bits.scale = Vector3.ONE * 2.0
	for piece in bits.get_children():
		if not piece is Node3D:
			continue
		var p := piece as Node3D
		p.position = Vector3.ZERO
		var out := Vector3(randf_range(-1, 1), 0, randf_range(-1, 1)).normalized() * randf_range(0.4, 1.2)
		var tw := p.create_tween().set_parallel()
		tw.tween_property(p, "position", out + Vector3(0, 0.6, 0), 0.25).set_ease(Tween.EASE_OUT)
		tw.tween_property(p, "rotation", Vector3(randf() * TAU, randf() * TAU, 0), 0.6)
		tw.chain().tween_property(p, "position:y", -0.45, 0.35).set_ease(Tween.EASE_IN)
	get_tree().create_timer(4.0).timeout.connect(bits.queue_free)


const COB := preload("res://assets/rio_grande_do_sul/war/corn/espiga_milho.glb")
const GRAINS := preload("res://assets/rio_grande_do_sul/war/corn/graos_milho.glb")


## Server: a shot meant for the player at the wheel hits the vehicle instead.
@rpc("any_peer", "call_local", "reliable")
func vehicle_hit(amount: int) -> void:
	if multiplayer.is_server():
		apply_damage(amount, null)


## One layer of an explosion: one-shot spheres whose colour (`ramp`:
## [[offset, Color], ...], HDR above 1 for the glow) and size (`sizes`:
## [[offset, factor], ...]) follow their lifetime. Not emitting yet; frees
## itself when done.
func _blast_particles(at: Vector3, amount: int, lifetime: float, explosiveness: float, gravity: Vector3,
		spread: float, v_min: float, v_max: float, damping: float, s_min: float, s_max: float, radius: float,
		ramp: Array, sizes: Array) -> CPUParticles3D:
	var parts := CPUParticles3D.new()
	parts.amount = amount
	parts.lifetime = lifetime
	parts.one_shot = true
	parts.explosiveness = explosiveness
	parts.direction = Vector3.UP
	parts.spread = spread
	parts.initial_velocity_min = v_min
	parts.initial_velocity_max = v_max
	parts.damping_min = damping
	parts.damping_max = damping
	parts.gravity = gravity
	parts.scale_amount_min = s_min
	parts.scale_amount_max = s_max
	parts.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	var g := Gradient.new()
	g.offsets = PackedFloat32Array(ramp.map(func(r): return r[0]))
	g.colors = PackedColorArray(ramp.map(func(r): return r[1]))
	parts.color_ramp = g
	if not sizes.is_empty():
		var c := Curve.new()
		c.max_value = 3.0
		for k in sizes:
			c.add_point(Vector2(k[0], k[1]))
		parts.scale_amount_curve = c
	var m := SphereMesh.new()
	m.radius = radius
	m.height = radius * 2.0
	m.radial_segments = 12
	m.rings = 6
	var mat := StandardMaterial3D.new()
	mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	mat.vertex_color_use_as_albedo = true          # the colour ramp drives colour and alpha
	mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	m.material = mat
	parts.mesh = m
	get_tree().current_scene.add_child(parts)
	parts.global_position = at
	get_tree().create_timer(lifetime + 1.5).timeout.connect(parts.queue_free)
	return parts


@rpc("authority", "call_local", "reliable")
func explode_fx(burnt_driver := false) -> void:
	_wrecked = true
	occupied = false
	if _driver:
		_driver.visible = false
	var at := global_position + Vector3(0, 2.0, 0)
	var flash := OmniLight3D.new()
	flash.light_color = Color(1.0, 0.6, 0.2)
	flash.light_energy = 16.0
	flash.omni_range = 30.0
	get_tree().current_scene.add_child(flash)
	flash.global_position = at
	var tw := flash.create_tween()
	tw.tween_property(flash, "light_energy", 0.0, 1.6)
	tw.tween_callback(flash.queue_free)
	# fireball (white-hot to orange to dark red, growing as it fades; bright
	# enough for the glow), sparks falling back, then smoke rising and thinning.
	# Colour and size change over each particle's life - plain spheres of one
	# colour read as flat discs scattered over the sky. Explosiveness stays
	# under 1: at exactly 1 these one-shot layers drew nothing
	var fire := _blast_particles(at, 24, 0.9, 0.95, Vector3(0, 2.0, 0), 180.0, 1.5, 4.5, 3.0, 1.4, 2.6, 0.5,
			[[0.0, Color(3.0, 2.2, 1.0, 1.0)], [0.2, Color(2.6, 1.0, 0.2, 1.0)], [0.5, Color(1.3, 0.32, 0.05, 0.9)],
			[0.8, Color(0.25, 0.08, 0.04, 0.5)], [1.0, Color(0.08, 0.06, 0.05, 0.0)]],
			[[0.0, 0.35], [0.25, 1.0], [1.0, 1.25]])
	fire.emission_shape = CPUParticles3D.EMISSION_SHAPE_SPHERE
	fire.emission_sphere_radius = 1.0
	var sparks := _blast_particles(at, 40, 1.0, 0.95, Vector3(0, -9.8, 0), 70.0, 8.0, 16.0, 0.5, 0.08, 0.14, 0.5,
			[[0.0, Color(3.0, 2.4, 1.2, 1.0)], [0.6, Color(1.8, 0.6, 0.12, 1.0)], [1.0, Color(0.6, 0.15, 0.05, 0.0)]],
			[])
	sparks.emitting = true
	fire.emitting = true
	var plume := _blast_particles(at, 40, 5.0, 0.4, Vector3(0, 1.4, 0), 25.0, 1.0, 2.5, 0.3, 1.2, 2.2, 0.5,
			[[0.0, Color(0.18, 0.16, 0.15, 0.0)], [0.1, Color(0.15, 0.14, 0.13, 0.6)], [0.6, Color(0.12, 0.11, 0.1, 0.45)],
			[1.0, Color(0.1, 0.1, 0.1, 0.0)]],
			[[0.0, 0.4], [1.0, 2.6]])
	plume.emission_shape = CPUParticles3D.EMISSION_SHAPE_SPHERE
	plume.emission_sphere_radius = 0.8
	get_tree().create_timer(0.25).timeout.connect(func(): if is_instance_valid(plume): plume.emitting = true)
	Sfx.play_at("robot_death", at, 10.0, 160.0)
	Sfx.play_at("prop_break", at, 6.0, 120.0)
	# the burnt-out wreck
	var burnt := StandardMaterial3D.new()
	burnt.albedo_color = Color(0.07, 0.06, 0.055)
	burnt.roughness = 1.0
	for mi in find_children("*", "MeshInstance3D", true, false):
		(mi as MeshInstance3D).material_override = burnt
	if burnt_driver:
		# the driver's charred body, lying beside the wreck
		const Civ := preload("res://scripts/civilian.gd")
		for m in Civ.MODELS:
			if m.begins_with("res://assets/common/people/"):
				var body: Node3D = (load(m) as PackedScene).instantiate()
				get_tree().current_scene.add_child(body)
				var side := global_transform.basis.x * -(_box.size.x / 2 + 1.0) if _box else Vector3.LEFT * 2.0
				body.global_position = global_position + side + Vector3(0, 0.12, 0)
				body.rotation = Vector3(-PI / 2, rotation.y + PI / 2, 0)
				var char_mat := StandardMaterial3D.new()
				char_mat.albedo_color = Color(0.05, 0.04, 0.035)
				char_mat.roughness = 1.0
				for mi in body.find_children("*", "MeshInstance3D", true, false):
					(mi as MeshInstance3D).material_override = char_mat
				var smoke := CPUParticles3D.new()
				smoke.amount = 16
				smoke.lifetime = 3.0
				smoke.direction = Vector3.UP
				smoke.spread = 15.0
				smoke.initial_velocity_min = 0.3
				smoke.initial_velocity_max = 0.8
				smoke.gravity = Vector3(0, 0.4, 0)
				var sm := SphereMesh.new()
				sm.radius = 0.25
				sm.height = 0.5
				var smat := StandardMaterial3D.new()
				smat.albedo_color = Color(0.15, 0.14, 0.13, 0.5)
				smat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
				smat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
				sm.material = smat
				smoke.mesh = sm
				body.add_child(smoke)
				get_tree().create_timer(40.0).timeout.connect(body.queue_free)
				break


## Every peer: the driver / rider is gone; a bike or motorbike falls over.
@rpc("authority", "call_local", "reliable")
func bail() -> void:
	occupied = false
	if _driver:
		_driver.visible = false
	for part in _rider_parts:
		(part as Node3D).visible = false
	if _rider:
		_rider.visible = false
		var model := get_child(0) as Node3D
		# it tips over on its base line: lift it by half its width so the
		# handlebar side lies on the street instead of under it, and lay the
		# collision box down with it (design mode clicks, shots)
		var fall := deg_to_rad(78)
		var lift: float = max(_box.size.x / 2.0, 0.25) if _box else 0.3
		_fall_tween = create_tween().set_parallel()
		_fall_tween.tween_property(model, "rotation:z", fall, 0.6).set_trans(Tween.TRANS_QUAD).set_ease(Tween.EASE_IN)
		_fall_tween.tween_property(model, "position:y", lift, 0.6).set_trans(Tween.TRANS_QUAD).set_ease(Tween.EASE_IN)
		if _cs:
			var c := _box_centre
			_fall_tween.tween_property(_cs, "rotation:z", fall, 0.6)
			_fall_tween.tween_property(_cs, "position", Vector3(c.x * cos(fall) - c.y * sin(fall),
					c.x * sin(fall) + c.y * cos(fall) + lift, c.z), 0.6)
		if _anim:
			_anim.pause()


## Bounds of all meshes under `node`, in this car's space.
func _bounds(node: Node3D) -> AABB:
	var out := AABB()
	var first := true
	var inv := global_transform.affine_inverse()
	for mi in node.find_children("*", "MeshInstance3D", true, false):
		var b: AABB = (inv * (mi as MeshInstance3D).global_transform) * (mi as MeshInstance3D).get_aabb()
		out = b if first else out.merge(b)
		first = false
	if node is MeshInstance3D:
		var b2: AABB = (inv * (node as MeshInstance3D).global_transform) * (node as MeshInstance3D).get_aabb()
		out = b2 if first else out.merge(b2)
	return out


## Every peer: roll the wheels by the distance actually travelled.
func _process(delta: float) -> void:
	var moved := global_position - _last_pos
	_last_pos = global_position
	moved.y = 0
	if _anim:
		var v: float = moved.length() / max(delta, 1e-4)
		var clip: String = KINDS[kind]["clip"] if v > 0.4 else KINDS[kind]["stop_clip"]
		if kind == "horse" and v > 0.4:
			# hysteresis: the per-frame speed wobbles, don't flicker between gaits
			var cantering := _anim.current_animation == "canter"
			clip = "canter" if v > (2.6 if cantering else 3.0) else ("walk" if v < 1.4 else "trot")
		if _anim.current_animation != clip and _anim.has_animation(clip):
			_anim.play(clip, 0.3)
		# ground speed of each gait at playback 1.0 (the hooves' backward sweep,
		# the Criollo pack's nominal speeds: walk 1.0, trot 2.1, canter 3.4 m/s)
		var gait: float = {"walk": 1.0, "canter": 3.4}.get(clip, KINDS[kind]["clip_speed"])
		var top := 2.2 if kind == "horse" else 1.5      # a ridden horse at full tilt: a fast canter
		_anim.speed_scale = clamp(v / gait, 0.3, top) if clip != KINDS[kind]["stop_clip"] else 1.0
		return
	_show_lamps()
	if _engine:
		var v: float = moved.length() / max(delta, 1e-4)
		# gears: the note climbs with the speed inside a gear and falls back at the change up
		# (never past the top gear: on a joined game a vehicle's position can jump
		# in one frame, which reads as any speed)
		if v > _gear_top[_gear] and _gear < _gear_top.size() - 1:
			_gear += 1
		elif _gear > 0 and v < _gear_top[_gear - 1] - 1.5:
			_gear -= 1
		var gear_from: float = _gear_top[_gear - 1] if _gear > 0 else 0.0
		var in_gear: float = clamp((v - gear_from) / (_gear_top[_gear] - gear_from), 0.0, 1.0)
		var revs: float = lerp(0.0 if _gear == 0 else 0.33 + 0.03 * _gear, 0.74 + 0.04 * _gear, in_gear)
		_revs = lerp(_revs, lerpf(_engine.idle_rpm(), _engine.top_rpm(), revs), min(1.0, delta * 3.5))
		# louder as it revs; the one you drive is heard close up, not from the chase camera's distance
		var mine := driver_peer != 0 and driver_peer == multiplayer.get_unique_id()
		var want_db: float = _engine_db + Tune.engine_db + clamp(v / 20.0, 0.0, 1.0) * Tune.engine_rev_db \
				+ (Tune.engine_driving_db if mine else 0.0) - (RADIO_DUCK_DB if mine and radio_on else 0.0)
		_engine.unit_size = 14.0 if mine else 6.0
		_engine.full = mine                # the driver hears the throttle open and shut
		if _wrecked:
			_engine.silence()
		else:
			_engine.drive(_revs, _foot, want_db, delta)
		_spray_tick(v)
		if _tyres:
			# nothing at walking pace, then louder and higher with the speed; on a wet street the water hisses
			var roll: float = 0.0 if _wrecked else pow(clamp((v - 1.0) / 15.0, 0.0, 1.4), 1.2)
			var wet: float = get_tree().current_scene.get("wet") if roll > 0.0 else 0.0
			if roll < 0.004:
				if _tyres.playing:
					_tyres.stop()
			else:
				if not _tyres.playing:
					_tyres.play(randf() * 3.5)
				var heavy := 3.0 if kind in ["bus", "truck", "lorry"] else (-5.0 if kind == "motoboy" else 0.0)
				var tyre_db: float = linear_to_db(roll) + Tune.tyre_db + heavy + 4.0 * wet \
						+ (Tune.tyre_driving_db if mine else 0.0) - (RADIO_DUCK_DB * 0.5 if mine and radio_on else 0.0)
				_tyres.volume_db = lerp(_tyres.volume_db, tyre_db, min(1.0, delta * 5.0))
				_tyres.pitch_scale = 0.72 + minf(v, 40.0) / 42.0 + 0.2 * wet      # (a vehicle put somewhere else 'moved' at any speed)
				_tyres.unit_size = 11.0 if mine else 5.0
	if _reel and driver_peer != 0:
		_reel.rotate_object_local(Vector3.RIGHT, -delta * 9.0)
	if _wheels.is_empty() or moved.length() < 0.0005 or moved.length() > 5.0:
		_last_yaw = rotation.y
		return
	var sign := 1.0 if moved.dot(-global_transform.basis.z) >= 0 else -1.0
	if _body != null:
		# from how it moves, on every peer: the bend it is in, how hard it speeds up or brakes
		var dist := moved.length()
		var v: float = sign * dist / max(delta, 1e-4)
		var bend: float = angle_difference(_last_yaw, rotation.y) / max(dist, 0.02) * sign      # 1 / radius, left > 0
		_last_yaw = rotation.y
		var acc: float = clampf((v - _last_v) / max(delta, 1e-4), -9.0, 5.0)
		# sliding tyres: the server says so (TYRES_SLIDE rides in `lamps`), every peer hears it
		_slide = lerpf(_slide, 1.0 if lamps & TYRES_SLIDE and driver_peer != 0 else 0.0, min(1.0, delta * 10.0))
		_skid_sound(delta, get_tree().current_scene.get("wet"))
		_last_v = v
		var k: float = min(1.0, delta * 8.0)
		_steer = lerpf(_steer, clampf(atan(_length * 0.6 * bend), -0.6, 0.6), k)
		for pivot in _steer_pivots:
			pivot.rotation.y = _steer
		_lean = _lean.lerp(Vector2(clampf(-0.012 * v * v * bend, -0.05, 0.05), clampf(0.006 * acc, -0.035, 0.03)), min(1.0, delta * 6.0))
		_body.rotation.z = _lean.x
		_body.rotation.x = _lean.y
	for w in _wheels:
		(w as Node3D).rotate_object_local(Vector3.RIGHT, -sign * moved.length() / max(_wheel_radius, 0.1))


## Server: place on an edge and start driving.
func start(on_edge: int, forward: bool) -> void:
	_follow(on_edge, forward)
	if _path.size() > 1:
		# start part-way along the edge, not on the shared junction node
		_i = clamp(_path.size() / 2, 1, _path.size() - 1)
		global_position = _path[_i - 1].lerp(_path[_i], randf_range(0.1, 0.9))
		reset_physics_interpolation()
		_blocked_time = 0.0


func _follow(edge_idx: int, forward: bool) -> void:
	var e: Dictionary = graph["edges"][edge_idx]
	var pts: Array = e["pts"].duplicate()
	if not forward:
		pts.reverse()
	_node = e["b"] if forward else e["a"]
	var off: float = (LANE_ONE_WAY if e["oneway"] else LANE_TWO_WAY) + KINDS[kind]["kerb"]
	_path = PackedVector3Array()
	for k in pts.size():
		var p := Vector3(pts[k][0], _h(pts[k]), pts[k][1])
		var q: Vector3 = Vector3(pts[min(k + 1, pts.size() - 1)][0], p.y, pts[min(k + 1, pts.size() - 1)][1])
		if k == pts.size() - 1:
			q = p + (p - Vector3(pts[k - 1][0], p.y, pts[k - 1][1]))
		var dir := (q - p).normalized()
		_path.append(p + dir.cross(Vector3.UP) * off)
	_i = 1
	_planned = null


## Ground height carried by a road point ([x, z, y]; flat maps have no y).
static func _h(pt: Array) -> float:
	return pt[2] if pt.size() > 2 else 0.0


## Buses: the next stop on their round and how long they still wait at one.
var _stop_i := -1
var _dwell := 0.0
var _left_stop := true
var _held := 0.0                     # extra wait for people still boarding
const DWELL_S := 6.0


## The stops of this bus's line: with bus lines designed in the map editor
## ("lines" in the road graph) each bus keeps to one, the buses spread over
## them; otherwise every stop is one round.
var line := -1
func _line_stops() -> Array:
	var lines: Array = graph.get("lines", [])
	if lines.is_empty():
		return graph.get("stops", [])
	if line < 0 or line >= lines.size():
		line = get_instance_id() % lines.size()
		_stop_i = -1
	return lines[line]


## A bus picks the street towards its next stop (shortest way through the
## road graph); null when it has no stops to serve.
func _bus_pick(options: Array) -> Variant:
	var stops: Array = _line_stops()
	if kind != "bus" or stops.is_empty() or options.is_empty():
		return null
	if _stop_i < 0:
		_stop_i = randi() % stops.size()
	var target: int = stops[_stop_i][0]
	var dist := _dist_to_edge(target)
	return _cheapest(options, target, dist)


## Shared shortest distances to the target street; preserves the legacy routing rules.
func _dist_to_edge(target: int) -> Dictionary:
	return BusRoutes.distances(graph, target)


## Of [edge, forward] options, the one on the shortest way to `target`; null if none leads there.
func _cheapest(options: Array, target: int, dist: Dictionary) -> Variant:
	var best: Variant = null
	var bd := INF
	for o in options:
		if o[0] == target:
			return o                             # the stop's own street
		var e: Dictionary = graph["edges"][o[0]]
		var end_node := int(e["b"]) if o[1] else int(e["a"])
		var d: float = graph["len"][o[0]] + dist.get(end_node, INF)
		if d < bd:
			bd = d
			best = o
	return best


## Bus at its stop: pull up for a few seconds, then make for the next one.
func _bus_at_stop(delta: float) -> bool:
	if kind != "bus" or driver_peer != 0:
		return false
	if _dwell > 0.0:
		_dwell -= delta
		_speed = 0.0
		# someone still walking to the door: hold on a little longer
		if _dwell < 0.5 and _held < 6.0 and get_tree().get_nodes_in_group("civilians").any(func(c): return c.get("_boarding") == self):
			_held += delta
			_dwell = 0.5
		if _dwell <= 0.0:
			_held = 0.0
			var stops: Array = _line_stops()
			_stop_i = (_stop_i + 1) % max(stops.size(), 1)
		return true
	var stops: Array = _line_stops()
	if _stop_i < 0 or stops.is_empty():
		return false
	var s: Array = stops[_stop_i]
	var d := Vector2(global_position.x, global_position.z).distance_to(Vector2(s[1], s[2]))
	if not _left_stop:
		_left_stop = d > 15.0            # pulled away: the next pass may stop here again
		return false
	if d < 5.0:
		_left_stop = false
		_dwell = DWELL_S
		get_tree().current_scene.bus_at_stop(self, s)
		Sfx.play_at("reload", global_position + Vector3(0, 1.5, 0), 0.0, 30.0)     # doors open
		return true
	return false


func _next_edge() -> void:
	var options: Array = graph["out"].get(_node, [])
	var came_from := -1
	if _path.size() >= 2:
		came_from = _node
	if options.is_empty():
		_enter_from_edge()   # left the map: come back in from another border street
		return
	var pick: Array
	if _planned is Array and not (_planned as Array).is_empty():
		pick = _planned                    # as indicated on the way here
	else:
		var route: Variant = _bus_pick(options)
		pick = route if route != null else options.pick_random()
	_turn_hold = 1.6                       # the indicator stays on through the turn
	_follow(pick[0], pick[1])


func _physics_process(delta: float) -> void:
	if driver_peer != 0:
		_drive(delta)
		return
	var now := Time.get_ticks_msec()
	var hazard := LAMP_HAZARD if now < _hazard_until else 0
	if _shove != Vector3.ZERO:
		lamps = hazard
		_apply_shove(delta)
		return
	if _path.size() < 2:
		lamps = hazard
		return
	if _bus_at_stop(delta):
		lamps = LAMP_BRAKE | LAMP_RIGHT        # at the kerb, about to pull out
		return
	var target := _path[min(_i, _path.size() - 1)]
	var to := target - global_position
	to.y = 0
	if to.length() < 1.2:
		_i += 1
		if _i >= _path.size():
			_next_edge()
		return
	# the way ahead is checked ten times a second (each car from its own phase)
	_block_cd -= delta
	if _block_cd <= 0.0:
		_block_cd = BLOCK_CHECK_S
		_was_blocked = _blocked()
	var blocked := _was_blocked
	_blocked_time = _blocked_time + delta if blocked else 0.0
	_honk_if_blocked(delta)
	if _blocked_time > 6.0:
		_enter_from_edge()   # gridlock: re-enter from the map border
		return
	_yield_cd -= delta
	if _yield_cd <= 0.0:
		_yield_cd = 0.25
		_yielding = _someone_on_zebra_ahead()
	var want := _cruise if not blocked and not _yielding and now >= _stun_until else 0.0
	# near the junction: the traffic light, and the indicator (the way out is
	# picked SIGNAL_M before it)
	at_light = false
	if _path.size() - _i <= 4:
		var left := to.length()
		for k in range(_i, _path.size() - 1):
			left += _path[k].distance_to(_path[k + 1])
		if _planned == null and left < SIGNAL_M:
			_plan_turn()
		if left < 45.0:
			var k2 := _path.size()
			var light := TrafficLights.approach(graph, _node, Vector2(_path[k2 - 1].x - _path[k2 - 2].x, _path[k2 - 1].z - _path[k2 - 2].z))
			var gap := left - TrafficLights.STOP_BACK
			# red: stop at the line; amber: only if there is still room to (past the line: clear the junction)
			if light > TrafficLights.GO and gap > -2.0 and (light == TrafficLights.STOP or gap > _speed * _speed / 6.0) \
					and gap < _speed * _speed / 10.0 + 2.0:
				want = 0.0
				at_light = true
	if blocked and is_instance_valid(_blocker) and (_blocker as Object).get("at_light") == true:
		at_light = true                    # in the queue at a red light: that is no gridlock
		_blocked_time = 0.0
	if _turn_hold > 0.0:
		_turn_hold -= delta
		if _turn_hold <= 0.0 and _planned == null:
			_turn_bits = 0
	lamps = hazard | (0 if hazard != 0 else _turn_bits) \
			| (LAMP_BRAKE if want < _speed - 0.3 or (want == 0.0 and _speed < 0.3 and occupied) else 0)
	_speed = move_toward(_speed, want, (4.0 if want > _speed else 12.0) * delta)
	var dir := to.normalized()
	global_position += dir * _speed * delta
	# follow the ground: the road points are far apart, so a straight line
	# between their heights cuts through crests and floats over dips. Probe
	# the street under the front and rear axles; their mean is the height,
	# their difference the pitch.
	var prev := _path[max(_i - 1, 0)]
	var seg := Vector2(target.x - prev.x, target.z - prev.z)
	var t: float = clamp(Vector2(global_position.x - prev.x, global_position.z - prev.z).dot(seg) / max(seg.length_squared(), 1e-4), 0.0, 1.0)
	var guess: float = lerp(prev.y, target.y, t)
	var ahead := Vector3(-sin(rotation.y), 0, -cos(rotation.y))
	var half: float = max(_length * 0.35, 0.5)
	# the street under the axles is probed again once the car has moved a
	# little (a crawl in a queue or a stop costs no rays); in between it
	# follows the last slope found. Turned round where it stands (a dead end
	# at the edge of what is loaded) it probes again: the old slope, the
	# other way round, put its nose into the street and its tail in the air
	var flat_at := Vector2(global_position.x, global_position.z)
	if _probe_at.distance_to(flat_at) > PROBE_EVERY_M or _probe_at == Vector2.INF \
			or absf(angle_difference(_probe_yaw, rotation.y)) > 0.25:
		_probe_at = flat_at
		_probe_yaw = rotation.y
		var yf := _ground_at(global_position + ahead * half, guess)
		var yr := _ground_at(global_position - ahead * half, guess)
		_probe_y = (yf + yr) / 2.0
		_probe_pitch = clamp(atan2(yf - yr, half * 2.0), -deg_to_rad(Tune.vehicle_max_pitch_deg), deg_to_rad(Tune.vehicle_max_pitch_deg))     # streets stay under ~12 degrees
		_probe_guess = guess
		_roll_to_ground(guess, delta)
	rotation.z = lerp_angle(rotation.z, _probe_roll, min(1.0, delta * 8.0))
	# on between probes along the slope (guess: the road's own height change)
	global_position.y = _probe_y + (guess - _probe_guess)
	rotation.x = lerp_angle(rotation.x, _probe_pitch, min(1.0, delta * 8.0))
	rotation.y = lerp_angle(rotation.y, atan2(-dir.x, -dir.z), min(1.0, delta * 5.0))


## Server: a player takes the vehicle (whoever was aboard gets out and runs).
func take(peer: int, by: Node3D) -> void:
	if not multiplayer.is_server() or driver_peer != 0 or _wrecked:
		return
	if occupied:
		apply_damage(0, by)
	driver_peer = peer
	set_meta("taken", true)                   # a player's from now on (the open world keeps its tile)
	_path = PackedVector3Array()
	_speed = 0.0
	collision_mask = 1 | 2 | 8 | 16 | 32      # 8: the map's edge walls
	set_driven.rpc(peer)


## Server: the player got out; the vehicle stays parked where it is.
func release() -> void:
	if not multiplayer.is_server():
		return
	driver_peer = 0
	_speed = 0.0
	_input = Vector3.ZERO
	lamps = 0
	collision_mask = 0
	set_driven.rpc(0)


## Every peer: show the player's figure at the wheel / on the saddle; ride
## clear of kerbs (collision box lifted a little while driven).
@rpc("authority", "call_local", "reliable")
func set_driven(peer: int) -> void:
	driver_peer = peer
	if peer != 0:
		_sleep(false)
	var model := get_child(0) as Node3D
	if _rider:
		_rider.visible = peer != 0
		if _fall_tween and peer != 0:
			_fall_tween.kill()       # taken while still falling over: it laid down under the rider
		model.rotation.z = 0.0
		model.position.y = 0.0
		if _cs:
			_cs.rotation.z = 0.0
			_cs.position = _box_centre
		if _anim and peer != 0:
			_anim.play()
	if _driver:
		_driver.visible = peer != 0
	for part in _rider_parts:
		(part as Node3D).visible = peer != 0
	if _anim and kind == "horse" and peer != 0:
		_anim.play()
	if _cs and _box:
		# (big wheels ride higher: a long vehicle's box dug its ends into the ground of a dip)
		var lift: float = {"harvester": 0.7, "truck": 0.4, "lorry": 0.4, "bus": 0.35}.get(kind, 0.25) if peer != 0 else 0.0
		_cs.position.y = _box_centre.y + lift / 2
		_box.size.y = max(0.3, (_box.size.y + (_cs.get_meta("lift", 0.0) as float)) - lift)
		_cs.set_meta("lift", lift)


## Driver's controls, sent every physics frame by the driving player.
@rpc("any_peer", "call_local", "unreliable")
func drive_input(throttle: float, steer: float, handbrake: float) -> void:
	var sender := multiplayer.get_remote_sender_id()
	if sender == 0:
		_foot = absf(throttle)          # (the driver's own engine sound)
	if multiplayer.is_server() and (sender if sender != 0 else 1) == driver_peer:
		_input = Vector3(clamp(throttle, -1, 1), clamp(steer, -1, 1), handbrake)


## Server: arcade handling - speed-dependent steering, coasting, braking,
## reverse; bumps stop it, people and robots in the way are run over.
## Harvester (server): the reel and its blades in front cut into whatever
## robot stands against them - driven slowly or standing still too (only a
## hit at speed hurt before): REEL_DPS a second, five bites a second, sparks
## and the clang of metal each time.
const REEL_DPS := 150.0
var _reel_cd := 0.0
func _reel_tick(delta: float) -> void:
	_reel_cd -= delta
	if _reel_cd > 0.0:
		return
	_reel_cd = 0.2
	var main := get_tree().current_scene
	var front: float = _box_centre.z - _box.size.z / 2.0           # the header's edge (front is -Z)
	var half_w: float = _box.size.x / 2.0 + 0.3
	var driver := main.players_root.get_node_or_null(str(driver_peer)) as Node3D
	var bite := int(REEL_DPS * 0.2)
	for e in main.enemies_root.get_children():
		if e.get("variant") == "swarm":
			for i in e.positions.size():
				var lp: Vector3 = to_local(e.positions[i])
				if (e.alive_mask >> i) & 1 == 1 and lp.z > front - 2.0 and lp.z < front + 1.5 and absf(lp.x) < half_w and lp.y < 3.0:
					e.hit_unit(i, 9999, driver)
			continue
		if not e.has_method("is_alive") or not e.is_alive():
			continue
		var l := to_local((e as Node3D).global_position)
		if l.z > front - 2.0 and l.z < front + 1.5 and absf(l.x) < half_w and l.y < 3.0:
			e.apply_damage(bite, driver)
			reel_bite.rpc((e as Node3D).global_position + Vector3(0, 1.0, 0))


## Every peer: sparks and the clang of the blades on a robot.
@rpc("authority", "call_local", "unreliable")
func reel_bite(at: Vector3) -> void:
	Sfx.play_at("robot_hit", at, 2.0, 50.0)
	var main := get_tree().current_scene
	if main.get("props"):
		main.props._sparks(at)


var _push_s := 0.0                      # seconds the driven vehicle has pushed against a prop
const LEAN_S := 0.5
func _drive(delta: float) -> void:
	if kind == "harvester":
		_reel_tick(delta)
	var spec: Array = DRIVE.get(kind, DRIVE["car"])
	var top: float = spec[0]
	var acc: float = spec[1]
	# a wet street holds less: slower away, a longer way to stop, less of the wheel's turn at speed
	var street_wet: float = get_tree().current_scene.get("wet")
	acc *= 1.0 - 0.2 * street_wet
	if _input.x > 0.1:
		_speed = move_toward(_speed, top, acc * delta * (1.0 if _speed >= 0 else 3.0))
	elif _input.x < -0.1:
		_speed = move_toward(_speed, -top * 0.3, acc * delta * (2.5 if _speed > 0 else 1.0))
	else:
		_speed = move_toward(_speed, 0.0, 1.5 * delta)
	if _input.z > 0.5:
		_speed = move_toward(_speed, 0.0, lerpf(14.0, 8.5, street_wet) * delta)
	lamps = (LAMP_BRAKE if _input.z > 0.5 or (_input.x < -0.1 and _speed > 0.5) else 0) \
			| (LAMP_REVERSE if _speed < -0.3 else 0) \
			| (LAMP_HAZARD if Time.get_ticks_msec() < _hazard_until else 0)
	var wheelbase: float = max(_length * 0.6, 1.0)
	# less lock at speed, like a real car (and far easier to hold a lane)
	var lock: float = spec[2] * lerp(1.0, 0.5, clamp(abs(_speed) / top, 0.0, 1.0))
	lock *= 1.0 - 0.3 * street_wet * clampf(absf(_speed) / top, 0.0, 1.0)
	var steer: float = _input.y
	if kind in ["motoboy", "cyclist"]:
		# a two-wheeler is short (about 1 m between its wheels here): at speed
		# full lock spun it ~5 rad/s. At top speed lean, not lock, does the
		# turning (a quarter of the lock left)
		wheelbase = max(wheelbase, 1.4)
		lock = spec[2] * lerp(1.0, 0.25, clamp(abs(_speed) / top, 0.0, 1.0))
	rotation.y -= _speed / wheelbase * tan(steer * lock) * delta
	# the tyres slide: the brake held on at speed, or more sideways pull than the street gives
	if (_input.z > 0.5 and absf(_speed) > 4.0) \
			or _speed * _speed * absf(tan(steer * lock)) / wheelbase > lerpf(8.5, 5.5, street_wet):
		lamps |= TYRES_SLIDE
	var fwd := Vector3(-sin(rotation.y), 0, -cos(rotation.y))
	var main := get_tree().current_scene
	var step := fwd * _speed * delta
	if not main.in_world(global_position + step * 4.0, 2.0):
		_speed *= -0.25                      # the map (the open world's loaded tiles) ends here
		step = Vector3.ZERO
	var col := move_and_collide(step)
	if col and col.get_normal().y > 0.4 and col.get_collider() is Node and (col.get_collider() as Node).get_parent() is MeshInstance3D:
		# the ground itself, rising under the box's end (a dip, the foot of a slope): no wall -
		# the wheels climb it (the height comes from the ground below, further down)
		global_position += col.get_remainder()
		col = null
	if col == null:
		_push_s = 0.0
	if col:
		var other := col.get_collider()
		var hit_v: float = absf(_speed)
		var driver := main.players_root.get_node_or_null(str(driver_peer)) as Node3D
		# leaning on it with the engine pulling does what speed does: standing against a bench
		# there is no room to take a run at it
		var prop: bool = other and (other.has_meta("prop_index") or other.has_meta("crush"))
		_push_s = _push_s + delta if prop and absf(_input.x) > 0.1 else 0.0
		if prop and PropsScript.of(other).crush(other, MASS.get(kind, 1.3), abs(_speed), fwd * signf(_speed), _push_s > LEAN_S):
			# a bin, bench or lamp knocked over: it costs a little speed, we drive on
			_speed *= clamp(1.0 - 0.15 / MASS.get(kind, 1.3), 0.6, 0.97)
		elif other and other.has_method("apply_damage") and abs(_speed) > 2.5:
			if other.is_in_group("robots") and kind == "harvester":
				other.apply_damage(400, driver)      # the reel shreds whatever it catches
				_speed *= 0.85
			elif other.is_in_group("robots"):
				# robots are armoured: a hard hit hurts, it takes several to wreck one
				other.apply_damage(int(min(abs(_speed) * 1.5, 25.0)), driver)
				_speed *= 0.5
			elif other.is_in_group("civilians"):
				other.apply_damage(int(abs(_speed) * 5.0), driver)    # counts as a civilian lost
				_speed *= 0.7
			elif other.get("kind") != null and MASS.has(other.kind):
				_ram(other, driver)
				_crash_at(col.get_position(), hit_v)
			else:
				other.apply_damage(int(abs(_speed) * 3.0), driver)
				_speed *= -0.25
				_crash_at(col.get_position(), hit_v)
		else:
			_speed *= -0.25
			_crash_at(col.get_position(), hit_v)       # a wall, a parked vehicle, a tree
	var half: float = max(_length * 0.35, 0.5)
	var yf := _ground_at(global_position + fwd * half, global_position.y)
	var yr := _ground_at(global_position - fwd * half, global_position.y)
	global_position.y = (yf + yr) / 2.0
	rotation.x = lerp_angle(rotation.x, clamp(atan2(yf - yr, half * 2.0), -deg_to_rad(Tune.vehicle_max_pitch_deg), deg_to_rad(Tune.vehicle_max_pitch_deg)), min(1.0, delta * 8.0))
	_probe_y = global_position.y
	_roll_to_ground(global_position.y, delta)       # the driven one: probed every tick, as precise as it gets
	global_position.y = _probe_y
	rotation.z = lerp_angle(rotation.z, _probe_roll, min(1.0, delta * 8.0))
	_probe_at = Vector2.INF                          # traffic again after: probe at once


## tonnes, roughly: who pushes whom in a crash
const MASS := {"cyclist": 0.1, "horse": 0.5, "motoboy": 0.25, "car": 1.3, "truck": 14.0, "bus": 12.0, "harvester": 16.0,
		"lorry": 9.0}


## Server: the driven vehicle hits another one. The heavier one wins: a much
## lighter vehicle is run over (bikes, motorbikes, horses: the rider is hit
## too), a lighter car is shoved along; a heavier one stops us.
func _ram(other: Node, driver: Node3D) -> void:
	var mine: float = MASS.get(kind, 1.3)
	var theirs: float = MASS[other.kind]
	var ratio := mine / theirs
	var v: float = abs(_speed)
	var fwd: Vector3 = Vector3(-sin(rotation.y), 0, -cos(rotation.y)) * signf(_speed)
	if other.has_method("alarm") and v > 1.5:
		other.alarm()
	if ratio >= 3.0 and theirs < 1.0:
		# a bicycle / motorbike / horse under a car or bus: rider down, machine wrecked
		other.apply_damage(int(v * 6.0 * ratio), driver)
		if other.has_method("run_over"):
			other.run_over(driver)
		add_collision_exception_with(other)     # drive over the wreck, don't stall on it
	elif ratio >= 1.5:
		# shove it: it slides away along our heading, its driver bails
		other.apply_damage(int(v * 2.0 * ratio), driver)
		if other.has_method("shove"):
			other.shove(fwd * v * min(ratio / 4.0, 1.0) * 0.9)
		_speed *= clamp(1.0 - theirs / mine, 0.3, 0.9)
	else:
		other.apply_damage(int(v * 2.0), driver)
		_speed *= -0.25 * clamp(theirs / mine, 0.2, 1.0)
		if other.has_method("shove") and ratio > 0.6:
			other.shove(fwd * v * 0.3)


var _shove := Vector3.ZERO


## Server: this vehicle ran into something solid at `v` m/s - heard by everyone.
var _crash_ms := 0
func _crash_at(at: Vector3, v: float) -> void:
	var now := Time.get_ticks_msec()
	if v < 2.5 or now - _crash_ms < 350:
		return
	_crash_ms = now
	crashed.rpc(at, clampf((v - 2.5) / 14.0, 0.0, 1.0))


@rpc("authority", "call_local", "unreliable")
func crashed(at: Vector3, force: float) -> void:
	Sfx.play_at("crash", at, lerpf(-10.0, 5.0, force) + Tune.crash_db, 130.0)


## Server: pushed by a heavier vehicle - slide (spinning a little) and stop.
func shove(vel: Vector3) -> void:
	if driver_peer != 0:
		return
	_shove = vel
	collision_mask = 1 | 16          # slide into buildings and other cars, not through them
	_cruise = 0.0
	_speed = 0.0
	_path = PackedVector3Array()          # knocked off its route: it stays where it ends up


## Server: a light vehicle run over by a heavy one: the rider is hurt and
## thrown off, the machine falls over.
func run_over(by: Node3D) -> void:
	if not occupied or driver_peer != 0:
		return
	occupied = false
	_cruise = 0.0
	_speed = 0.0
	bail.rpc()
	var main := get_tree().current_scene
	if main.has_method("spawn_fleeing"):
		var side := global_transform.basis.x * 1.2
		main.spawn_fleeing(global_position + side, global_position, -1, by, 35)


func _apply_shove(delta: float) -> void:
	if _shove.length() < 0.1:
		_shove = Vector3.ZERO
		return
	var step := _shove * delta
	var col := move_and_collide(step)
	if col and col.get_normal().y > 0.5:
		# scraping along the street: keep sliding over it
		global_position += col.get_remainder().slide(col.get_normal())
		col = null
	rotation.y += _shove.length() * delta * 0.15
	global_position.y = _ground_at(global_position, global_position.y)
	_shove = _shove.lerp(Vector3.ZERO, min(1.0, delta * 1.5)) if not col else _shove * 0.3


## Bank with a street that slopes sideways: probe under the left and right
## wheels (the +x side up means a positive roll about the car's z axis).
const BLOCK_CHECK_S := 0.1
const PROBE_EVERY_M := 1.5
var _block_cd := randf() * BLOCK_CHECK_S
var _was_blocked := false
var _probe_at := Vector2.INF
var _probe_yaw := 0.0
var _probe_y := 0.0
var _probe_pitch := 0.0
var _probe_guess := 0.0
var _probe_roll := 0.0
static var _block_box: BoxShape3D


func _roll_to_ground(guess: float, delta: float) -> void:
	if not kind in ["car", "bus", "truck", "harvester", "lorry"]:
		return                       # two wheels / a horse: no sideways lean from the road
	var w: float = max((_box.size.x if _box else 1.8) * 0.25, 0.3)
	var right := Vector3(cos(rotation.y), 0, -sin(rotation.y))
	var yl := _ground_at(global_position - right * w, guess)
	var yr := _ground_at(global_position + right * w, guess)
	if abs(yr - yl) > Tune.vehicle_kerb_step_m:
		return                       # a kerb under one side, not a sloping street
	var roll: float = clamp(atan2(yr - yl, w * 2.0), -deg_to_rad(Tune.vehicle_max_roll_deg), deg_to_rad(Tune.vehicle_max_roll_deg))
	_probe_roll = roll
	_probe_y = max(_probe_y, (yl + yr) / 2.0)


## A standing vehicle rests on the street under its four wheels: height,
## pitch along a climbing street and roll on a cambered one.
func settle_parked() -> void:
	await get_tree().physics_frame
	await get_tree().physics_frame
	if driver_peer != 0 or not is_inside_tree():
		return
	settle_now()
	if not occupied:
		_sleep(true)


## The water the wheels throw up on a wet street: a low cloud of mist behind
## the vehicle, more the faster it goes.
static var _spray_mesh: QuadMesh
func _spray_tick(v: float) -> void:
	var street_wet: float = get_tree().current_scene.get("wet")
	var on := street_wet > 0.3 and v > 5.0 and not _wrecked and kind in ["car", "bus", "truck", "lorry", "motoboy"]
	if _spray == null:
		if not on:
			return
		if _spray_mesh == null:
			var puff := GradientTexture2D.new()
			puff.fill = GradientTexture2D.FILL_RADIAL
			puff.fill_from = Vector2(0.5, 0.5)
			puff.fill_to = Vector2(0.5, 0.0)
			puff.width = 64
			puff.height = 64
			var fade := Gradient.new()
			fade.set_color(0, Color(1, 1, 1, 1))
			fade.set_color(1, Color(1, 1, 1, 0))
			puff.gradient = fade
			var mat := StandardMaterial3D.new()
			mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
			mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
			mat.albedo_texture = puff
			mat.albedo_color = Color(0.86, 0.88, 0.9, 0.3)
			mat.vertex_color_use_as_albedo = true
			mat.billboard_mode = BaseMaterial3D.BILLBOARD_PARTICLES
			mat.billboard_keep_scale = true
			_spray_mesh = QuadMesh.new()
			_spray_mesh.size = Vector2(1.7, 1.7)
			_spray_mesh.material = mat
		var pm := ParticleProcessMaterial.new()
		pm.emission_shape = ParticleProcessMaterial.EMISSION_SHAPE_BOX
		pm.emission_box_extents = Vector3(_box.size.x * 0.42, 0.05, 0.25)
		pm.direction = Vector3(0, 1, 0.6)
		pm.spread = 28.0
		pm.initial_velocity_min = 0.8
		pm.initial_velocity_max = 2.2
		pm.gravity = Vector3(0, -1.2, 0)
		pm.scale_min = 0.5
		pm.scale_max = 1.1
		var grow := Curve.new()
		grow.add_point(Vector2(0, 0.35))
		grow.add_point(Vector2(1, 1.6))
		var grow_tex := CurveTexture.new()
		grow_tex.curve = grow
		pm.scale_curve = grow_tex
		var thin := Gradient.new()
		thin.set_color(0, Color(1, 1, 1, 1))
		thin.set_color(1, Color(1, 1, 1, 0))
		var thin_tex := GradientTexture1D.new()
		thin_tex.gradient = thin
		pm.color_ramp = thin_tex
		_spray = GPUParticles3D.new()
		_spray.amount = 70 if kind == "car" or kind == "motoboy" else 110
		_spray.lifetime = 1.1
		_spray.local_coords = false
		_spray.process_material = pm
		_spray.draw_pass_1 = _spray_mesh
		_spray.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
		_spray.position = Vector3(0, 0.2, _length * 0.42)       # at the rear wheels (the front is -Z)
		add_child(_spray)
	_spray.emitting = on
	if on:
		_spray.amount_ratio = clampf((v - 4.0) / 12.0, 0.15, 1.0) * street_wet


func _skid_sound(delta: float, street_wet: float) -> void:
	if _slide < 0.1 or _wrecked:
		if _skid != null and _skid.playing:
			_skid.volume_db -= delta * 120.0          # let go: gone in a quarter of a second
			if _skid.volume_db < -45.0:
				_skid.stop()
		return
	if _skid == null:
		if _skid_loop == null:
			_skid_loop = TYRE_SKID.duplicate()
			_skid_loop.loop_mode = AudioStreamWAV.LOOP_FORWARD
			_skid_loop.loop_end = _skid_loop.data.size() / 2
		_skid = AudioStreamPlayer3D.new()
		_skid.stream = _skid_loop
		_skid.unit_size = 9.0
		_skid.max_distance = 90.0
		add_child(_skid)
	if not _skid.playing:
		_skid.volume_db = -30.0
		_skid.play(randf() * 1.5)
	# on a wet street tyres slide with far less of a screech
	_skid.volume_db = lerpf(_skid.volume_db, linear_to_db(_slide) + Tune.skid_db - 9.0 * street_wet, min(1.0, delta * 14.0))
	_skid.pitch_scale = (0.8 if kind in ["bus", "truck", "lorry"] else 1.0) * (0.94 + 0.1 * _slide)


## A parked, empty vehicle does nothing per frame and its engine is off
## until someone gets in (set_driven).
## the driver's radio is playing: the engine steps back under the music
var radio_on := false
const RADIO_DUCK_DB := 12.0


func _sleep(on: bool) -> void:
	set_physics_process(not on and multiplayer.is_server())
	set_process(not on)
	if _engine and on:
		_engine.silence()
	if _tyres and on:
		_tyres.stop()
	if _skid and on:
		_skid.stop()
	if _spray and on:
		_spray.emitting = false


func settle_now() -> void:
	var half_l: float = (_box.size.z if _box else 4.0) * 0.35
	var half_w: float = (_box.size.x if _box else 1.8) * 0.35
	var fwd := Vector3(-sin(rotation.y), 0, -cos(rotation.y))
	var right := Vector3(cos(rotation.y), 0, -sin(rotation.y))
	var guess := global_position.y
	var yf := (_ground_at(global_position + fwd * half_l - right * half_w, guess) + _ground_at(global_position + fwd * half_l + right * half_w, guess)) / 2.0
	var yb := (_ground_at(global_position - fwd * half_l - right * half_w, guess) + _ground_at(global_position - fwd * half_l + right * half_w, guess)) / 2.0
	var yl := (_ground_at(global_position + fwd * half_l - right * half_w, guess) + _ground_at(global_position - fwd * half_l - right * half_w, guess)) / 2.0
	var yr := (_ground_at(global_position + fwd * half_l + right * half_w, guess) + _ground_at(global_position - fwd * half_l + right * half_w, guess)) / 2.0
	global_position.y = (yf + yb) / 2.0
	rotation.x = clamp(atan2(yf - yb, half_l * 2.0), -deg_to_rad(Tune.vehicle_max_pitch_deg), deg_to_rad(Tune.vehicle_max_pitch_deg))
	rotation.z = clamp(atan2(yr - yl, half_w * 2.0), -deg_to_rad(Tune.vehicle_max_roll_deg), deg_to_rad(Tune.vehicle_max_roll_deg))


func speed_kmh() -> float:
	return abs(_speed) * 3.6


## Street height under `p` (the city's ground collision), or `guess` when the
## probe finds nothing plausible (a parked car's roof, a gap).
func _ground_at(p: Vector3, guess: float) -> float:
	var space := get_world_3d().direct_space_state
	var q := PhysicsRayQueryParameters3D.create(Vector3(p.x, guess + 4.0, p.z), Vector3(p.x, guess - 12.0, p.z), 1)
	for attempt in 3:
		var hit := space.intersect_ray(q)
		if hit.is_empty():
			break
		# only the city's ground meshes (their trimesh bodies hang under the
		# MeshInstance); props such as parked cars or bins are skipped
		if hit.collider.get_parent() is MeshInstance3D:
			return hit.position.y if abs(hit.position.y - guess) < 3.0 else guess
		q.exclude = q.exclude + [hit.rid]
	return guess


## Enter the map on a street that starts at the border, as if driving in.
func _enter_from_edge() -> void:
	var entries: Array = graph.get("entries", [])
	if entries.is_empty():
		var k: int = randi() % graph["edges"].size()
		start(k, graph["edges"][k]["oneway"] or randf() < 0.5)
		return
	var pick: Array = entries.pick_random()
	# a bus comes back in where its next stop can be reached (the street graph
	# is in pieces and mostly one-way); stops no entry reaches are skipped
	var stops: Array = _line_stops()
	if kind == "bus" and not stops.is_empty():
		if _stop_i < 0:
			_stop_i = randi() % stops.size()
		for tries in stops.size():
			var target: int = stops[_stop_i][0]
			var via: Variant = _cheapest(entries, target, _dist_to_edge(target))
			if via != null:
				pick = via
				break
			_stop_i = (_stop_i + 1) % stops.size()
	_follow(pick[0], pick[1])
	global_position = _path[0]
	reset_physics_interpolation()       # a jump back in at the map's edge, not a streak across it
	_i = 1
	_speed = _cruise * 0.6
	_blocked_time = 0.0


## Something (person, robot, player, car) right in front of the bumper?
## Somebody (a player or a pedestrian) on a zebra crossing just ahead: stop
## before it and let them cross.
var _yield_cd := 0.0
var _yielding := false
func _someone_on_zebra_ahead() -> bool:
	var main := get_tree().current_scene
	var zebras: Array = main.road_graph.get("crossings", []) if main.get("road_graph") else []
	var fwd := -global_transform.basis.z
	fwd.y = 0
	fwd = fwd.normalized()
	for zb in zebras:
		var at := Vector3(zb[0], global_position.y, zb[1])
		var rel := at - global_position
		var ahead := rel.dot(fwd)
		if ahead < _length / 2.0 or ahead > _length / 2.0 + 12.0 or Vector2(rel.x - fwd.x * ahead, rel.z - fwd.z * ahead).length() > 3.5:
			continue
		for group in ["players", "civilians"]:
			for who in get_tree().get_nodes_in_group(group):
				var p: Vector3 = (who as Node3D).global_position
				# (a pedestrian: one waiting at its kerb or walking over it, or anyone
				# standing in the street there - not who walks past on the pavement)
				var near := 4.0 if group == "players" else (6.0 if who.crossing else 2.5)
				if Vector2(p.x - at.x, p.z - at.z).length() < near and absf(p.y - global_position.y) < 3.0 \
						and (group == "players" or who.is_alive()):
					return true
	return false


func _blocked() -> bool:
	var q := PhysicsShapeQueryParameters3D.new()
	if _block_box == null:
		_block_box = BoxShape3D.new()          # one shape for every car's check
		_block_box.size = Vector3(2.2, 1.4, 5.0)
	q.shape = _block_box
	var fwd := -global_transform.basis.z
	q.transform = Transform3D(global_transform.basis, global_position + fwd * (_length / 2 + 2.8) + Vector3(0, 0.8, 0))
	q.collision_mask = 2 | 4 | 16 | 32
	q.exclude = [get_rid()]
	for hit in get_world_3d().direct_space_state.intersect_shape(q, 6):
		# cyclists keep to the kerb: motor traffic passes them instead of queueing
		if kind != "cyclist" and hit.collider.get("kind") == "cyclist":
			continue
		_blocker = hit.collider
		return true
	_blocker = null
	return false


## Server: someone stands in the way - sound the horn; a pedestrian steps
## off the carriageway to the side away from the car's path.
var _blocker: Object
var _horn_cd := 0.0
func _honk_if_blocked(delta: float) -> void:
	_horn_cd -= delta
	if _blocker == null or _blocked_time < 0.8 or _horn_cd > 0 or not occupied:
		return
	if not ((_blocker as Node).is_in_group("players") or (_blocker as Node).is_in_group("civilians")):
		return
	_horn_cd = Tune.horn_interval_s * randf_range(0.75, 1.25)
	honk.rpc()
	if (_blocker as Node).has_method("step_aside"):
		var right := global_transform.basis.x
		var side: float = sign(right.dot((_blocker as Node3D).global_position - global_position))
		_blocker.step_aside(right * (side if side != 0 else 1.0))


## The driving player pressed the horn: everyone hears it, people in the way step aside.
var _player_horn_cd := 0.0
@rpc("any_peer", "call_local", "unreliable")
func request_honk() -> void:
	var sender := multiplayer.get_remote_sender_id()
	if not multiplayer.is_server() or (sender if sender != 0 else 1) != driver_peer:
		return
	var now := Time.get_ticks_msec() / 1000.0
	if now < _player_horn_cd:
		return
	_player_horn_cd = now + 0.35
	honk.rpc()
	var fwd := -global_transform.basis.z
	for c in get_tree().get_nodes_in_group("civilians"):
		var to: Vector3 = c.global_position - global_position
		if c.has_method("step_aside") and to.length() < 14.0 and to.normalized().dot(fwd) > 0.6:
			c.step_aside(global_transform.basis.x * signf(global_transform.basis.x.dot(to)))


@rpc("authority", "call_local", "unreliable")
func honk() -> void:
	var cue: String = {"bus": "horn_bus", "truck": "horn_bus", "lorry": "horn_bus", "motoboy": "horn_moto", "cyclist": "bell_bike"}.get(kind, "horn_car")
	if kind != "horse":
		Sfx.play_at(cue, global_position + Vector3(0, 1.0, 0), 2.0, 70.0)
