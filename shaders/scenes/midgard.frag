
// Miðgarðr, the middle world, seen from orbit. Its curve fills the lower part of the screen and turns slowly under
// you, clouds moving over it. It follows the sun: by day you look down on its lit face; at sunrise and sunset the sun
// stands on its rim and the air glows along the edge; at night its cities show, and the aurora lights the limb.
vec3 paint(vec2 p, float t) {
    if (layerSel == 1) return spaceBg(p, t);         // layered: the painted sky; the rest is drawn live on top
    if (layerSel >= 2) return under;
    float dk = dayK();
    float e = px();
    vec3 col = spaceBg(p, t);
    vec2 C = vec2(-0.10, -1.55);
    float R = 1.95;
    vec2 l = (p - C) / R;
    float rl = length(l);
    // where the light comes from: in front of the planet by day, behind its rim at the ends of the day, behind it at night
    float b = 3.75 - 0.90 * ss(-0.30, 0.15, sun.y) - 2.25 * ss(0.15, 0.50, sun.y);
    vec3 L = normalize(vec3(-0.30 * (sun.z * 2.0 - 1.0), sin(b), cos(b)));
    // the sun itself, standing on the rim when it is low
    float rim = ss(0.30, 0.0, abs(sun.y - 0.12)) * (1.0 - nightK());
    vec2 sunP = C + normalize(vec2(-0.12 + 0.25 * (1.0 - sun.z * 2.0) * 0.3, 1.0)) * (R + 0.022);
    float sd = length(p - sunP);
    vec3 sunC = mix(glowA.rgb, vec3(1.0, 0.95, 0.85), 0.55);
    vec3 bg = col;
    if (rl < 1.0) {
        vec3 n = vec3(l, sqrt(1.0 - rl * rl));
        // spin the globe slowly; read the surface off longitude and latitude
        float lon = atan(n.x, n.y) + t * 0.0025;                                 // the axis points roughly at you,
        float lat = asin(clamp(n.z * 0.95 - 0.12, -1.0, 1.0));                  // so the curve you see is its middle latitudes
        vec2 uv = vec2(lon * 3.2, lat * 4.2);
        float land = fbm(uv * 1.6 + vec2(fbm(uv * 0.9 + 3.0), 0.0) * 0.8);
        float isLand = ss(0.50, 0.53, land);
        vec3 ocean = mix(vec3(0.02, 0.07, 0.17), vec3(0.04, 0.16, 0.30), ss(0.30, 0.50, land));
        vec3 ground = mix(vec3(0.33, 0.30, 0.18), vec3(0.20, 0.28, 0.14), ss(0.55, 0.70, land));
        ground = mix(ground, vec3(0.62, 0.50, 0.36), ss(0.62, 0.75, fbm(uv * 4.0 + 7.0)) * 0.5);
        vec3 surf = mix(ocean, ground, isLand);
        surf = mix(surf, vec3(0.88, 0.92, 0.96), ss(0.62, 0.70, abs(lat) + (fbm(uv * 3.0) - 0.5) * 0.1));  // ice caps
        // clouds, drifting a little faster than the ground turns
        vec2 cu = vec2(lon * 3.2 + t * 0.0016, lat * 4.2);
        float cl = fbm(cu * 2.2 + vec2(fbm(cu * 1.4 + t * 0.004) * 1.6, 0.0));
        float cloud = ss(0.50, 0.75, cl);
        float diff = dot(n, L);
        float lit = ss(-0.10, 0.35, diff);
        vec3 day = mix(surf, vec3(0.95), cloud * 0.85) * (0.25 + 0.95 * max(diff, 0.0));
        // a warm band along the line between day and night
        day += sunC * 0.35 * exp(-abs(diff) * 9.0) * (1.0 - lit * 0.6);
        // the night side: city lights where there is land and no cloud
        vec2 g = uv * 34.0;
        vec2 gid = floor(g);
        float town = step(0.72, hash12(gid)) * ss(0.30, 0.0, length(fract(g) - 0.5 - (hash22(gid) - 0.5) * 0.5));
        float region = ss(0.45, 0.65, fbm(uv * 2.5 + 11.0));
        vec3 lights = vec3(1.0, 0.72, 0.35) * (town * 1.4 + region * 0.10) * isLand * region * (1.0 - cloud * 0.8) * (0.85 + 0.15 * sin(t * 2.0 + hash12(gid) * 30.0));
        col = mix(lights + vec3(0.004, 0.006, 0.014), day, lit);
        // the air, thicker toward the edge, blue in light and amber where the sun is low
        float fres = pow(1.0 - n.z, 3.0);
        col += mix(vec3(0.25, 0.50, 1.0), sunC, 0.35 * rim) * fres * (0.04 + 0.96 * ss(-0.25, 0.4, diff)) * 0.9;
        col = mix(col, bg, ss(1.0 - e / R * 1.5, 1.0, rl));
    }
    // the thin shell of air beyond the rim, and the aurora above it on the night side
    float above = (rl - 1.0) * R;
    float shell = exp(-max(above, 0.0) * 55.0) * step(1.0, rl);
    vec2 rdir = normalize(p - C);
    float toward = dot(rdir.xy, normalize(sunP - C));
    vec3 air = mix(vec3(0.30, 0.55, 1.0), mix(sunC, vec3(1.0, 0.5, 0.4), 0.3), rim * ss(0.990, 1.0, toward));
    col += air * shell * (0.25 + 0.75 * dk + rim * 1.2) * 0.9;
    float aur = fbm(vec2(rdir.x * 30.0 + t * 0.05, t * 0.03)) ;
    float curtain = ss(0.45, 0.8, aur) * exp(-max(above - 0.02, 0.0) * 30.0) * ss(-0.002, 0.02, above) * ss(0.11, 0.02, above);
    col += mix(vec3(0.20, 1.0, 0.65), vec3(1.0, 0.40, 0.65), ss(0.03, 0.09, above)) * curtain * nightK() * 0.6;
    // the sun on the rim, with its spikes
    col += spikeStar(p, sunP, 0.05, sunC) * rim * 1.3 * step(1.0, rl - 0.004);
    col += sunC * exp(-sd * 9.0) * rim * 0.35;
    return col;
}
