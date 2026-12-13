// Ginnungagap's live layer: the nebula itself is painted (the midground); this draws the young stars inside it
// twinkling with their spikes, the glow round the brightest knot breathing, and faint dust drifting close to you.
// Premultiplied colour.
vec4 particles(vec2 p, float t) {
    float dk = dayK();
    vec4 P = vec4(0.0);
    vec2 x = layerPoint(p, shiftMG);
    for (int i = 0; i < 5; i++) {
        float fi = float(i);
        vec2 sp = vec2(hash11(fi * 3.1 + 1.0) * 1.3 - 0.6, 0.22 + hash11(fi * 7.7 + 2.0) * 0.6);
        float tw = 0.8 + 0.2 * sin(t * (0.6 + fi * 0.37) + fi * 4.0);
        vec3 tint = mix(vec3(1.0, 0.86, 0.70), vec3(0.78, 0.90, 1.0), ss(-0.3, 0.3, sp.x));
        P.rgb += spikeStar(x, sp, 0.016 + 0.010 * hash11(fi + 9.0), tint) * tw * mix(1.1, 0.8, dk);
    }
    vec2 core = vec2(0.10, 0.52);
    P.rgb += mix(glowA.rgb, vec3(1.0), 0.5) * exp(-length(x - core) * 9.0) * 0.22 * (0.85 + 0.15 * sin(t * 0.4));
    P.rgb += spaceDust(p, t);
    return P;
}
