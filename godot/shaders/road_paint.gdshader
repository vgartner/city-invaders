// The paint on the carriageway - lane lines, stop lines, zebra crossings
// (main.gd, _road_surface puts it on the map's paint meshes): the map's flat
// colour, worn. Tyres and years take the paint off in flakes, more in some
// stretches than in others; what is left is uneven and a little dirty. Placed
// in world coordinates from the asphalt's noise texture, so no two lines wear
// alike. Wet (`city_wet`), the paint darkens and shines like the tar round it.
shader_type spatial;
render_mode depth_draw_opaque;

uniform sampler2D albedo_tex : source_color, filter_linear_mipmap, repeat_enable;
uniform vec3 albedo_color : source_color = vec3(1.0);
uniform sampler2D noise_tex : filter_linear_mipmap, repeat_enable;
global uniform float city_wet;

varying vec3 at;

void vertex() {
	at = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
}

void fragment() {
	vec2 p = at.xz;
	float worn = smoothstep(0.35, 0.72, texture(noise_tex, p * 0.019 + vec2(0.21, 0.67)).r);
	float flake = texture(noise_tex, p * 0.83).r * 0.65 + texture(noise_tex, p * 2.9 + vec2(0.4, 0.1)).r * 0.35;
	float keep = smoothstep(-0.04, 0.04, flake - mix(0.2, 0.52, worn));
	vec3 c = texture(albedo_tex, UV).rgb * albedo_color;
	c *= mix(0.68, 1.0, texture(noise_tex, p * 0.23 + vec2(0.9, 0.3)).r) * mix(1.0, 0.82, worn);
	ALBEDO = c * mix(1.0, 0.72, city_wet);
	ROUGHNESS = mix(0.75, 0.3, city_wet);
	ALPHA = keep;
	ALPHA_SCISSOR_THRESHOLD = 0.5;
}
