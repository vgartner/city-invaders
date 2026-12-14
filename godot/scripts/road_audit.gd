extends RefCounted

## Uniform horizontal arc-length samples, independent of input vertex density.
static func samples(points: Array, step: float) -> Array:
	var out: Array = []
	if step <= 0.0 or not is_finite(step):
		return out
	var travelled := 0.0
	var next := 0.0
	var last: Dictionary = {}
	for i in range(1, points.size()):
		var a := Vector3(float(points[i-1][0]), float(points[i-1][2]) if points[i-1].size() > 2 else 0.0, float(points[i-1][1]))
		var b := Vector3(float(points[i][0]), float(points[i][2]) if points[i].size() > 2 else 0.0, float(points[i][1]))
		var delta := Vector3(b.x-a.x, 0, b.z-a.z)
		var length := delta.length()
		if length < 0.000001:
			continue
		var side := (delta/length).cross(Vector3.UP)
		while next < travelled + length - 0.000001:
			var t := clampf((next-travelled)/length, 0, 1)
			out.append({"at": a.lerp(b,t), "distance": next, "side": side})
			next += step
		travelled += length
		last = {"at": b, "distance": travelled, "side": side}
	if not last.is_empty() and (out.is_empty() or float(out[-1].distance) < travelled-0.000001):
		out.append(last)
	return out


## Compare measured height with the intended road profile. Grade uses the
## actual measured height; bumps use residuals so a natural hill stays a hill.
static func profile(samples_in: Array, max_step: float, max_dent: float, max_grade: float) -> Array:
	var out: Array = []
	var previous: Dictionary = {}
	var older: Dictionary = {}
	for q: Dictionary in samples_in:
		if not q.has("height"):
			previous = {}
			older = {}
			continue
		if not previous.is_empty():
			var ds: float = q.distance-previous.distance
			if ds <= 0.000001:
				continue
			var dy: float = q.height-previous.height
			var expected: float = q.at.y-previous.at.y
			var residual := dy-expected
			if absf(residual) > max_step:
				out.append({"kind":"step", "at":q.at, "value":residual})
			if absf(dy/ds) > max_grade:
				out.append({"kind":"steep", "at":q.at, "value":dy/ds})
			if not older.is_empty():
				var span: float = q.distance-older.distance
				var fraction: float = (previous.distance-older.distance)/span
				var error_a: float = older.height-older.at.y
				var error_b: float = q.height-q.at.y
				var dent: float = (previous.height-previous.at.y)-lerpf(error_a,error_b,fraction)
				if absf(dent) > max_dent:
					out.append({"kind":"dent", "at":previous.at, "value":dent})
		older = previous
		previous = q
	return out


## A single edge ray may miss numerically. Keep that diagnostic distinct
## from an unsupported patch; never manufacture a centre height from it.
static func supported_edge(probes: Array) -> bool:
	if probes.size() != 4:
		return false
	var low := INF
	var high := -INF
	for q: Dictionary in probes:
		if not q.has("y") or q.has("blocked"):
			return false
		low = minf(low,float(q.y))
		high = maxf(high,float(q.y))
	return high-low <= 0.02
