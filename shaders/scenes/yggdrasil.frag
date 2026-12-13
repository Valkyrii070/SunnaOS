
// Yggdrasil, the world tree. It stands on a high moor above a forest valley, so big that the air between you and it
// turns it blue-grey. Its trunk is a rope of great strands wound round each other; its roots come out of it like
// buttresses and arch over the moss; thin waterfalls drop from under the crown, which goes up into the cloud.
// Behind it, to the right, the sun breaks through and lays shafts of light down into the valley. Pale motes drift
// round the roots. It follows the sun: gold by day, a deep orange burn at sunset, and at night a blue darkness where
// the moon breaks through instead and the waterfalls and the motes are the brightest things.
const float GZ = 0.215;     // the moor at the tree's foot
const float HOR = 0.315;    // the far horizon
const float X0 = -0.24;     // the trunk's axis at its foot
const float TAU = 6.2831853;
mat2 rot2(float a) { float c = cos(a), s = sin(a); return mat2(c, -s, s, c); }
vec2 sdSeg(vec2 p, vec2 a, vec2 b) {
    vec2 pa = p - a, ba = b - a;
    float h = clamp(dot(pa, ba) / dot(ba, ba), 0.0, 1.0);
    return vec2(length(pa - ba * h), h);
}
vec2 bez(vec2 a, vec2 b, vec2 c, float u) { return mix(mix(a, b, u), mix(b, c, u), u); }
float n2(vec2 q) { return noise(q) * 0.65 + noise(q * 2.1 + 3.7) * 0.35; }

float axisX(float y) { return X0 + 0.035 * sin(y * 3.2 + 0.5) + (y - GZ) * 0.05; }
float radY(float y)  { return 0.115 + 0.21 * exp(-(y - GZ) * 7.0) + 0.07 * ss(0.58, 0.82, y); }
// the edge of the moor: level round the tree, falling away to the right towards the valley
float moorY(float x) { return GZ + 0.006 * sin(x * 9.0) - 0.095 * pow(ss(-0.05, 0.85, x), 1.3) + 0.008 * (fbm1(x * 7.0) - 0.5); }
// the crown, seen from below: > 0 inside. Off the top and the left, it ends on the right before the light
float crownF(vec2 c) {
    float low = 0.705 + 0.045 * sin(c.x * 4.0 + 0.7) - 0.06 * ss(-0.3, -0.8, c.x) + 0.035 * ss(0.05, 0.35, c.x);
    float right = 0.30 + 0.34 * ss(0.68, 1.08, c.y);
    float d = min(c.y - low, (right - c.x) * 0.8);
    return d + (n2(c * 3.2 + 7.0) - 0.5) * 0.11 + 0.12 * ss(0.84, 1.0, c.y) * ss(0.45, 0.1, c.x);
}

vec3 paint(vec2 p, float t) {
    float e = px();
    float n = nightK(), hi = highK();
    float day = ss(-0.14, 0.04, sun.y);
    vec3 L = lightCol();
    // the break in the cloud: the sun's light by day, the moon's at night
    vec2 sp = vec2(0.50 + sun.x * 0.12, HOR + 0.15 + clamp(sun.y, -0.25, 0.55) * 0.42);
    sp = mix(sp, vec2(0.46, 0.60), nightK());
    vec3 burn = mix(mix(glowA.rgb, glowB.rgb, 0.25 + 0.35 * sun.z) * 1.1, vec3(1.0, 0.95, 0.84), hi * 0.75);
    vec3 brk = mix(burn, vec3(0.62, 0.70, 0.92), n);
    float brkK = mix(1.0, 0.45, n);
    vec3 hor = horizonCol(), zen = zenithCol();
    // the air: what distance turns everything into
    vec3 air = mix(mix(hor, zen, 0.45) * mix(0.95, 0.75, day * (1.0 - hi)), vec3(0.08, 0.10, 0.17), n * 0.6);
    air = mix(air, brk * 0.9, 0.18 * brkK);
    float sd = length((p - sp) * vec2(0.85, 1.0));
    float glow = exp(-sd * 2.4);
    // ---- the sky: banks of heavy cloud, lit at the edges facing the light
    vec3 col = mix(hor, zen, pow(ss(HOR, 1.0, p.y), 0.8));
    col = mix(col, vec3(0.05, 0.07, 0.13), n * 0.4);
    col += brk * (0.55 * glow + 0.6 * exp(-sd * 9.0)) * brkK;
    vec2 cq = p * vec2(1.3, 2.4) + vec2(t * 0.005, 0.0);
    vec2 warp = vec2(fbm(cq * 0.6 + t * 0.002), fbm(cq * 0.6 + 4.0));
    float cl = fbm(cq + warp * 1.1);
    vec2 toS = normalize(sp - p + 1e-4);
    float cl2 = fbm(cq + warp * 1.1 + toS * vec2(1.3, 2.4) * 0.035);
    float dens = ss(0.42, 0.72, cl) * ss(HOR + 0.01, HOR + 0.08, p.y);
    float rim = clamp((cl - cl2) * 9.0, 0.0, 1.0);
    vec3 cloudBody = mix(mix(zen, hor, 0.35) * mix(0.55, 0.80, hi), vec3(0.04, 0.05, 0.09), n * 0.7);
    vec3 cloudC = cloudBody + brk * (rim * (0.35 + 1.4 * glow) + glow * 0.45) * brkK;
    col = mix(col, cloudC, dens * mix(0.85, 0.55, ss(0.25, 0.0, sd)));
    col += stars(p, t, 0.05) * n * (1.0 - dens) * ss(HOR + 0.05, HOR + 0.3, p.y) * vec3(0.8, 0.88, 1.0);
    // distant ridges along the horizon
    for (int k = 0; k < 2; k++) {
        float fk = float(k);
        float ry = HOR + 0.035 - fk * 0.018 + 0.028 * (fbm1(p.x * (3.0 + fk * 2.0) + fk * 7.0) - 0.4);
        vec3 rc = mix(air, mix(hor, brk, 0.3 * glow) * 0.95, 0.55 - fk * 0.15);
        rc = mix(rc, vec3(0.06, 0.08, 0.13), n * 0.5 * (0.6 + fk * 0.2));
        col = mix(col, rc, ss(ry + e, ry - e, p.y));
    }
    // ---- the valley below the moor: rows of forest in luminous mist
    for (int k = 0; k < 3; k++) {
        float fk = float(k);
        float sc = 70.0 - fk * 22.0;
        float base = HOR - 0.012 - fk * 0.035;
        float cx = floor(p.x * sc);
        float best = 0.0;
        for (int j = -1; j <= 1; j++) {
            float cc = cx + float(j);
            float hh = hash11(cc * 1.7 + fk * 31.0);
            vec2 c = vec2((cc + 0.5 + (hh - 0.5) * 0.7) / sc, base + (hash11(cc * 2.3 + fk) - 0.5) * 0.016 + 0.010 * (fbm1(cc * 0.15 + fk * 5.0) - 0.5) * 2.0);
            float r = (0.55 + 0.85 * hh) / sc;
            best = max(best, ss(r + e, r - e, length((p - c) * vec2(1.0, 0.85))));
        }
        float fm = max(best, ss(base + e, base - e, p.y));
        float far = 1.0 - fk / 3.0;
        vec3 fc = mix(vec3(0.05, 0.08, 0.06), vec3(0.20, 0.27, 0.15), day) * mix(vec3(0.8), L, 0.5 * day);
        fc = mix(fc, air * 1.02 + brk * 0.15 * glow * brkK, 0.35 + 0.45 * far);
        col = mix(col, fc, fm);
        // mist lying between the rows
        col = mix(col, mix(air, brk, 0.25 * brkK * glow) * 1.05, ss(base - 0.025, base + 0.002, p.y) * ss(base + 0.02, base, p.y) * 0.45 * (1.0 - fm * 0.5));
    }
    col = mix(under, col, layerK(1));                  // the sky and the valley are the background
    // ---- the moor: moss and grass coming towards you, darker as it comes
    float mY = moorY(p.x);
    if (p.y < mY + 0.01) {
        float dz = 0.10 / max(GZ + 0.02 - p.y, 0.004);
        vec2 w = vec2(p.x * dz, dz);
        float gr = fbm(w * 2.5);
        vec3 gc = mix(vec3(0.06, 0.09, 0.05), vec3(0.24, 0.30, 0.13), ss(0.30, 0.78, gr));
        gc *= 0.80 + 0.25 * noise(vec2(p.x * 260.0, p.y * 70.0)) + 0.15 * noise(vec2(p.x * 900.0, p.y * 25.0));
        gc *= mix(0.55, 1.0, ss(0.0, 0.45, abs(p.x - X0 - 0.05)));
        gc *= mix(vec3(0.55), L, 0.7 * day) * mix(0.45, 1.0, ss(0.0, GZ, p.y));
        // light lying on the moor where the shafts come down
        float patchMask = ss(0.55, 0.75, fbm(w * 0.8 + vec2(t * 0.01, 0.0)));
        gc += brk * 0.10 * day * patchMask * ss(-0.3, 0.6, p.x) * brkK;
        gc = mix(gc, vec3(0.012, 0.02, 0.03) + vec3(0.02, 0.03, 0.05) * gr, n * 0.85);
        gc = mix(gc, air, (1.0 - exp(-dz * 0.05)) * 0.55);
        float ty = clamp(p.y / (GZ - 0.035), 0.0, 1.0);
        float tx = mix(0.30, 0.112, pow(ty, 0.8)) + 0.025 * sin(ty * 4.0);
        float tw = mix(0.15, 0.004, pow(ty, 0.55));
        float trail = ss(tw, tw * 0.55, abs(p.x - tx) + (noise(vec2(p.x * 90.0, p.y * 30.0)) - 0.5) * tw * 0.5) * step(p.y, GZ - 0.032);
        vec3 tc = mix(vec3(0.24, 0.21, 0.15), vec3(0.38, 0.34, 0.25), noise(vec2(p.x * 120.0, p.y * 40.0))) * mix(vec3(0.5), L, 0.7 * day) * mix(0.55, 1.0, ss(0.0, GZ, p.y));
        tc = mix(tc, gc, ss(0.3, 0.8, noise(vec2(p.x * 60.0, p.y * 20.0))) * 0.45);            // grass growing back into it
        tc = mix(tc, vec3(0.02, 0.03, 0.04) + vec3(0.03, 0.035, 0.05) * gr, n * 0.85);
        tc = mix(tc, air, (1.0 - exp(-dz * 0.05)) * 0.55);
        gc = mix(gc, tc, trail * 0.80);
        float fgBand = ss(0.085, 0.055, p.y);
        float moorK = layerSel <= 1 ? 1.0 : layerSel == 2 ? 1.0 - fgBand : fgBand;
        col = mix(col, gc, ss(mY + e, mY - e, p.y) * moorK);
        // the edge of the moor catches the light
        col += brk * 0.12 * day * brkK * ss(mY - 0.006, mY, p.y) * ss(mY + 0.002, mY, p.y) * ss(0.0, 0.5, p.x) * (layerSel == 3 ? 0.0 : 1.0);
    }
    // ---- the trunk: eight great strands wound round each other like a rope
    float ax = axisX(p.y);
    float R = radY(p.y);
    float z1 = -9.0, m1 = 0.0, z2 = -9.0, m2 = 0.0;
    vec3 c1 = vec3(0.0), c2 = vec3(0.0);
    vec3 L3 = normalize(vec3(clamp((sp.x - p.x) * 2.0, -1.0, 1.0), 0.30, 0.65));
    float shadeY = mix(0.40, 1.0, ss(0.74, 0.42, p.y));                               // under the crown it is dim
    vec3 ambient = mix(vec3(0.030, 0.035, 0.065), vec3(0.17, 0.19, 0.23), day);
    vec3 sunL = mix(L, vec3(1.0, 0.93, 0.84), 0.35) * 1.15;
    for (int i = 0; i < 8; i++) {
        float fi = float(i);
        float h = hash11(fi * 7.31 + 1.0);
        float tau = 6.0;
        float ty = p.y - GZ;
        float tw = mix(0.11 + (ty - 0.11) * 0.12, ty, ss(0.07, 0.15, ty));          // the twist stops at the foot: the strands go down and out
        float a = fi * TAU / 8.0 + h * 0.20 + tw * tau + 0.10 * sin(p.y * 5.0 + fi * 1.7);
        float xi = ax + R * cos(a) * mix(0.74, 0.92, ss(GZ + 0.15, GZ, p.y));
        float zi = sin(a);
        float slope = -R * sin(a) * tau * 0.74;
        float splay = ss(GZ + 0.15, GZ - 0.01, p.y);
        float th = R * (0.31 + 0.08 * h) * (0.88 + 0.12 * sin(p.y * 9.0 + fi * 2.0) + 0.05 * noise(vec2(p.y * 30.0, fi))) * mix(1.0, 0.42 + 0.14 * h, splay);
        float dperp = (p.x - xi) / sqrt(1.0 + slope * slope);
        float m = ss(th + e, th - e, abs(dperp)) * ss(GZ - 0.04, GZ - 0.005, p.y + 0.012 * zi);
        if (m < 0.003) continue;
        float sv = clamp(dperp / th, -1.0, 1.0);
        vec3 nrm = normalize(vec3(cos(a) * 0.5 + sv * 0.85, 0.08, sin(a) * 0.5 + sqrt(1.0 - sv * sv) * 0.7));
        float lit = clamp(dot(nrm, L3), 0.0, 1.0);
        float bark = noise(vec2(sv * 9.0 + fi * 5.0, p.y * 4.0 + fi)) * 0.5 + noise(vec2(sv * 24.0 + fi, p.y * 11.0)) * 0.3 + noise(vec2(sv * 60.0, p.y * 30.0 + fi)) * 0.2;
        float ridge = 0.62 + 0.38 * ss(0.25, 0.65, 0.5 + 0.5 * sin(sv * 7.0 + bark * 5.0 + fi));
        vec3 wood = mix(vec3(0.14, 0.12, 0.10), vec3(0.40, 0.35, 0.29), bark * 0.75 + 0.25 * lit) * ridge;
        float occl = mix(0.30, 1.0, ss(1.0, 0.45, abs(sv))) * mix(0.45, 1.0, ss(-0.9, 0.5, zi));
        vec3 sc = wood * mix(ambient, sunL, lit * day * shadeY) * occl;
        // moss in the lower windings, on the faces turned up and out
        float moss = ss(0.46, 0.70, fbm(vec2(sv * 2.0 + fi * 3.0, p.y * 9.0)) + 0.12 * splay) * ss(0.55, GZ + 0.05, p.y) * ss(0.0, 0.7, nrm.z + 0.2 * splay);
        vec3 mossC = mix(vec3(0.07, 0.11, 0.05), vec3(0.33, 0.45, 0.15), lit) * mix(0.35, 1.0, day) * mix(vec3(0.9), L, 0.3 * day) * occl;
        sc = mix(sc, mossC, moss * 0.85);
        sc += brk * pow(lit, 5.0) * 0.20 * day * brkK * ss(0.2, 0.9, zi + 0.6);     // the lit edge of the winding
        sc = mix(sc, vec3(0.012, 0.014, 0.028) + vec3(0.05, 0.065, 0.11) * lit * (0.5 + bark) * occl, n * 0.88);
        float zs = R * 0.74 * zi + th * sqrt(1.0 - sv * sv) * 1.2;
        if (zs > z1) { z2 = z1; m2 = m1; c2 = c1; z1 = zs; m1 = m; c1 = sc; }
        else if (zs > z2) { z2 = zs; m2 = m; c2 = sc; }
    }
    float trunkM = m1 + (1.0 - m1) * m2;
    vec3 trunkC = mix(c2, c1, m1 / max(trunkM, 1e-3));
    // between the strands: the dark inside of the braid
    float hollow = ss(0.98, 0.84, abs(p.x - ax) / R) * ss(GZ - 0.01, GZ + 0.02, p.y) * ss(0.86, 0.80, p.y);
    vec3 hollowC = mix(vec3(0.008, 0.008, 0.012), vec3(0.030, 0.026, 0.026), day);
    trunkC = mix(hollowC, trunkC, trunkM);
    float tM = max(trunkM, hollow);
    // ---- the great limbs, leaving the top of the trunk for the crown
    float limbM = 0.0;
    vec3 limbC = vec3(0.0);
    for (int k = 0; k < 6; k++) {
        float fk = float(k);
        float sg = (k < 3) ? -1.0 : 1.0;
        float h = hash11(fk * 4.7 + 2.0);
        float y0 = 0.60 + 0.05 * h;
        vec2 A = vec2(axisX(y0) + sg * radY(y0) * 0.5, y0);
        vec2 C = vec2(A.x + sg * (0.22 + 0.35 * h + 0.12 * mod(fk, 3.0)), 0.80 + 0.22 * hash11(fk * 9.1));
        vec2 B = vec2(mix(A.x, C.x, 0.65), A.y + 0.05 + 0.04 * h);
        vec2 prev = A;
        for (int sI = 1; sI <= 6; sI++) {
            float u = float(sI) / 6.0;
            vec2 cur = bez(A, B, C, u);
            vec2 d = sdSeg(p, prev, cur);
            float uu = (float(sI) - 1.0 + d.y) / 6.0;
            float th = (0.055 - 0.012 * mod(fk, 3.0)) * mix(1.0, 0.35, uu);
            float m = ss(th + e, th - e, d.x);
            if (m > limbM) {
                vec2 dir = normalize(cur - prev);
                float side = dot(p - prev, vec2(-dir.y, dir.x)) / th;
                float lit = clamp(side * sign(-dir.y + 1e-4) * 0.5 + 0.5, 0.0, 1.0) * ss(-0.3, 0.6, sp.x - p.x);
                float bark = noise(vec2(uu * 30.0 + fk * 7.0, side * 4.0));
                vec3 lc = mix(vec3(0.10, 0.08, 0.07), vec3(0.26, 0.22, 0.18), bark) * mix(ambient, sunL, lit * day * 0.5) * 0.6;
                limbM = m; limbC = mix(lc, vec3(0.01, 0.012, 0.022), n * 0.88);
            }
            prev = cur;
        }
    }
    // ---- roots: buttresses that leave the trunk and dive into the moss, a few arching high enough to walk under
    float rz1 = -9.0, rm1 = 0.0, rz2 = -9.0, rm2 = 0.0;
    vec3 rc1 = vec3(0.0), rc2 = vec3(0.0);
    for (int k = 0; k < 10; k++) {
        float fk = float(k);
        float h = hash11(fk * 3.3 + 0.7), h2 = hash11(fk * 9.7 + 0.1);
        float sg = mod(fk, 2.0) < 0.5 ? -1.0 : 1.0;
        float yS = GZ + 0.02 + (sg < 0.0 ? 0.12 : 0.06) * h;
        vec2 A = vec2(axisX(yS) + sg * radY(yS) * (0.70 + 0.20 * h2), yS);
        float reach = 0.10 + 0.42 * h * (sg < 0.0 ? 1.15 : 0.95) * (0.7 + 0.6 * h2);
        float back = (k == 4 || k == 7) ? 1.0 : 0.0;
        vec2 C = vec2(A.x + sg * reach * mix(1.0, 0.6, back), mix(GZ - 0.015 - 0.11 * h2, GZ + 0.012, back));
        float arch = k == 2 ? 0.095 : k == 5 ? 0.05 : 0.004 + 0.03 * h2 * h;
        vec2 B = vec2(mix(A.x, C.x, 0.5), max(A.y, C.y) + arch);
        float th0 = (0.018 + 0.050 * h2 * h2) * mix(1.0, 0.7, back);
        float zr = -C.y;                                   // the nearer its foot, the more it is in front
        vec2 prev = A;
        float bestM = 0.0;
        vec3 bestC = vec3(0.0);
        for (int sI = 1; sI <= 12; sI++) {
            float u = float(sI) / 12.0;
            vec2 cur = bez(A, B, C, u);
            vec2 d = sdSeg(p, prev, cur);
            float uu = (float(sI) - 1.0 + d.y) / 12.0;
            float th = th0 * mix(1.0, 0.28, pow(uu, 0.8)) * (0.80 + 0.36 * noise(vec2(uu * 9.0, fk * 3.0)) + 0.18 * ss(0.68, 0.9, noise(vec2(uu * 26.0, fk)))) * (1.0 + 0.35 * ss(0.22, 0.0, uu));
            float m = ss(th + e, th - e, d.x) * ss(1.0, 0.84, uu);
            if (m > bestM) {
                vec2 dir = normalize(2.0 * (1.0 - uu) * (B - A) + 2.0 * uu * (C - B));
                vec2 nn = vec2(-dir.y, dir.x);
                if (nn.y < 0.0) nn = -nn;
                float side = clamp(dot(p - bez(A, B, C, uu), nn) / th, -1.0, 1.0);       // -1 underside … +1 the back
                vec3 nrm = normalize(vec3(nn.x * side, nn.y * side * 0.9 + 0.1, sqrt(1.0 - side * side) * 0.8));
                float lit = clamp(dot(nrm, L3), 0.0, 1.0);
                float bark = noise(vec2(uu * 9.0 + fk * 9.0, side * 7.0)) * 0.5 + noise(vec2(uu * 30.0, side * 18.0 + fk)) * 0.3 + noise(vec2(uu * 90.0, side * 40.0)) * 0.2;
                vec3 wood = mix(vec3(0.15, 0.12, 0.09), vec3(0.42, 0.35, 0.26), bark * 0.7 + 0.3 * lit);
                vec3 rc = wood * mix(ambient, sunL, lit * day) * mix(0.40, 1.0, ss(-1.0, 0.2, side)) * (0.70 + 0.30 * ss(0.3, 0.7, bark));
                float moss = ss(-0.1, 0.6, side) * ss(0.42, 0.68, fbm(vec2(uu * 9.0 + fk * 4.0, side * 1.5 + fk)));
                vec3 mossC = mix(vec3(0.07, 0.12, 0.05), vec3(0.36, 0.50, 0.16), lit) * mix(0.35, 1.0, day) * mix(vec3(0.9), L, 0.3 * day);
                rc = mix(rc, mossC, moss * 0.9);
                rc += brk * pow(lit, 6.0) * 0.18 * day * brkK;
                rc = mix(rc, vec3(0.012, 0.016, 0.028) + vec3(0.05, 0.065, 0.11) * lit * (0.5 + bark), n * 0.88);
                bestM = m; bestC = rc;
            }
            prev = cur;
        }
        if (bestM < 0.003) continue;
        if (zr > rz1) { rz2 = rz1; rm2 = rm1; rc2 = rc1; rz1 = zr; rm1 = bestM; rc1 = bestC; }
        else if (zr > rz2) { rz2 = zr; rm2 = bestM; rc2 = bestC; }
    }
    float rootM = rm1 + (1.0 - rm1) * rm2;
    vec3 rootC = mix(rc2, rc1, rm1 / max(rootM, 1e-3));
    // the trunk, the limbs and the roots are far off and huge: the air lies over them
    float hazeT = mix(0.22, 0.40, ss(GZ, 0.85, p.y));
    trunkC = mix(trunkC, air, hazeT * (1.0 - n * 0.5) * mix(0.35, 1.0, trunkM));
    trunkC = mix(trunkC, mix(vec3(0.02, 0.03, 0.03), vec3(0.08, 0.09, 0.08), day), ss(0.72, 0.90, p.y) * 0.75);
    limbC = mix(limbC, air, 0.16 * (1.0 - n * 0.5));
    rootC = mix(rootC, air, 0.16 * (1.0 - n * 0.5));
    col = mix(col, rootC, rootM * layerK(2));
    col = mix(col, limbC, limbM * layerK(2));
    col = mix(col, trunkC, tM * layerK(2));
    float woodM = max(max(tM, rootM), limbM);
    // ---- waterfalls dropping from the limbs under the crown onto the roots: two full, one thin, mist round them
    for (int k = 0; k < 3; k++) {
        float fk = float(k);
        float wx0 = k == 0 ? X0 - 0.140 : k == 1 ? X0 + 0.105 : X0 + 0.235;
        float top = k == 0 ? 0.66 : k == 1 ? 0.69 : 0.70;
        float foot = GZ + (k == 0 ? 0.030 : k == 1 ? 0.012 : 0.040);
        float full = k == 2 ? 0.35 : k == 0 ? 1.0 : 0.80;
        float fall = clamp((top - p.y) / (top - foot), 0.0, 1.0);                     // 0 at the lip … 1 at the foot
        float wx = wx0 + 0.003 * sin(p.y * 11.0 + fk * 2.0 + t * 0.30);
        float ww = (0.0020 + 0.0075 * full * pow(fall, 0.7)) * (0.85 + 0.30 * noise(vec2(p.y * 6.0 - t * 0.5, fk)));
        float along = ss(top + 0.005, top - 0.02, p.y) * ss(foot - 0.004, foot + 0.010, p.y);
        float dxw = (p.x - wx) / ww;
        // three braided streams inside the fall, foam streaking down them
        float braid = 0.0;
        for (int s = 0; s < 3; s++) {
            float fs = float(s);
            float off = (fs - 1.0) * 0.55 + 0.25 * sin(p.y * 9.0 + fs * 2.1 + fk);
            braid = max(braid, ss(0.55, 0.15, abs(dxw - off)));
        }
        float body = ss(1.0 + e / ww, 1.0 - e / ww, abs(dxw)) * mix(0.55, 1.0, braid);
        float foam = ss(0.25, 0.85, noise(vec2(dxw * 4.0 + fk * 7.0, p.y * 9.0 + t * 2.6)));          // streaks running down
        foam = 0.30 + 0.70 * foam * (0.70 + 0.30 * noise(vec2(dxw * 12.0, p.y * 70.0 + t * 7.0)));
        vec3 wc = mix(vec3(0.42, 0.52, 0.70), mix(vec3(0.90, 0.93, 0.96), brk, 0.18), day) * mix(0.80, 1.0, day);
        float edgeFray = ss(1.0, 0.55, abs(dxw) + (noise(vec2(p.y * 40.0 + t * 2.0, fk)) - 0.5) * 0.5);
        col = mix(col, wc * mix(0.70, 1.08, foam), body * along * mix(0.35, 0.80, foam) * edgeFray * layerK(2));
        float wmist = (0.05 * exp(-abs(p.x - wx) / (ww * 2.5)) + 0.04 * exp(-abs(p.x - wx) * 30.0) * full) * along;
        col = layerSel == 0 ? col + wc * wmist : mix(col, wc, clamp(wmist * 1.3, 0.0, 1.0) * layerK(2));          // the mist it drags with it
        float spray = exp(-length((p - vec2(wx, foot + 0.006)) * vec2(16.0, 26.0) / (0.6 + 0.4 * full))) * (0.6 + 0.4 * noise(vec2(p.x * 50.0 + t * 0.4, p.y * 50.0 - t * 1.6)));
        col = mix(col, wc * 0.92, spray * 0.50 * (0.5 + 0.5 * full) * layerK(2));
    }
    // ---- the crown: clumps of leaves upon clumps, dark, lit at the edges facing the light, lost in cloud at the top
    float cz = -9.0, cM = 0.0;
    vec3 cC = vec3(0.0);
    for (int layer = 0; layer < 3; layer++) {
        float fl = float(layer);
        float r = 0.075 * pow(0.60, fl);
        float scl = 1.0 / (r * 1.55);
        vec2 q = p * scl + fl * 3.1;
        vec2 c0 = floor(q);
        for (int j = -1; j <= 1; j++) for (int i = -1; i <= 1; i++) {
            vec2 gc = c0 + vec2(float(i), float(j));
            float h = hash12(gc + fl * 17.0);
            vec2 ctr = (gc + 0.5 + (hash22(gc + fl * 3.0) - 0.5) * 0.8 - fl * 3.1) / scl;
            float f = crownF(ctr);
            float rr = r * (0.70 + 0.55 * h);
            if (f < -rr * (layer > 0 ? 0.25 : 0.55)) continue;
            if (layer > 0 && f > 0.10) continue;                                // small clumps only at the edges
            if (f > 0.05 && ctr.y < 0.84 && n2(ctr * 5.0 + 3.0) > 0.70) continue;               // gaps where the sky shows through
            vec2 sw = vec2(sin(t * 0.30 + h * 9.0), cos(t * 0.26 + h * 5.0)) * 0.0025 * (1.0 + fl);
            vec2 d = (p - ctr - sw) / rr;
            vec2 ds = rot2(h * 6.2832) * d;
            ds.x *= 0.70 + 0.45 * fract(h * 7.31);
            float edge = length(ds) + (noise(d * 2.3 + h * 5.0) - 0.5) * 0.55 + (noise(d * 6.0 + h * 9.0) - 0.5) * 0.25 + (noise(d * 15.0 + h * 4.0) - 0.5) * 0.18;
            float m = ss(1.0, 1.0 - 2.0 * e / rr - 0.02, edge);
            if (m < 0.003) continue;
            float dd = clamp(dot(d, d), 0.0, 1.0);
            float zz = h * 0.8 - ctr.y * 1.5 + fl * 0.15;
            vec3 nrm = normalize(vec3(d, sqrt(1.0 - dd)));
            vec2 ts = normalize(sp - ctr + 1e-4);
            float lit = clamp(dot(nrm, normalize(vec3(ts * 0.8, 0.6))), 0.0, 1.0);
            float skyL = clamp(nrm.y * 0.5 + 0.5, 0.0, 1.0);
            float ao = mix(0.40, 1.0, ss(1.05, 0.45, edge));
            float exposed = ss(0.16, -0.02, f);
            float sunK = exposed * (0.30 + 0.70 * exp(-length(ctr - sp) * 1.4));
            vec2 lq = p * 120.0 + h * 13.0;
            float a1 = noise(lq) * 0.7 + noise(lq * 2.2 + 3.0) * 0.3;
            float a2 = noise(lq - ts * 0.5) * 0.7 + noise(lq * 2.2 + 3.0 - ts * 1.1) * 0.3;
            float leafHi = clamp((a1 - a2) * 2.4, 0.0, 1.0);
            float tex = a1;
            vec3 base = mix(vec3(0.012, 0.020, 0.026), mix(vec3(0.045, 0.075, 0.045), vec3(0.075, 0.115, 0.065), hi), day);
            vec3 lc = base * (0.45 + 0.85 * skyL) * ao * (0.75 + 0.50 * tex) * mix(0.65, 1.0, exposed);
            vec3 sunTint = mix(brk * 0.50 + vec3(0.03, 0.07, 0.0), vec3(0.36, 0.46, 0.22), hi * 0.5);
            lc += sunTint * (pow(lit, 1.5) * (0.35 + 0.8 * leafHi) + 0.10 * leafHi) * sunK * day * brkK * ao;
            lc += base * 0.6 * leafHi * skyL * ao;
            lc += vec3(0.07, 0.10, 0.18) * pow(lit, 2.0) * sunK * n * (0.5 + leafHi);                                                       // moonlit edges
            lc = mix(lc, air, 0.10 + 0.20 * ss(0.80, 1.0, p.y));
            if (zz > cz) { cC = mix(cC, lc, cM > 0.0 ? m : 1.0); cz = zz; }
            else { cC = mix(lc, cC, cM); }
            cM = max(cM, m);
        }
    }
    {
        float low = 0.705 + 0.045 * sin(p.x * 4.0 + 0.7) - 0.06 * ss(-0.3, -0.8, p.x) + 0.035 * ss(0.05, 0.35, p.x) - 0.030;
        float sxs = p.x * 260.0 + sin(t * 0.6 + p.y * 30.0) * 0.6 * ss(low, low - 0.08, p.y);
        float cs = floor(sxs);
        float hs = hash11(cs * 3.7);
        float len = 0.015 + 0.075 * hash11(cs * 1.9) * hash11(cs * 5.3);
        float strand = step(0.55, hs) * ss(0.40, 0.10, abs(fract(sxs) - 0.5)) * ss(low + 0.01, low - 0.002, p.y) * ss(low - len - 0.004, low - len + 0.010, p.y);
        strand *= step(p.x, 0.30 + 0.34 * ss(0.68, 1.08, p.y)) * step(-0.05, crownF(vec2(p.x, low + 0.03)));
        vec3 sc = mix(vec3(0.02, 0.03, 0.03), mix(vec3(0.10, 0.12, 0.08), vec3(0.16, 0.18, 0.12), hi), day);
        sc = mix(sc, air, 0.25);
        col = mix(col, sc, strand * 0.85 * (1.0 - cM) * layerK(2));
    }
    col = mix(col, cC, cM * layerK(2));
    // the top of the crown going up into cloud
    col = mix(col, mix(cloudBody, air, 0.5) + brk * 0.08 * glow * brkK, ss(0.88, 1.02, p.y) * ss(0.55, 0.82, cl) * 0.28 * ss(0.4, -0.2, p.x) * layerK(2));
    // mist drifting low across the roots and the foot of the trunk
    float mist = fbm(vec2(p.x * 2.4 - t * 0.012, p.y * 6.0 + t * 0.004));
    col = mix(col, mix(air, brk, 0.15 * brkK) * 1.04, ss(0.40, 0.85, mist) * ss(GZ + 0.12, GZ - 0.01, p.y) * ss(GZ - 0.10, GZ - 0.02, p.y) * 0.40 * fxK());
    // ---- shafts of light coming down from the break, through the gaps, into the valley
    vec2 dv = p - sp;
    float ang = atan(dv.y, dv.x);
    float rays = pow(ss(0.42, 0.88, fbm1(ang * 6.0 + t * 0.010)), 1.5) * ss(0.02, -0.15, dv.y);
    float through = 1.0 - cM * 0.85;
    col += brk * rays * exp(-length(dv) * 1.3) * 0.22 * brkK * mix(1.0, 0.5, n) * (layerSel == 1 ? 1.0 : through * (1.0 - woodM * 0.5)) * layerK(1);
    // ---- standing stones on the moor to the right, and a walker among the roots for scale
    for (int k = 0; k < 4; k++) {
        float fk = float(k);
        vec2 base = vec2(0.33 + fk * 0.055 + 0.02 * hash11(fk), moorY(0.33 + fk * 0.055) - 0.035 - 0.012 * hash11(fk * 3.0));
        float hgt = 0.050 + 0.030 * hash11(fk * 5.0) - (k == 2 ? 0.020 : 0.0);
        float wid = 0.013 + 0.006 * hash11(fk * 7.0);
        vec2 q = p - base;
        q.x -= q.y * (hash11(fk * 9.0) - 0.5) * 0.4;
        float edgeN = (noise(vec2(q.y * 70.0, fk * 7.0)) - 0.5) * 0.006;
        float shape = max(abs(q.x + edgeN) - wid * (1.0 - 0.25 * q.y / hgt), q.y - hgt + abs(q.x) * (0.8 + hash11(fk) * 1.2));
        float sm = ss(e, -e, shape) * step(-0.02, q.y);
        float lit = ss(-wid, wid, q.x);
        vec3 stone = mix(vec3(0.035, 0.04, 0.045), vec3(0.13, 0.13, 0.12), day) * (0.75 + 0.5 * noise(q * 160.0));
        stone = mix(stone, mix(vec3(0.04, 0.06, 0.03), vec3(0.12, 0.16, 0.07), day), ss(hgt * 0.45, 0.0, q.y) * 0.6 * noise(q * 90.0 + fk));
        stone *= mix(0.6, 1.0, lit);
        stone += brk * 0.12 * day * brkK * ss(wid * 0.5, wid, q.x + edgeN);
        stone = mix(stone, vec3(0.012, 0.016, 0.026), n * 0.85);
        stone = mix(stone, air, 0.10);
        col = mix(col, stone, sm * layerK(2));
    }
    {
        vec2 q = p - vec2(0.115, moorY(0.115) - 0.030);
        float body = max(abs(q.x) - (0.0026 - q.y * 0.06), q.y - 0.0105);
        body = min(body, length(q - vec2(0.0, 0.0128)) - 0.0021);
        body = min(body, max(abs(q.x - 0.0045 + q.y * 0.08) - 0.0004, q.y - 0.016));
        float fm = ss(e * 0.8, -e * 0.8, body) * step(-0.001, q.y);
        col = mix(col, mix(vec3(0.02, 0.025, 0.035), vec3(0.08, 0.08, 0.09), day), fm * 0.95 * layerK(2));
    }
    // ---- mossy boulders close by at the bottom left
    for (int k = 0; k < 3; k++) {
        float fk = float(k);
        vec2 c = k == 0 ? vec2(-0.70, 0.070) : k == 1 ? vec2(-0.565, 0.052) : vec2(-0.485, 0.058);
        float r = k == 0 ? 0.075 : k == 1 ? 0.045 : 0.022;
        vec2 q = (p - c) / r;
        q.y *= 1.25;
        float ang = atan(q.y, q.x);
        float rad = 1.0 + 0.10 * (noise1(ang * 2.5 + fk * 5.0) - 0.5) + 0.04 * noise1(ang * 9.0 + fk);
        float bm = ss(rad + 2.5 * e / r, rad - 2.5 * e / r, length(q));
        if (bm > 0.0) {
            vec3 nrm = normalize(vec3(q.x, q.y, sqrt(max(rad * rad - dot(q, q), 0.0))));
            float lit = clamp(dot(nrm, normalize(vec3(0.7, 0.5, 0.5))), 0.0, 1.0);
            vec3 rock = mix(vec3(0.07, 0.07, 0.075), vec3(0.22, 0.21, 0.20), noise(q * 6.0 + fk) * 0.6 + noise(q * 18.0) * 0.4);
            float mossK = ss(0.0, 0.5, nrm.y) * ss(0.35, 0.6, fbm(q * 2.0 + fk * 3.0));
            rock = mix(rock, vec3(0.16, 0.24, 0.07), mossK);
            vec3 bc = rock * mix(ambient * 0.9, sunL * 0.85, lit * day) * mix(0.6, 1.0, nrm.z);
            bc += brk * 0.10 * day * brkK * ss(0.75, 0.95, nrm.x) * ss(-0.2, 0.3, nrm.y);
            bc = mix(bc, vec3(0.010, 0.014, 0.024) + vec3(0.04, 0.05, 0.08) * lit, n * 0.88);
            col = mix(col, bc, bm * layerK(3));
        }
    }
    // the near grass and ferns, dark and soft against everything
    float grassTop = 0.030 + 0.022 * noise1(p.x * 120.0) + 0.010 * noise1(p.x * 380.0 + t * 0.5) + 0.05 * ss(-0.45, -0.8, p.x) * noise1(p.x * 30.0);
    col = mix(col, mix(vec3(0.008, 0.014, 0.014), vec3(0.04, 0.06, 0.035), day), ss(grassTop + e * 3.0, grassTop - e * 3.0, p.y) * layerK(3));
    // ---- pale motes drifting up round the roots; a few leaves coming down
    for (int j = 0; j < 2; j++) {
        float fj = float(j);
        vec2 mq = p * (16.0 - fj * 6.0) + vec2(t * 0.04 + fj * 3.0, sin(t * 0.2 + fj) * 0.3 - t * (0.05 + fj * 0.03));
        vec2 mid = floor(mq);
        float mh = hash12(mid + fj * 11.0);
        vec2 mo = fract(mq) - 0.5 - (hash22(mid + fj) - 0.5) * 0.6;
        float mote = step(0.90, mh) * (ss(0.07 + fj * 0.05, 0.0, length(mo)) + 0.30 * ss(0.28, 0.0, length(mo)))
                   * (0.5 + 0.5 * sin(t * (0.8 + mh) + mh * 40.0));
        col += mix(vec3(0.75, 0.90, 1.0), brk, 0.35 * day) * mote * ss(0.55, 0.12, p.y) * ss(0.25, -0.35, p.x) * mix(0.45, 1.0, n) * (1.0 - fj * 0.3) * fxK();
    }
    for (int j = 0; j < 2; j++) {
        float fj = float(j);
        vec2 q = p * (8.0 - fj * 3.0);
        q.y += t * (0.08 + fj * 0.06);
        q.x += sin(q.y * 0.8 + t * 0.5 + fj * 2.0) * 0.35 - t * 0.03;
        vec2 cid = floor(q);
        vec2 f = fract(q) - 0.5;
        float h = hash12(cid + fj * 19.0);
        if (h < 0.90) continue;
        vec2 o = (hash22(cid + fj * 5.0) - 0.5) * 0.45;
        float spin = t * (1.0 + h * 1.8) + h * 40.0;
        vec2 d = rot2(spin) * (f - o);
        d.x /= 0.25 + 0.75 * abs(sin(spin * 0.8 + h));
        float sz = 0.05 + fj * 0.02;
        float lm = ss(sz, sz - 0.012 - fj * 0.02, length(d * vec2(1.0, 2.0)) + abs(d.x) * 0.35);
        vec3 lc = mix(vec3(0.40, 0.50, 0.18), vec3(0.80, 0.60, 0.22), hash12(cid + 3.0)) * mix(vec3(0.35), L, 0.7 * day);
        lc = mix(lc, vec3(0.03, 0.04, 0.07), n * 0.85);
        col = mix(col, lc, lm * 0.8 * fxK());
    }
    if (layerSel <= 1) col = col * 0.97 + vec3(0.008, 0.010, 0.012);
    return col;
}
