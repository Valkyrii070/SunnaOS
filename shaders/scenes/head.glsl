// Sunna OS scene wallpapers: what every layered scene shares, ahead of common.glsl's helpers, sky.glsl and the scene.
// A scene file adds `vec3 paint(vec2 p, float t)`, as the realms' scenes do, and reads `layerSel` and `under` to paint
// one layer at a time (scripts/make-scene-wallpapers.py puts the pieces together and compiles them with qsb).
#version 440
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    float time;      // where the painted layers are in their motion: they're painted once, at one moment
    float day;       // 0 at night … 1 by day
    vec2 res;        // the size painted, in pixels
    vec4 tintA;      // the scene's two tints
    vec4 tintB;
    vec4 glowA;      // and its glow pair
    vec4 glowB;
    vec3 sun;        // x across the sky, y its height over the horizon, z 0 in the morning … 1 in the evening
    float overscan;  // how much more than the screen a layer covers (1.1: room for it to slide and grow)
    int layerSel;    // 0 the whole scene (its still); 1 the background; 2 the midground; 3 the foreground
};
vec3 under;          // what a layer is painted over: black, then white, to tell what covers and what shows through
