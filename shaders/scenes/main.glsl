
// One layer of the scene, or all of it. The background (and the whole scene) is opaque. A midground or foreground is
// painted twice, over black and over white: what changes between the two shows through, so its cover is one minus the
// difference, and what was painted over black is its colour already times that cover (the premultiplied colour Qt
// draws with). Light that only adds (a glow, mist lit by the sun) keeps at least its own brightness as cover.
void main() {
    vec2 uv = qt_TexCoord0;
    vec2 p = vec2((uv.x - 0.5) * res.x / max(res.y, 1.0), 1.0 - uv.y);
    p = vec2(0.0, 0.5) + (p - vec2(0.0, 0.5)) * overscan;
    if (layerSel <= 1) {
        under = vec3(0.0);
        vec3 c = paint(p, time);
        if (layerSel == 0) {
            c *= mix(0.80, 1.0, ss(1.2, 0.35, length((uv - 0.5) * vec2(1.0, 1.25))));
            c += (hash12(gl_FragCoord.xy) + hash12(gl_FragCoord.xy * 1.37 + 9.1) - 1.0) / 255.0;
        }
        fragColor = vec4(clamp(c, 0.0, 1.0), 1.0) * qt_Opacity;
    } else {
        under = vec3(0.0);
        vec3 b = clamp(paint(p, time), 0.0, 1.0);
        under = vec3(1.0);
        vec3 w = clamp(paint(p, time), 0.0, 1.0);
        float a = clamp(1.0 - dot(w - b, vec3(1.0 / 3.0)), 0.0, 1.0);
        a = max(a, max(b.r, max(b.g, b.b)));
        if (a < 1.5 / 255.0) { a = 0.0; b = vec3(0.0); }
        fragColor = vec4(b, a) * qt_Opacity;
    }
}
