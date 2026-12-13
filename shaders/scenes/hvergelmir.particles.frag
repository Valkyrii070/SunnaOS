// Hvergelmir's live layer: the black hole, traced every frame at the midground's depth: the disk turning, inner lanes
// faster, its far side bent into an arch over the shadow, the photon ring, and the stars behind pulled round its edge.
// The bent stars are taken from the same sky as the painted background, offset by as much as each ray was bent, so
// where the bending fades out they meet the painted layer exactly. Faint dust drifts close to you. Premultiplied.
float hash31(vec3 p) { p = fract(p * 0.1031); p += dot(p, p.zyx + 31.32); return fract((p.x + p.y) * p.z); }
float noise3(vec3 p) {
    vec3 i = floor(p), f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    return mix(mix(mix(hash31(i), hash31(i + vec3(1, 0, 0)), f.x), mix(hash31(i + vec3(0, 1, 0)), hash31(i + vec3(1, 1, 0)), f.x), f.y),
               mix(mix(hash31(i + vec3(0, 0, 1)), hash31(i + vec3(1, 0, 1)), f.x), mix(hash31(i + vec3(0, 1, 1)), hash31(i + vec3(1, 1, 1)), f.x), f.y), f.z);
}
float fbm3(vec3 p) { float v = 0.0, a = 0.5; for (int i = 0; i < 4; i++) { v += a * noise3(p); p = p * 2.03 + 1.7; a *= 0.5; } return v; }

// the gas's colour at a given temperature (1 = the inner edge on an ordinary day)
vec3 heat(float T) {
    vec3 c = mix(vec3(0.35, 0.05, 0.06), glowB.rgb, ss(0.15, 0.45, T));
    c = mix(c, glowA.rgb, ss(0.45, 0.80, T));
    c = mix(c, vec3(1.0, 0.93, 0.80), ss(0.80, 1.25, T));
    return mix(c, vec3(0.85, 0.90, 1.0), ss(1.3, 2.0, T));
}
const float R_IN = 3.0, R_OUT = 11.5;
vec4 diskAt(vec3 hit, float r, vec3 v, float t, float warm) {
    float phi = atan(hit.z, hit.x);
    float a = phi - 1.3 * pow(r, -1.5) * t;                       // carried round, inner lanes faster
    vec3 q = vec3(r * 1.9, cos(a) * 2.2, sin(a) * 2.2);
    float n = fbm3(q + vec3(0.0, 0.0, 3.0));
    float lanes = 0.65 + 0.35 * noise3(vec3(r * 8.0, cos(a) * 1.2, sin(a) * 1.2));
    float dens = ss(R_IN, R_IN + 0.4, r) * ss(R_OUT, R_OUT - 5.0, r) * (0.45 + 1.0 * n) * lanes;
    // Doppler: brighter and hotter where the gas moves toward you, dimmer and redder where it moves away
    float beta = clamp(sqrt(0.5 / (r - 1.0)), 0.0, 0.7) * 0.62;      // softened, so the far side still shows
    vec3 vel = normalize(vec3(-hit.z, 0.0, hit.x));
    float cosT = dot(vel, -normalize(v));
    float D = 1.0 / (inversesqrt(1.0 - beta * beta) * (1.0 - beta * cosT));
    float g = D * sqrt(1.0 - 1.0 / r);
    float T = pow(R_IN / r, 0.8) * g * warm;
    vec3 c = heat(T) * pow(g, 2.4) * pow(R_IN / r, 1.1) * 2.6;
    return vec4(c, clamp(dens * 0.95, 0.0, 0.97));
}

// where the painted background sees each screen point: the ray from the camera, unbent
vec2 bgUnbent(vec2 x) {
    vec2 uv = rot2(0.17) * (x - vec2(0.10, 0.52));
    vec3 ro = vec3(0.0, 2.3, -26.0);
    vec3 fw = normalize(-ro), rt = normalize(cross(vec3(0.0, 1.0, 0.0), fw)), up = cross(fw, rt);
    vec3 d = normalize(fw * 1.15 + rt * uv.x + up * uv.y);
    return d.xy / max(d.z, 0.25) * 0.85 + vec2(0.10, 0.52);
}

vec4 particles(vec2 p, float t) {
    float dk = dayK();
    float warm = mix(0.62, 1.12, ss(-0.20, 0.10, sun.y)) * mix(1.0, 1.25, highK());
    vec2 x = layerPoint(p, shiftMG);                       // the hole and its disk sit at the midground's depth
    vec2 uv = rot2(0.17) * (x - vec2(0.10, 0.52));
    vec4 P = vec4(0.0);
    float glowR = length(uv);
    vec3 bloom = heat(warm) * 0.05 * exp(-glowR * 6.0) * mix(0.6, 1.0, dk);
    if (glowR > 0.95) { P.rgb = bloom + spaceDust(p, t); return P; }   // too far out for the bending to show
    vec3 ro = vec3(0.0, 2.3, -26.0);
    vec3 fw = normalize(-ro), rt = normalize(cross(vec3(0.0, 1.0, 0.0), fw)), up = cross(fw, rt);
    vec3 v = normalize(fw * 1.15 + rt * uv.x + up * uv.y);
    vec3 pos = ro;
    vec3 Lm = cross(pos, v);
    float h2 = dot(Lm, Lm);
    vec3 col = vec3(0.0);
    float alpha = 0.0;
    bool fell = false;
    float rmin = 99.0;
    for (int i = 0; i < 220; i++) {
        float r = length(pos);
        rmin = min(rmin, r);
        if (r < 1.0) { fell = true; break; }
        if (r > 34.0 && dot(pos, v) > 0.0) break;
        float dt = clamp(0.07 * r, 0.025, 1.0);
        v += -1.5 * h2 * pos / pow(r, 5.0) * dt;
        vec3 np = pos + v * dt;
        if (pos.y * np.y < 0.0) {
            vec3 hit = mix(pos, np, pos.y / (pos.y - np.y));
            float rd = length(hit.xz);
            if (rd > R_IN && rd < R_OUT) {
                vec4 dc = diskAt(hit, rd, v, t, warm);
                col += (1.0 - alpha) * dc.rgb * dc.a;
                alpha += (1.0 - alpha) * dc.a;
                if (alpha > 0.97) break;
            }
        }
        pos = np;
    }
    // behind: the painted sky as it slides with the background, bent round the hole by as much as the ray was bent
    vec3 d = normalize(v);
    vec2 bent = d.xy / max(d.z, 0.25) * 0.85 + vec2(0.10, 0.52);
    vec2 delta = bent - bgUnbent(x);
    float w = fell ? 1.0 : ss(0.0007, 0.0030, length(delta)) * ss(0.95, 0.75, glowR);   // only where the bending shows
    vec3 bg = fell ? vec3(0.0) : spaceBg(bgUnbent(layerPoint(p, shiftBG)) + delta, t);
    col += (1.0 - alpha) * bg * w;
    alpha += (1.0 - alpha) * w;
    col += heat(warm * 1.1) * exp(-abs(rmin - 1.52) * 26.0) * 0.55 * (1.0 - alpha * 0.5) * (fell ? 0.0 : 1.0);
    P = vec4(col + bloom, alpha);
    P.rgb += spaceDust(p, t);
    return P;
}
