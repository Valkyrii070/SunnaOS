// Sunna's particle layer: the sun's path on the water (strokes of light flickering as the ripples turn under them,
// with a glow where it meets the far shore), the moon's at night, the fine ripple lines drifting toward you, mist
// moving along the far end of the fjord, and motes of light in the warm air. The path belongs to the water and the far
// mountains, so it slides with the background; the shore in front covers it. Premultiplied colour.
const float HZ = 0.30;                                    // the waterline, as in the painted layers

float pathStrokes(vec2 p, float dy, float rz, float cx, float t, float spread) {
    float row = floor(rz);
    float v = fract(rz) - 0.5;
    float hr = hash11(row * 1.37 + 3.0);
    float sx = (p.x - cx) / (dy * 0.85 + 0.004) * 4.0 + hr * 7.0;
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
// the dark shore in front (the foreground layer): where it stands, nothing on the water shows
float shore(vec2 q) {
    float e = px();
    float open = ss(0.20, 0.80, abs(q.x + 0.04));
    float near = 0.03 + ridge(q.x * 2.4 + 13.0, 0.35) * 0.12 * open + open * 0.06;
    float cell = floor(q.x * 95.0); float fx = fract(q.x * 95.0);
    near += (1.0 - abs(fx - 0.5) * 2.0) * (0.35 + 0.65 * hash11(cell)) * 0.022 * ss(0.25, 0.6, open);
    return ss(near + e, near - e, q.y);
}

vec4 particles(vec2 p, float t) {
    vec4 P = vec4(0.0);
    vec2 q = layerPoint(p, shiftBG);                                            // the water and the far mountains
    float front = 1.0 - shore(layerPoint(p, shiftFG));
    if (q.y < HZ) {
        float dy = max(HZ - q.y, 1e-4);
        float z = 0.12 / dy;
        float rz = log(z) * -42.0 - t * 0.55;                                   // ripple rows, drifting toward you
        float line = ss(0.20, 0.0, abs(fract(rz) - 0.5) - 0.28) * ss(0.55, 0.85, noise(vec2(q.x * 22.0 / (0.1 + dy * 3.0), floor(rz) * 0.7)));
        P.rgb += horizonCol() * 0.06 * line * ss(0.0, 0.02, dy) * (1.0 - nightK() * 0.7) * front;
        float sunUp = ss(-0.01, 0.03, sun.y) * (1.0 - nightK());
        vec3 sunL = mix(lightCol() * 1.1, vec3(1.0, 0.97, 0.90), highK());
        float far = ss(0.035, 0.0, dy);
        float glow = exp(-pow((q.x - sun.x) / (0.018 + dy * 0.25), 2.0)) * exp(-dy * 22.0);
        float strokes = pathStrokes(q, dy, rz, sun.x, t, mix(2.2, 1.6, highK()));
        P.rgb += sunL * (glow * 0.75 + strokes * (1.0 - far) * 1.15 + far * 0.6 * exp(-pow((q.x - sun.x) / 0.02, 2.0))) * sunUp * mix(1.0, 0.55, highK()) * front;
        vec2 mp = moonPos(HZ);
        float mstrokes = pathStrokes(q, dy, rz, mp.x, t, 1.4);
        P.rgb += vec3(0.75, 0.80, 0.95) * (mstrokes * 0.55 + exp(-pow((q.x - mp.x) / (0.012 + dy * 0.15), 2.0)) * exp(-dy * 18.0) * 0.25) * nightK() * front;
    }
    // mist lying along the water at the far end, drifting
    float y = q.y - HZ;
    float mist = fbm(vec2(q.x * 2.2 + t * 0.012, y * 12.0 - t * 0.004) + vec2(fbm(q * 3.0 + t * 0.005), 0.0));
    P = overP(P, horizonCol() * mix(1.0, 0.85, nightK()) * 1.04, ss(0.035, 0.0, y) * step(0.0, y) * ss(0.45, 0.8, mist) * 0.45);
    if (q.y < HZ) {                                                            // and its reflection
        float yr = (HZ - q.y) * 1.02;
        float mistR = fbm(vec2(q.x * 2.2 + t * 0.012, yr * 12.0 - t * 0.004) + vec2(fbm(vec2(q.x, HZ + yr) * 3.0 + t * 0.005), 0.0));
        P = overP(P, horizonCol() * mix(1.0, 0.85, nightK()) * 0.86, ss(0.035, 0.0, yr) * ss(0.45, 0.8, mistR) * 0.36 * front);
    }
    // motes of light drifting up through the warm air, close to you
    vec2 m = layerPoint(p, shiftFG) * 11.0; m.y -= t * 0.05; m.x += sin(m.y * 0.5 + t * 0.15) * 0.4;
    vec2 id = floor(m); vec2 fq = fract(m) - 0.5;
    float h = hash12(id);
    float mote = step(0.93, h) * ss(0.06, 0.0, length(fq - (hash22(id) - 0.5) * 0.6)) * (0.5 + 0.5 * sin(t * (1.0 + h * 2.0) + h * 30.0));
    P.rgb += mix(glowA.rgb, glowB.rgb, h) * mote * 0.45 * goldenK();
    return P;
}
