// Myrkviðr's particle layer: rain at four depths (fine and dense far off, long and soft near you), heavier drops
// falling off the boughs, rings opening on the puddles (which are painted in the midground and foreground, so the rings
// follow those layers as they slide), and low mist moving over the floor. Premultiplied colour.
const float EYE = 0.17;                                   // as in the painted layers
const float HZ = 0.41;

vec4 particles(vec2 p, float t) {
    float n = nightK(), hi = highK(), g = goldenK();
    float dayL = ss(-0.16, 0.02, sun.y);
    vec3 fogFar = mix(vec3(0.10, 0.12, 0.16), mix(vec3(0.50, 0.55, 0.55), vec3(0.70, 0.76, 0.74), hi), dayL);
    fogFar += mix(glowA.rgb, glowB.rgb, 0.4) * 0.18 * g * exp(-abs(p.x - sun.x) * 1.6);
    vec4 P = vec4(0.0);
    // rings on the puddles: on the foreground's ground where it is near, the midground's beyond
    vec2 q = layerPoint(p, shiftFG);
    float Z = q.y < HZ ? EYE / (HZ - q.y) : 99.0;
    if (Z > 1.85) { q = layerPoint(p, shiftMG); Z = q.y < HZ ? EYE / (HZ - q.y) : 99.0; }
    if (Z < 6.0) {
        vec2 w = vec2(q.x * Z, Z);
        float pf = fbm(w * 1.1 + 3.0);
        float puddle = ss(0.660, 0.672, pf + (noise(w * 12.0) - 0.5) * 0.01);
        vec2 rc = floor(w * 6.0);
        vec2 rf = fract(w * 6.0) - 0.5 - (hash22(rc) - 0.5) * 0.5;
        float rh = hash12(rc);
        float ph = fract(t * (0.9 + rh * 0.8) + rh * 10.0);
        float ring = ss(0.035, 0.0, abs(length(rf) - ph * 0.45)) * (1.0 - ph) * ss(6.0, 1.0, Z);
        P.rgb += fogFar * 0.25 * ring * puddle * mix(0.5, 1.0, dayL);
    }
    // low mist moving over the floor
    P = overP(P, fogFar * 0.85, ss(HZ - 0.02, HZ - 0.22, p.y) * ss(0.45, 0.85, fbm(vec2(p.x * 2.5 + t * 0.012, p.y * 6.0))) * 0.26);
    // rain
    vec3 rainC = mix(fogFar * 1.15 + 0.04, vec3(0.80, 0.85, 0.90), 0.3) * mix(1.0, 0.55, n);
    float bright = 0.75 + 0.35 * ss(HZ - 0.1, HZ + 0.5, p.y);                  // it shows best against the dark trees
    for (int j = 0; j < 4; j++) {
        float fj = float(j);                                                  // 0 far … 3 near
        float scale = 320.0 / (1.0 + fj * 0.75);
        vec2 r = vec2((p.x + p.y * 0.07) * scale, p.y * scale * 0.07);
        float ci = floor(r.x);
        float h = hash11(ci * 3.7 + fj * 17.0);
        float speed = (1.8 + fj * 0.55) * (0.85 + 0.3 * h);
        float yy = r.y + t * speed + h * 9.0;
        float y = fract(yy);
        float streak = ss(0.55 + 0.2 * h, 0.0, y) * ss(0.0, 0.05, y);
        float soft = 0.05 + fj * fj * 0.035;
        float wdt = ss(soft + 0.06, 0.0, abs(fract(r.x) - 0.5 - (h - 0.5) * 0.5));
        float keep = step(0.60 + fj * 0.09, hash11(ci * 1.9 + floor(yy) * 5.3 + fj));
        P = overP(P, rainC, streak * wdt * keep * (0.12 + fj * 0.03) * bright);
    }
    // heavier drops falling off the boughs
    vec2 dq = vec2(p.x * 40.0, p.y * 2.6 + t * 1.5);
    vec2 di = floor(dq);
    float dh = hash12(di);
    float dy = fract(dq.y + dh * 7.0);
    float drip = step(0.94, dh) * ss(0.07, 0.0, abs(fract(dq.x) - 0.5 - (dh - 0.5) * 0.4)) * ss(0.18, 0.0, dy) * ss(0.0, 0.03, dy);
    P = overP(P, rainC * 1.15, drip * 0.30);
    return P;
}
