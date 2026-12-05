class_name EngineSound
extends Node3D
## A vehicle's engine: loops of a modelled engine at a few speeds (rpm), made
## by tools/assets/gen_engine.py, each with the throttle open ("on") and shut
## ("off"). `drive` plays the two loops next to the engine's speed, each
## pitched to it, crossfaded at equal power; and, for the vehicle the player
## drives (`full`), the on loops against the off loops with the driver's foot.
## The traffic has the on loops only - two voices a vehicle at most.

const BANK := {
	"car": [850, 1700, 3000, 4600, 6200],
	"heavy": [600, 1000, 1500, 2100, 2700],
	"moto": [1300, 2600, 4200, 6000, 8000],
}
const OFF_LEVEL := 0.8          # the off loops against the on loops

var engine := "car"
var full := false               # the off loops too: the vehicle the player drives
var tone := 1.0                 # this vehicle's own pitch (no two alike)
var unit_size := 6.0
var max_distance := 60.0
var rpm := 0.0                  # what it plays now

var _voices := {}               # "on" / "off" -> [AudioStreamPlayer3D per loop]
var _level := {}                # player -> its level now (linear)
static var _streams := {}


static func _stream(path: String) -> AudioStreamWAV:
	if not _streams.has(path):
		var st: AudioStreamWAV = (load(path) as AudioStreamWAV).duplicate()
		st.loop_mode = AudioStreamWAV.LOOP_FORWARD
		st.loop_end = st.data.size() / 2          # 16 bit mono
		_streams[path] = st
	return _streams[path]


func idle_rpm() -> float:
	return BANK[engine][0]


func top_rpm() -> float:
	return BANK[engine][-1]


func _bank(side: String) -> Array:
	if not _voices.has(side):
		var players := []
		for r in BANK[engine]:
			var p := AudioStreamPlayer3D.new()
			p.stream = _stream("res://assets/audio/engine/engine_%s_%d_%s.wav" % [engine, r, side])
			p.volume_db = -60.0
			add_child(p)
			players.append(p)
			_level[p] = 0.0
		_voices[side] = players
	return _voices[side]


## Every frame: the engine turns at `to_rpm`, the driver's foot is `foot`
## down (0..1), the whole at `db`.
func drive(to_rpm: float, foot: float, db: float, delta: float) -> void:
	var loops: Array = BANK[engine]
	rpm = clampf(to_rpm, loops[0] * 0.6, loops[-1] * 1.12)
	var a := 0
	while a < loops.size() - 1 and loops[a + 1] <= rpm:
		a += 1
	var b: int = mini(a + 1, loops.size() - 1)
	var mix := 0.0
	if b != a:
		mix = clampf(log(rpm / loops[a]) / log(float(loops[b]) / loops[a]), 0.0, 1.0)
	var on := 1.0
	if full:
		on = sqrt(lerpf(0.06, 1.0, clampf(foot, 0.0, 1.0)))
	_side(_bank("on"), a, b, mix, on, db, delta)
	if full or _voices.has("off"):
		_side(_bank("off"), a, b, mix, sqrt(1.0 - on * on) * OFF_LEVEL if full else 0.0, db, delta)


func _side(players: Array, a: int, b: int, mix: float, gain: float, db: float, delta: float) -> void:
	for i in players.size():
		var p: AudioStreamPlayer3D = players[i]
		var want := 0.0
		if i == a and i == b:
			want = gain
		elif i == a:
			want = gain * cos(mix * PI * 0.5)
		elif i == b:
			want = gain * sin(mix * PI * 0.5)
		var now: float = move_toward(_level[p], want, delta * 6.0)
		_level[p] = now
		if now < 0.002:
			if p.playing:
				p.stop()
			continue
		p.pitch_scale = clampf(rpm / BANK[engine][i], 0.4, 2.5) * tone
		p.volume_db = db + linear_to_db(now)
		p.unit_size = unit_size
		p.max_distance = max_distance
		if not p.playing:
			p.play(randf() * p.stream.get_length())


func silence() -> void:
	for side in _voices:
		for p in _voices[side]:
			(p as AudioStreamPlayer3D).stop()
			_level[p] = 0.0
