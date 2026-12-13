
// Sköll, the wolf that chases the sun: an eclipse that follows the day. At noon the moon is only nearing the sun;
// through the afternoon it takes a bite; at sunset a diamond flashes on the rim; by night the sun is gone behind it and
// only the corona is left, its streamers turning slowly, red prominences at the edge.
mat2 rot2(float a) { float c = cos(a), s = sin(a); return mat2(c, -s, s, c); }
vec3 paint(vec2 p, float t) {
    if (layerSel == 1) return spaceBg(p, t);         // layered: the painted sky; the rest is drawn live on top
    if (layerSel >= 2) return under;
    float dk = dayK();
    float e = px();
    vec3 col = spaceBg(p, t);
    vec2 c = vec2(0.22, 0.56);
    float R = 0.115;
    // how far the moon has come across: apart by day, touching at golden hour, centred at night
    float cover = 1.0 - 0.13 * ss(-0.05, 0.15, sun.y) - 0.87 * ss(0.15, 0.50, sun.y);
    vec2 moonC = c + vec2(cos(2.45), sin(2.45)) * R * 2.15 * (1.0 - cover) * (1.0 - cover * 0.0);
    float Rm = R * 1.025;
    vec2 d = p - c;
    float r = length(d);
    vec2 dir = d / max(r, 1e-4);
    float total = ss(0.72, 0.98, cover);                          // how close to totality
    float shown = 1.0 - total * 0.92;                             // how much of the sun's light still reaches the sky
    // the corona: always there, only seen once the disc is covered
    float streamers = fbm(rot2(t * 0.012) * dir * 2.6 + vec2(r * 2.2 - t * 0.015, 0.0));
    float fine = noise(rot2(-t * 0.008) * dir * 40.0 + r * 3.0);
    float out_ = max(r - R, 0.0);
    float corona = (0.55 * exp(-out_ * 22.0) + 0.45 * exp(-out_ * 6.0) * pow(ss(0.30, 0.85, streamers), 1.6)) * (0.75 + 0.25 * fine);
    vec3 coronaC = mix(vec3(0.95, 0.90, 1.0), mix(glowA.rgb, vec3(1.0), 0.55), 0.3);
    col += coronaC * corona * mix(0.25, 1.15, total) * step(R * 0.98, r);
    // the sun's own glare, which drowns the corona until the moon covers it
    vec3 sunC = mix(vec3(1.0, 0.66, 0.36), vec3(1.0, 0.95, 0.86), highK());
    col += sunC * (0.40 * exp(-out_ * 7.0) + 0.45 * exp(-out_ * 25.0)) * shown;
    // the disc
    float disc = ss(R + e, R - e, r);
    float mu = sqrt(max(1.0 - (r / R) * (r / R), 0.0));
    float gran = fbm(d / R * 7.0 + vec2(t * 0.02, -t * 0.015));
    col = mix(col, sunC * (0.62 + 0.45 * mu) * (0.85 + 0.25 * gran) * 1.2, disc);
    // prominences: red loops standing off the limb, flickering
    float prom = pow(ss(0.62, 0.9, fbm(dir * 5.0 + vec2(t * 0.03, 0.0))), 2.0) * exp(-out_ * 160.0) * step(R, r);
    col += vec3(1.0, 0.25, 0.35) * prom * (0.4 + 1.6 * total);
    // the moon, dark, with a little earthshine; and the diamond where the last light slips past its edge
    vec2 dm = p - moonC;
    float rm = length(dm);
    float moon = ss(Rm + e, Rm - e, rm);
    vec3 moonCol = mix(vec3(0.012, 0.012, 0.022), vec3(0.06, 0.06, 0.10), 0.2 + 0.4 * dk) * (0.8 + 0.3 * fbm(dm / Rm * 4.0));
    vec2 toSun = normalize(c - moonC + 1e-5);
    float crescent = ss(0.90, 0.995, dot(dm / Rm, toSun)) * (1.0 - cover);              // a thin lit edge while it is still apart
    moonCol += mix(vec3(0.05, 0.05, 0.07), vec3(0.085, 0.085, 0.11), dk) * (0.6 + 0.4 * fbm(dm / Rm * 6.0 + 2.0)) * sqrt(max(1.0 - (rm / Rm) * (rm / Rm), 0.0)) * (1.0 - total);
    moonCol += sunC * crescent * 0.85;
    col = mix(col, moonCol, moon);
    vec2 contact = moonC + normalize(c - moonC + 1e-5) * Rm;           // where the moon's edge last touches the sun
    float diamond = ss(0.80, 0.93, cover) * ss(1.0, 0.94, cover);
    float dd = length(p - contact);
    col += spikeStar(p, contact, 0.030, vec3(1.0, 0.97, 0.90)) * diamond * 1.6;
    col += vec3(1.0, 0.96, 0.9) * exp(-dd * 40.0) * diamond * 0.8;
    // a bright ring of chromosphere at totality
    col += vec3(1.0, 0.35, 0.45) * exp(-abs(rm - Rm) * 900.0) * total * step(Rm, rm) * 0.7;
    return col;
}
