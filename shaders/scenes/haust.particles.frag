// Haust's particle layer: leaves coming down through the wood (far ones small and sharp, near ones big and soft,
// each turning as it falls), motes catching the light in the shafts, and the shafts themselves breathing a little over
// the nearer trees. Premultiplied colour.
const float HZ = 0.43;                                    // the horizon, as in the painted layers
const float VX = 0.03;
float pathX(float Z) { return 0.30 * sin(Z * 0.21 + 0.6) - 0.16; }

vec3 fallColour(float h) {
    vec3 a = vec3(0.98, 0.66, 0.14), b = vec3(0.92, 0.40, 0.08), c = vec3(0.74, 0.17, 0.08), d = vec3(0.80, 0.55, 0.14);
    return h < 0.34 ? mix(a, b, h * 3.0) : h < 0.68 ? mix(b, c, (h - 0.34) * 3.0) : h < 0.9 ? mix(c, a, (h - 0.68) * 4.0) : d;
}
// a leaf: maple (five pointed lobes) or birch (a small toothed oval)
float leafMask(vec2 d, float size, float maple, float aa) {
    d /= size;
    float r = length(d), a = atan(d.y, d.x);
    float lobes = 0.50 + 0.50 * pow(abs(cos(a * 2.5 + 1.5708)), 2.2) + 0.04 * sin(a * 25.0) - 0.22 * ss(0.6, 1.0, -sin(a));
    float oval = length(d * vec2(1.0, 1.7)) * (1.0 + 0.05 * sin(a * 18.0));
    return ss(1.0, 1.0 - aa / size - 0.06, mix(oval, r / lobes, maple));
}

vec4 particles(vec2 p, float t) {
    float n = nightK(), hi = highK();
    vec3 L = lightCol();
    float dayL = ss(-0.15, 0.05, sun.y);
    vec2 sunScr = vec2(VX + pathX(40.0) / 40.0 + sun.x * 0.30, HZ + 0.05 + clamp(sun.y, -0.1, 0.55) * 0.55);
    vec3 beam = mix(mix(glowA.rgb, vec3(1.0, 0.86, 0.60), 0.5), vec3(1.0, 0.94, 0.80), hi * 0.7);
    vec4 P = vec4(0.0);
    // the shafts, moving: the background holds the light; this lays a little of it, shifting, over the nearer trees
    vec2 dv = p - sunScr;
    float ang = atan(dv.y, dv.x);
    float rays = ss(0.48, 0.85, fbm1(ang * 3.5 + t * 0.010) * 0.8 + noise1(ang * 9.0 - t * 0.015) * 0.2);
    P.rgb += beam * rays * exp(-length(dv) * 1.4) * 0.07 * dayL * (1.0 - n) * ss(HZ - 0.10, HZ + 0.04, p.y);
    // motes turning in the light
    vec2 mq = p * 30.0 + vec2(t * 0.15, -t * 0.08);
    vec2 mid = floor(mq);
    float mh = hash12(mid);
    float mote = step(0.94, mh) * ss(0.16, 0.0, length(fract(mq) - 0.5 - (hash22(mid) - 0.5) * 0.5)) * (0.5 + 0.5 * sin(t * 2.0 + mh * 40.0));
    P.rgb += beam * mote * (rays * 0.8 + 0.15) * mix(0.6, 0.0, n) + vec3(0.6, 0.7, 0.9) * mote * n * 0.25;
    // leaves coming down
    for (int j = 0; j < 3; j++) {
        float fj = float(j);                                                    // 0 far … 2 near
        vec2 q = p * (9.0 - fj * 3.0);
        q.y += t * (0.10 + fj * 0.07);
        q.x += sin(q.y * 0.7 + t * 0.5 + fj * 2.0) * 0.4 - t * 0.02;
        vec2 cid = floor(q);
        vec2 f = fract(q) - 0.5;
        float h = hash12(cid + fj * 19.0);
        if (h < 0.80 + fj * 0.06) continue;
        vec2 o = (hash22(cid + fj * 5.0) - 0.5) * 0.4;
        float spin = t * (0.8 + h * 1.6) + h * 40.0;
        vec2 d = rot2(spin) * (f - o);
        d.x /= 0.25 + 0.75 * abs(sin(spin * 0.7 + h * 3.0));                    // turning: seen edge-on, then flat
        float soft = 1.0 + fj * fj * 2.2;                                         // near ones out of focus
        float maple = step(0.5, hash12(cid + 7.0));
        float lm = leafMask(d, 0.09 + fj * 0.02, maple, 0.012 * soft);
        vec3 lc = fallColour(hash12(cid + 3.0)) * mix(mix(vec3(0.05, 0.06, 0.1), vec3(0.4, 0.3, 0.25), dayL), L * 1.1, 0.6 * dayL);
        lc += fallColour(hash12(cid + 3.0)) * exp(-length(p - sunScr) * 2.0) * 0.6 * dayL;   // lit through near the sun
        lc = mix(lc, vec3(0.05, 0.05, 0.08), n * 0.85);
        P = overP(P, lc, lm * (0.85 - fj * 0.1));
    }
    return P;
}
