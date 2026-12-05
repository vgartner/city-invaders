// The carriageway (main.gd, _road_surface puts it on the map's asphalt
// meshes): the map's own asphalt texture, and over it what a street has that
// a tiled photo of one doesn't -
//  - the tile's repeat broken by the same texture read again, turned and
//    much larger, lightening and darkening it;
//  - lighter and darker stretches tens of metres across, and smaller ones;
//  - oil and tyre stains, dark and a little glossy;
//  - cracks: thin dark lines that wander, more in some stretches than others.
// All of it is placed in the world's own coordinates, so it does not repeat
// from street to street. `city_wet` (0 dry .. 1 after rain) darkens the tar
// and fills its hollows with water that mirrors the sky and the lamps.
shader_type spatial;

uniform sampler2D albedo_tex : source_color, filter_linear_mipmap_anisotropic, repeat_enable;
uniform sampler2D normal_tex : hint_normal, filter_linear_mipmap_anisotropic, repeat_enable;
uniform sampler2D rough_tex : hint_default_white, filter_linear_mipmap_anisotropic, repeat_enable;
uniform sampler2D noise_tex : filter_linear_mipmap, repeat_enable;
uniform float roughness = 0.91;
uniform float normal_scale = 1.0;
global uniform float city_wet;
global uniform float city_rain;            // how hard it rains now: rings on the puddles

varying vec3 at;

float hash(vec2 p) {
	vec3 q = fract(vec3(p.xyx) * vec3(0.1031, 0.1030, 0.0973));
	q += dot(q, q.yzx + 33.33);
	return fract((q.x + q.y) * q.z);
}

// The rings of drops falling into standing water: one drop a cell of `size`
// metres, each at its own moment; returns the slope to add to the normal.
vec2 rings(vec2 p, float size, float seed) {
	vec2 g = p / size;
	vec2 id = floor(g) + seed;
	vec2 f = fract(g) - 0.5 - (vec2(hash(id + 3.1), hash(id + 7.7)) - 0.5) * 0.5;
	float t = fract(TIME * (0.9 + 0.5 * hash(id + 1.3)) + hash(id) * 9.0);
	float d = length(f);
	float r = t * 0.42;
	float ring = sin((d - r) * 70.0) * smoothstep(0.05, 0.0, abs(d - r)) * (1.0 - t) * (1.0 - t);
	return f / max(d, 1e-3) * ring;
}

void vertex() {
	at = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
}

void fragment() {
	vec3 a = texture(albedo_tex, UV).rgb;
	// the same texture, turned 37 degrees and 3.5 times the size: its light
	// and dark against the texture's mean
	vec2 turned = mat2(vec2(0.7986, 0.6018), vec2(-0.6018, 0.7986)) * UV * 0.283;
	float mean = dot(textureLod(albedo_tex, UV, 9.0).rgb, vec3(0.333)) + 0.001;
	float large = dot(texture(albedo_tex, turned).rgb, vec3(0.333)) / mean;
	a *= mix(1.0, large, 0.55);
	vec2 p = at.xz;
	float wide = texture(noise_tex, p * 0.0113).r;
	float mid = texture(noise_tex, p * 0.061 + vec2(0.3, 0.7)).r;
	float tone = smoothstep(0.22, 0.78, wide * 0.6 + mid * 0.4);
	a *= mix(0.6, 1.32, tone);
	// the light stretches are old tar, greyer and dusty
	a = mix(a, vec3(dot(a, vec3(0.333))) * vec3(1.04, 1.0, 0.94), smoothstep(0.55, 0.9, tone) * 0.5);
	// stains
	float stain = smoothstep(0.56, 0.66, texture(noise_tex, p * 0.13 + vec2(0.37, 0.11)).r) * smoothstep(0.4, 0.55, mid);
	a *= mix(1.0, 0.5, stain);
	// cracks: the line where a slow noise crosses its middle, in the stretches a slower one picks
	// (two sets of lines at different sizes; a finer noise makes them ragged)
	float ragged = (texture(noise_tex, p * 0.41).r - 0.5) * 0.05;
	float line = min(abs(texture(noise_tex, p * 0.033 + vec2(0.11, 0.53)).r - 0.5 + ragged),
			abs(texture(noise_tex, p * 0.071 + vec2(0.71, 0.23)).r - 0.47 + ragged) * 1.6);
	float cracked = smoothstep(0.46, 0.6, texture(noise_tex, p * 0.0071 + vec2(0.5, 0.2)).r);
	float crack = (1.0 - smoothstep(0.006, 0.026, line)) * cracked;
	a *= 1.0 - 0.72 * crack;
	float rough = clamp(roughness * texture(rough_tex, UV).g * mix(1.0, 0.7, stain), 0.0, 1.0);
	// rain: wet tar is darker and shines; water stands where the street is low (the wide noise)
	float puddle = city_wet * smoothstep(0.52, 0.68, wide * 0.5 + mid * 0.5 + (city_wet - 1.0) * 0.12);
	a *= mix(1.0, 0.58, city_wet);
	ALBEDO = a;
	ROUGHNESS = mix(mix(rough, 0.42, city_wet), 0.07, puddle);
	SPECULAR = mix(0.5, 0.75, puddle);
	vec3 nm = mix(texture(normal_tex, UV).rgb, vec3(0.5, 0.5, 1.0), puddle);
	if (city_rain > 0.0 && puddle > 0.0) {
		nm.xy += (rings(p, 0.36, 0.0) + rings(p + 0.17, 0.23, 40.0)) * 0.2 * min(1.0, city_rain * 1.5) * puddle;
	}
	NORMAL_MAP = nm;
	NORMAL_MAP_DEPTH = mix(normal_scale, 1.0, puddle);
}
