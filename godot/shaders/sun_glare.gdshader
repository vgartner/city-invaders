// The sun in the eye (or the lens): what looking towards it does to the
// picture. A quad over the whole view, added to it (main.gd, _setup_sun_glare):
// a white-hot core, a glow round it, a wide veil that washes the sky out, a
// star of thin rays, and three faint reflections on the line from the sun
// through the middle of the picture. `amount` is how much of the sun is in
// sight - main.gd casts rays at it, so it goes out behind a building.
shader_type spatial;
render_mode unshaded, blend_add, depth_test_disabled, depth_draw_never, cull_disabled, fog_disabled, shadows_disabled;

uniform vec3 sun_dir = vec3(0.0, 1.0, 0.0);   // towards the sun
uniform vec3 tint : source_color = vec3(1.0, 0.95, 0.85);
uniform float amount = 0.0;                   // 0 hidden .. 1 the whole disc in sight
uniform float rays = 1.0;                     // the star's strength
uniform float ghosts = 1.0;                   // the reflections' strength

varying flat vec2 sun_uv;
varying flat float sun_front;

void vertex() {
	vec3 v = (VIEW_MATRIX * vec4(sun_dir, 0.0)).xyz;
	vec4 clip = PROJECTION_MATRIX * vec4(v * 1000.0, 1.0);
	sun_uv = clip.xy / max(clip.w, 1e-5) * 0.5 + 0.5;
	sun_front = -v.z;
	POSITION = vec4(VERTEX.xy, 0.5, 1.0);
}

float ring(vec2 d, float size) {
	float x = length(d) / size;
	return smoothstep(1.0, 0.8, x) * (0.5 + 0.5 * smoothstep(0.4, 0.95, x));
}

void fragment() {
	float k = amount * smoothstep(0.0, 0.15, sun_front);
	if (k < 0.003) {
		discard;
	}
	vec2 asp = vec2(VIEWPORT_SIZE.x / VIEWPORT_SIZE.y, 1.0);
	vec2 d = (SCREEN_UV - sun_uv) * asp;          // in picture heights
	float r = length(d);
	// the core, its glow, and the veil over a third of the picture
	float light = smoothstep(0.028, 0.01, r) * 8.0 + exp(-r * 24.0) * 2.2 + exp(-r * 6.5) * 1.1 + exp(-r * 2.0) * 0.4;
	// the star: three blades, six thin rays that fade along their length
	float star = 0.0;
	if (r < 0.24) {
		for (int i = 0; i < 3; i++) {
			float a = 0.42 + float(i) * 1.0472;
			vec2 along = vec2(cos(a), sin(a));
			float l = abs(dot(d, along));
			float w = abs(dot(d, vec2(-along.y, along.x)));
			float fade = max(0.0, 1.0 - l / 0.24);
			star += fade * fade * exp(-w * w / (0.000003 + l * l * 0.0006));
		}
		star *= 0.4 * rays * smoothstep(0.004, 0.02, r);
	}
	// reflections between the lens's glasses, on the line through the middle
	vec2 axis = vec2(0.5) - sun_uv;
	vec3 refl = vec3(0.4, 0.8, 0.5) * ring((SCREEN_UV - (sun_uv + axis * 1.5)) * asp, 0.03) * 0.07
			+ vec3(0.7, 0.4, 0.85) * ring((SCREEN_UV - (sun_uv + axis * 2.15)) * asp, 0.075) * 0.04
			+ vec3(1.0, 0.65, 0.35) * ring((SCREEN_UV - (sun_uv + axis * 0.6)) * asp, 0.018) * 0.06;
	ALBEDO = tint * ((light + star) + refl * ghosts) * k;
}
