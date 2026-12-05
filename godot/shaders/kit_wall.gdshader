// A generated building's wall from the facade kit (main.gd, _kit_facades):
// the kit tile's colour, normal and roughness, its height map as depth
// (steep parallax, as StandardMaterial3D does it), and behind every pane of
// glass a room - a box as deep as a room is, its walls, floor, ceiling and a
// few things in it worked out from where the eye's ray ends in it (interior
// mapping: no geometry, no texture). After dark some rooms have their lamp
// on, behind curtains drawn part of the way.
shader_type spatial;

uniform sampler2D albedo_tex : source_color, filter_linear_mipmap_anisotropic, repeat_enable;
uniform sampler2D normal_tex : hint_normal, filter_linear_mipmap_anisotropic, repeat_enable;
uniform sampler2D rough_tex : hint_roughness_g, filter_linear_mipmap_anisotropic, repeat_enable;
uniform sampler2D height_tex : hint_default_white, filter_linear_mipmap, repeat_enable;
uniform vec3 albedo_color : source_color = vec3(1.0);
uniform float normal_scale = 1.0;
uniform float height_scale = 10.0;        // StandardMaterial3D's heightmap_scale
uniform int layers_min = 8;               // 0: no depth at all
uniform int layers_max = 24;
uniform float glass_level = 0.459;        // the glass in the height map (bake_facades.py: 0.18 m behind the wall)
uniform vec2 cells = vec2(2.0, 2.0);      // rooms across and up one tile: a bay, a storey
uniform vec3 room_m = vec3(3.0, 3.2, 4.5);   // a room: across, up, deep
uniform float shop = 0.0;                 // 1: the street storey's shop - deeper, lit all evening
global uniform float city_night;          // 0 day .. 1 night (open_world.gd)

varying float wall_seed;

float hash(vec2 p) {
	vec3 q = fract(vec3(p.xyx) * vec3(0.1031, 0.1030, 0.0973));
	q += dot(q, q.yzx + 33.33);
	return fract((q.x + q.y) * q.z);
}

void vertex() {
	// the same for the whole wall: its plane (the walls of a map are one mesh
	// a material, so there is nothing else to tell two buildings apart)
	vec3 n = normalize(NORMAL);
	wall_seed = hash(vec2(floor(dot(VERTEX, n) * 2.0 + 0.37), floor(atan(n.z, n.x) * 40.0)));
}

// The room behind the pane: `p` where the ray enters (metres: across, down
// from the ceiling), `d` its direction (z < 0 is into the room). Returns the
// colour there by day; `lamp` how much of the room's own lamp reaches it.
vec3 room(vec2 p, vec3 d, vec2 id, out float lamp) {
	vec3 size = room_m;
	size.z *= mix(1.0, 1.6, shop);
	vec3 o = vec3(p, 0.0);
	vec3 t3 = vec3(
			d.x > 0.0 ? (size.x - o.x) / d.x : -o.x / min(d.x, -1e-4),
			d.y > 0.0 ? (size.y - o.y) / d.y : -o.y / min(d.y, -1e-4),
			size.z / max(-d.z, 1e-4));
	float t = min(t3.x, min(t3.y, t3.z));
	vec3 h = o + d * t;                           // where it ends: x across, y down, z back (negative)
	float r1 = hash(id + 3.1), r2 = hash(id + 17.7), r3 = hash(id + 41.3);
	// the walls: a paint of the room's own, a home's warm or a shop's white
	vec3 paint = mix(mix(vec3(0.78, 0.72, 0.62), vec3(0.62, 0.70, 0.72), r1), vec3(0.80, 0.66, 0.58), r2 * r2);
	paint = mix(paint, vec3(0.86, 0.86, 0.84), shop);
	vec3 c;
	if (t == t3.z) {
		c = paint;
		vec2 q = vec2(h.x / size.x, h.y / size.y);
		// against the back wall: a cupboard or shelves, a picture, a door
		float furn = step(0.55 + 0.2 * r3, q.y) * step(0.12, q.x) * step(q.x, 0.55 + 0.3 * r1);
		c = mix(c, mix(vec3(0.32, 0.22, 0.15), vec3(0.55, 0.52, 0.48), r2), furn);
		float shelf = shop * step(0.2, q.y) * step(fract(q.y * 5.0), 0.12);
		c = mix(c, vec3(0.3), shelf);
		float goods = shop * step(0.2, q.y) * step(0.12, fract(q.y * 5.0)) * step(0.35, hash(floor(vec2(q.x * 14.0, q.y * 5.0)) + id));
		c = mix(c, 0.35 + 0.5 * vec3(hash(floor(vec2(q.x * 14.0, q.y * 5.0)) + id + 1.0), r2, r1), goods * 0.8);
		float pic = (1.0 - shop) * step(0.62, q.x) * step(q.x, 0.86) * step(0.22, q.y) * step(q.y, 0.45) * step(0.4, r3);
		c = mix(c, vec3(0.2 + 0.5 * r1, 0.3, 0.25 + 0.4 * r2), pic);
	} else if (t == t3.y) {
		// the ceiling, white, or the floor: boards, a shop's pale tiles
		vec3 boards = vec3(0.42, 0.29, 0.18) * (0.85 + 0.15 * step(0.5, fract(h.x * 4.0)));
		vec3 tiles = vec3(0.7) * (0.9 + 0.1 * step(0.5, fract(h.x * 2.0) + fract(h.z * 2.0) * 0.0));
		c = d.y > 0.0 ? mix(boards, tiles, shop) : vec3(0.88);
	} else {
		c = paint * 0.82;
	}
	// the lamp hangs in the middle of the ceiling: near it is bright
	vec3 lamp_at = vec3(size.x * 0.5, 0.25, -size.z * 0.45);
	lamp = 1.0 / (1.0 + 0.35 * dot(h - lamp_at, h - lamp_at));
	// by day the light comes through the pane and fades into the room
	return c * mix(0.5, 0.16, clamp(-h.z / size.z, 0.0, 1.0));
}

void fragment() {
	vec2 uv = UV;
	vec3 view_ts = normalize(normalize(-VERTEX) * mat3(TANGENT, -BINORMAL, NORMAL));
	if (layers_min > 0) {
		float n_layers = mix(float(layers_max), float(layers_min), abs(view_ts.z));
		float layer = 1.0 / n_layers;
		vec2 delta = view_ts.xy * height_scale * 0.01 / n_layers;
		float depth = 1.0 - texture(height_tex, uv).r;
		float cur = 0.0;
		for (int i = 0; i < layers_max && cur < depth; i++) {
			uv -= delta;
			depth = 1.0 - texture(height_tex, uv).r;
			cur += layer;
		}
		vec2 prev = uv + delta;
		float after = depth - cur;
		float before = (1.0 - texture(height_tex, prev).r) - cur + layer;
		uv = mix(uv, prev, after / (after - before));
	}
	vec3 base = texture(albedo_tex, uv).rgb * albedo_color;
	float rough = texture(rough_tex, uv).g;
	ALBEDO = base;
	ROUGHNESS = rough;
	NORMAL_MAP = texture(normal_tex, uv).rgb;
	NORMAL_MAP_DEPTH = normal_scale;
	float glass = (1.0 - smoothstep(0.02, 0.035, abs(texture(height_tex, uv).r - glass_level))) * step(0.5, cells.x);
	if (glass > 0.0) {
		vec2 cell = uv * cells;
		vec2 id = floor(cell) + wall_seed * 977.0;
		vec2 f = fract(cell);
		float lamp;
		// tangent space is metres: x along the wall, y down it, z out of it
		vec3 inside = room(f * room_m.xy, -view_ts, id, lamp);
		float r1 = hash(id + 7.7), r2 = hash(id + 29.3), r3 = hash(id + 53.9);
		// curtains from the sides, drawn as far as whoever lives there left them; some shut
		float open_w = shop > 0.5 ? 1.0 : (r1 < 0.18 ? 0.0 : 0.25 + 0.7 * r2);
		float curtain = step(open_w * 0.5, abs(f.x - 0.5) * (1.0 + 0.06 * sin(f.x * 90.0)));
		vec3 cloth = mix(vec3(0.82, 0.78, 0.68), vec3(0.55, 0.62, 0.66), r3) * (0.85 + 0.15 * sin(f.x * 90.0));
		// who has the lamp on: more than half the homes in the evening, every other shop window
		float lit = step(shop > 0.5 ? 0.45 : 0.42, r3 * 0.6 + r1 * 0.4) * city_night;
		vec3 glow = mix(vec3(1.0, 0.74, 0.42), vec3(0.95, 0.93, 0.85), shop > 0.5 ? 0.8 : step(0.75, r2));
		vec3 day = mix(inside, cloth * 0.55, curtain);
		// the pane is glass: dark and smooth, the sky and the street in it
		ALBEDO = mix(base, day * mix(1.0, 0.25, city_night), glass);
		ROUGHNESS = mix(rough, 0.06, glass);
		SPECULAR = mix(0.5, 0.7, glass);
		// the lamp's light on what the eye sees in the room; a drawn curtain glows dimly with it
		vec3 lamp_light = mix(inside * (1.5 + 7.0 * lamp), cloth * 0.42, curtain) * glow;
		EMISSION = lamp_light * lit * glass * 0.55;      // (a night phase exposes the picture more than the day)
	}
}
