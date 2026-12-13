"""Forge's shader preview: a Godot shader (.gdshader) drawn beside its code as it's typed, its uniforms as controls,
its errors on their lines.

Godot's shading language is GLSL with Godot's own words around it: `shader_type`, `render_mode`, uniforms with
hints and first values, `varying`, and `vertex()`, `fragment()`, `light()`, `sky()` with built-ins (UV, COLOR, TIME,
ALBEDO…). Here it becomes the GLSL 4.50 that Qt Quick's ShaderEffect runs (Qt's shader baker, qsb, compiles it for
the graphics card in use):
  - the user's text stays line for line (`#line 1` before it), so an error comes back on the line it's on;
  - Godot's own declarations are blanked in place and declared again above it; the uniforms go in the uniform
    block ShaderEffect fills from its properties (renamed u_<name>, so none collides with an Item's own properties);
  - the built-ins are plain variables, set before the user's function is called and read after it.
canvas_item shaders are drawn on a sprite (its vertex() moves a grid of points), spatial ones on a lit sphere found
by tracing a ray in each pixel (their vertex() isn't drawn), sky ones as the sky around a turning camera. Particles
and fog shaders have no preview; Godot's editor shows those."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

KINDS = ("canvas_item", "spatial", "sky")
STAGE_FUNCS = {"canvas_item": ("vertex", "fragment", "light"), "spatial": ("vertex", "fragment", "light"), "sky": ("sky",)}
# uniform types: (QML property type, how many numbers) for the ones a control can change; others keep their first value
QML_TYPES = {"float": ("real", 1), "int": ("int", 1), "uint": ("int", 1), "bool": ("bool", 1),
             "vec2": ("vector2d", 2), "vec3": ("vector3d", 3), "vec4": ("vector4d", 4), "mat4": ("matrix4x4", 16)}
SAMPLERS = {"sampler2D"}
CONSTANTS = "#define PI 3.1415926535897932384626433833\n#define TAU 6.28318530717958647692528676655\n#define E 2.7182818284590452353602874714\n"

UNIFORM = re.compile(r"\b(?:(global|instance)\s+)?uniform\s+(?:(?:lowp|mediump|highp)\s+)?(\w+)\s+(\w+)\s*(\[\s*\d*\s*\])?\s*"
                     r"(?::\s*(?P<hints>[^=;]*?))?\s*(?:=\s*(?P<default>[^;]+?))?\s*;", re.S)
VARYING = re.compile(r"\bvarying\s+(?:(flat|smooth)\s+)?(?:(?:lowp|mediump|highp)\s+)?(\w+)\s+(\w+)\s*(\[\s*\d+\s*\])?\s*;")
STATEMENTS = re.compile(r"\b(shader_type|render_mode|group_uniforms|subgroup_uniforms)\b[^;]*;")
STAGE_SIG = re.compile(r"\bvoid\s+(vertex|fragment|light|sky|start|process|fog)\s*\(\s*\)")


def qsb_path() -> str:
    for p in (shutil.which("qsb") or "", "/usr/lib/qt6/bin/qsb", "/usr/lib/qt6/libexec/qsb", shutil.which("pyside6-qsb") or ""):
        if p and os.access(p, os.X_OK):
            return p
    return ""


# ------------------------------------------------------------------------------------------- reading a shader
def blank(text: str, a: int, b: int) -> str:
    """text with [a, b) made spaces, its line ends kept (so every line stays where it was)."""
    return text[:a] + "".join("\n" if ch == "\n" else " " for ch in text[a:b]) + text[b:]


def no_comments(text: str) -> str:
    """The text with its comments made spaces (same length, same lines): for finding things in it."""
    out, i, n = [], 0, len(text)
    while i < n:
        if text.startswith("//", i):
            j = text.find("\n", i)
            j = n if j < 0 else j
            out.append(" " * (j - i))
            i = j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            out.append("".join("\n" if ch == "\n" else " " for ch in text[i:j]))
            i = j
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


def split_top(s: str) -> list:
    """Hints split at the commas that aren't inside brackets: hint_range(0, 1, 0.1), source_color."""
    out, depth, cur = [], 0, ""
    for ch in s:
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        if ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


def numbers_of(expr: str, count: int):
    """A uniform's first value as numbers: `1.5`, `vec3(1.0)`, `vec4(1, 0.5, 0, 1)`, `true`; None when it's more than
    that (an expression)."""
    e = (expr or "").strip()
    if not e:
        return None
    if e in ("true", "false"):
        return [1.0 if e == "true" else 0.0]
    m = re.fullmatch(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?[uUfF]?", e)
    if m:
        return [float(e.rstrip("uUfF"))] * count
    m = re.fullmatch(r"[iub]?vec[234]\s*\((.*)\)|mat4\s*\((.*)\)", e, re.S)
    if m:
        inner = m.group(1) if m.group(1) is not None else m.group(2)
        parts = [p.strip() for p in inner.split(",") if p.strip()]
        try:
            vals = [float(p.rstrip("uUfF")) if p not in ("true", "false") else (1.0 if p == "true" else 0.0) for p in parts]
        except ValueError:
            return None
        if len(vals) == 1:
            return vals * count if count != 16 else [vals[0] if r == c else 0.0 for r in range(4) for c in range(4)]
        return vals if len(vals) == count else None
    return None


def read_hints(raw: str) -> dict:
    h = {"range": None, "color": False, "texture": "", "screen": False, "repeat": None, "nearest": False, "enum": [], "other": []}
    for part in split_top(raw or ""):
        m = re.fullmatch(r"hint_range\s*\((.*)\)", part, re.S)
        if m:
            vals = [x.strip() for x in m.group(1).split(",")]
            try:
                h["range"] = [float(vals[0]), float(vals[1]), float(vals[2]) if len(vals) > 2 else 0.0]
            except (ValueError, IndexError):
                h["other"].append(part)
            continue
        m = re.fullmatch(r"hint_enum\s*\((.*)\)", part, re.S)
        if m:
            h["enum"] = [x.strip().strip('"') for x in m.group(1).split(",")]
            continue
        if part == "source_color":
            h["color"] = True
        elif part in ("hint_default_white", "hint_default_black", "hint_default_transparent", "hint_normal", "hint_anisotropy",
                      "hint_roughness_r", "hint_roughness_g", "hint_roughness_b", "hint_roughness_a", "hint_roughness_normal", "hint_roughness_gray"):
            h["texture"] = part
        elif part in ("hint_screen_texture", "hint_depth_texture", "hint_normal_roughness_texture"):
            h["screen"] = part
        elif part in ("repeat_enable", "repeat_disable"):
            h["repeat"] = part == "repeat_enable"
        elif part.startswith("filter_"):
            h["nearest"] = part.startswith("filter_nearest")
        else:
            h["other"].append(part)
    return h


def read(text: str) -> dict:
    """What a Godot shader is: its kind, render modes, uniforms (with hints, first values and where they are),
    varyings and which of its stage functions it has."""
    clean = no_comments(text)
    m = re.search(r"\bshader_type\s+(\w+)\s*;", clean)
    kind = m.group(1) if m else ""
    modes = [x.strip() for m2 in re.finditer(r"\brender_mode\s+([^;]+);", clean) for x in m2.group(1).split(",") if x.strip()]
    uniforms = []
    for u in UNIFORM.finditer(clean):
        typ, name = u.group(2), u.group(3)
        count = QML_TYPES.get(typ, ("", 1))[1]
        hints = read_hints(u.group("hints") or "")
        value = numbers_of(u.group("default") or "", count)
        uniforms.append({"name": name, "type": typ, "array": bool(u.group(4)), "size": re.sub(r"\s", "", u.group(4) or ""), "scope": u.group(1) or "", "hints": hints,
                         "default": (u.group("default") or "").strip(), "value": value, "line": clean[:u.start()].count("\n"),
                         "span": [u.start(), u.end()], "sampler": typ in SAMPLERS or typ.endswith(("sampler2D", "sampler3D", "samplerCube", "sampler2DArray"))})
    varyings = [{"flat": v.group(1) == "flat", "type": v.group(2), "name": v.group(3), "array": v.group(4) or "", "span": [v.start(), v.end()]}
                for v in VARYING.finditer(clean)]
    funcs = {f.group(1) for f in STAGE_SIG.finditer(clean)}
    return {"kind": kind, "modes": modes, "uniforms": uniforms, "varyings": varyings, "functions": sorted(funcs)}


def body_span(text: str, sig_end: int):
    """From the end of a function's signature: the span of its body, braces included."""
    i = text.find("{", sig_end)
    semi = text.find(";", sig_end)
    if i < 0 or 0 <= semi < i:                              # (a declaration only, "void fragment();": no body of its own)
        return None
    depth = 0
    for j in range(i, len(text)):
        if text[j] == "{":
            depth += 1
        elif text[j] == "}":
            depth -= 1
            if depth == 0:
                return i, j + 1
    return i, len(text)


# ------------------------------------------------------------------------------------------- Godot → GLSL
BUILTINS = {
    "canvas_item": {
        "vertex": "vec2 VERTEX; vec2 UV; vec4 COLOR; float POINT_SIZE; mat4 MODEL_MATRIX; mat4 CANVAS_MATRIX; mat4 SCREEN_MATRIX; "
                  "vec4 INSTANCE_CUSTOM; int INSTANCE_ID; int VERTEX_ID; vec4 CUSTOM0; vec4 CUSTOM1; bool AT_LIGHT_PASS;",
        "fragment": "vec4 COLOR; vec2 UV; vec4 FRAGCOORD; vec2 SCREEN_UV; vec2 POINT_COORD; vec3 NORMAL; vec3 NORMAL_MAP; float NORMAL_MAP_DEPTH; "
                    "vec2 VERTEX; vec3 LIGHT_VERTEX; vec2 SHADOW_VERTEX; vec4 SPECULAR_SHININESS; bool AT_LIGHT_PASS; vec4 REGION_RECT;",
    },
    "spatial": {
        "vertex": "",
        "fragment": "vec2 VIEWPORT_SIZE; vec4 FRAGCOORD; bool FRONT_FACING; vec3 VIEW; vec2 UV; vec2 UV2; vec4 COLOR; vec2 POINT_COORD; bool OUTPUT_IS_SRGB; "
                    "mat4 MODEL_MATRIX; mat4 INV_VIEW_MATRIX; mat4 VIEW_MATRIX; mat4 PROJECTION_MATRIX; mat4 INV_PROJECTION_MATRIX; vec3 NODE_POSITION_WORLD; "
                    "vec3 NODE_POSITION_VIEW; vec3 CAMERA_POSITION_WORLD; vec3 CAMERA_DIRECTION_WORLD; uint CAMERA_VISIBLE_LAYERS; vec3 VERTEX; vec3 LIGHT_VERTEX; "
                    "vec2 SCREEN_UV; vec3 NORMAL; vec3 TANGENT; vec3 BINORMAL; vec3 NORMAL_MAP; float NORMAL_MAP_DEPTH; vec3 BENT_NORMAL_MAP; vec3 ALBEDO; "
                    "float ALPHA; float ALPHA_SCISSOR_THRESHOLD; float ALPHA_HASH_SCALE; float ALPHA_ANTIALIASING_EDGE; vec2 ALPHA_TEXTURE_COORDINATE; "
                    "float PREMUL_ALPHA_FACTOR; float METALLIC; float SPECULAR; float ROUGHNESS; float RIM; float RIM_TINT; float CLEARCOAT; float CLEARCOAT_GLOSS; "
                    "float CLEARCOAT_ROUGHNESS; float ANISOTROPY; vec2 ANISOTROPY_FLOW; float SSS_STRENGTH; vec4 SSS_TRANSMITTANCE_COLOR; float SSS_TRANSMITTANCE_DEPTH; "
                    "float SSS_TRANSMITTANCE_BOOST; vec3 BACKLIGHT; float AO; float AO_LIGHT_AFFECT; vec3 EMISSION; vec4 FOG; vec4 RADIANCE; vec4 IRRADIANCE; "
                    "float DEPTH; vec3 EYE_OFFSET; uint VIEW_INDEX; uint VIEW_MONO_LEFT; uint VIEW_RIGHT;",
    },
    "sky": {
        "sky": "vec3 COLOR; float ALPHA; vec4 FOG; vec3 EYEDIR; vec2 SCREEN_UV; vec2 SKY_COORDS; vec4 HALF_RES_COLOR; vec4 QUARTER_RES_COLOR; vec4 RADIANCE; "
               "vec3 POSITION; bool AT_HALF_RES_PASS; bool AT_QUARTER_RES_PASS; bool AT_CUBEMAP_PASS; "
               "bool LIGHT0_ENABLED; vec3 LIGHT0_DIRECTION; float LIGHT0_ENERGY; vec3 LIGHT0_COLOR; float LIGHT0_SIZE; "
               "bool LIGHT1_ENABLED; vec3 LIGHT1_DIRECTION; float LIGHT1_ENERGY; vec3 LIGHT1_COLOR; float LIGHT1_SIZE; "
               "bool LIGHT2_ENABLED; vec3 LIGHT2_DIRECTION; float LIGHT2_ENERGY; vec3 LIGHT2_COLOR; float LIGHT2_SIZE; "
               "bool LIGHT3_ENABLED; vec3 LIGHT3_DIRECTION; float LIGHT3_ENERGY; vec3 LIGHT3_COLOR; float LIGHT3_SIZE;",
    },
}
# what Forge feeds every shader (in the uniform block, before the user's uniforms)
FED = [("float", "huginn_time"), ("vec2", "huginn_item"), ("vec4", "huginn_sprite"), ("vec2", "huginn_texture_pixel_size"), ("float", "huginn_turn")]


def _block(info: dict) -> tuple:
    """The uniform block (the same in both stages), the samplers, and constants for uniforms no control can change."""
    lines = ["layout(std140, binding = 0) uniform buf {", "    mat4 qt_Matrix;", "    float qt_Opacity;"]
    lines += [f"    {t} {n};" for t, n in FED]
    samplers, consts, binding = [], [], 1
    if info["kind"] == "canvas_item":
        samplers.append(f"layout(binding = {binding}) uniform sampler2D huginn_texture;")
        binding += 1
    for u in info["uniforms"]:
        if u["sampler"]:                                     # every kind declared as itself, so the shader compiles (the preview
            samplers.append(f"layout(binding = {binding}) uniform {u['type']} u_{u['name']}{u.get('size', '')};")   # feeds 2D ones: notes_of)
            binding += 1
            continue
        if u["type"] in QML_TYPES and not u["array"]:
            lines.append(f"    {u['type']} u_{u['name']};")
        else:                                                # (an array, an ivec…: it keeps its first value)
            init = u["default"] or (f"{u['type']}(0)" if not u["array"] else "")
            consts.append(f"const {u['type']} u_{u['name']}{u.get('size', '')} = {init};" if init else
                          f"{u['type']} u_{u['name']}{u.get('size', '')};")
    lines.append("};")
    return "\n".join(lines), "\n".join(samplers), "\n".join(consts)


def _defines(info: dict, stage: str) -> str:
    out = [CONSTANTS, "#define TIME huginn_time", "#define TEXTURE_PIXEL_SIZE huginn_texture_pixel_size", "#define SCREEN_PIXEL_SIZE (1.0 / huginn_item)"]
    if info["kind"] == "canvas_item":
        out.append("#define TEXTURE huginn_texture")
    if stage == "vertex":                                    # (helpers written for fragment() still compile in the vertex stage)
        out += ["#define dFdx(x) ((x) * 0.0)", "#define dFdy(x) ((x) * 0.0)", "#define fwidth(x) ((x) * 0.0)", "#define discard return"]
    own = {m.group(1) for m in re.finditer(r"#define (\w+)", "\n".join(out))}
    out += [f"#define {u['name']} u_{u['name']}" for u in info["uniforms"] if u["name"] not in own]   # (TIME, PI…: Godot's own names)
    return "\n".join(out)


def _user(text: str, info: dict, keep: tuple) -> str:
    """The user's text, line for line: Godot's declarations blanked, the stage functions renamed, those of the
    other stage (and light(), which the preview doesn't light with) blanked."""
    clean = no_comments(text)
    spans = [tuple(u["span"]) for u in info["uniforms"]] + [tuple(v["span"]) for v in info["varyings"]]
    spans += [(m.start(), m.end()) for m in STATEMENTS.finditer(clean)]
    spans += [(m.start(), m.end()) for m in re.finditer(r"(?m)^\s*#include\b.*$", clean)]
    for m in STAGE_SIG.finditer(clean):
        if m.group(1) not in keep:
            b = body_span(clean, m.end())
            spans.append((m.start(), b[1] if b else m.end()))
    out = text
    for a, b in sorted(spans, reverse=True):
        out = blank(out, a, b)
    return STAGE_SIG.sub(lambda m: f"void _godot_{m.group(1)}()", out)


def translate(text: str, stage: str, info: dict = None) -> str:
    """The GLSL 4.50 that Qt's shader baker compiles for one stage ("vertex" or "fragment") of the preview."""
    info = info or read(text)
    kind = info["kind"]
    block, samplers, consts = _block(info)
    fns = set(info["functions"])
    loc = 3
    vary = []
    for v in info["varyings"]:
        vary.append(f"layout(location = {loc}) {'flat ' if v['flat'] else ''}{'out' if stage == 'vertex' else 'in'} {v['type']} {v['name']}{v['array']};")
        loc += 1
    head = ["#version 450", _defines(info, stage), block, samplers]
    if stage == "vertex":
        head += ["layout(location = 0) in vec4 qt_Vertex;", "layout(location = 1) in vec2 qt_MultiTexCoord0;",
                 "layout(location = 0) out vec2 huginn_uv;", "layout(location = 1) out vec4 huginn_colour;", "layout(location = 2) out vec2 huginn_local;"]
        head.append(BUILTINS[kind]["vertex"] if kind == "canvas_item" else "")
    else:
        head += ["layout(location = 0) in vec2 huginn_uv;", "layout(location = 1) in vec4 huginn_colour;", "layout(location = 2) in vec2 huginn_local;",
                 "layout(location = 0) out vec4 fragColor;", BUILTINS[kind]["sky" if kind == "sky" else "fragment"]]
    head += vary + [consts]
    keep = ("vertex",) if stage == "vertex" and kind == "canvas_item" else ("fragment",) if stage == "fragment" and kind != "sky" else ("sky",) if stage == "fragment" else ()
    if stage == "fragment" or kind == "canvas_item":
        user = _user(text, info, keep)
    else:                                                   # (a 3D or sky shader's code is all in its fragment stage)
        user = "".join("\n" if ch == "\n" else " " for ch in text)
    # the preview's own lines are numbered from 100000, so a problem there is never put on one of yours
    return "#version 450\n#line 100000\n" + "\n".join(head[1:]) + "\n#line 1\n" + user + "\n#line 200000\n" + _main(kind, stage, fns)


def _main(kind: str, stage: str, fns: set) -> str:
    if stage == "vertex":
        if kind == "canvas_item":                            # the sprite: a grid of points the user's vertex() can move
            call = "_godot_vertex();" if "vertex" in fns else ""
            return ("void main() {\n"
                    "    vec2 t = qt_MultiTexCoord0;\n"
                    "    UV = t; COLOR = vec4(1.0); VERTEX = (t - 0.5) * huginn_sprite.zw; POINT_SIZE = 1.0;\n"
                    "    MODEL_MATRIX = mat4(1.0); CANVAS_MATRIX = mat4(1.0); SCREEN_MATRIX = mat4(1.0); INSTANCE_CUSTOM = vec4(0.0);\n"
                    "    INSTANCE_ID = 0; VERTEX_ID = gl_VertexIndex; CUSTOM0 = vec4(0.0); CUSTOM1 = vec4(0.0); AT_LIGHT_PASS = false;\n"
                    f"    {call}\n"
                    "    vec2 p = huginn_sprite.xy + huginn_sprite.zw * 0.5 + VERTEX;\n"
                    "    huginn_uv = UV; huginn_colour = COLOR; huginn_local = p / huginn_item;\n"
                    "    gl_Position = qt_Matrix * vec4(p, 0.0, 1.0);\n}\n")
        return ("void main() {\n    huginn_uv = qt_MultiTexCoord0; huginn_colour = vec4(1.0); huginn_local = qt_MultiTexCoord0;\n"
                "    gl_Position = qt_Matrix * qt_Vertex;\n}\n")
    if kind == "canvas_item":
        call = "_godot_fragment();" if "fragment" in fns else ""
        return ("void main() {\n"
                "    UV = huginn_uv; SCREEN_UV = huginn_local; FRAGCOORD = vec4(huginn_local * huginn_item, 0.0, 1.0); POINT_COORD = vec2(0.5);\n"
                "    NORMAL = vec3(0.0, 0.0, 1.0); NORMAL_MAP = vec3(0.5, 0.5, 1.0); NORMAL_MAP_DEPTH = 1.0; VERTEX = (UV - 0.5) * huginn_sprite.zw;\n"
                "    LIGHT_VERTEX = vec3(VERTEX, 0.0); SHADOW_VERTEX = VERTEX; SPECULAR_SHININESS = vec4(1.0); AT_LIGHT_PASS = false; REGION_RECT = vec4(0.0, 0.0, 1.0, 1.0);\n"
                "    COLOR = texture(TEXTURE, UV) * huginn_colour;\n"
                f"    {call}\n"
                "    fragColor = vec4(COLOR.rgb * COLOR.a, COLOR.a) * qt_Opacity;\n}\n")
    if kind == "sky":
        call = "_godot_sky();" if "sky" in fns else ""
        return ("void main() {\n"
                "    vec2 s = huginn_local * 2.0 - 1.0; float a = huginn_item.x / max(1.0, huginn_item.y);\n"
                "    vec3 d = normalize(vec3(s.x * a, -s.y, -1.6));\n"
                "    float c = cos(huginn_turn), sn = sin(huginn_turn); EYEDIR = vec3(c * d.x + sn * d.z, d.y, -sn * d.x + c * d.z);\n"
                "    SCREEN_UV = huginn_local; SKY_COORDS = vec2(atan(EYEDIR.x, -EYEDIR.z) / TAU + 0.5, acos(clamp(EYEDIR.y, -1.0, 1.0)) / PI);\n"
                "    POSITION = vec3(0.0); COLOR = vec3(0.0); ALPHA = 1.0; FOG = vec4(0.0); HALF_RES_COLOR = vec4(0.0); QUARTER_RES_COLOR = vec4(0.0); RADIANCE = vec4(0.0);\n"
                "    AT_HALF_RES_PASS = false; AT_QUARTER_RES_PASS = false; AT_CUBEMAP_PASS = false;\n"
                "    LIGHT0_ENABLED = true; LIGHT0_DIRECTION = normalize(vec3(0.4, 0.6, -0.7)); LIGHT0_ENERGY = 1.0; LIGHT0_COLOR = vec3(1.0, 0.96, 0.9); LIGHT0_SIZE = 0.05;\n"
                "    LIGHT1_ENABLED = false; LIGHT2_ENABLED = false; LIGHT3_ENABLED = false;\n"
                f"    {call}\n"
                "    fragColor = vec4(COLOR * ALPHA, ALPHA) * qt_Opacity;\n}\n")
    call = "_godot_fragment();" if "fragment" in fns else ""      # spatial: a lit sphere, traced in each pixel
    return ("void main() {\n"
            "    vec2 s = huginn_local * 2.0 - 1.0; float a = huginn_item.x / max(1.0, huginn_item.y);\n"
            "    vec3 ro = vec3(0.0, 0.0, 3.0); vec3 rd = normalize(vec3(s.x * a, -s.y, -2.2));\n"
            "    float b = dot(ro, rd), cc = dot(ro, ro) - 1.0, h = b * b - cc;\n"
            "    if (h < 0.0) { fragColor = vec4(0.0); return; }\n"
            "    vec3 p = ro + rd * (-b - sqrt(h)); vec3 n = normalize(p);\n"
            "    float c = cos(huginn_turn), sn = sin(huginn_turn); vec3 m = vec3(c * n.x - sn * n.z, n.y, sn * n.x + c * n.z);\n"
            "    UV = vec2(atan(m.x, m.z) / TAU + 0.5, acos(clamp(m.y, -1.0, 1.0)) / PI); UV2 = UV;\n"
            "    VERTEX = p - ro; NORMAL = n; VIEW = normalize(-VERTEX); TANGENT = normalize(vec3(c, 0.0, -sn) - n * dot(vec3(c, 0.0, -sn), n)); BINORMAL = cross(NORMAL, TANGENT);\n"
            "    FRAGCOORD = vec4(huginn_local * huginn_item, 0.0, 1.0); SCREEN_UV = huginn_local; VIEWPORT_SIZE = huginn_item; FRONT_FACING = true; COLOR = vec4(1.0);\n"
            "    POINT_COORD = vec2(0.5); OUTPUT_IS_SRGB = true; MODEL_MATRIX = mat4(1.0); VIEW_MATRIX = mat4(1.0); INV_VIEW_MATRIX = mat4(1.0); PROJECTION_MATRIX = mat4(1.0); INV_PROJECTION_MATRIX = mat4(1.0);\n"
            "    NODE_POSITION_WORLD = vec3(0.0); NODE_POSITION_VIEW = -ro; CAMERA_POSITION_WORLD = ro; CAMERA_DIRECTION_WORLD = vec3(0.0, 0.0, -1.0); LIGHT_VERTEX = VERTEX;\n"
            "    ALBEDO = vec3(1.0); ALPHA = 1.0; METALLIC = 0.0; SPECULAR = 0.5; ROUGHNESS = 1.0; EMISSION = vec3(0.0); AO = 1.0; AO_LIGHT_AFFECT = 0.0;\n"
            "    NORMAL_MAP = vec3(0.5, 0.5, 1.0); NORMAL_MAP_DEPTH = 1.0; RIM = 0.0; RIM_TINT = 0.5; CLEARCOAT = 0.0; CLEARCOAT_GLOSS = 0.0; CLEARCOAT_ROUGHNESS = 0.0;\n"
            "    ANISOTROPY = 0.0; ANISOTROPY_FLOW = vec2(1.0, 0.0); BACKLIGHT = vec3(0.0); SSS_STRENGTH = 0.0; FOG = vec4(0.0); RADIANCE = vec4(0.0); IRRADIANCE = vec4(0.0); DEPTH = gl_FragCoord.z;\n"
            f"    {call}\n"
            "    vec3 nm = NORMAL_MAP * 2.0 - 1.0; nm.xy *= NORMAL_MAP_DEPTH;\n"
            "    vec3 N = normalize(TANGENT * nm.x + BINORMAL * nm.y + NORMAL * nm.z);\n"
            "    vec3 L = normalize(vec3(-0.5, 0.7, 0.6)), V = VIEW, H = normalize(L + V);\n"
            "    float r = clamp(ROUGHNESS, 0.04, 1.0), sh = exp2(10.0 * (1.0 - r) + 1.0);\n"
            "    vec3 base = ALBEDO * (1.0 - METALLIC), f0 = mix(vec3(0.08 * SPECULAR), ALBEDO, METALLIC);\n"
            "    float d = max(dot(N, L), 0.0), sp = pow(max(dot(N, H), 0.0), sh) * (sh + 2.0) / 8.0;\n"
            "    float fill = max(dot(N, normalize(vec3(0.6, -0.2, 0.7))), 0.0) * 0.25;\n"
            "    vec3 col = base * (d + fill + 0.18) * AO + f0 * sp * d + EMISSION;\n"
            "    col += RIM * pow(1.0 - max(dot(N, V), 0.0), 3.0) * mix(vec3(1.0), ALBEDO, RIM_TINT);\n"
            "    fragColor = vec4(col * ALPHA, ALPHA) * qt_Opacity;\n}\n")


def unshaded(info: dict) -> bool:
    return "unshaded" in info["modes"]


# ------------------------------------------------------------------------------------------- compiling
ERROR = re.compile(r"\bERROR:\s*(?:(\d+)?:)?(\d+):\s*(.*)$", re.M)     # glslang's, inside qsb's "Shader baking failed: …"


def bake(glsl: str, out: Path, qsb: str = "", names=None) -> list:
    """qsb on one stage: [] when it compiled, else [(line, message)] on the user's lines (0-based; -1 when the
    trouble is in the preview's own part)."""
    qsb = qsb or qsb_path()
    if not qsb:
        return [(-1, "The preview needs Qt's shader baker (the qt6-shader-baker package).")]
    stage = out.with_suffix("")
    src = stage.with_name(stage.name)
    src.write_text(glsl, encoding="utf-8")
    try:
        r = subprocess.run([qsb, "--glsl", "330,300 es,150", "-o", str(out), str(src)], capture_output=True, text=True, timeout=30,
                           env=dict(os.environ, LC_ALL="C.UTF-8"))
    except (OSError, subprocess.TimeoutExpired) as e:
        return [(-1, f"Qt's shader baker didn't run ({e}).")]
    if r.returncode == 0 and out.is_file():
        return []
    said = (r.stdout or "") + (r.stderr or "")
    found = []
    for m in ERROR.finditer(said):
        line, msg = int(m.group(2)), m.group(3).strip()
        if "compilation terminated" in msg or "compilation errors" in msg or not msg:
            continue
        if names is None:
            msg = re.sub(r"\bu_(?=\w)", "", msg)
        elif names:                                            # (only the preview's own u_ on your uniforms; a u_ of yours stays)
            msg = re.sub(r"\bu_(" + "|".join(re.escape(x) for x in sorted(names, key=len, reverse=True)) + r")\b", r"\1", msg)
        found.append((line - 1 if line < 100000 else -1, msg.replace("_godot_", "")))
    return found or [(-1, said.strip().splitlines()[-1] if said.strip() else "The shader didn't compile.")]


def notes_of(text: str, info: dict = None) -> list:
    """What the preview can't show as Godot would, on its line: [{line, message}] (not errors: it still draws)."""
    info = info or read(text)
    out = []
    for u in info["uniforms"]:
        if u["sampler"] and (u["type"] != "sampler2D" or u["array"]):
            line = text.count("\n", 0, u["span"][0])
            out.append({"line": line, "message": f"The preview feeds 2D textures only: {u['name']} (a {u['type']}{' array' if u['array'] else ''}) reads nothing here; Godot's editor shows it."})
    for m in re.finditer(r"(?m)^\s*#include\b.*$", no_comments(text)):
        out.append({"line": text.count("\n", 0, m.start()), "message": "The preview doesn't follow #include: what that file holds is left out here; Godot's editor shows it whole."})
    return out


def errors_of(text: str, workdir: Path, n: int, qsb: str = "") -> tuple:
    """Both stages baked into workdir: (vertex .qsb, fragment .qsb, [{line, message}])."""
    info = read(text)
    if info["kind"] not in KINDS:
        return "", "", [{"line": 0, "message": ("Particles and fog shaders have no preview here: Godot's editor shows them." if info["kind"] in ("particles", "fog")
                                                 else "A shader starts with shader_type (canvas_item, spatial or sky).")}]
    msgs, seen = [], set()
    v, f = workdir / f"p{n}.vert.qsb", workdir / f"p{n}.frag.qsb"
    for stage, out in (("vertex", v), ("fragment", f)):
        for line, msg in bake(translate(text, stage, info), out, qsb, names={u["name"] for u in info["uniforms"]}):
            if (line, msg) not in seen:
                seen.add((line, msg))
                msgs.append({"line": line, "message": msg})
    return str(v), str(f), msgs


# ------------------------------------------------------------------------------------------- the controls
def controls(info: dict) -> list:
    """The uniforms as the preview shows them: a slider (with its range), a switch, a colour, numbers, a picture to
    sample, or fixed (a type no control changes)."""
    out = []
    for u in info["uniforms"]:
        h, typ = u["hints"], u["type"]
        row = {"name": u["name"], "prop": "u_" + u["name"], "type": typ, "line": u["line"], "default": u["default"], "kind": "fixed", "value": u["value"]}
        if u["sampler"]:
            row["kind"] = "texture" if typ == "sampler2D" and not u["array"] else "fixed"
            row["texture"] = ("screen" if h["screen"] == "hint_screen_texture" else "black" if h["screen"] else
                              {"hint_default_white": "white", "hint_default_black": "black", "hint_default_transparent": "clear", "hint_normal": "normal",
                               "hint_anisotropy": "flow"}.get(h["texture"], "white" if h["texture"].startswith("hint_roughness") else "noise"))
            row["repeat"] = bool(h["repeat"])
            row["nearest"] = h["nearest"]
        elif typ in QML_TYPES and not u["array"]:
            count = QML_TYPES[typ][1]
            if row["value"] is None:
                row["value"] = [0.0] * count
                row["guessed"] = bool(u["default"])               # (a first value worked out at run time: 0 here)
            if typ == "bool":
                row["kind"] = "bool"
            elif typ in ("vec3", "vec4") and h["color"]:
                row["kind"] = "color"
                if count == 3 and len(row["value"]) == 3:
                    row["value"] = row["value"] + [1.0]
            elif typ == "mat4":
                row["kind"] = "fixed"
            else:
                lo, hi, step = h["range"] or guess_range(row["value"], typ)
                row.update(kind="number", min=lo, max=hi, step=step or (1.0 if typ in ("int", "uint") else 0.0), count=count,
                           enum=h["enum"] if typ in ("int", "uint") else [])
        out.append(row)
    return out


def guess_range(value: list, typ: str) -> list:
    """A slider's range for a number with no hint_range: around its first value."""
    v = max((abs(x) for x in value), default=0.0)
    if typ in ("int", "uint"):
        top = max(10, int(v * 2) or 10)
        return [0 if typ == "uint" or min(value, default=0) >= 0 else -top, top, 1]
    if v <= 1.0:
        return [0.0 if min(value, default=0) >= 0 else -1.0, 1.0, 0.0]
    return [0.0 if min(value, default=0) >= 0 else -v * 2, v * 2, 0.0]


def literal(typ: str, value: list) -> str:
    """A value as Godot writes it, for "make this the first value"."""
    def num(x, whole=False):
        if whole:
            return str(int(round(x)))
        s = f"{x:.4f}".rstrip("0")
        return s + "0" if s.endswith(".") else s
    if typ == "bool":
        return "true" if value and value[0] else "false"
    if typ in ("int", "uint"):
        return num(value[0], True)
    if typ == "float":
        return num(value[0])
    if typ in ("vec2", "vec3", "vec4"):
        n = int(typ[-1])
        return f"{typ}(" + ", ".join(num(x) for x in value[:n]) + ")"
    return ""


def with_default(text: str, name: str, typ: str, value: list):
    """(start, end, new declaration) that gives a uniform this first value; None when it can't be found."""
    info = read(text)
    u = next((x for x in info["uniforms"] if x["name"] == name), None)
    lit = literal(typ, value)
    if u is None or not lit:
        return None
    a, b = u["span"]
    decl = text[a:b]
    m = re.search(r"=\s*[^;]+;\s*$", decl)
    new = (decl[:m.start()] + "= " + lit + ";") if m else decl[:-1].rstrip() + " = " + lit + ";"
    return a, b, new


def component(info: dict, vert: str, frag: str) -> str:
    """The ShaderEffect, as QML, for these baked stages: a property for each uniform a control changes, and the
    pictures it samples (Image, through a ShaderEffectSource when it repeats)."""
    lines = ["import QtQuick", "ShaderEffect {", "    id: fx", "    anchors.fill: parent", "    blending: true",
             f"    vertexShader: \"{Path(vert).as_uri()}\"", f"    fragmentShader: \"{Path(frag).as_uri()}\"",
             "    property real huginn_time: 0", "    property vector2d huginn_item: Qt.vector2d(width, height)", "    property vector4d huginn_sprite: Qt.vector4d(0, 0, width, height)",
             "    property vector2d huginn_texture_pixel_size: Qt.vector2d(1 / 256, 1 / 256)", "    property real huginn_turn: 0"]
    if info["kind"] == "canvas_item":
        lines.insert(4, "    mesh: GridMesh { resolution: Qt.size(48, 48) }")
    pics = [("huginn_texture", "sprite", False, False)] if info["kind"] == "canvas_item" else []
    for row in controls(info):
        if row["kind"] == "texture":
            pics.append((row["prop"], row["texture"], row["repeat"], row["nearest"]))
        elif row["kind"] in ("number", "color", "bool") or (row["kind"] == "fixed" and row["type"] in QML_TYPES and row["value"] is not None):
            qtype = QML_TYPES[row["type"]][0]
            lines.append(f"    property {qtype} {row['prop']}: {qml_value(row['type'], row['value'])}")
    for prop, kind, repeat, nearest in pics:
        lines.append(f"    Image {{ id: img_{prop}; visible: false; source: \"image://shadertex/{kind}\"; smooth: {str(not nearest).lower()}; sourceSize: Qt.size(256, 256) }}")
        if repeat:
            lines.append(f"    ShaderEffectSource {{ id: src_{prop}; sourceItem: img_{prop}; hideSource: true; visible: false; wrapMode: ShaderEffectSource.Repeat; "
                         f"smooth: {str(not nearest).lower()}; width: 256; height: 256 }}")
            lines.append(f"    property var {prop}: src_{prop}")
        else:
            lines.append(f"    property var {prop}: img_{prop}")
    lines.append("    function picture(prop, url) { var m = ({" + ", ".join(f'"{p}": img_{p}' for p, *_r in pics) + "}); if (m[prop]) m[prop].source = url }")
    lines.append("}")
    return "\n".join(lines)


def qml_value(typ: str, value) -> str:
    v = list(value or [0.0] * QML_TYPES[typ][1])
    if typ == "bool":
        return "true" if v[0] else "false"
    if typ in ("int", "uint"):
        return str(int(v[0]))
    if typ == "float":
        return repr(float(v[0]))
    if typ in ("vec2", "vec3", "vec4"):
        return f"Qt.vector{typ[-1]}d(" + ", ".join(repr(float(x)) for x in v[:int(typ[-1])]) + ")"
    if typ == "mat4":
        return "Qt.matrix4x4(" + ", ".join(repr(float(x)) for x in (v + [0.0] * 16)[:16]) + ")"
    return "0"


# ------------------------------------------------------------------------------------------- in Forge (Qt)
try:
    from PySide6.QtCore import Property, QObject, Qt, Signal, Slot
    from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QRadialGradient
    from PySide6.QtQuick import QQuickImageProvider
except ImportError:                                          # (the translation above works without Qt)
    QObject = None

if QObject is not None:
    class ShaderPreview(QObject):
        """Backend.shader: the shader in front, baked in the background a moment after typing stops."""
        changed = Signal()

        def __init__(self, code, parent=None):
            super().__init__(parent)
            self._code, self._state, self._version, self._n = code, {}, 0, 0
            base = os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()
            self._dir = Path(tempfile.mkdtemp(prefix="huginn-shaders-", dir=base if os.path.isdir(base) else None))
            self._keep = []                                   # the baked files in use (and the one before, while QML lets go of it)

        state = Property("QVariantMap", lambda self: self._state, notify=changed)
        available = Property(bool, lambda self: bool(qsb_path()), constant=True)

        @Slot(int)
        def compile(self, i: int) -> None:
            code = self._code
            if not 0 <= i < len(code._docs):
                return
            d = code._docs[i]
            self._version += 1
            self._n += 1
            version, n, text, path = self._version, self._n, d.text, d.path
            import threading

            def work():
                try:
                    info = read(text)
                    vert, frag, errs = errors_of(text, self._dir, n)
                    out = {"ok": not errs, "kind": info["kind"], "errors": errs, "notes": notes_of(text, info), "controls": controls(info), "path": path, "version": version,
                           "unshaded": unshaded(info), "vertexShown": info["kind"] == "canvas_item" or "vertex" not in info["functions"],
                           "qml": component(info, vert, frag) if not errs else "", "files": [vert, frag]}
                except Exception as e:                         # noqa: BLE001  (a preview that broke: say so, don't take Forge with it)
                    out = {"ok": False, "kind": "", "errors": [{"line": -1, "message": f"The preview broke: {e}"}], "controls": [], "path": path,
                           "version": version, "qml": "", "files": []}
                code._back.emit(lambda: self._landed(d, out))
            threading.Thread(target=work, daemon=True).start()

        def _landed(self, d, out: dict) -> None:
            if out["version"] != self._version:               # (typed again since: this one is already old)
                for f in out["files"]:
                    Path(f).unlink(missing_ok=True)
                return
            if out["ok"]:
                for f in self._keep[:-2]:
                    Path(f).unlink(missing_ok=True)
                self._keep = self._keep[-2:] + out["files"]
            if out["ok"] or out["controls"] or self._state.get("path") != out["path"]:
                keep_qml = self._state.get("qml") if not out["ok"] and self._state.get("path") == out["path"] else None
                self._state = dict(out, qml=out["qml"] or keep_qml or "", stale=bool(keep_qml))
            else:
                self._state = dict(self._state, ok=False, errors=out["errors"], stale=True)
            if d in self._code._docs:
                d.problems = [{"line": e["line"], "col": 0, "endLine": e["line"], "endCol": 400, "severity": 1, "message": e["message"], "source": "shader preview"}
                              for e in out["errors"] if e["line"] >= 0] + \
                             [{"line": e["line"], "col": 0, "endLine": e["line"], "endCol": 400, "severity": 3, "message": e["message"], "source": "shader preview"}
                              for e in out.get("notes", [])]
                self._code._changed()
            self.changed.emit()

        @Slot(int, str, str, "QVariantList", result="QVariantMap")
        def firstValue(self, i: int, name: str, typ: str, value) -> dict:
            """A control's value as the uniform's first value in the code: {old declaration, new one}."""
            code = self._code
            if not 0 <= i < len(code._docs):
                return {}
            text = code._docs[i].text
            got = with_default(text, name, typ, [float(x) for x in (value.toVariant() if hasattr(value, "toVariant") else value)])
            return {"old": text[got[0]:got[1]], "text": got[2]} if got else {}

        @Slot(result="QVariantList")
        def pictures(self) -> list:
            """The project's pictures, to sample instead of the preview's own."""
            files = self._code._all_files() if self._code._root else []
            return [{"rel": f, "url": (self._code._root / f).as_uri()} for f in files if f.lower().endswith((".png", ".jpg", ".jpeg", ".webp", ".svg", ".bmp"))][:400]

        def close(self) -> None:
            shutil.rmtree(self._dir, ignore_errors=True)

    class ShaderTextures(QQuickImageProvider):
        """image://shadertex/<kind>: the pictures a preview samples when the shader doesn't name its own: a sprite
        (canvas_item's TEXTURE), noise, white, black, clear, a flat normal map, a flow map, and the screen behind."""

        def __init__(self):
            super().__init__(QQuickImageProvider.ImageType.Image)
            self._made = {}

        def requestImage(self, kind, size, requested):
            kind = kind.split("?")[0]
            if kind not in self._made:
                self._made[kind] = picture(kind)
            img = self._made[kind]
            if size is not None:
                size.setWidth(img.width())
                size.setHeight(img.height())
            return img

    def picture(kind: str, n: int = 256):
        img = QImage(n, n, QImage.Format.Format_ARGB32_Premultiplied)
        flat = {"white": QColor(255, 255, 255), "black": QColor(0, 0, 0), "clear": QColor(0, 0, 0, 0), "normal": QColor(128, 128, 255), "flow": QColor(255, 128, 0)}
        if kind in flat:
            img.fill(flat[kind])
            return img
        if kind == "noise":                                   # smooth value noise, the same each time
            import random
            rnd = random.Random(7)
            g = 16
            grid = [[rnd.random() for _ in range(g + 1)] for _ in range(g + 1)]
            for y in range(n):
                for x in range(n):
                    fx, fy = x * g / n, y * g / n
                    ix, iy = int(fx), int(fy)
                    tx, ty = fx - ix, fy - iy
                    tx, ty = tx * tx * (3 - 2 * tx), ty * ty * (3 - 2 * ty)
                    a = grid[iy][ix] * (1 - tx) + grid[iy][(ix + 1) % (g + 1)] * tx
                    b = grid[(iy + 1) % (g + 1)][ix] * (1 - tx) + grid[(iy + 1) % (g + 1)][(ix + 1) % (g + 1)] * tx
                    v = int(255 * (a * (1 - ty) + b * ty))
                    img.setPixel(x, y, QColor(v, v, v).rgba())
            return img
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if kind == "screen":                                  # what's behind: a sky, hills and a sun, for screen-reading shaders
            g = QLinearGradient(0, 0, 0, n)
            g.setColorAt(0, QColor("#2B3A67"))
            g.setColorAt(0.6, QColor("#E58C5A"))
            g.setColorAt(1, QColor("#F2D0A4"))
            p.fillRect(0, 0, n, n, g)
            p.setBrush(QColor("#FFE7A8"))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(int(n * 0.62), int(n * 0.28), int(n * 0.16), int(n * 0.16))
            hills = QPainterPath()
            hills.moveTo(0, n)
            hills.cubicTo(n * 0.2, n * 0.62, n * 0.45, n * 0.82, n * 0.7, n * 0.66)
            hills.cubicTo(n * 0.85, n * 0.58, n, n * 0.72, n, n * 0.72)
            hills.lineTo(n, n)
            hills.closeSubpath()
            p.setBrush(QColor("#3B5D4A"))
            p.drawPath(hills)
        else:                                                 # the sprite: a crystal, lit from above (made here)
            r = QRadialGradient(n * 0.42, n * 0.3, n * 0.62)
            r.setColorAt(0, QColor("#C9F1FF"))
            r.setColorAt(0.5, QColor("#5AB4E8"))
            r.setColorAt(1, QColor("#2E3F9E"))
            gem = QPainterPath()
            gem.moveTo(n * 0.5, n * 0.06)
            gem.lineTo(n * 0.86, n * 0.36)
            gem.lineTo(n * 0.5, n * 0.94)
            gem.lineTo(n * 0.14, n * 0.36)
            gem.closeSubpath()
            p.setPen(QColor(255, 255, 255, 170))
            p.setBrush(r)
            p.drawPath(gem)
            p.setPen(QColor(255, 255, 255, 110))
            p.drawLine(int(n * 0.14), int(n * 0.36), int(n * 0.86), int(n * 0.36))
            p.drawLine(int(n * 0.5), int(n * 0.06), int(n * 0.36), int(n * 0.36))
            p.drawLine(int(n * 0.5), int(n * 0.06), int(n * 0.64), int(n * 0.36))
            p.drawLine(int(n * 0.36), int(n * 0.36), int(n * 0.5), int(n * 0.94))
            p.drawLine(int(n * 0.64), int(n * 0.36), int(n * 0.5), int(n * 0.94))
        p.end()
        return img
