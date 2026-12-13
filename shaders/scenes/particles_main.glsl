// The particle layer goes on top of the three painted layers. Its colour is premultiplied (Qt's ShaderEffect blends
// that way), and it carries the vignette and the dither for the whole picture, once: the vignette as a little black
// laid over the edges, the dither as a faint positive noise so dark gradients never band.
void main() {
    vec2 uv = qt_TexCoord0;
    vec2 p = vec2((uv.x - 0.5) * res.x / max(res.y, 1.0), 1.0 - uv.y);
    vec4 P = particles(p, time);
    float v = mix(0.80, 1.0, ss(1.2, 0.35, length((uv - 0.5) * vec2(1.0, 1.25))));
    float d = (hash12(gl_FragCoord.xy) + hash12(gl_FragCoord.xy * 1.37 + 9.1)) / 255.0;
    fragColor = vec4(P.rgb * v + d, 1.0 - (1.0 - P.a) * v) * qt_Opacity;
}
