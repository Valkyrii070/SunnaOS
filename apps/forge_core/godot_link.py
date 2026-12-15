"""Forge's line to a Godot 4 game it started: the game is run with --remote-debug pointing here, and Forge speaks to
it as Godot's own editor does (core/debugger/remote_debugger*.cpp, servers/debugger/servers_debugger.cpp and
scene/debugger/scene_debugger.cpp in Godot's source).

On the wire: each message is a 32-bit little-endian length, then a Variant (core/io/marshalls.cpp's encoding) that
is an Array [message name, thread id, data Array].

What Forge does with it:
  - the script profiler ("profiler:servers"): each frame's time and the script functions that took the most, so a
    stutter can be traced to the function that ran long (Performance panel);
  - errors and warnings the game raises, with their call stacks (Problems);
  - "reload_scripts" and "scene:reload_cached_files": a script, shader or resource saved here reaches the game that
    is running, without a restart;
  - the scene tree and "scene:set_object_property": a member variable changed here is changed on every live object
    of that script.
The game's own breakpoints and error breaks are switched off ("set_skip_breakpoints", "set_ignore_error_breaks"):
Forge's debugger is the Debug panel (through Godot's editor); here the game always carries on."""
from __future__ import annotations

import struct
import time
from collections import deque

# ------------------------------------------------------------------------------------------- Variant encoding
NIL, BOOL, INT, FLOAT, STRING = 0, 1, 2, 3, 4
VECTOR2, VECTOR2I, RECT2, RECT2I, VECTOR3, VECTOR3I, TRANSFORM2D, VECTOR4, VECTOR4I, PLANE, QUATERNION, AABB, BASIS, TRANSFORM3D, PROJECTION = range(5, 20)
COLOR, STRING_NAME, NODE_PATH, RID, OBJECT, CALLABLE, SIGNAL, DICTIONARY, ARRAY = range(20, 29)
PACKED_BYTE, PACKED_INT32, PACKED_INT64, PACKED_FLOAT32, PACKED_FLOAT64, PACKED_STRING, PACKED_VECTOR2, PACKED_VECTOR3, PACKED_COLOR, PACKED_VECTOR4 = range(29, 39)
FLAG_64 = 1 << 16
OBJECT_AS_ID = 1 << 16
# how many reals (or ints) each maths type holds
REALS = {VECTOR2: 2, RECT2: 4, VECTOR3: 3, TRANSFORM2D: 6, VECTOR4: 4, PLANE: 4, QUATERNION: 4, AABB: 6, BASIS: 9, TRANSFORM3D: 12, PROJECTION: 16}
INTS = {VECTOR2I: 2, RECT2I: 4, VECTOR3I: 3, VECTOR4I: 4}
MAX_DEPTH = 64


class Packed(list):
    """A list sent as a PackedStringArray (what reload_cached_files expects)."""


class ObjectId(int):
    """An object the game named by its id (EncodedObjectAsID)."""


class LinkError(ValueError):
    pass


def _pad(n: int) -> int:
    return (4 - n % 4) % 4


def _enc_str(s: str) -> bytes:
    b = s.encode("utf-8")
    return struct.pack("<I", len(b)) + b + b"\0" * _pad(len(b))


def encode(v) -> bytes:
    if v is None:
        return struct.pack("<I", NIL)
    if isinstance(v, bool):
        return struct.pack("<II", BOOL, int(v))
    if isinstance(v, int):
        if -(1 << 31) <= v < (1 << 31):
            return struct.pack("<Ii", INT, v)
        return struct.pack("<Iq", INT | FLAG_64, v)
    if isinstance(v, float):
        return struct.pack("<Id", FLOAT | FLAG_64, v)
    if isinstance(v, str):
        return struct.pack("<I", STRING) + _enc_str(v)
    if isinstance(v, Packed):
        return struct.pack("<II", PACKED_STRING, len(v)) + b"".join(_enc_str(str(x)) for x in v)
    if isinstance(v, (list, tuple)):
        return struct.pack("<II", ARRAY, len(v)) + b"".join(encode(x) for x in v)
    if isinstance(v, dict):
        return struct.pack("<II", DICTIONARY, len(v)) + b"".join(encode(k) + encode(x) for k, x in v.items())
    if isinstance(v, (bytes, bytearray)):
        return struct.pack("<II", PACKED_BYTE, len(v)) + bytes(v) + b"\0" * _pad(len(v))
    raise LinkError(f"can't send a {type(v).__name__} to Godot")


class _Reader:
    def __init__(self, buf: bytes):
        self.b, self.at = buf, 0

    def take(self, n: int) -> bytes:
        if n < 0 or self.at + n > len(self.b):
            raise LinkError("message cut short")
        out = self.b[self.at:self.at + n]
        self.at += n
        return out

    def u32(self) -> int:
        return struct.unpack("<I", self.take(4))[0]

    def string(self) -> str:
        n = self.u32()
        s = self.take(n).decode("utf-8", "replace")
        self.take(_pad(n))
        return s


def _container_type(r: _Reader, kind: int) -> None:
    """A typed Array's or Dictionary's element type: read past it (Forge doesn't need it)."""
    if kind == 1:
        r.u32()
    elif kind in (2, 3):
        r.string()


def _decode(r: _Reader, depth: int = 0):
    if depth > MAX_DEPTH:
        raise LinkError("too deep")
    header = r.u32()
    t, wide = header & 0xFF, bool(header & FLAG_64)
    real = ("<d", 8) if wide else ("<f", 4)
    if t == NIL:
        return None
    if t == BOOL:
        return bool(r.u32())
    if t == INT:
        return struct.unpack("<q", r.take(8))[0] if wide else struct.unpack("<i", r.take(4))[0]
    if t == FLOAT:
        return struct.unpack(real[0], r.take(real[1]))[0]
    if t in (STRING, STRING_NAME):
        return r.string()
    if t in REALS:
        n = REALS[t]
        return tuple(struct.unpack("<" + real[0][1] * n, r.take(real[1] * n)))
    if t in INTS:
        n = INTS[t]
        return tuple(struct.unpack("<" + "i" * n, r.take(4 * n)))
    if t == COLOR:
        return tuple(struct.unpack("<4f", r.take(16)))
    if t == NODE_PATH:
        names = r.u32()
        if not names & 0x80000000:
            raise LinkError("old node path")
        names &= 0x7FFFFFFF
        subs, flags = r.u32(), r.u32()
        if flags & 2:
            subs += 1
        parts = [r.string() for _ in range(names + subs)]
        return ("/" if flags & 1 else "") + "/".join(parts[:names]) + "".join(":" + s for s in parts[names:])
    if t == RID:
        return struct.unpack("<Q", r.take(8))[0]
    if t == OBJECT:
        if header & OBJECT_AS_ID:
            oid = struct.unpack("<Q", r.take(8))[0]
            return ObjectId(oid) if oid else None
        cls = r.string()
        if not cls:
            return None
        props = {}
        for _ in range(r.u32()):
            name = r.string()
            props[name] = _decode(r, depth + 1)
        return {"class": cls, **props}
    if t == CALLABLE:                                    # (Godot sends a Callable as its header alone: marshalls.cpp has nothing to write for it)
        return None
    if t == SIGNAL:
        name = r.string()
        return (name, struct.unpack("<Q", r.take(8))[0])
    if t == DICTIONARY:
        _container_type(r, (header >> 16) & 3)
        _container_type(r, (header >> 18) & 3)
        out = {}
        for _ in range(r.u32() & 0x7FFFFFFF):
            k = _decode(r, depth + 1)
            out[k if isinstance(k, (str, int, float, bool, type(None), tuple)) else repr(k)] = _decode(r, depth + 1)
        return out
    if t == ARRAY:
        _container_type(r, (header >> 16) & 3)
        return [_decode(r, depth + 1) for _ in range(r.u32() & 0x7FFFFFFF)]
    if t == PACKED_BYTE:
        n = r.u32()
        out = r.take(n)
        r.take(_pad(n))
        return out
    if t in (PACKED_INT32, PACKED_INT64, PACKED_FLOAT32, PACKED_FLOAT64):
        n = r.u32()
        fmt, size = {PACKED_INT32: ("i", 4), PACKED_INT64: ("q", 8), PACKED_FLOAT32: ("f", 4), PACKED_FLOAT64: ("d", 8)}[t]
        blob = r.take(size * n)                          # (checked against what's there before anything is made for it)
        return list(struct.unpack(f"<{n}{fmt}", blob))
    if t == PACKED_STRING:
        return [r.string() for _ in range(r.u32())]
    if t in (PACKED_VECTOR2, PACKED_VECTOR3, PACKED_VECTOR4):
        n, k = r.u32(), {PACKED_VECTOR2: 2, PACKED_VECTOR3: 3, PACKED_VECTOR4: 4}[t]
        blob = r.take(real[1] * n * k)
        flat = struct.unpack(f"<{n * k}{real[0][1]}", blob)
        return [tuple(flat[i * k:(i + 1) * k]) for i in range(n)]
    if t == PACKED_COLOR:
        n = r.u32()
        blob = r.take(16 * n)
        flat = struct.unpack(f"<{n * 4}f", blob)
        return [tuple(flat[i * 4:(i + 1) * 4]) for i in range(n)]
    raise LinkError(f"unknown type {t}")


def decode(buf: bytes):
    """A whole Variant from a message's bytes."""
    r = _Reader(buf)
    v = _decode(r)
    if r.at != len(buf):
        raise LinkError("bytes left over")
    return v


def frame(message: str, data: list, thread: int) -> bytes:
    """A message as it goes on the wire."""
    body = encode([message, thread, list(data)])
    return struct.pack("<I", len(body)) + body


class Unframer:
    """Bytes as they come off the socket, messages as they're complete."""
    LIMIT = (8 << 20) + 4                                   # (Godot's own buffer)

    def __init__(self):
        self.buf = bytearray()

    def feed(self, data: bytes) -> list:
        self.buf += data
        out = []
        while len(self.buf) >= 4:
            n = struct.unpack("<I", self.buf[:4])[0]
            if n > self.LIMIT:
                raise LinkError("message too big")
            if len(self.buf) < 4 + n:
                break
            body = bytes(self.buf[4:4 + n])
            del self.buf[:4 + n]
            msg = decode(body)
            if isinstance(msg, list) and len(msg) == 3 and isinstance(msg[0], str):
                out.append((msg[0], msg[1], msg[2] if isinstance(msg[2], list) else []))
        return out


# ------------------------------------------------------------------------------------------- what the game says
def place_of(signature: str) -> dict:
    """A profiled function's signature ("res://player.gd::42::_physics_process", as GDScript names them) as
    {file (res://), line (from 1), name}."""
    parts = signature.split("::")
    if len(parts) >= 3 and parts[-2].lstrip("-").isdigit():
        return {"file": "::".join(parts[:-2]), "line": int(parts[-2]), "name": parts[-1]}
    return {"file": "", "line": 0, "name": signature}


def read_profile_frame(data: list, signatures: dict) -> dict:
    """servers:profile_frame → {n, ms, processMs, physicsMs, scriptMs, functions: [{name, file, line, selfMs, totalMs,
    calls}]} (the slowest first)."""
    if len(data) < 7:
        raise LinkError("short profile frame")
    n, frame_t, process_t, physics_t, _physics_frame, script_t, servers = data[:7]
    i = 7
    for _ in range(int(servers)):                          # (the servers' own times: not used here)
        i += 2 + int(data[i + 1])
    count = int(data[i]) if i < len(data) else 0
    i += 1
    funcs = []
    if count < 0 or i + count > len(data):
        raise LinkError("profile frame cut short")
    for k in range(count // 5):
        sig, calls, self_t, total_t = data[i + k * 5:i + k * 5 + 4]
        where = place_of(signatures.get(int(sig), ""))
        funcs.append({**where, "selfMs": float(self_t) * 1000, "totalMs": float(total_t) * 1000, "calls": int(calls)})
    funcs.sort(key=lambda f: -f["selfMs"])
    return {"n": int(n), "ms": float(frame_t) * 1000, "processMs": float(process_t) * 1000, "physicsMs": float(physics_t) * 1000,
            "scriptMs": float(script_t) * 1000, "functions": funcs}


def read_error(data: list) -> dict:
    """An "error" message (DebuggerMarshalls::OutputError) → {message, detail, file, line, func, warning, stack}."""
    if len(data) < 11:
        raise LinkError("short error")
    _h, _m, _s, _ms, file, func, line, error, descr, warning, size = data[:11]
    stack = []
    rest = data[11:11 + int(size)]
    for k in range(0, len(rest) - 2, 3):
        stack.append({"file": rest[k], "func": rest[k + 1], "line": int(rest[k + 2] or 0)})
    return {"message": str(descr or error), "detail": str(error) if descr else "", "file": str(file), "line": int(line or 0), "func": str(func),
            "warning": bool(warning), "stack": stack}


def read_tree(data: list) -> list:
    """scene:scene_tree → [{name, type, id, scene, depth, path}] (type is a script's class_name, or its path)."""
    out, stack = [], []
    if len(data) % 6:
        raise LinkError("scene tree cut short")
    for k in range(0, len(data) - 5, 6):
        children, name, kind, oid, scene, _flags = data[k:k + 6]
        if int(children) < 0:
            raise LinkError("scene tree with a node of fewer than no children")
        while stack and stack[-1][1] == 0:
            stack.pop()
        if stack:
            stack[-1][1] -= 1
        path = "/".join([s[0] for s in stack] + [str(name)])
        out.append({"name": str(name), "type": str(kind), "id": int(oid), "scene": str(scene), "depth": len(stack), "path": "/" + path})
        stack.append([str(name), int(children)])
    return out


class Hitches:
    """Frames in, stutters out. A hitch is a frame that missed the budget and took at least twice the usual (the
    median of the last two seconds or so), so a game that is slow all the time isn't one long list of hitches."""
    KEEP = 200

    def __init__(self, budget_ms: float = 1000 / 60):
        self.budget = budget_ms
        self.recent = deque(maxlen=120)                     # for "the usual"
        self.graph = deque(maxlen=600)                      # (n, ms, hitch?) for the panel's graph
        self.found = deque(maxlen=self.KEEP)
        self.totals = {}                                    # (file, line, name) → self ms, calls, worst, frames
        self.started = time.monotonic()
        self.frames = 0

    def usual(self) -> float:
        if not self.recent:
            return 0.0
        s = sorted(self.recent)
        return s[len(s) // 2]

    def add(self, f: dict, at: float = None):
        at = time.monotonic() if at is None else at
        usual = self.usual()
        hitch = len(self.recent) >= 30 and f["ms"] > self.budget and f["ms"] >= 2 * max(usual, 0.1)
        self.frames += 1
        self.recent.append(f["ms"])
        self.graph.append((f["n"], round(f["ms"], 2), hitch))
        for fn in f["functions"]:
            key = (fn["file"], fn["line"], fn["name"])
            t = self.totals.setdefault(key, {"selfMs": 0.0, "calls": 0, "worstMs": 0.0, "frames": 0})
            t["selfMs"] += fn["selfMs"]
            t["calls"] += fn["calls"]
            t["frames"] += 1
            t["worstMs"] = max(t["worstMs"], fn["selfMs"])
        if not hitch:
            return None
        h = {"n": f["n"], "ms": round(f["ms"], 2), "usualMs": round(usual, 2), "at": round(at - self.started, 2), "scriptMs": round(f["scriptMs"], 2),
             "physicsMs": round(f["physicsMs"], 2), "processMs": round(f["processMs"], 2), "functions": [dict(x) for x in f["functions"][:8]]}
        h["blame"] = blame(h)
        self.found.append(h)
        return h

    def slowest(self, cap: int = 40) -> list:
        rows = [{"file": k[0], "line": k[1], "name": k[2], **v, "avgMs": v["selfMs"] / max(1, v["frames"])} for k, v in self.totals.items()]
        rows.sort(key=lambda r: -r["selfMs"])
        return rows[:cap]

    def clear(self) -> None:
        self.found.clear()
        self.totals.clear()
        self.graph.clear()
        self.recent.clear()
        self.started = time.monotonic()
        self.frames = 0


def blame(h: dict) -> str:
    """In a few words, where a hitch's time went."""
    fns = h["functions"]
    if fns and fns[0]["selfMs"] >= 0.3 * h["ms"]:
        return f"{fns[0]['name'].split('.')[-1]} ({fns[0]['file'].rsplit('/', 1)[-1]}) took {fns[0]['selfMs']:.0f} ms"
    if h["scriptMs"] >= 0.5 * h["ms"]:
        return f"scripts took {h['scriptMs']:.0f} ms"
    if h["physicsMs"] >= 0.5 * h["ms"]:
        return f"physics took {h['physicsMs']:.0f} ms"
    return "not the scripts: drawing, loading or the engine itself"


MAIN_THREAD = 1                                             # (Thread::MAIN_ID; learnt again from what the game sends)
