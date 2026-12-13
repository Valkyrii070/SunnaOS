
// Sunna: a fjord between snow-capped mountains; the sun crosses the sky above it and lays a glittering path on the water.
float peakBump(float x, float c, float h, float w) { return h * pow(clamp(1.0 - abs(x - c) / w, 0.0, 1.0), 1.3); }
float farLine(float x, int o) {
    float b = max(max(peakBump(x, -0.51, 0.90, 0.36), peakBump(x, -0.05, 0.50, 0.24)), peakBump(x, 0.58, 1.0, 0.32));
    return 0.02 + 0.24 * (0.45 * ridgeN(x * 2.2 + 1.0, 0.9, o) + 0.55 * b + 0.05);
}
float midLine(float x) {
    float open = ss(0.04, 0.62, abs(x - 0.02));
    return 0.006 + (0.06 + 0.13 * ridge(x * 3.0 + 7.0, 0.7)) * open;
}
float edgeBlur = 1.0;                                           // softer edges when drawn as a reflection
vec3 underA = vec3(0.0);                                        // what a layer pass draws over (see layers)
vec3 above(vec2 p, float t, float hz) {
    float e = px() * edgeBlur;
    vec3 col = mix(underA, skyAt(p, t, hz, 0.8), layerK(1));
    vec3 L = lightCol();
    // the far range: hazy, its sunward faces lit, snow on the high ground
    float y = p.y - hz;
    float f = farLine(p.x, 5);
    float fm = ss(f + e, f - e, y);
    float sl = (farLine(p.x + 0.01, 3) - farLine(p.x - 0.01, 3)) / 0.02;
    float lit = clamp(faceLight(vec2(p.x * 11.0, y * 16.0), p.x) * 0.8 + facing(p.x, sl) * 0.25, -1.0, 1.0);
    vec3 rock = mix(vec3(0.20, 0.17, 0.24), vec3(0.42, 0.40, 0.46), highK());
    rock *= 0.62 + 0.55 * max(lit, 0.0) * (L.r + L.g) * 0.5 * (1.0 - nightK() * 0.8);
    float snow = ss(f - 0.05 - noise(vec2(p.x * 30.0, y * 40.0)) * 0.03, f - 0.02, y) * ss(0.10, 0.18, f);
    vec3 snowC = mix(vec3(0.62, 0.66, 0.80), vec3(0.95), highK()) * mix(0.75, 1.15, max(lit, 0.0)) * mix(vec3(1.0), L, 0.45);
    snowC = mix(snowC, vec3(0.26, 0.30, 0.45), nightK() * 0.75);
    vec3 farC = haze(mix(rock, snowC, snow), mix(0.38, 0.20, highK()) + 0.25 * (1.0 - ss(0.0, 0.2, y)));
    col = mix(col, farC, fm * layerK(1));
    // the near walls of the fjord, darker and sharper
    float m = midLine(p.x);
    float mm = ss(m + e, m - e, y);
    vec3 midC = mix(vec3(0.13, 0.10, 0.16), vec3(0.30, 0.34, 0.40), highK());
    midC = haze(midC * (0.80 + 0.35 * max(faceLight(vec2(p.x * 14.0 + 5.0, y * 22.0), p.x), 0.0)), 0.14);
    midC = mix(midC, vec3(0.05, 0.05, 0.10), nightK() * 0.6);
    col = mix(col, midC, mm * layerK(2));
    // mist lying along the water at the far end
    float mist = fbm(vec2(p.x * 2.2 + t * 0.012, y * 12.0 - t * 0.004) + vec2(fbm(p * 3.0 + t * 0.005), 0.0));
    col = mix(col, haze(col, 1.0) * 1.04, ss(0.035, 0.0, y) * ss(0.45, 0.8, mist) * 0.45 * fxK());
    return col;
}

// ---- The water: painted, like the rest of the scene -------------------------------------------------------------
// A still fjord: the scene mirrored, softened and darkened toward you, crossed by fine ripple lines and broad bands
// where a breath of wind ruffles it. The sun's path is drawn as strokes of light lying across the water, tiny and close
// together far off, longer and further apart near you, each flickering on and off as the ripples turn under it.
float pathStrokes(vec2 p, float dy, float rz, float cx, float t, float spread) {
    float row = floor(rz);
    float v = fract(rz) - 0.5;
    float hr = hash11(row * 1.37 + 3.0);
    float sx = (p.x - cx) / (dy * 0.85 + 0.004) * 4.0 + hr * 7.0;              // cells along the row, wider near you
    float cell = floor(sx);
    float u = fract(sx) - 0.5;
    float h = hash12(vec2(cell, row));
    float off = (p.x - cx) / (dy * 0.85 + 0.004) * 4.0;
    float lane = exp(-pow(off / spread, 2.0));
    float len = 0.18 + 0.30 * hash12(vec2(row, cell + 7.0)) * (0.5 + lane);
    float on = step(h, 0.25 + 0.7 * lane);
    float flick = ss(0.15, 0.85, 0.5 + 0.5 * sin(t * (1.6 + h * 2.5) + h * 40.0));
    float shape = ss(len, len - 0.10, abs(u)) * ss(0.22, 0.06, abs(v));
    return shape * on * flick * lane;
}
vec3 water(vec2 p, float t, float hz) {
    float dy = max(hz - p.y, 1e-4);
    float z = 0.12 / dy;
    float rz = log(z) * -42.0 - t * 0.55;                                      // ripple rows, drifting toward you
    // the mirror image, a little wobbly and softened
    float wob = (noise(vec2(p.x * 9.0 / (0.15 + dy * 2.0), floor(rz) * 0.37)) - 0.5) * (0.0015 + dy * 0.018);
    float wind = ss(0.55, 0.78, fbm(vec2(p.x * 2.4 + t * 0.010, log(z) * 3.2 - t * 0.012) + vec2(fbm(p * 3.0) * 0.8, 0.0)));
    discK = 0.0; edgeBlur = 4.0;
    vec2 rp = vec2(p.x + wob * (1.0 + wind * 1.5), hz + dy * 1.02);
    vec3 refl;
    float wMask = 1.0;
    if (layerSel == 2) {
        // the midground pass: only the near walls are mirrored here; find how much of them shows, and their colour
        underA = vec3(0.0); vec3 rB = above(rp, t, hz);
        underA = vec3(1.0); vec3 rW = above(rp, t, hz);
        underA = under;
        wMask = clamp(1.0 - dot(rW - rB, vec3(1.0 / 3.0)), 0.0, 1.0);
        refl = rB / max(wMask, 1e-4);
    } else {
        refl = above(rp, t, hz);
    }
    discK = 1.0; edgeBlur = 1.0;
    vec3 deepC = mix(mix(vec3(0.02, 0.025, 0.06), vec3(0.10, 0.07, 0.12), goldenK()), vec3(0.10, 0.22, 0.30), highK());
    vec3 col = mix(refl * mix(0.80, 0.86, highK()), deepC, ss(0.0, 0.34, dy) * 0.55);
    // where the wind ruffles it, the water catches more of the bright sky low down
    col = mix(col, mix(col, horizonCol() * mix(0.85, 0.3, nightK()), 0.20), wind * ss(0.0, 0.05, dy));
    // fine ripple lines catching the light
    float line = ss(0.20, 0.0, abs(fract(rz) - 0.5) - 0.28) * ss(0.55, 0.85, noise(vec2(p.x * 22.0 / (0.1 + dy * 3.0), floor(rz) * 0.7)));
    col += horizonCol() * 0.06 * line * ss(0.0, 0.02, dy) * (1.0 - nightK() * 0.7) * fxK();
    // the sun's path: a soft glow where it meets the horizon, strokes of light below it
    float sunUp = ss(-0.01, 0.03, sun.y) * (1.0 - nightK());
    vec3 sunL = mix(lightCol() * 1.1, vec3(1.0, 0.97, 0.90), highK());
    float far = ss(0.035, 0.0, dy);
    float glow = exp(-pow((p.x - sun.x) / (0.018 + dy * 0.25), 2.0)) * exp(-dy * 22.0);
    float strokes = pathStrokes(p, dy, rz, sun.x, t, mix(2.2, 1.6, highK()));
    col += sunL * (glow * 0.75 + strokes * (1.0 - far) * 1.15 + far * 0.6 * exp(-pow((p.x - sun.x) / 0.02, 2.0))) * sunUp * mix(1.0, 0.55, highK()) * fxK();
    // the moon's, fainter and cooler
    vec2 mp = moonPos(hz);
    float mstrokes = pathStrokes(p, dy, rz, mp.x, t, 1.4);
    col += vec3(0.75, 0.80, 0.95) * (mstrokes * 0.55 + exp(-pow((p.x - mp.x) / (0.012 + dy * 0.15), 2.0)) * exp(-dy * 18.0) * 0.25) * nightK() * fxK();
    // a warm line where the water meets the far shore when the sun is low
    col += glowA.rgb * 0.04 * exp(-dy * 250.0) * (1.0 - highK()) * (1.0 - nightK()) * layerK(1);
    if (layerSel == 2) col = mix(under, col, wMask);
    return col;
}
vec3 paint(vec2 p, float t) {
    float hz = 0.30;
    vec3 col;
    underA = under;
    if (layerSel == 3) {
        col = under;                                            // the foreground is only the shore in front
    } else if (p.y >= hz) {
        col = above(p, t, hz);
    } else {
        col = water(p, t, hz);
    }
    // dark hills at both sides in front of the water
    float e = px();
    float open = ss(0.20, 0.80, abs(p.x + 0.04));
    float near = 0.03 + ridge(p.x * 2.4 + 13.0, 0.35) * 0.12 * open + open * 0.06;
    float cell = floor(p.x * 95.0); float fx = fract(p.x * 95.0);              // spruce along the shore
    near += (1.0 - abs(fx - 0.5) * 2.0) * (0.35 + 0.65 * hash11(cell)) * 0.022 * ss(0.25, 0.6, open);
    float nm = ss(near + e, near - e, p.y);
    vec3 nearC = mix(vec3(0.06, 0.05, 0.08), vec3(0.20, 0.24, 0.27), highK());
    nearC = mix(nearC, vec3(0.025, 0.025, 0.05), nightK() * 0.6);
    col = mix(col, nearC, nm * layerK(3));
    col += lightCol() * 0.10 * nm * exp(-max(near - p.y, 0.0) * 120.0) * (1.0 - nightK()) * layerK(3);
    // a few motes of light drifting up through the warm air
    vec2 q = p * 11.0; q.y -= t * 0.05; q.x += sin(q.y * 0.5 + t * 0.15) * 0.4;
    vec2 id = floor(q); vec2 fq = fract(q) - 0.5;
    float h = hash12(id);
    float mote = step(0.93, h) * ss(0.06, 0.0, length(fq - (hash22(id) - 0.5) * 0.6)) * (0.5 + 0.5 * sin(t * (1.0 + h * 2.0) + h * 30.0));
    col += mix(glowA.rgb, glowB.rgb, h) * mote * 0.45 * goldenK() * fxK();
    return col;
}
