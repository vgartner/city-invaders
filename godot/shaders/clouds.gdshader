// The clouds: one sheet of them high over the city, drawn on the sky behind
// everything else (a quad pinned to the far plane; main.gd, _setup_clouds).
// The view's ray meets a flattened dome, a noise texture read there at three
// sizes is the cloud, `cover` how much of the sky it takes. The side towards
// the sun is lit, the thick middle and the far side are in shade.
shader_type spatial;
render_mode unshaded, blend_mix, depth_draw_never, cull_disabled, fog_disabled, shadows_disabled;

uniform sampler2D noise : repeat_enable, filter_linear_mipmap;
uniform float cover = 0.45;                 // 0 clear .. 1 overcast
uniform vec3 lit : source_color = vec3(1.0);
uniform vec3 shade : source_color = vec3(0.6, 0.64, 0.72);
uniform vec3 sun_dir = vec3(0.0, 1.0, 0.0);  // towards the sun (or the moon)
uniform vec2 wind = vec2(0.004, 0.0015);     // the sheet's drift, texture widths a second
uniform float closed = 0.0;                 // 1: a closed deck, no blue between the clouds
uniform float opacity = 1.0;

void vertex() {
	// the far plane (reverse Z: just above 0), whatever the mesh's place
	POSITION = vec4(VERTEX.xy, 0.000001, 1.0);
}

float density(vec2 uv, float t) {
	float n = texture(noise, uv + wind * t).r * 0.58
			+ texture(noise, uv * 2.7 + vec2(0.31, 0.17) + wind * t * 1.6).r * 0.28
			+ texture(noise, uv * 7.3 + wind * t * 2.4).r * 0.14;
	return n;
}

void fragment() {
	vec2 ndc = SCREEN_UV * 2.0 - 1.0;
	vec4 v = INV_PROJECTION_MATRIX * vec4(ndc, 0.5, 1.0);
	vec3 dir = normalize((INV_VIEW_MATRIX * vec4(normalize(v.xyz / v.w), 0.0)).xyz);
	float up = dir.y;
	if (up < 0.005) {
		discard;
	}
	// a dome much wider than high: clouds crowd together towards the horizon
	vec2 uv = dir.xz / (up + 0.22) * 0.11;
	float lo = 1.0 - cover * 0.86;                 // noise sits round 0.5: full cover still has gaps of thin cloud
	float n = density(uv, TIME);
	float d = smoothstep(lo - 0.13, lo + 0.13, n);
	// a second reading a step towards the sun: more cloud there is shade here
	float towards = density(uv + normalize(sun_dir.xz + vec2(1e-4)) * 0.012, TIME);
	float dark = clamp(0.25 + d * 0.45 + (towards - n) * 3.0, 0.0, 1.0);
	// a closed deck: grey all over, its lumps only a little lighter and darker
	dark = mix(dark, clamp(0.2 + n * 1.1, 0.0, 1.0), closed);
	ALBEDO = mix(lit, shade, dark);
	ALPHA = max(d, closed) * smoothstep(0.005, 0.11, up) * opacity;
}
