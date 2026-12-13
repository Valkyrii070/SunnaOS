
// Draupnir, Odin's gold ring: a star wearing a ring of gold dust that turns around it, inner lanes faster than outer,
// and a small world going round outside it. By day the star burns white-gold; through sunset it turns amber, and at
// night it sinks to an ember while the ring keeps its glow.
mat2 rot2(float a) { float c = cos(a), s = sin(a); return mat2(c, -s, s, c); }
float band(float r, float a, float b, float w) { return ss(a - w, a + w, r) * ss(b + w, b - w, r); }
vec3 paint(vec2 p, float t) {
    if (layerSel == 1) return spaceBg(p, t);         // layered: the painted sky; the rest is drawn live on top
    if (layerSel >= 2) return under;
    float dk = dayK();
    float e = px();
    vec3 col = spaceBg(p, t);
    vec2 c = vec2(0.17, 0.54);
    const float S = 1.38;                                       // the whole system's scale on screen
    float R = 0.080 * S;
    vec3 starC = mix(vec3(1.0, 0.40, 0.20), mix(vec3(1.0, 0.70, 0.36), vec3(1.0, 0.94, 0.82), highK()), ss(-0.18, 0.06, sun.y));
    float bright = mix(0.55, 1.0, ss(-0.18, 0.06, sun.y));
    vec2 d = p - c;
    float r = length(d);
    col += starC * (0.30 * exp(-max(r - R, 0.0) * 7.0 / S) + 0.35 * exp(-max(r - R, 0.0) * 28.0 / S)) * bright;
    vec2 dir = d / max(r, 1e-4);
    float streak = fbm(rot2(t * 0.01) * dir * 3.0 + r * 1.5 - t * 0.02);
    col += starC * pow(ss(0.35, 0.85, streak), 2.0) * exp(-max(r - R, 0.0) * 14.0 / S) * 0.45 * bright * step(R, r);
    // the ring's plane: tilted, seen nearly edge-on
    const float tilt = -0.30, inc = 0.23;
    vec2 q = rot2(tilt) * d;
    q.y /= inc;
    float rr = length(q) / S;
    float lean = q.y;                                           // < 0: the near half, in front of the star
    // the ring: lanes and gaps, fine grooves, clumps carried round at their own speed
    float lanes = band(rr, 0.125, 0.165, 0.004) * 0.45 + band(rr, 0.172, 0.236, 0.003) + band(rr, 0.246, 0.286, 0.003) * 0.7
                + band(rr, 0.298, 0.302, 0.0015) * 0.8;
    float grooves = 0.84 + 0.16 * noise(vec2(rr * 520.0, 0.5)) + 0.12 * (noise(vec2(rr * 90.0, 3.0)) - 0.5);
    float w = 0.16 * pow(0.17 / max(rr, 0.05), 1.5);            // inner lanes go round faster
    vec2 spin = rot2(-w * t) * q / S;
    float clumps = fbm(spin * 18.0 + 4.0);
    float knots = pow(ss(0.55, 0.85, noise(spin * 55.0)), 2.0);
    float dens = lanes * grooves * (0.55 + 0.75 * clumps) ;
    vec3 ringC = mix(glowA.rgb, glowB.rgb, ss(0.13, 0.30, rr));
    ringC = mix(ringC, vec3(1.0, 0.93, 0.80), 0.35 * highK() * band(rr, 0.172, 0.236, 0.003));
    float lit = (0.35 + 0.65 * 0.17 / max(rr, 0.05)) * mix(0.75, 1.0, bright);
    vec3 ring = ringC * lit * (1.0 + knots * 1.6);
    float ringA = clamp(dens * 0.92, 0.0, 1.0);
    float sheet = band(rr, 0.11, 0.33, 0.03) * 0.10;              // the faint dust the lanes sit in
    ringA = max(ringA, sheet);
    // the far half first, then the star over it, then the near half over the star
    float far = step(0.0, lean);
    col = mix(col, ring * 1.05, ringA * far);
    col += ringC * knots * lanes * 0.25 * far;
    float disc = ss(R + e, R - e, r);
    float mu = sqrt(max(1.0 - (r / R) * (r / R), 0.0));
    float gran = fbm(d / R * 6.0 + vec2(t * 0.025, -t * 0.017)) + 0.5 * fbm(d / R * 15.0 - t * 0.03);
    vec3 surf = starC * (0.55 + 0.55 * mu) * (0.78 + 0.34 * gran) * mix(1.25, 1.12, highK()) * bright;
    col = mix(col, surf, disc);
    col = mix(col, ring * mix(0.9, 0.6, disc), ringA * (1.0 - far) * mix(1.0, 0.85, disc));
    col += ringC * knots * lanes * 0.25 * (1.0 - far);
    // a small world going round outside the ring, lit on the side that faces the star
    float pa = 0.6 + t * 0.035;
    vec2 pq = vec2(cos(pa), sin(pa)) * 0.39 * S;
    vec2 pp = c + rot2(-tilt) * vec2(pq.x, pq.y * inc);
    float pr = 0.0115 * S;
    float pd = length(p - pp);
    float planet = ss(pr + e, pr - e, pd);
    vec2 toStar = normalize(c - pp);
    float side = ss(-0.25, 0.55, dot(normalize(p - pp + 1e-5), toStar));
    vec3 world = mix(vec3(0.03, 0.03, 0.06), mix(vec3(0.30, 0.45, 0.70), starC, 0.35) * bright, side);
    float hidden = step(0.0, pq.y) * disc;                        // behind the star when it is on the far side
    col = mix(col, world, planet * (1.0 - hidden));
    col += vec3(0.4, 0.55, 0.9) * 0.10 * exp(-max(pd - pr, 0.0) * 160.0) * (1.0 - planet) * (1.0 - hidden);
    return col;
}
