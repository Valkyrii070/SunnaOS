
// Ginnungagap, the yawning void where the fire of Muspelheim met the ice of Niflheim and the world began: a nebula,
// warm gold and coral on one side, ice blue on the other, dark dust lanes between and young stars lighting it from
// inside. The gas folds slowly. It follows the sun: the fire side burns brighter by day, the ice side wins at night.
mat2 rot2(float a) { float c = cos(a), s = sin(a); return mat2(c, -s, s, c); }
float gas(vec2 q, float t) {
    vec2 w = vec2(fbm(q * 0.9 + vec2(t * 0.004, 0.0) + 1.0), fbm(q * 0.9 - vec2(0.0, t * 0.003) + 6.0));
    vec2 w2 = vec2(fbm(q * 1.6 + w * 2.0 + 3.0 + t * 0.002), fbm(q * 1.6 + w * 2.0 + 9.0));
    return fbm(q * 1.1 + w2 * 1.05);
}
vec3 paint(vec2 p, float t) {
    float dk = dayK();
    if (layerSel == 1) return spaceBg(p, t) * 0.8;   // layered: the sky behind; the nebula is the midground
    if (layerSel == 3) return under;
    vec3 col = layerSel == 2 ? under : spaceBg(p, t) * 0.8;
    vec2 q = rot2(0.35) * (p - vec2(0.05, 0.5)) * 2.2;
    float g = gas(q, t);
    float g2 = gas(q * 1.9 + 4.0, t * 1.3);
    float side = ss(-0.9, 0.9, q.x + (g - 0.5) * 1.4);             // 0 fire … 1 ice, along a ragged front
    float body = ss(0.40, 0.84, g) * exp(-pow((q.y + (g2 - 0.5) * 0.8) / 0.75, 2.0)) * ss(2.4, 0.9, abs(q.x));   // a band across the sky
    vec3 fire = mix(glowB.rgb * 0.95, glowA.rgb * 1.25, ss(0.40, 0.75, g2));
    vec3 ice = mix(vec3(0.16, 0.34, 0.78), vec3(0.55, 0.85, 1.0), ss(0.45, 0.85, g2));
    float fireK = mix(0.55, 1.20, dk), iceK = mix(1.15, 0.55, dk);
    vec3 neb = mix(fire * fireK, ice * iceK, side);
    // where fire meets ice: a bright seam of pink-white
    float seam = exp(-abs(side - 0.5) * 9.0) * ss(0.5, 0.8, g);
    neb += vec3(1.0, 0.80, 0.88) * seam * 0.8;
    col += neb * body * (0.85 + 1.05 * g2);
    // dark dust lanes across it
    float lane = ss(0.55, 0.72, fbm(rot2(-0.6) * q * 2.4 + g * 1.5 + 12.0)) * ss(0.30, 0.6, g);
    col *= 1.0 - lane * 0.6;
    // young stars lighting it from inside, the brightest with spikes, all slowly twinkling
    col += stars(p * 1.3 + 2.0, t, 0.05) * mix(vec3(1.0, 0.85, 0.75), vec3(0.75, 0.88, 1.0), side) * (0.6 + body);
    for (int i = 0; i < 5; i++) {
        float fi = float(i);
        vec2 sp = vec2(hash11(fi * 3.1 + 1.0) * 1.3 - 0.6, 0.22 + hash11(fi * 7.7 + 2.0) * 0.6);
        float tw = 0.8 + 0.2 * sin(t * (0.6 + fi * 0.37) + fi * 4.0);
        vec3 tint = mix(vec3(1.0, 0.86, 0.70), vec3(0.78, 0.90, 1.0), ss(-0.3, 0.3, sp.x));
        col += spikeStar(p, sp, 0.016 + 0.010 * hash11(fi + 9.0), tint) * tw * mix(1.1, 0.8, dk) * fxK();
    }
    // a faint glow round the brightest knot, where something is being born
    vec2 core = vec2(0.10, 0.52);
    col += mix(glowA.rgb, vec3(1.0), 0.5) * exp(-length(p - core) * 9.0) * 0.22 * (0.85 + 0.15 * sin(t * 0.4)) * fxK();
    return col;
}
