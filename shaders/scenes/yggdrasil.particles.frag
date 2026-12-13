// Yggdrasil's particle layer: foam running down the painted waterfalls and spray rising where they land (both in the
// midground's place, so they stay on the tree as it slides), mist drifting across the roots, pale motes rising round
// them, and a few leaves coming down. Premultiplied colour.
const float GZ = 0.215;                                   // as in the painted layers
const float HOR = 0.315;
const float X0 = -0.24;

vec4 particles(vec2 p, float t) {
    float e = px();
    float n = nightK(), hi = highK();
    float dayL = ss(-0.14, 0.04, sun.y);
    vec3 L = lightCol();
    vec3 burn = mix(mix(glowA.rgb, glowB.rgb, 0.25 + 0.35 * sun.z) * 1.1, vec3(1.0, 0.95, 0.84), hi * 0.75);
    vec3 brk = mix(burn, vec3(0.62, 0.70, 0.92), n);
    float brkK = mix(1.0, 0.45, n);
    vec3 hor = horizonCol(), zen = zenithCol();
    vec3 air = mix(mix(hor, zen, 0.45) * mix(0.95, 0.75, dayL * (1.0 - hi)), vec3(0.08, 0.10, 0.17), n * 0.6);
    air = mix(air, brk * 0.9, 0.18 * brkK);
    vec4 P = vec4(0.0);
    vec2 q = layerPoint(p, shiftMG);                       // where the midground (the tree) is now
    // the waterfalls: foam streaking down them, spray at their feet. Their shape is the painted one (time 40).
    for (int k = 0; k < 3; k++) {
        float fk = float(k);
        float wx0 = k == 0 ? X0 - 0.140 : k == 1 ? X0 + 0.105 : X0 + 0.235;
        float top = k == 0 ? 0.66 : k == 1 ? 0.69 : 0.70;
        float foot = GZ + (k == 0 ? 0.030 : k == 1 ? 0.012 : 0.040);
        float full = k == 2 ? 0.35 : k == 0 ? 1.0 : 0.80;
        float fall = clamp((top - q.y) / (top - foot), 0.0, 1.0);
        float wx = wx0 + 0.003 * sin(q.y * 11.0 + fk * 2.0 + 12.0);
        float ww = (0.0020 + 0.0075 * full * pow(fall, 0.7)) * (0.85 + 0.30 * noise(vec2(q.y * 6.0 - 20.0, fk)));
        float along = ss(top - 0.035, top - 0.07, q.y) * ss(foot - 0.004, foot + 0.010, q.y);   // not up under the crown
        float dxw = (q.x - wx) / ww;
        float body = ss(1.0 + e / ww, 1.0 - e / ww, abs(dxw));
        float foam = ss(0.55, 0.90, noise(vec2(dxw * 4.0 + fk * 7.0, q.y * 9.0 + t * 2.6))) * (0.6 + 0.4 * noise(vec2(dxw * 12.0, q.y * 70.0 + t * 7.0)));
        vec3 wc = mix(vec3(0.42, 0.52, 0.70), mix(vec3(0.90, 0.93, 0.96), brk, 0.18), dayL) * mix(0.80, 1.0, dayL);
        P.rgb += wc * 0.30 * body * along * foam;
        float spray = exp(-length((q - vec2(wx, foot + 0.010)) * vec2(14.0, 20.0) / (0.6 + 0.4 * full)));
        spray *= ss(0.45, 0.85, noise(vec2(q.x * 60.0 + t * 0.5, q.y * 60.0 - t * 2.2)));
        P = overP(P, wc * 0.95, spray * 0.30 * (0.5 + 0.5 * full));
    }
    // mist drifting low across the roots
    float mist = fbm(vec2(q.x * 2.4 - t * 0.012, q.y * 6.0 + t * 0.004));
    P = overP(P, mix(air, brk, 0.15 * brkK) * 1.04, ss(0.40, 0.85, mist) * ss(GZ + 0.12, GZ - 0.01, q.y) * ss(GZ - 0.10, GZ - 0.02, q.y) * 0.40);
    // pale motes rising round the roots
    for (int j = 0; j < 2; j++) {
        float fj = float(j);
        vec2 mq = p * (16.0 - fj * 6.0) + vec2(t * 0.04 + fj * 3.0, sin(t * 0.2 + fj) * 0.3 - t * (0.05 + fj * 0.03));
        vec2 mid = floor(mq);
        float mh = hash12(mid + fj * 11.0);
        vec2 mo = fract(mq) - 0.5 - (hash22(mid + fj) - 0.5) * 0.6;
        float mote = step(0.90, mh) * (ss(0.07 + fj * 0.05, 0.0, length(mo)) + 0.30 * ss(0.28, 0.0, length(mo)))
                   * (0.5 + 0.5 * sin(t * (0.8 + mh) + mh * 40.0));
        P.rgb += mix(vec3(0.75, 0.90, 1.0), brk, 0.35 * dayL) * mote * ss(0.55, 0.12, p.y) * ss(0.25, -0.35, p.x) * mix(0.45, 1.0, n) * (1.0 - fj * 0.3);
    }
    // a few leaves coming down from the crown
    for (int j = 0; j < 2; j++) {
        float fj = float(j);
        vec2 r = p * (8.0 - fj * 3.0);
        r.y += t * (0.08 + fj * 0.06);
        r.x += sin(r.y * 0.8 + t * 0.5 + fj * 2.0) * 0.35 - t * 0.03;
        vec2 cid = floor(r);
        vec2 f = fract(r) - 0.5;
        float h = hash12(cid + fj * 19.0);
        if (h < 0.90) continue;
        vec2 o = (hash22(cid + fj * 5.0) - 0.5) * 0.45;
        float spin = t * (1.0 + h * 1.8) + h * 40.0;
        vec2 d = rot2(spin) * (f - o);
        d.x /= 0.25 + 0.75 * abs(sin(spin * 0.8 + h));
        float sz = 0.05 + fj * 0.02;
        float lm = ss(sz, sz - 0.012 - fj * 0.02, length(d * vec2(1.0, 2.0)) + abs(d.x) * 0.35);
        vec3 lc = mix(vec3(0.40, 0.50, 0.18), vec3(0.80, 0.60, 0.22), hash12(cid + 3.0)) * mix(vec3(0.35), L, 0.7 * dayL);
        lc = mix(lc, vec3(0.03, 0.04, 0.07), n * 0.85);
        P = overP(P, lc, lm * 0.8);
    }
    return P;
}
