
// Haust, autumn: a path through a wood of birch and maple. It winds away from you toward a bright opening where the
// low sun comes through. The trees stand back on either side, trunks leaning a little, thinning as they rise into
// crowns of gold and red that meet overhead, glowing where the light comes through them. The low sun throws the trunks'
// shadows down the path toward you in long stripes; fallen leaves lie thick off the path and banked at its edges, and
// more come down, the near ones big and soft. Follows the sun: gold by day, deep orange at sunrise and sunset, and at
// night a blue-grey wood under the moon, the path pale, a few motes drifting in the dark.
const float EYE = 0.17;                                   // eye height, scene units
const float HZ = 0.43;                                    // the horizon
const float VX = 0.03;                                    // where the path vanishes, across
const float PATH_W = 0.40;                                // the path's half-width, scene units
const float SPACING = 0.95;

float pathX(float Z) { return 0.30 * sin(Z * 0.21 + 0.6) - 0.16; }   // the path wanders a little as it goes

vec3 fallColour(float h) {
    vec3 a = vec3(0.98, 0.66, 0.14), b = vec3(0.92, 0.40, 0.08), c = vec3(0.74, 0.17, 0.08), d = vec3(0.80, 0.55, 0.14);
    return h < 0.34 ? mix(a, b, h * 3.0) : h < 0.68 ? mix(b, c, (h - 0.34) * 3.0) : h < 0.9 ? mix(c, a, (h - 0.68) * 4.0) : d;
}
mat2 rot2(float a) { float c = cos(a), s = sin(a); return mat2(c, -s, s, c); }
vec2 sdSeg(vec2 p, vec2 a, vec2 b) {
    vec2 pa = p - a, ba = b - a;
    float h = clamp(dot(pa, ba) / dot(ba, ba), 0.0, 1.0);
    return vec2(length(pa - ba * h), h);
}

// a fallen leaf: maple (five pointed lobes) or birch (a small toothed oval); > 0 inside
float leafMask(vec2 d, float size, float maple, float aa) {
    d /= size;
    float r = length(d), a = atan(d.y, d.x);
    float lobes = 0.50 + 0.50 * pow(abs(cos(a * 2.5 + 1.5708)), 2.2) + 0.04 * sin(a * 25.0) - 0.22 * ss(0.6, 1.0, -sin(a));   // a notch at the stem
    float oval = length(d * vec2(1.0, 1.7)) * (1.0 + 0.05 * sin(a * 18.0));
    float shape = mix(oval, r / lobes, maple);
    return ss(1.0, 1.0 - aa / size - 0.06, shape);
}

// the tree in layer i, cell cc: is there one, where is it, and what is it like
struct Tree { float ok; float X; float R; float birch; float lean; float bend; float Hc; float Rc; float h; };
Tree treeAt(float fi, float cc, float Z) {
    Tree tr;
    float h = hash11(cc * 1.37 + fi * 9.1);
    tr.h = h;
    tr.X = (cc + 0.5 + (h - 0.5) * 0.7 - fi * 3.17) * SPACING;
    tr.ok = (abs(tr.X - pathX(Z)) < PATH_W + 0.22 + h * 0.3 || h < 0.10) ? 0.0 : 1.0;
    tr.birch = hash11(cc * 4.9 + fi) < 0.5 ? 1.0 : 0.0;
    tr.R = tr.birch > 0.5 ? 0.034 + 0.016 * h : 0.050 + 0.032 * hash11(cc * 2.2 + fi);
    tr.lean = (hash11(cc * 6.1 + fi) - 0.5) * 0.10;
    tr.bend = (hash11(cc * 8.8 + fi) - 0.5) * 0.10;
    tr.Hc = (tr.birch > 0.5 ? 1.55 : 1.35) + 0.6 * hash11(cc * 7.7 + fi);
    tr.Rc = (tr.birch > 0.5 ? 0.55 : 0.75) + 0.30 * hash11(cc * 8.3 + fi);
    return tr;
}
// the trunk's centre line, in world units across, at height Y above the ground
float trunkOff(Tree tr, float Y) { return tr.lean * Y + tr.bend * sin(Y * 1.9 + tr.h * 6.0) * 0.5; }

vec3 paint(vec2 p, float t) {
    float e = px();
    float n = nightK(), hi = highK(), g = goldenK();
    vec3 L = lightCol();
    float day = ss(-0.15, 0.05, sun.y);
    // where the light comes from: ahead of you, low over the far end of the path
    vec2 sunScr = vec2(VX + pathX(40.0) / 40.0 + sun.x * 0.30, HZ + 0.05 + clamp(sun.y, -0.1, 0.55) * 0.55);
    float toSun = length((p - sunScr) * vec2(0.85, 1.15));
    vec3 beam = mix(mix(glowA.rgb, vec3(1.0, 0.86, 0.60), 0.5), vec3(1.0, 0.94, 0.80), hi * 0.7);
    // the air: warm and bright toward the opening, cooler and darker overhead and to the sides
    vec3 airFar = mix(vec3(0.11, 0.13, 0.21), mix(mix(glowA.rgb, vec3(1.0, 0.80, 0.55), 0.45) * 1.05, vec3(1.0, 0.93, 0.78), hi * 0.7), day);
    vec3 airNear = mix(vec3(0.050, 0.060, 0.100), mix(vec3(0.50, 0.32, 0.19), vec3(0.60, 0.53, 0.40), hi), day);
    vec3 air = mix(airNear, airFar, exp(-toSun * 2.0));
    vec3 col = mix(under, air, layerK(1));
    // the low sun's direction along the ground: shadows run back toward you
    float sdx = (sunScr.x - VX) * 1.6;
    float shadowLen = clamp(2.2 / max(sun.y + 0.04, 0.05), 6.0, 34.0);
    // ---- the ground: a worn path, leaves thick off it and banked along its edges, striped by the trunks' shadows
    if (p.y < HZ) {
        float Z = EYE / (HZ - p.y);
        float X = (p.x - VX) * Z;
        vec2 w = vec2(X, Z);
        float dPath = abs(X - pathX(Z)) - PATH_W - (fbm1(Z * 3.0) - 0.5) * 0.16;
        float onPath = ss(0.05, -0.05, dPath);
        vec3 soil = mix(vec3(0.40, 0.31, 0.21), vec3(0.56, 0.46, 0.33), noise(w * 7.0) * 0.6 + noise(w * 31.0) * 0.4);
        soil *= 1.0 + 0.10 * ss(0.0, -PATH_W, dPath);                               // paler down the middle
        soil *= 0.92 + 0.08 * ss(0.3, 0.7, noise(vec2((X - pathX(Z)) * 18.0, Z * 2.0)));  // worn ruts along it
        soil *= 1.0 - 0.18 * ss(0.55, 0.75, fbm(w * 1.3 + 9.0));                       // damp patches
        {
            vec2 sq = w * 26.0;
            vec2 sc0 = floor(sq);
            float sh = hash12(sc0);
            vec2 so = fract(sq) - 0.5 - (hash22(sc0) - 0.5) * 0.5;
            float stone = step(0.95, sh) * ss(0.20, 0.13, length(so * vec2(1.0, 1.3)));
            soil = mix(soil, soil * mix(0.65, 1.25, ss(-0.1, 0.15, so.y)), stone * ss(3.5, 1.2, Z));
            vec2 tq = rot2(hash12(floor(w * 9.0)) * 6.0) * (fract(w * 9.0) - 0.5);
            float twig = step(0.86, hash12(floor(w * 9.0) + 3.0)) * ss(0.012, 0.004, abs(tq.y)) * ss(0.30, 0.22, abs(tq.x));
            soil = mix(soil, vec3(0.20, 0.13, 0.08), twig * ss(6.0, 2.0, Z));
        }
        vec3 litter = mix(vec3(0.42, 0.20, 0.07), vec3(0.55, 0.32, 0.10), fbm(w * 2.0));   // what the leaves average to, far off
        vec3 ground = mix(litter, soil, onPath);
        float bank = exp(-pow((dPath - 0.02) / 0.06, 2.0));                           // leaves heaped at the edges
        float leafPx = 1.0 / (22.0 * Z) / e;
        if (leafPx > 1.0) {
            vec3 lit = ground;
            for (int k = 0; k < 4; k++) {
                float fk = float(k);
                float sc = 18.0 + fk * 7.0;
                vec2 q = w * sc + fk * 7.3;
                vec2 c0 = floor(q);
                for (int j = -1; j <= 1; j++) for (int i = -1; i <= 1; i++) {
                    vec2 cc = c0 + vec2(float(i), float(j));
                    float h = hash12(cc + fk * 31.0);
                    float keep = mix(1.0, 0.10, onPath) + 0.5 * bank;
                    if (h > keep) continue;
                    vec2 o = hash22(cc + fk * 13.0);
                    vec2 d = rot2(h * 30.0) * (q - cc - o);
                    float maple = step(0.45, hash12(cc * 5.7 + fk));
                    float m = leafMask(d, (0.50 + 0.30 * hash12(cc * 1.7)) * mix(1.0, 0.6, 1.0 - maple), maple, 1.4 / leafPx * sc / 22.0);
                    vec3 lc = mix(fallColour(hash12(cc * 2.3 + fk)), vec3(0.36, 0.22, 0.10), 0.30 * hash12(cc * 4.4));
                    lc = mix(lc, vec3(0.85, 0.66, 0.16), (1.0 - maple) * 0.6);                   // birch leaves are yellow
                    lc *= 0.55 + 0.45 * hash12(cc * 3.1);
                    float curl = ss(0.15, 0.6, length(d) / 0.6);
                    lc *= 0.85 + 0.25 * curl * ss(0.0, 0.5, d.y);                               // curled edges catch the light
                    lit = mix(lit, lc, m * ss(1.0, 2.5, leafPx));
                }
            }
            ground = lit;
        }
        // light: dappled through the canopy, strongest down the path toward the opening
        float dap = ss(0.46, 0.70, fbm(vec2(X * 1.3 + sin(t * 0.3) * 0.03, Z * 0.6) + 3.0 + vec2(t * 0.01, 0.0)));
        float open = exp(-abs(X - pathX(Z)) * 0.9);
        float light = clamp(dap * 0.6 + open * 0.55, 0.0, 1.0);
        // the trunks' shadows, cast back toward you along the ground
        float shadow = 0.0;
        for (int i = 0; i < 11; i++) {
            float fi = float(i);
            float Zt = 16.0 / pow(1.30, fi);
            float s = Zt - Z;
            if (s <= 0.0 || s > shadowLen) continue;
            float Xc = X + s * sdx;
            float c0 = floor(Xc / SPACING + fi * 3.17);
            for (int k = -1; k <= 1; k++) {
                Tree tr = treeAt(fi, c0 + float(k), Zt);
                if (tr.ok < 0.5) continue;
                float wdt = tr.R * 1.15 + s * 0.012;
                float sh = ss(wdt, wdt * 0.45, abs(Xc - tr.X)) * (1.0 - s / shadowLen);
                shadow = max(shadow, sh);
            }
        }
        vec3 shade = ground * mix(vec3(0.05, 0.06, 0.10), mix(vec3(0.34, 0.27, 0.28), vec3(0.50, 0.48, 0.48), hi), day);
        vec3 sunlit = ground * L * mix(0.4, 1.45, day) * (1.0 - n);
        ground = mix(shade, sunlit, light * (1.0 - shadow * 0.85) * day);
        ground += mix(vec3(0.010, 0.014, 0.025), vec3(0.06, 0.07, 0.10), onPath) * n * (1.0 - shadow * 0.5);   // the path pale under the moon
        col = mix(col, mix(ground, air, 1.0 - exp(-Z * 0.085)), bandK(Z, 4.9, 2.2));
    }
    // ---- the trees, far to near: trunk and branches, then the crown; the nearest out of focus
    for (int i = 0; i < 11; i++) {
        float fi = float(i);
        float Z = 16.0 / pow(1.30, fi);
        if (rowK(fi, 5.0, 8.0) < 0.5) continue;            // this row belongs to another layer
        float fog = 1.0 - exp(-Z * 0.085);
        float blur = 1.0 + 6.0 * ss(2.0, 1.0, Z);                    // depth of field: soft near you
        float ee = e * blur;
        float yG = HZ - EYE / Z;
        float Y = (p.y - HZ) * Z + EYE;                               // height above the ground at this layer, world units
        float xw = (p.x - VX) * Z;
        float c0 = floor(xw / SPACING + fi * 3.17);
        for (int k = -1; k <= 1; k++) {
            Tree tr = treeAt(fi, c0 + float(k), Z);
            if (tr.ok < 0.5) continue;
            float cc = c0 + float(k);
            float birch = tr.birch;
            vec3 dark = mix(vec3(0.05, 0.06, 0.10), vec3(0.38, 0.31, 0.29), day);
            // trunk: thins as it rises, flares at the foot, leans and bends a little; it goes on up into the crown
            float Rw = tr.R * (1.0 - 0.30 * clamp(Y / tr.Hc, 0.0, 1.3)) * (1.0 + 0.55 * exp(-max(Y, 0.0) * 14.0)) * sqrt(clamp((tr.Hc + 0.50 - Y) / 0.60, 0.0, 1.0));
            Rw = max(Rw, 1e-4);
            float dxw = xw - tr.X - trunkOff(tr, Y);
            float u = dxw / Rw;
            float wpx = Rw / Z;
            float trunk = ss(1.0 + ee / wpx, 1.0 - ee / wpx, abs(u)) * ss(yG - ee, yG + ee, p.y) * step(Y, tr.Hc + 0.49);
            u = clamp(u, -4.0, 4.0);
            // branches: three or four leaving the trunk for the crown
            float br = 0.0, bu = 0.0;
            if (Y > tr.Hc * 0.45 && abs(dxw) < tr.Rc * 1.2) {
                for (int b = 0; b < 4; b++) {
                    float fb = float(b);
                    float hb = hash11(cc * 3.7 + fi * 1.3 + fb * 5.1);
                    float y0 = tr.Hc * (0.55 + 0.35 * fb / 3.0);
                    float sg = mod(fb + floor(tr.h * 2.0), 2.0) < 0.5 ? -1.0 : 1.0;
                    vec2 A = vec2(trunkOff(tr, y0), y0);
                    vec2 B = A + vec2(sg * tr.Rc * (0.30 + 0.30 * hb), 0.50 + 0.30 * hb);
                    vec2 P = vec2(xw - tr.X, Y);
                    P.x -= sg * 0.06 * sin(clamp((P.y - A.y) / (B.y - A.y), 0.0, 1.0) * 3.1416);   // a gentle curve
                    vec2 d = sdSeg(P, A, B);
                    float th = tr.R * 0.40 * mix(1.0, 0.30, d.y);
                    vec2 cwb = vec2(P.x - trunkOff(tr, tr.Hc), P.y - (tr.Hc + 0.30)) / tr.Rc;
                    float m = ss(th + ee * Z, th - ee * Z, d.x) * ss(1.0, 0.75, length(cwb * vec2(1.0, 1.25)));
                    if (m > br) { br = m; bu = d.y; }
                }
            }
            float woodM = max(trunk, br);
            if (woodM > 0.001) {
                vec3 bark;
                if (birch > 0.5) {
                    float lent = ss(0.70, 0.78, noise(vec2(u * 0.7 + cc * 3.0, Y * 70.0))) * ss(0.95, 0.15, abs(u)) * ss(0.6, 0.0, abs(noise(vec2(cc, Y * 70.0)) - 0.5) * 2.0 * 0.0);
                    float lines = ss(0.62, 0.70, noise(vec2(u * 3.0 + cc, Y * 160.0))) * 0.6;           // thin dark lenticels
                    float knot = ss(0.85, 0.90, noise(vec2(cc * 7.0, Y * 9.0))) * ss(0.45, 0.0, abs(u - (noise(vec2(cc, Y * 9.0)) - 0.5) * 0.8));   // dark chevrons where branches fell
                    float foot = ss(0.30, 0.0, Y) * ss(0.4, 0.8, noise(vec2(u * 2.0 + cc, Y * 20.0)));  // the old base goes dark and rough
                    float marks = clamp(max(max(lent, lines), max(knot, foot)), 0.0, 1.0);
                    bark = mix(vec3(0.86, 0.83, 0.77), vec3(0.09, 0.08, 0.07), marks);
                } else {
                    float fis = ridge(u * 3.0 + noise(vec2(u * 2.0, Y * 3.0)) * 1.5 + cc, 0.7);
                    bark = mix(vec3(0.15, 0.12, 0.10), vec3(0.36, 0.31, 0.26), fis);
                }
                bark = mix(bark, birch > 0.5 ? vec3(0.30, 0.26, 0.22) : vec3(0.12, 0.10, 0.08), br * (1.0 - trunk));
                float face = sqrt(max(1.0 - u * u, 0.0));
                float side = clamp((sunScr.x - (tr.X / Z + VX)) * 3.0, -1.0, 1.0);
                float lit = 0.30 + 0.45 * clamp(u * side * 0.8 + face * 0.3, 0.0, 1.0);
                vec3 bc = bark * mix(dark, L * 0.9, lit * day);
                bc += beam * pow(clamp(abs(u), 0.0, 1.0), 8.0) * 0.50 * day * exp(-toSun * 1.2) * (1.0 - n) * trunk;   // the rim the light catches
                bc += (birch > 0.5 ? bark * vec3(0.16, 0.18, 0.24) : vec3(0.02, 0.025, 0.04)) * n * face;          // birch pale under the moon
                col = mix(col, mix(bc, air, fog), woodM);
            }
            // the crown: overlapping clumps of leaves around the branch ends, glowing where the light comes through
            vec2 cw = vec2(xw - tr.X - trunkOff(tr, tr.Hc), Y - (tr.Hc + 0.30)) / tr.Rc;    // crown space: about -1 … 1
            if (dot(cw, cw) < 2.6) {
                vec2 sway = vec2(sin(t * 0.45 + cc + fi), cos(t * 0.37 + cc * 1.3)) * 0.020;
                float cz = -9.0, cm = 0.0;
                vec3 ccol = vec3(0.0);
                vec2 q = cw * 2.2 + vec2(cc * 7.1, fi * 3.3);
                vec2 g0 = floor(q);
                for (int j = -1; j <= 1; j++) for (int ii = -1; ii <= 1; ii++) {
                    vec2 gc = g0 + vec2(float(ii), float(j));
                    float hh = hash12(gc + fi * 17.0);
                    vec2 ctr = gc + 0.5 + (hash22(gc + fi * 3.0) - 0.5) * 0.8;
                    vec2 local = (ctr - vec2(cc * 7.1, fi * 3.3)) / 2.2;                       // clump centre in crown space
                    float inCrown = length(local * vec2(1.0, 1.25)) + (noise(local * 2.0 + cc) - 0.5) * 0.5;
                    if (inCrown > 0.95) continue;
                    float rr = 0.50 + 0.30 * hh;
                    vec2 d = (q - ctr - sway * (2.0 + hh)) / rr;
                    float edge = length(d) + (noise(d * 3.5 + hh * 9.0) - 0.5) * 0.35 + (noise(d * 11.0 + hh * 4.0) - 0.5) * 0.22 * (1.0 / blur);
                    float aa = ee * Z / tr.Rc * 2.2 / rr * 1.5;
                    float m = ss(1.0, 1.0 - aa - 0.03, edge);
                    if (m < 0.002) continue;
                    float zz = hh - local.y * 0.3;
                    float rim = ss(0.45, 1.0, edge);                                           // thin leaves at the edge let light through
                    float leaves = noise(q * 9.0 + hh * 5.0) * 0.6 + noise(q * 23.0) * 0.4;
                    leaves = mix(0.5, leaves, 1.0 / blur);
                    vec3 leafC = fallColour(hash11(cc * 5.3 + fi * 2.0 + hh * 0.35)) * (birch > 0.5 ? vec3(1.05, 1.08, 0.85) : vec3(1.0));
                    float through = exp(-length(p - sunScr) * 1.6) * day;
                    float upper = ss(0.6, -0.6, d.y);
                    vec3 Lsoft = mix(L, vec3(1.0, 0.92, 0.82), 0.45);
                    vec3 fc = leafC * mix(dark * mix(0.7, 1.0, upper), Lsoft, clamp(upper * 0.30 + through * 0.6, 0.0, 1.0) * day);
                    fc *= (0.70 + 0.50 * leaves) * mix(0.70, 1.0, rim);
                    fc += leafC * beam * (rim * 0.55 + 0.20) * (through * 1.4 + 0.10) * day * (1.0 - n);    // the glow of backlit leaves
                    fc += vec3(0.015, 0.02, 0.035) * n;
                    if (zz > cz) { ccol = mix(ccol, fc, cm > 0.0 ? m : 1.0); cz = zz; }
                    else ccol = mix(fc, ccol, cm);
                    cm = max(cm, m);
                }
                // light through the gaps between clumps near the crown's edge
                col = mix(col, mix(ccol, air, fog * 0.9), cm);
            }
        }
    }
    // ---- light: a soft glow round the opening, broad shafts through the air, motes turning in them
    vec2 dv = p - sunScr;
    float ang = atan(dv.y, dv.x);
    float rays = ss(0.48, 0.85, fbm1(ang * 3.5 + t * 0.010) * 0.8 + noise1(ang * 9.0 - t * 0.015) * 0.2);
    col += beam * rays * exp(-length(dv) * 1.4) * 0.20 * day * (1.0 - n) * ss(HZ - 0.10, HZ + 0.04, p.y) * layerK(1);
    col += beam * (exp(-toSun * 3.2) * 0.30 + exp(-toSun * 12.0) * 0.25) * day * (1.0 - n) * layerK(1);
    vec2 mq = p * 30.0 + vec2(t * 0.15, -t * 0.08);
    vec2 mid = floor(mq);
    float mh = hash12(mid);
    float mote = step(0.94, mh) * ss(0.16, 0.0, length(fract(mq) - 0.5 - (hash22(mid) - 0.5) * 0.5)) * (0.5 + 0.5 * sin(t * 2.0 + mh * 40.0));
    col += (beam * mote * (rays * 0.8 + 0.15) * mix(0.6, 0.0, n) + vec3(0.6, 0.7, 0.9) * mote * n * 0.25) * fxK();
    // ---- leaves coming down: far ones small and sharp, near ones big and soft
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
        d.x /= 0.25 + 0.75 * abs(sin(spin * 0.7 + h * 3.0));
        float soft = 1.0 + fj * fj * 2.2;
        float maple = step(0.5, hash12(cid + 7.0));
        float lm = leafMask(d, 0.09 + fj * 0.02, maple, 0.012 * soft);
        vec3 lc = fallColour(hash12(cid + 3.0)) * mix(mix(vec3(0.05, 0.06, 0.1), vec3(0.4, 0.3, 0.25), day), L * 1.1, 0.6 * day);
        lc += fallColour(hash12(cid + 3.0)) * exp(-length(p - sunScr) * 2.0) * 0.6 * day;
        lc = mix(lc, vec3(0.05, 0.05, 0.08), n * 0.85);
        col = mix(col, lc, lm * (0.85 - fj * 0.1) * fxK());
    }
    // a gentle grade: lifted shadows, warm highlights
    if (layerSel <= 1) col = col * 0.97 + vec3(0.012, 0.010, 0.012);
    return col;
}
