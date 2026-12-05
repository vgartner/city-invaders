class_name TrafficLights
## Traffic lights. A signal pole of the street furniture (props.gd, from
## OpenStreetMap's highway=traffic_signals) takes the junction of the street
## graph nearest to it; a junction with a pole is signalled, and every
## approach to it is in one of two phases: along the junction's axis or
## across it. Each phase has 16 s of green and 3 s of amber, then red while
## the other one goes, with a second of red for all in between.
##
## Nothing travels over the network: the state is worked out from the clock
## and the junction's place, the same on every peer. The server's cars read
## it (car.gd stops them STOP_BACK before the junction on red, and on amber
## when they still can), every peer's poles show it.

const CYCLE := 40.0
const GREEN := 16.0
const AMBER := 3.0
const SNAP_M := 34.0         # a pole takes a junction no farther than this
const STOP_BACK := 7.5       # the stop line, metres before the junction's middle
enum { GO, CAUTION, STOP }


static func now() -> float:
	return Time.get_unix_time_from_system()


## A junction's own number, from where it is (the graph's indices differ
## from peer to peer as the open world's tiles come and go).
static func key_of(node: Array) -> Vector2i:
	return Vector2i(roundi(node[0]), roundi(node[1]))


static func state(key: Vector2i, phase: int, t: float) -> int:
	var offset: float = float(posmod(key.x * 7919 + key.y * 104729, 997)) / 997.0 * CYCLE
	var u: float = fposmod(t + offset - (CYCLE / 2.0 if phase == 1 else 0.0), CYCLE)
	return GO if u < GREEN else (CAUTION if u < GREEN + AMBER else STOP)


## 0 along the junction's axis, 1 across it.
static func phase_of(axis: Vector2, heading: Vector2) -> int:
	return 0 if absf(axis.dot(heading.normalized())) > 0.707 else 1


## Server, a car `heading` for the junction `node`: GO, CAUTION, STOP, or -1
## where there is no signal.
static func approach(graph: Dictionary, node: int, heading: Vector2) -> int:
	var signals: Dictionary = graph.get("signals", {})
	if signals.is_empty() or node < 0 or node >= (graph["nodes"] as Array).size():
		return -1
	var key := key_of(graph["nodes"][node])
	if not signals.has(key):
		return -1
	return state(key, phase_of(signals[key], heading), now())


## A pole at `pos`: the junction it takes and the approach it stands by -
## {"key", "phase", "yaw"} (yaw: its lamps face the traffic that comes in),
## empty when no junction is near. Marks the junction as signalled.
static func bind(graph: Dictionary, pos: Vector3) -> Dictionary:
	var nodes: Array = graph.get("nodes", [])
	var at := Vector2(pos.x, pos.z)
	var best := -1
	var best_d := SNAP_M
	for i in nodes.size():
		var d := at.distance_to(Vector2(nodes[i][0], nodes[i][1]))
		if d < best_d:
			best_d = d
			best = i
	if best < 0:
		return {}
	var centre := Vector2(nodes[best][0], nodes[best][1])
	# the ways in: the direction each one leaves the junction by
	var ways: Array[Vector2] = []
	var all: Array[Vector2] = []
	for e in graph["edges"]:
		var pts: Array = e["pts"]
		if pts.size() < 2:
			continue
		for end in [0, 1]:
			if int(e["a"] if end == 0 else e["b"]) != best:
				continue
			var p: Array = pts[1] if end == 0 else pts[pts.size() - 2]
			var out := (Vector2(p[0], p[1]) - centre).normalized()
			all.append(out)
			if end == 1 or not e["oneway"]:          # (a one-way street only comes in at its far end)
				ways.append(out)
	if ways.is_empty():
		return {}
	var signals: Dictionary = graph.get_or_add("signals", {})
	var key := key_of(nodes[best])
	if not signals.has(key):
		# the axis: one of the streets, the same one on every peer
		var axis := all[0]
		for o in all:
			if Vector2i(roundi(o.x * 100.0), roundi(o.y * 100.0)) > Vector2i(roundi(axis.x * 100.0), roundi(axis.y * 100.0)):
				axis = o
		signals[key] = axis
	# the pole's approach: the way in whose line passes nearest to it
	var mine := ways[0]
	var near := INF
	for o in ways:
		var along := (at - centre).dot(o)
		var off := ((at - centre) - o * along).length() + (0.0 if along > 0.0 else 50.0)
		if off < near:
			near = off
			mine = o
	return {"key": key, "phase": phase_of(signals[key], mine), "yaw": atan2(mine.x, mine.y)}
