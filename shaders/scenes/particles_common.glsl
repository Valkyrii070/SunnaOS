// Huginn OS layered live wallpapers: what every scene's particle layer shares. A scene's particle file adds
// `vec4 particles(vec2 p, float t)`, returning premultiplied colour; particles_main.glsl goes after it. Build like the
// live wallpapers: this file + the scene's .particles.frag + particles_main.glsl, through qsb.
#version 440
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    float time;      // seconds of motion, as LiveWallpaper.qml keeps it
    float day;       // 0 at night … 1 by day
    vec2 res;        // the size, in pixels
    vec4 tintA;
    vec4 tintB;
    vec4 glowA;      // the realm's glow pair (Sunna: #FFB547, #FF6F7D)
    vec4 glowB;
    vec3 sun;        // x across the sky, y height above the horizon (-0.3 … 0.6), z 0 morning … 1 evening
    vec3 shiftBG;    // how far the background, the midground and the foreground have slid (xy, scene units, height = 1)
    vec3 shiftMG;    // and how far each is zoomed in (z, 1 = not at all), so effects that belong to a layer (puddle rings,
    vec3 shiftFG;    // waterfalls, the sun's path on the water) stay in their place on it
    vec2 zoomAt;      // the point the view moves in toward, in scene units
    float fit;       // how much larger than the scene units the layers are shown (wider screens than 16:10: width / height / 1.6)
};

// smoothstep, defined for edges either way round (GLSL leaves smoothstep(a, b, x) with a > b undefined)
float ss(float a, float b, float x) { float t = clamp((x - a) / (b - a), 0.0, 1.0); return t * t * (3.0 - 2.0 * t); }
float hash11(float p) { p = fract(p * 0.1031); p *= p + 33.33; p *= p + p; return fract(p); }
float hash12(vec2 p) { vec3 p3 = fract(vec3(p.xyx) * 0.1031); p3 += dot(p3, p3.yzx + 33.33); return fract((p3.x + p3.y) * p3.z); }
vec2 hash22(vec2 p) { vec3 p3 = fract(vec3(p.xyx) * vec3(0.1031, 0.1030, 0.0973)); p3 += dot(p3, p3.yzx + 33.33); return fract((p3.xx + p3.yz) * p3.zy); }
float noise1(float x) { float i = floor(x); float f = fract(x); return mix(hash11(i), hash11(i + 1.0), f * f * (3.0 - 2.0 * f)); }
float noise(vec2 p) {
    vec2 i = floor(p); vec2 f = fract(p); vec2 u = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash12(i), hash12(i + vec2(1.0, 0.0)), u.x), mix(hash12(i + vec2(0.0, 1.0)), hash12(i + vec2(1.0, 1.0)), u.x), u.y);
}
float fbm1(float x) { float v = 0.0; float a = 0.5; for (int i = 0; i < 5; i++) { v += a * noise1(x); x = x * 2.03 + 17.0; a *= 0.5; } return v; }
float fbm(vec2 p) { float v = 0.0; float a = 0.5; for (int i = 0; i < 5; i++) { v += a * noise(p); p = mat2(1.6, 1.2, -1.2, 1.6) * p + 3.1; a *= 0.5; } return v; }
// A skyline: soft hills (sharp 0) to steep peaks (sharp 1), about 0…1 high. `octaves` 5 for the outline, fewer
// for a smoother version of the same line (the lit and shaded faces of a range).
float ridgeN(float x, float sharp, int octaves) {
    float v = 0.0; float a = 0.5;
    for (int i = 0; i < 5; i++) {
        if (i >= octaves) break;
        float n = noise1(x); v += a * mix(n, 1.0 - abs(n * 2.0 - 1.0), sharp); x = x * 2.1 + 5.3; a *= 0.5;
    }
    return (v - 0.47) * 1.8 + 0.5;
}
float ridge(float x, float sharp) { return ridgeN(x, sharp, 5); }
// Stars: one in `density` of a grid's cells, each its own size, twinkling at its own pace.
float stars(vec2 p, float t, float density) {
    vec2 g = p * 70.0; vec2 id = floor(g); vec2 f = fract(g) - 0.5;
    float h = hash12(id);
    vec2 o = (hash22(id) - 0.5) * 0.7;
    float size = mix(0.04, 0.10, hash12(id + 4.7));
    float d = length(f - o);
    float tw = 0.65 + 0.35 * sin(t * (0.7 + 2.0 * hash12(id + 2.3)) + h * 50.0);
    return step(1.0 - density, h) * (ss(size, size * 0.15, d) + 0.18 * ss(size * 3.5, 0.0, d)) * tw * mix(0.35, 1.0, hash12(id + 9.9));
}
float px() { return 1.0 / max(res.y, 1.0); }


// ---- The Sunna family: one sun, shared by every scene ----------------------------------------------------------
// `sun` says where the real sun is: x across the sky (scene units, -0.8 … 0.8), y its height above the horizon line
// (-0.3 well below … 0.6 noon), z 0 in the morning … 1 in the evening (dawn is pinker, dusk warmer).
// huginn_sun.py already knows sunrise and sunset; it would set this alongside `day`.

float discK = 1.0;                                                            // 0 while drawing a reflection
float nightK()  { return ss(-0.02, -0.16, sun.y); }                          // 1 once it is properly dark
float goldenK() { return ss(-0.10, 0.0, sun.y) * ss(0.30, 0.06, sun.y); }   // 1 while the sun is low
float highK()   { return ss(0.12, 0.45, sun.y); }                           // 1 in the middle of the day

vec3 ramp(float h, vec3 night, vec3 blue, vec3 gold, vec3 morning, vec3 noon) {
    vec3 c = mix(night, blue, ss(-0.20, -0.07, h));
    c = mix(c, gold, ss(-0.07, 0.04, h));
    c = mix(c, morning, ss(0.10, 0.28, h));
    return mix(c, noon, ss(0.28, 0.50, h));
}
// the sky's colour straight up, and along the horizon
vec3 zenithCol() {
    return ramp(sun.y, vec3(0.025, 0.035, 0.09), vec3(0.10, 0.12, 0.28), mix(vec3(0.22, 0.27, 0.50), vec3(0.24, 0.22, 0.46), sun.z),
                vec3(0.30, 0.48, 0.76), vec3(0.33, 0.56, 0.84));
}
vec3 horizonCol() {
    return ramp(sun.y, vec3(0.09, 0.08, 0.17), mix(vec3(0.62, 0.42, 0.55), vec3(0.70, 0.36, 0.38), sun.z),
                mix(vec3(1.00, 0.74, 0.58), vec3(1.00, 0.62, 0.40), sun.z), vec3(0.88, 0.90, 0.92), vec3(0.83, 0.90, 0.95));
}
// the colour of sunlight (or moonlight) falling on things
vec3 lightCol() {
    vec3 low = mix(glowA.rgb, glowB.rgb, 0.25 + 0.35 * sun.z);
    vec3 c = mix(vec3(0.30, 0.36, 0.55) * 0.55, low * 1.15, ss(-0.08, 0.0, sun.y));
    return mix(c, vec3(1.05, 1.0, 0.94), ss(0.12, 0.40, sun.y));
}

vec2 sunPos(float hz) { return vec2(sun.x, hz + sun.y); }
vec2 moonPos(float hz) { return vec2(0.30, hz + 0.50); }

// the space scenes' sky, and a bright star with soft spikes
float dayK() { return ss(-0.14, 0.30, sun.y); }
vec3 spaceBg(vec2 p, float t) {
    float dk = dayK();
    vec3 top = mix(vec3(0.008, 0.009, 0.024), vec3(0.055, 0.055, 0.150), dk);
    vec3 bot = mix(vec3(0.026, 0.012, 0.034), vec3(0.150, 0.080, 0.190), dk);
    vec3 col = mix(bot, top, ss(-0.1, 1.1, p.y + p.x * 0.2));
    vec2 q = p * 1.8 + vec2(t * 0.0015, 0.0);
    float dust = fbm(q + vec2(fbm(q * 0.8 + 4.0), fbm(q * 0.8 + 9.0)) * 1.2);
    col += mix(glowB.rgb * 0.8, vec3(0.32, 0.30, 0.70), ss(-0.6, 0.6, p.x)) * ss(0.45, 0.90, dust) * mix(0.035, 0.10, dk);
    col += stars(p, t, 0.05) * vec3(0.82, 0.88, 1.0) * mix(1.0, 0.65, dk);
    col += stars(p * 1.9 + 3.1, t, 0.10) * vec3(0.75, 0.80, 0.95) * mix(0.55, 0.25, dk);
    col += stars(p * 0.55 + 7.7, t * 0.7, 0.025) * vec3(1.0, 0.92, 0.82) * 0.9;
    return col;
}
// a bright star with soft four-point spikes
vec3 spikeStar(vec2 p, vec2 c, float s, vec3 tint) {
    vec2 d = abs(p - c);
    float core = exp(-length(p - c) / (s * 0.25));
    float spike = exp(-d.x / (s * 0.04)) * exp(-d.y / (s * 1.2)) + exp(-d.y / (s * 0.04)) * exp(-d.x / (s * 1.2));
    return tint * (core * 1.2 + spike * 0.35 + exp(-length(p - c) / s) * 0.15);
}


// premultiplied colour, painted over what is already there
vec4 overP(vec4 P, vec3 c, float a) { return vec4(c * a, a) + P * (1.0 - a); }
mat2 rot2(float a) { float c = cos(a), s = sin(a); return mat2(c, -s, s, c); }
// the point of a sliding layer's own picture that is showing at screen point p
vec2 layerPoint(vec2 p, vec3 shift) {
    vec2 q = vec2(0.0, 0.5) + (p - shift.xy - vec2(0.0, 0.5)) / max(fit, 1e-3);
    return zoomAt + (q - zoomAt) / max(shift.z, 1e-3);       // zoomed in about zoomAt as the view moves in
}
// part of a layer's slide and zoom, for things that sit between two depths
vec3 partShift(vec3 s, float k) { return vec3(s.xy * k, 1.0 + (s.z - 1.0) * k); }

// faint dust drifting close to you, in front of everything, out of focus: the space scenes' foreground
vec3 spaceDust(vec2 p, float t) {
    vec3 c = vec3(0.0);
    for (int j = 0; j < 2; j++) {
        float fj = float(j);
        vec2 q = layerPoint(p, partShift(shiftFG, 0.7 + 0.3 * fj)) * (6.0 - fj * 2.0) + vec2(t * (0.006 + fj * 0.004), t * 0.003) + fj * 7.3;
        vec2 id = floor(q);
        float h = hash12(id);
        vec2 o = fract(q) - 0.5 - (hash22(id) - 0.5) * 0.7;
        float r = 0.035 + fj * 0.03;
        float speck = step(0.86, h) * exp(-dot(o, o) / (r * r)) * (0.6 + 0.4 * sin(t * (0.3 + h) + h * 20.0));
        c += mix(vec3(0.70, 0.78, 1.0), glowA.rgb, 0.35 * hash11(h * 9.0)) * speck * (0.10 + 0.06 * fj) * mix(1.0, 0.6, dayK());
    }
    return c;
}
