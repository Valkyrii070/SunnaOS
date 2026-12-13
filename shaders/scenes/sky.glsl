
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

// the sky above a horizon at hz: gradient, the sun's glow, its disc, the moon and stars, and thin clouds
vec3 skyAt(vec2 p, float t, float hz, float cloudy) {
    float up = max(p.y - hz, 0.0);
    vec3 col = mix(horizonCol(), zenithCol(), pow(ss(0.0, 0.62, up), 0.75));
    vec2 sp = sunPos(hz);
    float d = length(p - sp);
    float g = goldenK();
    vec3 glow = mix(mix(glowA.rgb, glowB.rgb, 0.3 + 0.4 * sun.z), vec3(1.0, 0.95, 0.85), highK());
    float below = ss(0.06, -0.06, sun.y);                                    // a sun under the horizon still lights it
    col += glow * (0.55 * exp(-d * 3.0) + 0.5 * exp(-d * 12.0)) * mix(0.35, 1.0, g) * (1.0 - below * 0.55) * (1.0 - nightK());
    col += glow * 0.30 * exp(-up * 9.0) * exp(-abs(p.x - sp.x) * 1.4) * ss(-0.18, -0.02, sun.y) * (1.0 - highK());
    // thin high cloud, lit from below when the sun is low
    if (cloudy > 0.0) {
        vec2 q = vec2(p.x * 1.4 + t * 0.006, (p.y - hz) * 6.5);
        float c = fbm(q + vec2(fbm(q * 0.7 + t * 0.002) * 1.5, 0.0));
        c = ss(0.50, 0.78, c) * ss(0.02, 0.10, up) * ss(0.75, 0.35, up) * cloudy;
        vec3 cc = mix(zenithCol() * 0.8 + vec3(0.03), lightCol() * 0.95, 0.35 + 0.65 * exp(-length(p - sp) * 1.6) * (1.0 - nightK()));
        cc = mix(cc, vec3(0.97, 0.97, 0.98), highK() * 0.7);
        col = mix(col, cc, c * mix(0.75, 0.35, nightK()));
    }
    // the disc, drawn over its own glow
    float r = 0.028;
    vec3 disc = mix(vec3(1.0, 0.86, 0.62), vec3(1.0, 0.99, 0.95), highK()) * 1.25;
    col = mix(col, disc, ss(r, r - 0.0035, d) * ss(-0.04, 0.0, p.y - hz + 0.0) * (1.0 - nightK()) * discK);
    // the moon and the stars, once it is dark
    float n = nightK();
    vec2 mp = moonPos(hz);
    float md = length(p - mp);
    col += vec3(0.55, 0.62, 0.80) * 0.10 * exp(-md * 7.0) * n;
    float moon = ss(0.018, 0.0155, md) * (0.85 + 0.15 * ss(0.0, 0.02, length(p - mp - vec2(0.006, 0.004))));
    col = mix(col, vec3(0.90, 0.92, 0.98), moon * n * discK);
    col += stars(p, t, 0.04) * n * ss(0.03, 0.30, up) * vec3(0.85, 0.90, 1.0) * (1.0 - moon);
    return col;
}
// aerial perspective: things far away take on the colour of the air near the horizon
vec3 haze(vec3 col, float k) { return mix(col, horizonCol() * mix(1.0, 0.85, nightK()), clamp(k, 0.0, 1.0)); }
// how much a slope faces the sun: +1 facing it, -1 away (for silhouettes, `slope` is the ridge's rise per unit x)
float facing(float x, float slope) { return clamp(-slope * clamp((sun.x - x) * 6.0, -1.0, 1.0) * 2.5, -1.0, 1.0); }

// rock and snow faces: a ridged 2D height field lit from the sun's side, so a range gets gullies and crests, not stripes
float ridged2(vec2 q) { float v = 0.0; float a = 0.5; for (int i = 0; i < 4; i++) { v += a * (1.0 - abs(noise(q) * 2.0 - 1.0)); q = mat2(1.6, 1.2, -1.2, 1.6) * q + 1.7; a *= 0.5; } return v; }
float faceLight(vec2 q, float x) {
    vec2 d = vec2(clamp((sun.x - x) * 6.0, -1.0, 1.0) * 0.06, 0.05);   // no seam under the sun
    return clamp((ridged2(q + d) - ridged2(q)) * 9.0, -1.0, 1.0);
}

// ---- Space: the same sun, seen from out there ---------------------------------------------------------------
// By day the void is a deep violet-blue with more dust lit up; at night it is near black and the stars come forward.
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

// ---- layers for parallax: which parts of a scene the current pass draws. layerSel 0 draws everything (the live
// wallpaper as it is); 1 the background, opaque; 2 the midground and 3 the foreground, each over a flat `under` colour
// so that two passes (over black, over white) give its colour and its alpha.
float layerK(int k) { return (layerSel == 0 || layerSel == k) ? 1.0 : 0.0; }
float fxK() { return layerSel == 0 ? 1.0 : 0.0; }                       // animated things: they go to the particle layer
// the ground, split by distance into three bands that meet the layers' trees: Zb between background and midground,
// Zf between midground and foreground, feathered a little so the bands blend where they meet
float bandK(float Z, float Zb, float Zf) {
    if (layerSel <= 1) return 1.0;
    float lz = log(max(Z, 1e-3));
    float fg = ss(log(Zf) + 0.05, log(Zf) - 0.05, lz);
    float bg = ss(log(Zb) - 0.05, log(Zb) + 0.05, lz);
    return layerSel == 2 ? (1.0 - fg) * (1.0 - bg) : fg;
}
// a row of trees at index i (far 0 … near): background below iMG, midground below iFG, foreground after
float rowK(float i, float iMG, float iFG) { return i < iMG ? layerK(1) : i < iFG ? layerK(2) : layerK(3); }
