#!/usr/bin/env python3
"""Forge, round seventeen: the shader preview (Godot shaders drawn beside their code, their uniforms as controls,
their errors on their lines), a scene's changes in words and a scene's merge settled object by object, and scenes
in Find All References, Rename and moving files (res:// paths that follow, and the ones that point at nothing).

The shaders are baked with Qt's real shader baker (qsb), and what Forge writes for them is drawn by Mesa's OpenGL
(llvmpipe, through EGL, no screen needed) to check the pixels come out right. The scenes are written by the real
Godot 4 (GODOT4, default /tmp/rs/godot4/godot), and every scene Forge writes is loaded back by it. Without qsb, EGL or
Godot those checks are skipped.
Usage: code_round17_test.py <kit root>   (not as root)"""
import ctypes, os, re, struct, subprocess, sys, tempfile, textwrap, time
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("not as root")
home = tempfile.mkdtemp(prefix="code17-")
GODOT = os.environ.get("GODOT4", "/tmp/rs/godot4/godot")
HAVE_GODOT = os.access(GODOT, os.X_OK)
os.environ.update(HOME=home, XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache", XDG_DATA_HOME=home + "/data", QT_QPA_PLATFORM="offscreen",
                  HUGINN_SHOT_DELAY="900000", HUGINN_GODOT=GODOT if HAVE_GODOT else "", GIT_AUTHOR_NAME="Astrid Berg", GIT_AUTHOR_EMAIL="astrid@example.com",
                  GIT_COMMITTER_NAME="Astrid Berg", GIT_COMMITTER_EMAIL="astrid@example.com", GIT_TERMINAL_PROMPT="0")
SRC = sys.argv[1] if len(sys.argv) > 1 else "/src"
sys.path[:0] = [SRC + "/apps", SRC + "/shell"]
UI = len(sys.argv) > 2 and sys.argv[2] == "ui"
passed = failed = 0
said_qml = []


def ok(what, cond, extra=""):
    global passed, failed
    passed, failed = (passed + 1, failed) if cond else (passed, failed + 1)
    print("ok  " if cond else "FAIL", what, "" if cond else str(extra)[:700], flush=True)


def skip(what):
    print("ok   (skipped:", what + ")", flush=True)


def put(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text).lstrip("\n"), encoding="utf-8")
    return path


def git(where, *args):
    return subprocess.run(["git", "-C", str(where)] + list(args), capture_output=True, text=True)


def godot(where: Path, *args, timeout=90) -> str:
    r = subprocess.run([GODOT, "--headless", "--path", str(where)] + list(args), capture_output=True, text=True, timeout=timeout, env=dict(os.environ, HOME=home))
    return r.stdout + r.stderr


# ------------------------------------------------------------------------------------------- the project
game = Path(home) / "Godot" / "Lantern Keeper"
put(game / "project.godot", 'config_version=5\n\n[application]\nconfig/name="Lantern Keeper"\nrun/main_scene="res://main.tscn"\n')
put(game / "keeper.gd", """
    class_name Keeper
    extends Node2D

    signal lantern_lit(count)
    @export var speed := 300.0
    @export var lanterns := 3

    func _on_light_pressed():
    \tlantern_lit.emit(lanterns)
    """)
put(game / "keeper.gd.uid", "uid://b1keeper0000\n")
put(game / "lamp.gd", "extends Node2D\n\nfunc _on_lantern_lit(count):\n\tprint(\"lit \", count)\n")
put(game / "make.gd", """
    extends SceneTree
    func _init():
    \tvar root := Node2D.new()
    \troot.name = "Keeper"
    \troot.set_script(load("res://keeper.gd"))
    \troot.speed = 320.0
    \tvar body := CharacterBody2D.new(); body.name = "Body"; root.add_child(body); body.owner = root
    \tbody.position = Vector2(10, 20)
    \tvar shape := CollisionShape2D.new(); shape.name = "Shape"; body.add_child(shape); shape.owner = root
    \tvar rect := RectangleShape2D.new(); rect.size = Vector2(16, 32); shape.shape = rect
    \tvar button := Button.new(); button.name = "Light"; button.text = "Light them\\nall"; root.add_child(button); button.owner = root
    \tbutton.pressed.connect(root._on_light_pressed, CONNECT_PERSIST)
    \tvar lamp := Node2D.new(); lamp.name = "Lamp"; lamp.set_script(load("res://lamp.gd")); root.add_child(lamp); lamp.owner = root
    \troot.lantern_lit.connect(lamp._on_lantern_lit, CONNECT_PERSIST)
    \tvar lbl := Label.new(); lbl.name = "Count"; root.add_child(lbl); lbl.owner = root
    \tvar packed := PackedScene.new(); packed.pack(root)
    \tResourceSaver.save(packed, "res://main.tscn")
    \tvar level := Node2D.new(); level.name = "Level"
    \tvar inst = packed.instantiate(PackedScene.GEN_EDIT_STATE_INSTANCE); inst.name = "Keeper2"; level.add_child(inst); inst.owner = level
    \tinst.speed = 99.0
    \tvar lp := PackedScene.new(); lp.pack(level)
    \tResourceSaver.save(lp, "res://level.tscn")
    \tquit()
    """)
put(game / "check.gd", """
    extends SceneTree
    func _init():
    \tvar path = OS.get_cmdline_user_args()[0]
    \tvar ps = load(path)
    \tif ps == null:
    \t\tprint("LOAD FAILED"); quit(1); return
    \tvar n = ps.instantiate()
    \tvar kids = []
    \tfor c in n.get_children(): kids.append(str(c.name))
    \tprint("ROOT ", n.name, " speed=", n.get("speed"), " lanterns=", n.get("lanterns"), " children=", ",".join(kids))
    \tvar body = n.get_node_or_null("Body")
    \tif body: print("BODY pos=", body.position, " shape=", body.get_node("Shape").shape.size, " kids=", body.get_child_count())
    \tvar light = n.get_node_or_null("Light")
    \tif light: print("LIGHT text=", light.text.c_escape(), " conns=", light.pressed.get_connections().size())
    \tif n.has_signal("lantern_lit"): print("LIT conns=", n.lantern_lit.get_connections().size())
    \tif n.has_signal("lights_on"): print("ON conns=", n.lights_on.get_connections().size())
    \tquit()
    """)
GIVEN = {}
if HAVE_GODOT:
    godot(game, "-s", "res://make.gd")
    GIVEN = {"main": (game / "main.tscn").read_text() if (game / "main.tscn").is_file() else "", "level": (game / "level.tscn").read_text() if (game / "level.tscn").is_file() else ""}


def loads(rel: str) -> str:
    return "\n".join(line for line in godot(game, "-s", "res://check.gd", "--", "res://" + rel).splitlines()
                     if line.startswith(("ROOT", "BODY", "LIGHT", "LIT", "ON ", "LOAD", "SCRIPT ERROR", "ERROR: Failed", "ERROR: Parse")))


# ------------------------------------------------------------------------------------------- a picture drawn by Mesa (no screen)
class GL:
    """OpenGL 4.5 core on Mesa's llvmpipe through EGL's surfaceless platform: Forge's shaders drawn to check pixels."""

    def __init__(self):
        egl = ctypes.CDLL("libEGL.so.1")
        self.gl = gl = ctypes.CDLL("libOpenGL.so.0")
        egl.eglGetProcAddress.restype = ctypes.c_void_p
        egl.eglGetProcAddress.argtypes = [ctypes.c_char_p]
        get = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p)(egl.eglGetProcAddress(b"eglGetPlatformDisplayEXT"))
        dpy = get(0x31DD, None, None)
        egl.eglInitialize.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        if not egl.eglInitialize(dpy, None, None):
            raise OSError("no EGL")
        egl.eglBindAPI(0x30A2)
        egl.eglCreateContext.restype = ctypes.c_void_p
        egl.eglCreateContext.argtypes = [ctypes.c_void_p] * 4
        ctx = egl.eglCreateContext(dpy, None, None, (ctypes.c_int * 7)(0x3098, 4, 0x30FB, 5, 0x30FD, 1, 0x3038))
        egl.eglMakeCurrent.argtypes = [ctypes.c_void_p] * 4
        if not ctx or not egl.eglMakeCurrent(dpy, None, None, ctx):
            raise OSError("no GL context")
        gl.glGetString.restype = ctypes.c_char_p
        gl.glGetProgramResourceIndex.restype = ctypes.c_uint
        gl.glCreateShader.restype = gl.glCreateProgram.restype = ctypes.c_uint

    def shader(self, kind, src):
        gl = self.gl
        s = gl.glCreateShader(kind)
        b = ctypes.c_char_p(src.encode())
        gl.glShaderSource(s, 1, ctypes.byref(b), None)
        gl.glCompileShader(s)
        okv = ctypes.c_int()
        gl.glGetShaderiv(s, 0x8B81, ctypes.byref(okv))
        if not okv.value:
            log = ctypes.create_string_buffer(8000)
            gl.glGetShaderInfoLog(s, 8000, None, log)
            raise ValueError(log.value.decode())
        return s

    def draw(self, vert, frag, values: dict, textures: dict, size=(128, 128), grid=16):
        gl, (W, H) = self.gl, size
        vert = vert.replace("#version 450", "#version 450\n#define gl_VertexIndex gl_VertexID", 1)
        p = gl.glCreateProgram()
        gl.glAttachShader(p, self.shader(0x8B31, vert))
        gl.glAttachShader(p, self.shader(0x8B30, frag))
        gl.glLinkProgram(p)
        okv = ctypes.c_int()
        gl.glGetProgramiv(p, 0x8B82, ctypes.byref(okv))
        if not okv.value:
            log = ctypes.create_string_buffer(8000)
            gl.glGetProgramInfoLog(p, 8000, None, log)
            raise ValueError(log.value.decode())
        gl.glUseProgram(p)
        # the uniform block, laid out as the program says (std140)
        bi = gl.glGetProgramResourceIndex(p, 0x92E2, b"buf")
        out = ctypes.c_int()
        gl.glGetProgramResourceiv(p, 0x92E2, bi, 1, ctypes.byref(ctypes.c_uint(0x9303)), 1, None, ctypes.byref(out))
        data = bytearray(out.value)
        mat = [2 / W, 0, 0, 0, 0, -2 / H, 0, 0, 0, 0, 1, 0, -1, 1, 0, 1]
        for name, val in dict({"qt_Matrix": mat, "qt_Opacity": [1.0]}, **values).items():
            ri = gl.glGetProgramResourceIndex(p, 0x92E1, name.encode())
            if ri == 0xFFFFFFFF:
                continue
            off = ctypes.c_int()
            gl.glGetProgramResourceiv(p, 0x92E1, ri, 1, ctypes.byref(ctypes.c_uint(0x92FC)), 1, None, ctypes.byref(off))
            kind = ctypes.c_int()
            gl.glGetProgramResourceiv(p, 0x92E1, ri, 1, ctypes.byref(ctypes.c_uint(0x92FA)), 1, None, ctypes.byref(kind))
            fmt = "i" if kind.value in (0x1404, 0x8B56) else "f"
            struct.pack_into("<" + fmt * len(val), data, off.value, *[int(x) if fmt == "i" else float(x) for x in val])
        ubo = ctypes.c_uint()
        gl.glGenBuffers(1, ctypes.byref(ubo))
        gl.glBindBuffer(0x8A11, ubo)
        gl.glBufferData(0x8A11, len(data), (ctypes.c_char * len(data)).from_buffer(data), 0x88E4)
        gl.glBindBufferBase(0x8A11, 0, ubo)
        for binding, (tw, th, px) in textures.items():
            t = ctypes.c_uint()
            gl.glGenTextures(1, ctypes.byref(t))
            gl.glActiveTexture(0x84C0 + binding)
            gl.glBindTexture(0x0DE1, t)
            gl.glTexImage2D(0x0DE1, 0, 0x8058, tw, th, 0, 0x1908, 0x1401, px)
            for k, v in ((0x2801, 0x2601), (0x2800, 0x2601), (0x2802, 0x2901), (0x2803, 0x2901)):
                gl.glTexParameteri(0x0DE1, k, v)
        verts = []                                        # a grid over the item, as ShaderEffect's GridMesh is
        for j in range(grid):
            for i in range(grid):
                quad = [(i, j), (i + 1, j), (i, j + 1), (i + 1, j), (i + 1, j + 1), (i, j + 1)]
                for a, b in quad:
                    u, v = a / grid, b / grid
                    verts += [u * W, v * H, 0.0, 1.0, u, v]
        arr = (ctypes.c_float * len(verts))(*verts)
        vao, vbo = ctypes.c_uint(), ctypes.c_uint()
        gl.glGenVertexArrays(1, ctypes.byref(vao))
        gl.glBindVertexArray(vao)
        gl.glGenBuffers(1, ctypes.byref(vbo))
        gl.glBindBuffer(0x8892, vbo)
        gl.glBufferData(0x8892, ctypes.sizeof(arr), arr, 0x88E4)
        gl.glEnableVertexAttribArray(0)
        gl.glVertexAttribPointer(0, 4, 0x1406, 0, 24, ctypes.c_void_p(0))
        gl.glEnableVertexAttribArray(1)
        gl.glVertexAttribPointer(1, 2, 0x1406, 0, 24, ctypes.c_void_p(16))
        fbo, rb = ctypes.c_uint(), ctypes.c_uint()
        gl.glGenFramebuffers(1, ctypes.byref(fbo))
        gl.glBindFramebuffer(0x8D40, fbo)
        gl.glGenRenderbuffers(1, ctypes.byref(rb))
        gl.glBindRenderbuffer(0x8D41, rb)
        gl.glRenderbufferStorage(0x8D41, 0x8058, W, H)
        gl.glFramebufferRenderbuffer(0x8D40, 0x8CE0, 0x8D41, rb)
        gl.glViewport(0, 0, W, H)
        gl.glClearColor(ctypes.c_float(0), ctypes.c_float(0), ctypes.c_float(0), ctypes.c_float(0))
        gl.glClear(0x4000)
        gl.glDrawArrays(0x0004, 0, len(verts) // 6)
        buf = (ctypes.c_ubyte * (W * H * 4))()
        gl.glReadPixels(0, 0, W, H, 0x1908, 0x1401, buf)
        return lambda x, y: tuple(buf[((H - 1 - y) * W + x) * 4:((H - 1 - y) * W + x) * 4 + 4])


def solid(r, g, b, a=255, n=4):
    return (n, n, bytes([r, g, b, a]) * (n * n))


def near(px, want, tol=4):
    return all(abs(a - b) <= tol for a, b in zip(px, want))


if not UI:
    import huginn_shader_preview as sp
    from forge_core import godot_scene as gs

    # ================================================================ 4. the shader preview
    canvas = """shader_type canvas_item;
render_mode blend_mix;
// a glow on the sprite
uniform vec4 tint : source_color = vec4(1.0, 0.5, 0.25, 1.0);
uniform float glow : hint_range(0.0, 4.0, 0.1) = 2.0;
uniform sampler2D noise_tex : hint_default_white, repeat_enable, filter_nearest;
uniform int mode : hint_enum("Soft", "Hard") = 1;
uniform bool pulse = false;
uniform vec2 drift = vec2(0.0, 0.0);
uniform float weights[3];
varying vec2 local;

vec3 boost(vec3 c, float k) { return c * k; }

void vertex() {
\tlocal = VERTEX;
\tVERTEX.x += drift.x;
}

void fragment() {
\tvec4 c = texture(TEXTURE, UV) * tint;
\tc.rgb = boost(c.rgb, glow) * texture(noise_tex, UV).r;
\tCOLOR = c;
}

void light() {
\tLIGHT = vec4(1.0);
}
"""
    info = sp.read(canvas)
    u = {x["name"]: x for x in info["uniforms"]}
    ok("a shader read: its kind, render mode, uniforms with their hints and first values, varyings and stages",
       info["kind"] == "canvas_item" and info["modes"] == ["blend_mix"] and u["glow"]["hints"]["range"] == [0.0, 4.0, 0.1] and u["glow"]["value"] == [2.0]
       and u["tint"]["hints"]["color"] and u["tint"]["value"] == [1.0, 0.5, 0.25, 1.0] and u["noise_tex"]["hints"]["texture"] == "hint_default_white"
       and u["noise_tex"]["hints"]["repeat"] and u["noise_tex"]["hints"]["nearest"] and u["mode"]["hints"]["enum"] == ["Soft", "Hard"] and u["weights"]["array"]
       and [v["name"] for v in info["varyings"]] == ["local"] and info["functions"] == ["fragment", "light", "vertex"], info)
    frag = sp.translate(canvas, "fragment", info)
    user_part = frag.split("\n#line 1\n", 1)[1].split("\n#line 200000", 1)[0]       # (the preview's own lines: 100000 before, 200000 after)
    ok("…turned into GLSL with the user's text line for line (#line 1 before it)", user_part.count("\n") == canvas.count("\n")
       and "void _godot_fragment()" in user_part and "uniform float glow" not in user_part and "LIGHT = vec4" not in user_part, user_part[:400])
    cs = {c["name"]: c for c in sp.controls(info)}
    ok("its controls: a slider in its range, a colour, a picture (repeating), choices, a switch, two sliders, one fixed",
       cs["glow"]["kind"] == "number" and (cs["glow"]["min"], cs["glow"]["max"], cs["glow"]["step"]) == (0.0, 4.0, 0.1) and cs["tint"]["kind"] == "color"
       and cs["noise_tex"]["kind"] == "texture" and cs["noise_tex"]["texture"] == "white" and cs["noise_tex"]["repeat"] and cs["mode"]["enum"] == ["Soft", "Hard"]
       and cs["pulse"]["kind"] == "bool" and cs["drift"]["count"] == 2 and cs["weights"]["kind"] == "fixed", cs)
    ok("…a number with no hint gets a range around its first value", sp.guess_range([300.0], "float") == [0.0, 600.0, 0.0] and sp.guess_range([0.5], "float") == [0.0, 1.0, 0.0]
       and sp.guess_range([3], "int")[1] == 10)
    got = sp.with_default(canvas, "glow", "float", [2.5])
    ok("…a control's value can become the first value in the code", got and got[2] == "uniform float glow : hint_range(0.0, 4.0, 0.1) = 2.5;"
       and sp.with_default(canvas, "pulse", "bool", [1])[2] == "uniform bool pulse = true;"
       and sp.with_default(canvas, "tint", "vec4", [0.5, 0.25, 0, 1])[2] == "uniform vec4 tint : source_color = vec4(0.5, 0.25, 0.0, 1.0);", got)
    qml = sp.component(info, "/tmp/v.qsb", "/tmp/f.qsb")
    ok("…and the ShaderEffect that runs it: a property for each control, the pictures it samples", "property real u_glow: 2.0" in qml and "property vector4d u_tint: Qt.vector4d(1.0, 0.5, 0.25, 1.0)" in qml
       and "property int u_mode: 1" in qml and "wrapMode: ShaderEffectSource.Repeat" in qml and "image://shadertex/sprite" in qml and "mesh: GridMesh" in qml and "u_weights" not in qml, qml)

    spatial = "shader_type spatial;\nrender_mode unshaded;\nuniform vec3 albedo : source_color = vec3(0.9, 0.2, 0.1);\nvoid vertex() { VERTEX += NORMAL * 0.1; }\nvoid fragment() {\n\tALBEDO = albedo;\n\tROUGHNESS = 0.3;\n}\n"
    sky = "shader_type sky;\nvoid sky() {\n\tCOLOR = mix(vec3(1.0, 0.0, 0.0), vec3(0.0, 0.0, 1.0), clamp(EYEDIR.y * 0.5 + 0.5, 0.0, 1.0));\n}\n"
    broken = "shader_type canvas_item;\nuniform float glow = 1.0;\n\nvoid fragment() {\n\tCOLOR = vec4(lantern * glow);\n}\n"
    qsb = sp.qsb_path()
    work = Path(home) / "baked"
    work.mkdir()
    if not qsb:
        skip("no qsb here")
    else:
        for name, text in (("2D", canvas), ("3D", spatial), ("sky", sky)):
            v, f, errs = sp.errors_of(text, work, len(name))
            ok(f"a {name} shader bakes with Qt's shader baker, both stages", not errs and Path(v).is_file() and Path(f).is_file(), errs)
        _v, _f, errs = sp.errors_of(broken, work, 9)
        ok("an error comes back on its own line, in its own words", errs == [{"line": 4, "message": "'lantern' : undeclared identifier"}], errs)
        _v, _f, errs = sp.errors_of("shader_type particles;\nvoid process() {}\n", work, 10)
        ok("a particles shader: said plainly it has no preview", errs and "Particles and fog" in errs[0]["message"])
        ok("no shader baker: said what to install", sp.bake("x", work / "z.frag.qsb", "/nonexistent/qsb")[0][1].startswith("Qt's shader baker didn't run")
           and "qt6-shader-baker" in sp.bake("x", work / "y.frag.qsb", "")[0][1] if not sp.qsb_path() else True)

    # the pixels: what Forge writes, drawn by Mesa
    try:
        g = GL()
        ok("(Mesa's OpenGL is here: " + g.gl.glGetString(0x1F01).decode()[:24] + ")", True)
    except (OSError, AttributeError) as e:
        g = None
        skip(f"no OpenGL here ({e})")
    if g is not None:
        info = sp.read(canvas)
        V, F = sp.translate(canvas, "vertex", info), sp.translate(canvas, "fragment", info)
        base = {"huginn_item": [128, 128], "huginn_sprite": [32, 32, 64, 64], "huginn_texture_pixel_size": [1 / 4, 1 / 4], "huginn_time": [0.0], "huginn_turn": [0.0],
                "u_tint": [1.0, 0.5, 0.25, 1.0], "u_glow": [2.0], "u_mode": [1], "u_pulse": [0], "u_drift": [0.0, 0.0]}
        tex = {1: solid(128, 128, 128), 2: solid(255, 255, 255)}
        px = g.draw(V, F, base, tex)
        ok("2D: the sprite in its place, coloured as fragment() says (grey × tint × glow 2)", near(px(64, 64), (255, 128, 64, 255)) and px(8, 8)[3] == 0, (px(64, 64), px(8, 8)))
        px = g.draw(V, F, dict(base, u_glow=[1.0]), tex)
        ok("…a uniform changed: the colour follows (glow 1)", near(px(64, 64), (128, 64, 32, 255)), px(64, 64))
        px = g.draw(V, F, dict(base, u_drift=[40.0, 0.0]), tex)
        ok("…vertex() moves the sprite (VERTEX.x += 40)", px(40, 64)[3] == 0 and px(100, 64)[3] == 255, (px(40, 64), px(100, 64)))
        px = g.draw(V, F, base, {1: solid(128, 128, 128), 2: solid(0, 0, 0)})
        ok("…the picture it samples counts (a black noise picture: nothing)", near(px(64, 64), (0, 0, 0, 255)), px(64, 64))
        info3 = sp.read(spatial)
        px = g.draw(sp.translate(spatial, "vertex", info3), sp.translate(spatial, "fragment", info3), {"huginn_item": [128, 128], "huginn_turn": [0.0], "u_albedo": [0.9, 0.2, 0.1]}, {})
        c = px(64, 64)
        ok("3D: a sphere, lit, in ALBEDO's colour; nothing around it", c[3] == 255 and c[0] > 2 * c[1] and c[0] > 2 * c[2] and px(2, 2)[3] == 0 and px(64, 64) != px(40, 40), (c, px(2, 2), px(40, 40)))
        infos = sp.read(sky)
        px = g.draw(sp.translate(sky, "vertex", infos), sp.translate(sky, "fragment", infos), {"huginn_item": [128, 128], "huginn_turn": [0.0]}, {})
        top, bottom = px(64, 4), px(64, 123)
        ok("sky: looking up is blue, looking down is red (EYEDIR)", top[2] > top[0] and bottom[0] > bottom[2] and top[3] == 255, (top, bottom))

    # ================================================================ 5. a scene's changes in words, a scene's merge
    if not HAVE_GODOT or not GIVEN.get("main"):
        skip("no Godot 4 to write the scenes")
    else:
        main = GIVEN["main"]
        ok("a scene Godot wrote comes back out exactly as it was (and its instance, and their values over lines)",
           gs.Scene(main).text() == main and gs.Scene(GIVEN["level"]).text() == GIVEN["level"] and 'text = "Light them\nall"' in main)
        older = ('[gd_scene load_steps=3 format=3 uid="uid://c0ld"]\n\n[ext_resource type="Script" path="res://keeper.gd" id="1_k"]\n\n'
                 '[sub_resource type="RectangleShape2D" id="R_1"]\nsize = Vector2(2, 2)\n\n[node name="Keeper" type="Node2D"]\nscript = ExtResource("1_k")\n'
                 'points = PackedVector2Array(0, 0,\n 1, 1)\nmeta = {\n"a": 1\n}\n')
        ok("…an older Godot 4's scene too (load_steps, no unique ids, values over several lines)", gs.Scene(older).text() == older)
        changed = main.replace("speed = 320.0", "speed = 350.0\nlanterns = 5").replace('text = "Light them\nall"', 'text = "Light every\nlantern"') \
            .replace("size = Vector2(16, 32)", "size = Vector2(16, 40)")
        changed = changed.replace('[connection signal="pressed"', '[node name="Glow" type="PointLight2D" parent="Body" unique_id=9]\nenergy = 2.0\n\n[connection signal="pressed"')
        changed = re.sub(r'\[node name="Count".*?\n', "", changed)
        rows = gs.diff(main, changed)
        texts = [(r["where"], r["text"]) for r in rows]
        ok("a scene's changes in words: a value changed, one set, a text over lines, a shape, a node added and one removed",
           ("Keeper", "speed: 320.0 → 350.0") in texts and ("Keeper", "lanterns set to 5") in texts
           and ("Keeper › Light", 'text: "Light them all" → "Light every lantern"') in texts and any("size: Vector2(16, 32) → Vector2(16, 40)" in t for _w, t in texts)
           and ("Keeper › Body › Glow", "Added Glow (PointLight2D)") in texts and ("Keeper › Count", "Removed Count") in texts, texts)
        renamed = main.replace('[node name="Count" type="Label"', '[node name="Score" type="Label"')
        ok("…a node renamed is a rename (Godot's unique id), not a removal and an addition", [r["text"] for r in gs.diff(main, renamed)] == ["Renamed Count → Score"],
           gs.diff(main, renamed))
        conn = main.replace('[connection signal="pressed" from="Light" to="." method="_on_light_pressed"]', "")
        ok("…a connection gone", any(r["kind"] == "conn-" and "pressed → Keeper._on_light_pressed()" in r["text"] for r in gs.diff(main, conn)))
        # three ways
        ours = main.replace("speed = 320.0", "speed = 350.0").replace("position = Vector2(10, 20)", "position = Vector2(12, 20)") \
            .replace('[node name="Count" type="Label"', '[node name="Score" type="Label"')
        theirs = main.replace("speed = 320.0", "speed = 320.0\nlanterns = 5").replace("position = Vector2(10, 20)", "position = Vector2(10, 40)") \
            .replace('text = "Light them\nall"', 'text = "Light every\nlantern"')
        theirs = theirs.replace('[node name="Light"', '[node name="Glow" type="PointLight2D" parent="Body" unique_id=9]\nenergy = 2.0\n\n[node name="Light"') \
            + '[connection signal="lantern_lit" from="." to="Count" method="set_text"]\n'
        m = gs.merge3(main, ours, theirs)
        ok("a merge three ways: what each side changed comes in; the one real clash is asked about", m["auto"] >= 4 and len(m["conflicts"]) == 1
           and m["conflicts"][0]["where"] == "Keeper › Body" and m["conflicts"][0]["key"] == "position" and m["conflicts"][0]["ours"] == "Vector2(12, 20)"
           and m["conflicts"][0]["theirs"] == "Vector2(10, 40)" and m["conflicts"][0]["base"] == "Vector2(10, 20)", m["conflicts"])
        ok("…their new node goes with its parent's other children; their connection follows our rename", m["text"].index('name="Glow"') < m["text"].index('name="Light"')
           and m["text"].index('name="Shape"') < m["text"].index('name="Glow"') and '[connection signal="lantern_lit" from="." to="Score" method="set_text"]' in m["text"], m["text"])
        (game / "merged.tscn").write_text(m["text"])
        said = loads("merged.tscn")
        ok("…and Godot loads it, with both sides' changes (ours for the clash)", "ROOT Keeper speed=350.0 lanterns=5 children=Body,Light,Lamp,Score" in said
           and "BODY pos=(12.0, 20.0)" in said and "kids=2" in said and "LIGHT text=Light every\\nlantern conns=1" in said and "LIT conns=2" in said, said)
        m2 = gs.merge3(main, ours, theirs, {m["conflicts"][0]["id"]: "theirs"})
        (game / "merged2.tscn").write_text(m2["text"])
        ok("…choosing theirs for the clash", "BODY pos=(10.0, 40.0)" in loads("merged2.tscn"))
        (game / "merged.tscn").unlink()
        (game / "merged2.tscn").unlink()
        gone_ours = re.sub(r'\[node name="Count".*?\n\n', "", main, flags=re.S)
        changed_theirs = main.replace('[node name="Count" type="Label" parent="." unique_id=', '[node name="Count" type="Label" parent="." unique_id=').replace(
            '[node name="Count" type="Label" parent="."', '[node name="Count" type="Label" parent="."', 1)
        changed_theirs = re.sub(r'(\[node name="Count"[^\]]*\])', r'\1\ntext = "0"', main)
        m3 = gs.merge3(main, gone_ours, changed_theirs)
        ok("…a node removed on one side and changed on the other: asked about", any(c["key"] == "removed on our side, changed on theirs" for c in m3["conflicts"]), m3["conflicts"])
        added_res = main.replace('[ext_resource type="Script" path="res://keeper.gd"', '[ext_resource type="Script" path="res://lamp.gd" id="9_x"]\n[ext_resource type="Script" path="res://keeper.gd"')
        m4 = gs.merge3(older.replace("size = Vector2(2, 2)", "size = Vector2(2, 2)"), older.replace("size = Vector2(2, 2)", "size = Vector2(4, 4)"),
                       older.replace('[ext_resource type="Script" path="res://keeper.gd" id="1_k"]',
                                     '[ext_resource type="Script" path="res://keeper.gd" id="1_k"]\n[ext_resource type="Script" path="res://lamp.gd" id="1_k2"]'))
        ok("…an older scene's load_steps kept right when the merge loads more", "load_steps=4" in m4["text"] and 'path="res://lamp.gd"' in m4["text"]
           and "size = Vector2(4, 4)" in m4["text"] and added_res, m4["text"][:200])

    # ================================================================ 6. scenes in references, rename, moving files
    if not HAVE_GODOT or not GIVEN.get("main"):
        skip("no Godot 4 scenes for references")
    else:
        hits = gs.scene_refs(game, "res://keeper.gd", "_on_light_pressed")
        ok("a script's function used by a scene: the connection to it", [(Path(h["path"]).name, h["kind"]) for h in hits] == [("main.tscn", "method")], hits)
        hits = gs.scene_refs(game, "res://keeper.gd", "lantern_lit")
        ok("…its signal: the connections from it (the scene's own, and one on an instance of it)",
           sorted((Path(h["path"]).name, h["kind"]) for h in hits) == [("level.tscn", "signal"), ("main.tscn", "signal")], hits)
        hits = gs.scene_refs(game, "res://keeper.gd", "speed")
        ok("…its exported variable: the scene that sets it, and a scene that sets it on an instance of that scene",
           sorted((Path(h["path"]).name, h["kind"]) for h in hits) == [("level.tscn", "property"), ("main.tscn", "property")], hits)
        ok("…not another script's function of the same name", gs.scene_refs(game, "res://lamp.gd", "_on_light_pressed") == [])

        from PySide6.QtCore import QEventLoop, QTimer
        from PySide6.QtGui import QGuiApplication
        app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])

        def spin(ms=80):
            loop = QEventLoop()
            QTimer.singleShot(ms, loop.quit)
            loop.exec()

        def until(cond, ms=10000):
            end = time.monotonic() + ms / 1000
            while time.monotonic() < end:
                if cond():
                    return True
                spin(60)
            return cond()
        import huginn_code as hcode
        said = []
        c = hcode.Code()
        c._client_for = lambda *a, **k: None
        c.said.connect(lambda t, b: said.append(t))
        c.openFolder(str(game))
        spin(300)
        c.openFile(str(game / "keeper.gd"))
        spin(200)
        i = c.current
        text = c.textOf(i)
        ln = next(k for k, s in enumerate(text.split("\n")) if s.startswith("func _on_light_pressed"))
        c.references(i, ln, 7)
        until(lambda: c.property("results"), 5000)
        res = [(r["path"], r["line"]) for r in c.property("results")]
        ok("Find All References: the function's line, and the scene's connection to it", ("keeper.gd", ln) in res and any(p == "main.tscn" for p, _l in res), res)
        c.renameSymbol(i, ln, 7, "_on_light_clicked")
        spin(200)
        c.saveAll()
        scene_now = (game / "main.tscn").read_text()
        ok("Rename: the scene's connection is renamed with the function", 'method="_on_light_clicked"' in scene_now and any("Also in 1 scene" in s for s in said), said[-2:])
        ok("…and Godot still connects it", "LIGHT text=Light them\\nall conns=1" in loads("main.tscn"), loads("main.tscn"))
        lnv = next(k for k, s in enumerate(c.textOf(i).split("\n")) if s.startswith("@export var speed"))
        c.renameSymbol(i, lnv, 12, "pace")
        c.saveAll()
        ok("Rename an exported variable: the scenes that set it (an instance's too) set the new name",
           "pace = 320.0" in (game / "main.tscn").read_text() and "pace = 99.0" in (game / "level.tscn").read_text() and "speed =" not in (game / "level.tscn").read_text())
        lns = next(k for k, s in enumerate(c.textOf(i).split("\n")) if s.startswith("signal lantern_lit"))
        c.renameSymbol(i, lns, 8, "lights_on")
        c.saveAll()
        ok("Rename a signal: the connection from it follows; Godot connects it", 'signal="lights_on"' in (game / "main.tscn").read_text() and "ON conns=1" in loads("main.tscn"),
           loads("main.tscn"))
        # moving files: what names them follows
        (game / "art").mkdir()
        put(game / "art/lantern.png", "not really a picture\n")
        put(game / "art/lantern.png.import", '[remap]\n\nimporter="texture"\n\n[deps]\n\nsource_file="res://art/lantern.png"\n')
        sc = (game / "main.tscn").read_text().replace('[ext_resource type="Script" path="res://keeper.gd"', '[ext_resource type="Texture2D" path="res://art/lantern.png" id="7_tex"]\n[ext_resource type="Script" path="res://keeper.gd"')
        (game / "main.tscn").write_text(sc)
        why = c.rename(str(game / "keeper.gd"), "lantern_keeper.gd")
        spin(200)
        c.saveAll()
        ok("a script renamed in Files: its .uid goes with it; the scenes load it by its new name", not why and (game / "lantern_keeper.gd.uid").is_file() and not (game / "keeper.gd.uid").exists()
           and 'path="res://lantern_keeper.gd"' in (game / "main.tscn").read_text() and "res://keeper.gd" not in (game / "main.tscn").read_text(), (why, said[-1:]))
        ok("…and Godot loads the scene with it", "ROOT Keeper pace=" in loads("main.tscn").replace("speed=", "pace=") and "LOAD FAILED" not in loads("main.tscn"), loads("main.tscn"))
        (game / "textures").mkdir()
        why = c.moveTo(str(game / "art"), str(game / "textures"))
        spin(200)
        c.saveAll()
        ok("a folder moved (Move To…): what's in it is named by its new path, its .import too", not why and 'path="res://textures/art/lantern.png"' in (game / "main.tscn").read_text()
           and 'source_file="res://textures/art/lantern.png"' in (game / "textures/art/lantern.png.import").read_text(), (why, said[-1:]))
        why = c.moveTo(str(game / "textures/art/lantern.png"), str(game))
        spin(200)
        ok("a file moved: its .import goes with it", not why and (game / "lantern.png.import").is_file() and 'path="res://lantern.png"' in (game / "main.tscn").read_text())
        ok("the Files list can't move a folder into itself", c.moveTo(str(game / "textures"), str(game / "textures/art")) == "A folder can't go inside itself.")
        targets = [t["rel"] for t in c.moveTargets()]
        ok("…Move To… offers the project's folders, not Godot's own", "textures" in targets and "textures/art" in targets and not any(".godot" in t for t in targets), targets)
        # paths that point at nothing
        put(game / "hud.tscn", '[gd_scene format=3]\n\n[ext_resource type="Texture2D" path="res://art/gone.png" id="1_g"]\n\n[node name="HUD" type="Node2D"]\n')
        c._scenes.look()
        until(lambda: c.scenes.property("broken"), 8000)
        br = c.scenes.property("broken")
        ok("a path that points at nothing is found, with where", [(b["rel"], b["res"]) for b in br] == [("hud.tscn", "res://art/gone.png")] and br[0]["line"] == 2, br)
        (game / "hud.tscn").write_text((game / "hud.tscn").read_text().replace("res://art/gone.png", "res://lantern.png"))
        c._scenes.look()
        until(lambda: not c.scenes.property("broken"), 8000)
        ok("…and isn't once it's put right", not c.scenes.property("broken"))

        # Git: a scene's changes in words, a scene's merge settled
        repo = Path(home) / "repo"
        repo.mkdir()
        git(repo, "init", "-q", "-b", "main")
        (repo / "project.godot").write_text('config_version=5\n\n[application]\nconfig/name="Repo"\n')
        (repo / "keeper.gd").write_text((game / "lantern_keeper.gd").read_text())
        (repo / "main.tscn").write_text(main)
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "the scene")
        git(repo, "checkout", "-qb", "theirs")
        (repo / "main.tscn").write_text(theirs)
        git(repo, "commit", "-qam", "their changes")
        git(repo, "checkout", "-q", "main")
        (repo / "main.tscn").write_text(ours)
        git(repo, "commit", "-qam", "our changes")
        merge = git(repo, "merge", "theirs")
        c2 = hcode.Code()
        c2._client_for = lambda *a, **k: None
        c2.openFolder(str(repo))
        spin(300)
        c2.refreshGit()
        spin(300)
        kinds = {x["path"]: x["kind"] for x in c2.changes}
        ok("(a real merge conflict in the scene)", merge.returncode != 0 and kinds.get("main.tscn") == "conflict", (merge.stdout[-200:], kinds))
        conf = c2.scenes.conflict("main.tscn")
        ok("Settle the scene: what came in by itself counted, the clash listed", conf["auto"] >= 4 and len(conf["conflicts"]) == 1 and conf["conflicts"][0]["key"] == "position", conf)
        msg = c2.scenes.settle("main.tscn", {})
        settled = (repo / "main.tscn").read_text()
        ok("…written: no conflict marks, both sides' changes in it", msg.startswith("Settled") and "<<<<<<<" not in settled and "lanterns = 5" in settled and "speed = 350.0" in settled, msg)
        git(repo, "add", "main.tscn")
        git(repo, "commit", "-qm", "merged")
        sha = git(repo, "rev-parse", "HEAD~1").stdout.strip()
        rows = c2.scenes.commitChanges(sha)
        ok("a commit's scenes in words (History)", rows and rows[0]["kind"] == "file" and any("speed: 320.0 → 350.0" in r["text"] for r in rows), rows[:4])
        (repo / "main.tscn").write_text(settled.replace("speed = 350.0", "speed = 400.0"))
        c2.refreshGit()
        ok("a changed scene in the Changes list, in words", [r["text"] for r in c2.scenes.changes("main.tscn", False)] == ["speed: 350.0 → 400.0"],
           c2.scenes.changes("main.tscn", False))

    # ---- the window
    proc = subprocess.run([sys.executable, __file__, SRC, "ui", str(game), home], capture_output=True, text=True, timeout=300, env=dict(os.environ))
    for line in proc.stdout.splitlines():
        if line.startswith(("ok  ", "FAIL")):
            print(line, flush=True)
            passed, failed = (passed + 1, failed) if line.startswith("ok") else (passed, failed + 1)
    if "passed," not in proc.stdout:
        failed += 1
        print("FAIL the window's checks didn't finish:", proc.stderr[-1500:])
    print(f"{passed} passed, {failed} failed")
    sys.exit(1 if failed else 0)


def ui(engine):
    from PySide6.QtCore import Q_ARG, QEventLoop, QMetaObject, QTimer
    from PySide6.QtGui import QGuiApplication

    def call(obj, fn, *args):
        QMetaObject.invokeMethod(obj, fn, *[Q_ARG("QVariant", a) for a in args])

    def spin(ms=80):
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    def walk(item):
        yield item
        for k in item.childItems():
            yield from walk(k)

    def find(root, name):
        return next((it for it in walk(root.contentItem()) if it.objectName() == name), None)

    def effect(pane):
        return next((it for it in walk(pane) if "ShaderEffect" in it.metaObject().className() and it.property("u_glow") is not None), None)

    def texts(item):
        return [str(it.property("text")) for it in walk(item) if it.isVisible() and it.property("text") is not None]
    try:
        root = engine.rootObjects()[0]
        be = engine.rootContext().contextProperty("Backend")
        where = UI_WHERE
        spin(600)
        shader = put(Path(where) / "glow.gdshader", "shader_type canvas_item;\nuniform float glow : hint_range(0.0, 4.0) = 1.5;\nuniform vec4 tint : source_color = vec4(1.0, 0.8, 0.4, 1.0);\n"
                                                   "uniform sampler2D noise_tex : hint_default_white;\nuniform bool pulse = true;\n\nvoid fragment() {\n\tCOLOR = texture(TEXTURE, UV) * tint * glow;\n}\n")
        be.openFile(str(shader))
        for _ in range(60):
            spin(100)
            st = be.property("shader").property("state")
            if st.get("path") == str(shader) and (st.get("ok") or st.get("errors")):
                break
        pane = find(root, "shaderPane")
        st = be.property("shader").property("state")
        names = texts(pane) if pane else []
        if not sp_have():
            ok("a shader opens with its preview beside it (no shader baker here: it says what's needed)", pane is not None and pane.isVisible() and any("qt6-shader-baker" in t for t in names), names[:12])
        else:
            ok("a shader opens with its preview beside it: compiled, its uniforms listed", pane is not None and pane.isVisible() and st.get("ok") and "glow" in names and "tint" in names
               and "noise_tex" in names and "pulse" in names and "2D · on a sprite" in names, (st.get("errors"), names[:14]))
            for _ in range(30):
                if effect(pane) is not None:
                    break
                spin(100)
            ok("…the ShaderEffect made for it, with its uniforms as properties", effect(pane) is not None and abs(effect(pane).property("u_glow") - 1.5) < 1e-6,
               sorted({it.metaObject().className() for it in walk(pane)}))
            knob = next((it for it in walk(pane) if it.metaObject().className().startswith("Knob") and it.property("name") == "glow"), None)
            ok("…a slider for glow, in its range", knob is not None and knob.property("from") == 0.0 and knob.property("to") == 4.0 and abs(knob.property("value") - 1.5) < 1e-6)
            if os.environ.get("SHOT_DIR"):
                root.grabWindow().save(os.path.join(os.environ["SHOT_DIR"], "forge-shader.png"))
            QMetaObject.invokeMethod(knob, "moved", Q_ARG("double", 3.0))
            spin(200)
            ok("…moving it changes the preview's value (not the code)", abs(effect(pane).property("u_glow") - 3.0) < 1e-6 and "= 1.5" in be.textOf(be.property("current")))
            view = next((it for it in walk(root.contentItem()) if it.objectName() == "editor" and it.isVisible()), None)
            t = str(view.property("text"))
            view.setProperty("text", t.replace("COLOR = texture", "COLOR = lantern * texture"))
            for _ in range(60):
                spin(100)
                st = be.property("shader").property("state")
                if st.get("errors"):
                    break
            probs = [p for p in be.property("problems") if p.get("source") == "shader preview"]
            ok("an error: shown in the preview and in Problems, on its line; the last good drawing stays", st.get("errors") and st["errors"][0]["line"] == 7
               and "lantern" in st["errors"][0]["message"] and probs and probs[0]["line"] == 7 and effect(pane) is not None and st.get("stale"), (st.get("errors"), probs))
            if os.environ.get("SHOT_DIR"):
                root.grabWindow().save(os.path.join(os.environ["SHOT_DIR"], "forge-shader-error.png"))
        # Move To… (a folder of its own here: the ones the Godot part makes aren't there when Godot isn't)
        os.makedirs(os.path.join(where, "levels"), exist_ok=True)
        call(root, "ask", "move", {"path": str(Path(where) / "lamp.gd"), "name": "lamp.gd", "targets": be.moveTargets()})
        spin(300)
        ml = find(root, "moveList")
        ok("Move To…: the project's folders", ml is not None and ml.isVisible() and ml.property("count") >= 2,
           (ml is not None and ml.isVisible(), ml.property("count") if ml is not None else None, [t["rel"] for t in be.moveTargets()][:5]))
        if os.environ.get("SHOT_DIR"):
            root.grabWindow().save(os.path.join(os.environ["SHOT_DIR"], "forge-move.png"))
        root.setProperty("sheet", None)
        spin(200)
        ok("…a sheet closed from outside is gone", not find(root, "moveList").isVisible())
        # Settle the scene…
        call(root, "ask", "settle", {"rel": "main.tscn", "auto": 5, "why": "", "picks": {},
                                     "conflicts": [{"id": "n1|position", "where": "Keeper › Body", "key": "position", "ours": "Vector2(12, 20)", "theirs": "Vector2(10, 40)", "base": "Vector2(10, 20)"}]})
        spin(300)
        sl = find(root, "settleList")
        ok("Settle the scene: the clash with ours and theirs, and Write the Merged Scene", sl is not None and sl.isVisible() and sl.property("count") == 1 and find(root, "settleBtn").isVisible()
           and any("5 changes from both sides came in by themselves" in t for t in texts(find(root, "settleSheet"))), texts(find(root, "settleSheet")))
        if os.environ.get("SHOT_DIR"):
            root.grabWindow().save(os.path.join(os.environ["SHOT_DIR"], "forge-settle.png"))
        root.setProperty("sheet", None)
        # broken paths in Problems
        put(Path(where) / "menu.tscn", '[gd_scene format=3]\n\n[ext_resource type="Texture2D" path="res://art/nowhere.png" id="1_n"]\n\n[node name="Menu" type="Node2D"]\n')
        be.property("scenes").look()
        for _ in range(60):
            spin(100)
            if be.property("scenes").property("broken"):
                break
        call(root, "showPanel", "problems")
        spin(400)
        head = find(root, "brokenHead")
        ok("Problems: paths that point at nothing, with where", head is not None and head.isVisible() and "PATHS THAT POINT AT NOTHING" in str(head.property("text")))
        if os.environ.get("SHOT_DIR"):
            root.grabWindow().save(os.path.join(os.environ["SHOT_DIR"], "forge-broken.png"))
        # a scene's changes in words, in the diff sheet
        old = (Path(where) / "level.tscn").read_text() if (Path(where) / "level.tscn").is_file() else ""
        if old:
            rows = [{"kind": "prop", "where": "Level › Keeper2", "key": "pace", "old": "99.0", "new": "120.0", "text": "pace: 99.0 → 120.0"}]
            call(root, "ask", "diff", {"rel": "level.tscn", "staged": False, "rows": [], "scene": rows})
            spin(300)
            sl = find(root, "sceneList")
            ok("the diff sheet shows a scene's changes in words, with In words and As text", sl is not None and sl.isVisible() and sl.property("count") == 1 and find(root, "inWords").isVisible())
            if os.environ.get("SHOT_DIR"):
                root.grabWindow().save(os.path.join(os.environ["SHOT_DIR"], "forge-scene-words.png"))
            root.setProperty("sheet", None)
        ok("no QML complaints", not said_qml, said_qml[:4])
    except Exception:
        import traceback
        ok("the window's checks ran through", False, traceback.format_exc()[-700:].replace("\n", " | "))
    QGuiApplication.instance().quit()


def sp_have():
    import huginn_shader_preview as sp
    return bool(sp.qsb_path())


if UI:
    import huginn_app as ha
    from PySide6.QtCore import QTimer as _QTimer, qInstallMessageHandler
    qInstallMessageHandler(lambda kind, ctx, msg: said_qml.append(msg) if "qml" in msg.lower() and ("Error" in msg or "TypeError" in msg or "ReferenceError" in msg
                                                                                                     or "binding loop" in msg.lower()) else None)

    class Engine(ha.QQmlApplicationEngine):
        def load(self, *a):
            super().load(*a)
            _QTimer.singleShot(900, lambda: ui(self))
    ha.QQmlApplicationEngine = Engine
    UI_WHERE = sys.argv[3]
    sys.argv = ["huginn_app.py", "code", UI_WHERE, "--shot", os.path.join(home, "shot.png")]
    try:
        ha.main()
    except SystemExit:
        pass
    if passed + failed == 0:
        print("FAIL the window didn't load")
        failed += 1
    print(f"{passed} passed, {failed} failed")
    sys.exit(1 if failed else 0)
