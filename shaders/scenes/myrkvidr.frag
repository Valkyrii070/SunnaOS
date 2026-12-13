
// Myrkviðr, the dark forest, from inside it in the rain. Old spruce stand back into the fog row after row: tall dark
// cones whose boughs droop and curl up at the tips, fringed with hanging twigs, dead branches low on the old trunks,
// young spruce full to the ground between them. Moss and fern underfoot, a fallen trunk going green, puddles holding the
// grey light and ringing where the drops land. Rain falls in fine streaks far off and soft ones near you; heavier drops
// come off the boughs; cloud drifts through the deeper rows. Grey-green by day, a little warmth in the fog on the sun's
// side at sunrise and sunset, at night a faint blue-silver.
const float EYE = 0.17;
const float HZ = 0.41;
const float VX = 0.0;
mat2 rot2(float a) { float c = cos(a), s = sin(a); return mat2(c, -s, s, c); }
vec2 sdSeg(vec2 p, vec2 a, vec2 b) {
    vec2 pa = p - a, ba = b - a;
    float h = clamp(dot(pa, ba) / dot(ba, ba), 0.0, 1.0);
    return vec2(length(pa - ba * h), h);
}

// a spruce from the side: boughs in loose tiers that droop from the trunk and turn up at the tips, each with a fringe of
// twigs hanging under it; the upper tiers' fringes hang over the lower ones. q: across from the trunk and up, world units.
// Returns coverage; shade.x is 0 under a bough … 1 on its wet upper side, shade.y how far out along it (0 trunk … 1 tip).
float spruce(vec2 q, float id, float Yc, float Ytop, float Wmax, float aa, out vec2 shade) {
    shade = vec2(0.0);
    if (q.y < Yc - 0.30 || q.y > Ytop) return 0.0;
    float a = abs(q.x);
    float side = q.x < 0.0 ? 0.0 : 1.0;
    float cover = 0.0, bestY = -9.0;
    float tierH = 0.075 + 0.02 * hash11(id * 3.1);
    float k0 = floor((q.y - Yc) / tierH);
    for (int k = -1; k <= 4; k++) {
        float tier = k0 + float(k);
        if (tier < 0.0) continue;
        float hk = hash11(tier * 7.3 + id + side * 13.7);
        if (hk < 0.12 && tier > 1.0) continue;                                    // a bough missing here and there
        float Yt = Yc + (tier + (hk - 0.5) * 0.6) * tierH;
        if (Yt > Ytop) continue;
        float cone = pow(clamp(1.0 - (Yt - Yc) / (Ytop - Yc), 0.0, 1.0), 0.85);
        float reach = Wmax * cone * (0.70 + 0.45 * hk) + 0.03;
        float s = a / reach;
        float edgeN = (noise(vec2(q.y * 30.0, tier + id)) - 0.5) * 0.14;
        if (s > 1.0 + edgeN) continue;
        float droop = min(reach * (0.22 + 0.16 * hk), 0.20);
        float spine = Yt - droop * pow(s, 1.5) + droop * 0.55 * pow(s, 4.0);        // down, then the tip turns up
        float topT = 0.010 + 0.006 * noise(vec2(a * 160.0, tier));                     // the needles on top
        float strands = noise(vec2(a * 85.0 + tier * 7.0, 1.3)) * 0.7 + noise(vec2(a * 210.0, tier)) * 0.3;
        float fringe = (0.020 + 0.075 * s * (1.0 - 0.6 * ss(0.85, 1.0, s))) * (0.50 + 0.65 * strands);   // twigs hanging under it
        float d = q.y - spine;
        float m = ss(topT + aa, topT - aa, d) * ss(-fringe - aa, -fringe + aa, d) * ss(1.0 + edgeN, 0.96 + edgeN, s) * ss(0.02, 0.10, s);
        if (m > 0.02 && Yt > bestY) {
            bestY = Yt;
            shade = vec2(ss(-fringe, topT, d), s);
        }
        cover = max(cover, m);
    }
    return cover;
}

vec3 paint(vec2 p, float t) {
    float e = px();
    float n = nightK(), hi = highK(), g = goldenK();
    float day = ss(-0.16, 0.02, sun.y);
    // the fog: bright and cool deep in the wood, warming on the sun's side when it is low; darker overhead
    vec3 fogFar = mix(vec3(0.10, 0.12, 0.16), mix(vec3(0.50, 0.55, 0.55), vec3(0.70, 0.76, 0.74), hi), day);
    fogFar += mix(glowA.rgb, glowB.rgb, 0.4) * 0.18 * g * exp(-abs(p.x - sun.x) * 1.6);
    vec3 fogNear = mix(vec3(0.045, 0.055, 0.075), mix(vec3(0.20, 0.24, 0.24), vec3(0.30, 0.35, 0.34), hi), day);
    vec3 air = mix(fogNear, fogFar, exp(-abs(p.y - HZ - 0.05) * 2.6) * 0.85 + 0.15);
    vec3 col = mix(under, air, layerK(1));
    vec3 needleDark = mix(vec3(0.015, 0.022, 0.026), vec3(0.030, 0.048, 0.040), day);
    vec3 needleWet = mix(vec3(0.05, 0.065, 0.08), vec3(0.11, 0.15, 0.12), day);
    // ---- the floor: moss in hummocks, needle litter, puddles holding the light, rings where the rain lands
    if (p.y < HZ) {
        float Z = EYE / (HZ - p.y);
        float X = (p.x - VX) * Z;
        vec2 w = vec2(X, Z);
        float moss = fbm(w * 1.8);
        float hum = fbm(w * 4.0 + 2.0);                                         // hummocks: lit on top, dark between
        vec3 ground = mix(vec3(0.06, 0.08, 0.04), vec3(0.20, 0.25, 0.10), ss(0.35, 0.7, moss));
        ground *= 0.65 + 0.55 * ss(0.35, 0.65, hum);
        ground = mix(ground, vec3(0.19, 0.13, 0.08), ss(0.58, 0.78, fbm(w * 3.0 + 5.0)) * 0.55);      // needle litter
        ground *= 0.80 + 0.40 * noise(w * vec2(40.0, 40.0)) * ss(8.0, 2.0, Z);
        ground *= mix(0.30, 0.62, day);
        // puddles: sharp-edged, a dark wet rim, the grey fog above mirrored in them with the trunks' dark streaks
        float pf = fbm(w * 1.1 + 3.0);
        float puddle = ss(0.660, 0.672, pf + (noise(w * 12.0) - 0.5) * 0.01);
        float rim = ss(0.62, 0.66, pf) * (1.0 - puddle);
        vec2 rc = floor(w * 6.0);
        vec2 rf = fract(w * 6.0) - 0.5 - (hash22(rc) - 0.5) * 0.5;
        float rh = hash12(rc);
        float ph = fract(t * (0.9 + rh * 0.8) + rh * 10.0);
        float ring = ss(0.035, 0.0, abs(length(rf) - ph * 0.45)) * (1.0 - ph) * ss(6.0, 1.0, Z) * fxK();
        float streaks = ss(0.45, 0.75, noise(vec2(p.x * 38.0, 0.5))) * 0.55;                  // reflected trunks
        vec3 mirror = mix(fogFar * 0.75, fogNear * 0.7, ss(0.0, 0.25, HZ - p.y)) * (1.0 - streaks) + fogFar * 0.25 * ring;
        ground *= 1.0 - 0.35 * rim;
        ground = mix(ground, mirror * mix(0.5, 1.0, day), puddle);
        col = mix(col, mix(ground, air, 1.0 - exp(-Z * 0.15)), bandK(Z, 5.4, 1.85));
    }
    // ---- the spruce, far to near; the nearest soft, out of focus
    for (int i = 0; i < 11; i++) {
        float fi = float(i);
        float Z = 18.0 / pow(1.31, fi);
        float rk = rowK(fi, 5.0, 9.0);
        float fog = 1.0 - exp(-Z * 0.17);
        float blur = 1.0 + 7.0 * ss(2.0, 1.0, Z);
        float ee = e * blur;
        float yG = HZ - EYE / Z;
        float spacing = 0.78;
        float xs = (p.x - VX) * Z / spacing + fi * 3.71;
        float c0 = floor(xs);
        float Y = (p.y - HZ) * Z + EYE;                                   // height at this pixel, at this depth
        for (int k = -1; k <= 1; k++) {
            float cc = c0 + float(k);
            float h = hash11(cc * 1.37 + fi * 9.1);
            if (h < 0.12) continue;
            float X = (cc + 0.5 + (h - 0.5) * 0.7 - fi * 3.71) * spacing;
            if (abs(X - 0.05) < 0.22 + 0.1 * fi / 10.0 && Z < 3.0) continue;   // a little clearing in front of you
            bool young = hash11(cc * 6.3 + fi) < 0.28;
            float sx = X / Z + VX;
            float R = young ? 0.012 + 0.006 * h : 0.030 + 0.024 * hash11(cc * 2.2 + fi);
            float Ytop = young ? 0.55 + 0.9 * hash11(cc * 3.9 + fi) : 3.2 + 1.5 * hash11(cc * 3.9 + fi);
            float Yc = young ? 0.02 : 0.40 + 0.55 * hash11(cc * 5.7 + fi);  // where the living boughs start
            float Wmax = young ? 0.18 + 0.16 * h : 0.42 + 0.26 * hash11(cc * 8.1 + fi);
            float lean = (hash11(cc * 9.3 + fi) - 0.5) * 0.03;
            float dxw = (p.x - sx) * Z - lean * Y;
            float Rw = R * (1.0 - 0.25 * clamp(Y / Ytop, 0.0, 1.0)) * (1.0 + 0.5 * exp(-max(Y, 0.0) * 18.0));
            float u = dxw / Rw;
            float trunk = ss(1.0 + ee * Z / Rw, 1.0 - ee * Z / Rw, abs(u)) * ss(yG - ee, yG + ee, p.y) * step(Y, Ytop);
            vec2 sh;
            float bough = (abs(dxw) < Wmax * 1.25) ? spruce(vec2(dxw, Y), cc * 1.7 + fi, Yc, Ytop, Wmax, ee * Z * 1.2, sh) : 0.0;
            // dead branches low on the old trunks: thin, drooping, broken off short
            float dead = 0.0;
            if (!young && Y < Yc && Y > 0.10 && abs(dxw) < 0.30) {
                float tierD = floor(Y * 10.0 + hash11(cc) * 3.0);
                float hd = hash11(tierD * 3.1 + cc + fi);
                float sgd = hd < 0.5 ? -1.0 : 1.0;
                float yb = (tierD - hash11(cc) * 3.0 + 0.5) / 10.0;
                float len = 0.08 + 0.18 * hash11(tierD + cc * 2.0);
                vec2 dd = sdSeg(vec2(dxw * sgd, Y), vec2(0.0, yb), vec2(len, yb - len * 0.45));
                dead = ss(0.0045 + ee * Z, 0.0045 - ee * Z * 0.5, dd.x) * step(0.35, hd) * (1.0 / blur);
            }
            float m = max(max(trunk, bough), dead * 0.8);
            if (m < 0.001) continue;
            float face = sqrt(max(1.0 - u * u, 0.0));
            vec3 bark = mix(vec3(0.075, 0.062, 0.055), vec3(0.21, 0.16, 0.13), ridge(u * 2.5 + noise(vec2(u, Y * 6.0)) * 1.5 + cc, 0.7));
            bark = mix(bark, vec3(0.12, 0.16, 0.07), ss(0.20, 0.0, Y) * 0.7 * ss(0.3, 0.6, noise(vec2(u * 3.0, Y * 20.0 + cc))));   // moss at the foot
            bark = mix(bark, vec3(0.20, 0.22, 0.18), ss(0.62, 0.80, noise(vec2(u * 2.0 + cc, Y * 4.0))) * 0.5);                   // grey lichen
            bark *= mix(0.5, 1.0, face) * mix(0.35, 0.9, day);
            bark += fogFar * 0.06 * pow(clamp(abs(u), 0.0, 1.0), 6.0) * ss(0.03, 0.25, Y);    // the wet edges catch the light
            vec3 needles = mix(needleDark, needleWet, pow(sh.x, 1.5) * mix(0.5, 1.0, sh.y));
            needles *= mix(0.55, 1.0, sh.y);                                                    // dark in toward the trunk
            needles += fogFar * 0.07 * ss(0.75, 1.0, sh.x) * sh.y;                               // a wet sheen on top
            vec3 tc = trunk > bough ? bark : needles;
            if (dead > max(trunk, bough)) tc = vec3(0.09, 0.08, 0.07) * mix(0.4, 1.0, day);
            tc = mix(tc, vec3(0.015, 0.02, 0.03) + tc * 0.4, n * 0.6);
            col = mix(col, mix(tc, air, fog), m * rk);
        }
        // cloud drifting through the deeper rows
        if (i < 7) {
            float drift = fbm(vec2(p.x * (1.4 + fi * 0.25) + t * (0.010 + fi * 0.002), p.y * 2.0 + fi * 4.0));
            col = mix(col, fogFar, ss(0.45, 0.85, drift) * 0.16 * ss(HZ + 0.45, HZ - 0.08, p.y) * ss(yG - 0.01, yG + 0.03, p.y) * rk);   // it lies behind the nearer ground
        }
        // ---- a fallen trunk going green, lying across the floor at the left, between the near rows
        if (i == 8) {
            vec2 A = vec2(-0.86, 0.150), B = vec2(-0.20, 0.300);
            vec2 d = sdSeg(p, A, B);
            float th = mix(0.034, 0.012, d.y);
            vec2 dir = normalize(B - A);
            float side = dot(p - mix(A, B, d.y), vec2(-dir.y, dir.x)) / th;
            float lm = ss(th + e * 2.0, th - e * 2.0, d.x) * ss(0.0, 0.02, d.y) * ss(1.0, 0.97, d.y);
            if (lm > 0.0) {
                float mossK = ss(-0.2, 0.5, side) * ss(0.35, 0.6, fbm(vec2(d.y * 30.0, side * 2.0)));
                vec3 wood = mix(vec3(0.10, 0.08, 0.06), vec3(0.22, 0.18, 0.14), noise(vec2(d.y * 120.0, side * 6.0))) * mix(0.45, 1.0, ss(-1.0, 0.4, side));
                vec3 lc = mix(wood, mix(vec3(0.10, 0.16, 0.05), vec3(0.26, 0.36, 0.10), ss(0.0, 0.9, side)), mossK);
                lc *= mix(0.35, 0.85, day);
                lc = mix(lc, vec3(0.015, 0.02, 0.03) + lc * 0.4, n * 0.6);
                lc = mix(lc, air, 0.12);
                col = mix(col, lc, lm * layerK(3));
            }
        }
    }
    // ---- ferns in the foreground: fronds arching out of a few clumps, leaflets getting smaller toward each tip
    for (int c = 0; c < 4; c++) {
        float fc = float(c);
        vec2 base = vec2(-0.66 + fc * 0.46 + 0.08 * hash11(fc * 3.3), 0.020 + 0.025 * hash11(fc * 7.1));
        float sc = 0.75 + 0.40 * hash11(fc * 5.5);
        float fm = 0.0, fs = 0.0, fl = 0.0;
        float fe = e * 2.5;                                                            // near you, a little soft
        for (int f = 0; f < 8; f++) {
            float ff = float(f);
            float hf = hash11(fc * 11.0 + ff * 3.7);
            float ang = mix(-1.25, 1.25, (ff + 0.5) / 8.0) + (hf - 0.5) * 0.30;
            float len = (0.11 + 0.06 * hf) * sc * (1.0 - 0.25 * abs(ang));
            vec2 dir = vec2(sin(ang), cos(ang));
            vec2 nrm = vec2(dir.y, -dir.x);
            vec2 q = p - base;
            float sway = sin(t * 0.8 + ff * 1.7 + fc) * 0.003;
            float along = dot(q, dir) / len;
            if (along < 0.0 || along > 1.1) continue;
            float bend = (0.45 * along * along * len + sway * along) * sign(ang + 1e-3);     // arching over under its weight
            float across = dot(q, nrm) - bend;
            float tipFall = along * along * len * 0.35;
            across += 0.0 * tipFall;
            float rachis = ss(0.0020 + fe, 0.0008, abs(across)) * ss(1.0, 0.93, along);
            float wdt = 0.028 * sc * sin(3.1416 * clamp(along * 0.92 + 0.08, 0.0, 1.0)) * (1.0 - 0.30 * along);
            float pinna = (fract(along * 22.0 + hf) - 0.5) * 2.0;                             // rounded leaflets with small gaps
            float lobe = wdt * sqrt(max(1.0 - pinna * pinna, 0.0)) * (0.85 + 0.15 * ss(0.0, 0.3, abs(across) / max(wdt, 1e-4)));
            float leaf = ss(lobe + fe, lobe - fe, abs(across)) * step(0.10, along) * ss(1.05, 0.95, along);
            float m = max(rachis, leaf);
            if (m > fm) { fm = m; fs = along; fl = across / max(wdt, 1e-4); }
        }
        if (fm > 0.0) {
            vec3 fernC = mix(vec3(0.035, 0.055, 0.025), vec3(0.13, 0.19, 0.07), 0.35 + 0.65 * fs) * mix(0.30, 0.95, day);
            fernC *= 0.85 + 0.25 * ss(-0.2, 0.8, fl);
            fernC += fogFar * 0.04;
            fernC = mix(fernC, vec3(0.015, 0.02, 0.03) + fernC * 0.4, n * 0.6);
            col = mix(col, fernC, fm * 0.95 * layerK(3));
        }
    }
    // ---- rain: fine and dense far off, sparse, long and soft near you; lighter than the dark trees behind it
    vec3 rainC = mix(fogFar * 1.15 + 0.04, vec3(0.80, 0.85, 0.90), 0.3) * mix(1.0, 0.55, n);
    for (int j = 0; j < 4; j++) {
        float fj = float(j);                                                  // 0 far … 3 near
        float scale = 320.0 / (1.0 + fj * 0.75);
        vec2 q = vec2((p.x + p.y * 0.07) * scale, p.y * scale * 0.07);
        float ci = floor(q.x);
        float h = hash11(ci * 3.7 + fj * 17.0);
        float speed = (1.8 + fj * 0.55) * (0.85 + 0.3 * h);
        float yy = q.y + t * speed + h * 9.0;
        float y = fract(yy);
        float streak = ss(0.55 + 0.2 * h, 0.0, y) * ss(0.0, 0.05, y);
        float soft = 0.05 + fj * fj * 0.035;
        float wdt = ss(soft + 0.06, 0.0, abs(fract(q.x) - 0.5 - (h - 0.5) * 0.5));
        float keep = step(0.60 + fj * 0.09, hash11(ci * 1.9 + floor(yy) * 5.3 + fj));
        float bright = 0.6 + 0.6 * (1.0 - dot(col, vec3(0.33)));             // rain shows best against the dark
        col = mix(col, rainC, streak * wdt * keep * (0.12 + fj * 0.03) * bright * fxK());
    }
    // heavier drops falling off the boughs
    vec2 dq = vec2(p.x * 40.0, p.y * 2.6 + t * 1.5);
    vec2 di = floor(dq);
    float dh = hash12(di);
    float dy = fract(dq.y + dh * 7.0);
    float drip = step(0.94, dh) * ss(0.07, 0.0, abs(fract(dq.x) - 0.5 - (dh - 0.5) * 0.4)) * ss(0.18, 0.0, dy) * ss(0.0, 0.03, dy);
    col = mix(col, rainC * 1.15, drip * 0.30 * fxK());
    // low mist on the floor, moving
    col = mix(col, fogFar * 0.85, ss(HZ - 0.02, HZ - 0.22, p.y) * ss(0.45, 0.85, fbm(vec2(p.x * 2.5 + t * 0.012, p.y * 6.0))) * 0.26 * fxK());
    if (layerSel <= 1) col = col * 0.97 + vec3(0.010, 0.012, 0.014);
    return col;
}
