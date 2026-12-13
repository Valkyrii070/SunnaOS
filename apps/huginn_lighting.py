"""Lighting that moves: Huginn's own answer to Razer Chroma, run inside the Devices service (huginn_devices.py).

What lights the devices, at each moment, is a mode, set for the desktop and for each game (Devices › Game Lighting,
kept in devices.json under "lighting"):

  device   each device's own effect, played by the device itself (nothing is sent while it runs)
  keys     a base colour, and the keys a game uses picked out (WASD and the rest, by game)
  sound    the keyboard as a level meter of what's playing, the mouse and dock pulsing with the beat
  game     what's happening in the game: health, flashes, the bomb (Counter-Strike 2) or health and mana (Dota 2),
           from the game's own Game State Integration, which Valve's games send to a local address
  chroma   a game's own Razer Chroma lighting

A game that speaks Razer Chroma's REST API finds Huginn at http://localhost:54235/razer/chromasdk, as it would
Razer's software on Windows; while one has a session open its lighting wins, unless turned off for it.

Moving lighting is sent as custom frames (huginn_razer.Device.frame), each device by its own writer, which only
ever sends the newest frame: a wireless mouse takes ~60 ms a report, a keyboard by its receiver ~35 ms a frame."""
from __future__ import annotations

import colorsys
import json
import math
import os
import random
import subprocess
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import huginn_devices as hd

PORT = 54235
GAME_MARK = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "huginn" / "game-playing"
MODES = ("device", "keys", "sound", "game", "chroma")
GSI_GAMES = {"730": "cs2", "570": "dota2"}
TOKEN_FILE = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "huginn/lighting-token"


def gsi_token() -> str:
    """The secret the games' config files carry, so only they can tell the lights what's happening (any local
    program could before). Made once, private to you."""
    try:
        t = TOKEN_FILE.read_text(encoding="utf-8").strip()
        if len(t) >= 32:
            return t
    except OSError:
        pass
    import huginn_store
    import secrets
    t = secrets.token_hex(24)
    huginn_store.write_text(TOKEN_FILE, t, mode=0o600)
    return t

# Razer Chroma's keyboard grid (6 rows by 22 columns), which Razer keyboards' own lights follow: key -> (row, col)
KEYS = {"ESC": (0, 1), **{f"F{i}": (0, 2 + i) for i in range(1, 13)}, "PRINT": (0, 15), "SCROLL": (0, 16), "PAUSE": (0, 17),
        "GRAVE": (1, 1), **{str(i): (1, 1 + i) for i in range(1, 10)}, "0": (1, 11), "MINUS": (1, 12), "EQUAL": (1, 13),
        "BACKSPACE": (1, 14), "INSERT": (1, 15), "HOME": (1, 16), "PAGEUP": (1, 17), "NUMLOCK": (1, 18),
        "TAB": (2, 1), **{k: (2, 2 + i) for i, k in enumerate("QWERTYUIOP")}, "LBRACKET": (2, 12), "RBRACKET": (2, 13),
        "BACKSLASH": (2, 14), "DELETE": (2, 15), "END": (2, 16), "PAGEDOWN": (2, 17),
        "CAPS": (3, 1), **{k: (3, 2 + i) for i, k in enumerate("ASDFGHJKL")}, "SEMICOLON": (3, 11), "QUOTE": (3, 12), "ENTER": (3, 14),
        "LSHIFT": (4, 1), **{k: (4, 3 + i) for i, k in enumerate("ZXCVBNM")}, "COMMA": (4, 10), "PERIOD": (4, 11), "SLASH": (4, 12),
        "RSHIFT": (4, 14), "UP": (4, 16),
        "LCTRL": (5, 1), "LWIN": (5, 2), "LALT": (5, 3), "SPACE": (5, 7), "RALT": (5, 11), "FN": (5, 12), "MENU": (5, 13), "RCTRL": (5, 14),
        "LEFT": (5, 15), "DOWN": (5, 16), "RIGHT": (5, 17)}
KEY_SETS = {
    "wasd": ["W", "A", "S", "D"],
    "shooter": ["W", "A", "S", "D", "Q", "E", "R", "F", "G", "B", "TAB", "SPACE", "LSHIFT", "LCTRL", "1", "2", "3", "4", "5"],
    "moba": ["Q", "W", "E", "R", "D", "F", "1", "2", "3", "4", "5", "6", "SPACE", "LALT"],
    "arrows": ["UP", "DOWN", "LEFT", "RIGHT", "SPACE", "ENTER"],
}
DEFAULT_SET = {"730": "shooter", "570": "moba"}


def hexrgb(c: str) -> tuple:
    c = (c or "#FFFFFF").lstrip("#")
    try:
        return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return (255, 255, 255)


def bgr(v: int) -> tuple:
    """Chroma's colours are 0x00BBGGRR."""
    v = int(v)
    return (v & 0xFF, (v >> 8) & 0xFF, (v >> 16) & 0xFF)


def scale(c: tuple, k: float) -> tuple:
    return tuple(max(0, min(255, int(round(x * k)))) for x in c)


def blank(rows: int, cols: int, c=(0, 0, 0)) -> list:
    return [[c] * cols for _ in range(rows)]


def lighting_config(cfg: dict) -> dict:
    lt = cfg.get("lighting") or {}
    return {"mode": lt.get("mode", "device"), "games": lt.get("games") or {}, "chroma": lt.get("chroma", True),
            "gsi": lt.get("gsi", False), "base": lt.get("base", "#16324F"), "pick": lt.get("pick", "#3DD68C")}


def scope_for(cfg: dict, game: str) -> dict:
    """The lighting for now: the game's own settings when one is playing and has them, else the desktop's."""
    lt = lighting_config(cfg)
    g = lt["games"].get(game) if game else None
    appid = game.split(":", 1)[1] if game.startswith("steam:") else ""
    mode = (g or {}).get("mode") or lt["mode"]
    return {"mode": mode, "chroma": (g or {}).get("chroma", lt["chroma"]), "base": (g or {}).get("base", lt["base"]),
            "pick": (g or {}).get("pick", lt["pick"]), "keys": (g or {}).get("keys") or DEFAULT_SET.get(appid, "wasd"),
            "gsi": GSI_GAMES.get(appid, "") if lt["gsi"] else "", "game": game}


def running_game(proc: str = "/proc") -> str:
    """The Steam game running now, as "steam:<appid>" (from its environment), or ""."""
    me = os.getuid()
    try:
        pids = [p for p in os.listdir(proc) if p.isdigit()]
    except OSError:
        return ""
    for pid in pids:
        try:
            if os.stat(f"{proc}/{pid}").st_uid != me:
                continue
            env = Path(f"{proc}/{pid}/environ").read_bytes().split(b"\0")
        except OSError:
            continue
        for v in env:
            if v.startswith((b"SteamAppId=", b"SteamGameId=")):
                val = v.split(b"=", 1)[1].decode(errors="replace")
                if val.isdigit() and val != "0" and int(val) < 1 << 32:
                    return "steam:" + val
    return ""


# ---------------------------------------------------------------------------------------------- what to draw
def draw_keys(rows: int, cols: int, scope: dict) -> list:
    base, pick = hexrgb(scope["base"]), hexrgb(scope["pick"])
    grid = blank(rows, cols, base)
    for k in KEY_SETS.get(scope["keys"], KEY_SETS["wasd"]):
        r, c = KEYS.get(k, (-1, -1))
        if 0 <= r < rows and 0 <= c < cols:
            grid[r][c] = pick
    return grid


def draw_sound(rows: int, cols: int, level: float, bands: list, t: float) -> list:
    """Columns rise with the sound across the spectrum (keyboards); a single light pulses with the level."""
    if rows * cols == 1:
        hue = (t * 0.05) % 1
        return [[scale(tuple(int(255 * x) for x in colorsys.hsv_to_rgb(hue, 0.8, 1)), 0.15 + 0.85 * min(1, level * 2.2))]]
    grid = blank(rows, cols, (4, 6, 10))
    n = len(bands) or 1
    for c in range(cols):
        b = bands[min(n - 1, int(c * n / cols))] if bands else level
        lit = int(round(min(1.0, b) * rows))
        hue = 0.33 - 0.33 * c / max(1, cols - 1)
        for r in range(rows):
            if rows - r <= lit:
                k = 0.45 + 0.55 * (rows - r) / rows
                grid[r][c] = scale(tuple(int(255 * x) for x in colorsys.hsv_to_rgb(hue + 0.6 * (1 - (rows - r) / rows) * 0.2, 0.9, 1)), k)
    return grid


def draw_game(rows: int, cols: int, state: dict, t: float) -> list:
    """Counter-Strike 2 and Dota 2, from their Game State Integration."""
    kind = state.get("kind", "")
    if state.get("flashed", 0) > 30:                                        # blinded: everything white, fading
        return blank(rows, cols, scale((255, 255, 255), state["flashed"] / 255))
    hp = max(0.0, min(1.0, state.get("health", 100) / 100))
    if kind == "cs2" and state.get("bomb") == "planted":
        beat = 0.5 + 0.5 * math.sin(t * (6 + 10 * min(1, state.get("bomb_age", 0) / 40)))
        base = scale((230, 40, 30), 0.25 + 0.75 * beat)
    elif hp <= 0:
        base = (25, 25, 30)
    else:
        base = (int(255 * (1 - hp)), int(200 * hp), int(60 * hp))       # green to red as health goes
    if state.get("burning"):
        base = (255, 90 + int(40 * math.sin(t * 9)), 0)
    if rows * cols == 1:
        return [[base]]
    grid = blank(rows, cols, scale(base, 0.35))
    # the function row as a health bar; for Dota 2, the number row as mana
    lit = int(round(hp * 12))
    for i in range(12):
        grid[0][3 + i] = base if i < lit else (20, 4, 4)
    if kind == "dota2":
        mana = max(0.0, min(1.0, state.get("mana", 0) / 100))
        for i in range(10):
            if 2 + i < cols:
                grid[1][2 + i] = (40, 90, 255) if i < round(mana * 10) else (4, 6, 20)
    for k in KEY_SETS["shooter" if kind == "cs2" else "moba"]:
        r, c = KEYS.get(k, (-1, -1))
        if 1 < r < rows and c < cols:
            grid[r][c] = (255, 255, 255) if hp > 0 else (60, 60, 60)
    return grid


def draw_chroma(rows: int, cols: int, kind: str, fx: dict, t: float) -> list:
    """A game's Chroma effect for this device: keyboards from the keyboard effect; a mouse and a dock from the mouse
    effect (its logo, row 7 column 3 of Chroma's 9 by 7 mouse grid), or the keyboard's average."""
    kb, mouse = fx.get("keyboard"), fx.get("mouse")

    def from_effect(e, r_, c_):
        name, p = e.get("effect"), e.get("param")
        if name == "CHROMA_STATIC":
            return bgr((p or {}).get("color", 0))
        if name in ("CHROMA_CUSTOM", "CHROMA_CUSTOM2"):
            try:
                return bgr(p[r_][c_])
            except (IndexError, TypeError, KeyError):
                return (0, 0, 0)
        if name == "CHROMA_CUSTOM_KEY":
            try:
                k = p["key"][r_][c_]
                return bgr(k) if k & 0x01000000 else bgr(p["color"][r_][c_])
            except (IndexError, TypeError, KeyError):
                return (0, 0, 0)
        return (0, 0, 0)
    if kind == "keyboard" and kb:
        return [[from_effect(kb, r, c) for c in range(cols)] for r in range(rows)]
    if mouse:
        return [[from_effect(mouse, 7, 3) if mouse.get("effect") != "CHROMA_STATIC" else from_effect(mouse, 0, 0)]]
    if kb:
        cells = [from_effect(kb, r, c) for r in range(6) for c in range(22)]
        lit = [x for x in cells if sum(x)] or [(0, 0, 0)]
        return [[tuple(sum(x[i] for x in lit) // len(lit) for i in range(3))]]
    return blank(rows, cols)


# ---------------------------------------------------------------------------------------------- Chroma's REST API
class Chroma:
    """Sessions and effects, as Razer's Chroma SDK REST server keeps them. Thread-safe."""

    def __init__(self):
        self.lock = threading.Lock()
        self.sessions = {}            # id -> {title, seen, effects: {uuid: (device, body)}, current: {device: body}}
        self.next = random.randint(10000, 60000)

    def open(self, info: dict) -> dict:
        with self.lock:
            self.next += 1
            sid = self.next
            self.sessions[sid] = {"title": str(info.get("title", "an app"))[:80], "seen": time.monotonic(), "effects": {}, "current": {}}
        return {"sessionid": sid, "uri": f"http://localhost:{PORT}/sessions/{sid}/chromasdk"}

    def close(self, sid: int) -> None:
        with self.lock:
            self.sessions.pop(sid, None)

    def touch(self, sid: int) -> bool:
        with self.lock:
            s = self.sessions.get(sid)
            if s:
                s["seen"] = time.monotonic()
            return bool(s)

    def put(self, sid: int, device: str, body: dict, create: bool = False) -> dict:
        with self.lock:
            s = self.sessions.get(sid)
            if not s:
                return {"result": 1168}
            s["seen"] = time.monotonic()
            if create:
                eid = str(uuid.uuid4())
                s["effects"][eid] = (device, body)
                return {"result": 0, "id": eid}
            s["current"][device] = body
            return {"result": 0}

    def use(self, sid: int, ids) -> dict:
        with self.lock:
            s = self.sessions.get(sid)
            if not s:
                return {"result": 1168}
            for eid in ids:
                if eid in s["effects"]:
                    dev, body = s["effects"][eid]
                    s["current"][dev] = body
            s["seen"] = time.monotonic()
            return {"result": 0}

    def drop(self, sid: int, ids) -> dict:
        with self.lock:
            s = self.sessions.get(sid)
            for eid in ids if s else []:
                s["effects"].pop(eid, None)
            return {"result": 0}

    def active(self, timeout: float = 15) -> dict:
        """The newest live session's effects ({} when none): a session not heard from for 15 s has gone."""
        now = time.monotonic()
        with self.lock:
            for sid in [k for k, s in self.sessions.items() if now - s["seen"] > timeout]:
                self.sessions.pop(sid)
            live = sorted(self.sessions.values(), key=lambda s: s["seen"])
            return dict(live[-1]["current"]) if live else {}


class Handler(BaseHTTPRequestHandler):
    server_version = "Huginn-Chroma/1.0"
    chroma: Chroma = None
    gsi = None

    def log_message(self, *a):                                           # quiet
        pass

    def _json(self) -> dict:
        try:
            n = min(int(self.headers.get("Content-Length") or 0), 1 << 20)
            return json.loads(self.rfile.read(n) or b"{}") if n else {}
        except (ValueError, OSError):
            return {}

    def _send(self, obj, code: int = 200) -> None:
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _route(self, method: str) -> None:
        if self.client_address[0] not in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
            return self._send({"result": 5}, 403)
        # a web page can reach localhost too: browsers name their page (Origin) and can be pointed here by a
        # rebound name (Host); games and Chroma apps do neither
        port = self.server.server_address[1]
        if self.headers.get("Origin") or (self.headers.get("Host") or "") not in {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}:
            return self._send({"result": 5}, 403)
        path = self.path.split("?", 1)[0].rstrip("/")
        body = self._json() if method in ("POST", "PUT", "DELETE") else {}
        if path == "/razer/chromasdk":
            if method == "GET":
                return self._send({"core": "3.36.00", "device": "3.36.00", "version": "3.36.00"})
            if method == "POST":
                return self._send(self.chroma.open(body))
        if path.startswith("/gsi/") and method == "POST" and self.gsi is not None:
            import hmac
            given = str((body.get("auth") or {}).get("token") or "") if isinstance(body.get("auth"), dict) else ""
            if not hmac.compare_digest(given.encode(), gsi_token().encode()):
                return self._send({}, 403)
            self.gsi(path[5:], body)
            return self._send({})
        parts = path.split("/")                                          # /sessions/<sid>/chromasdk[/<what>]
        if len(parts) >= 4 and parts[1] == "sessions" and parts[3] == "chromasdk" and parts[2].isdigit():
            sid, what = int(parts[2]), parts[4] if len(parts) > 4 else ""
            if what == "" and method == "DELETE":
                self.chroma.close(sid)
                return self._send({"result": 0})
            if what == "heartbeat":
                return self._send({"tick": int(time.time())} if self.chroma.touch(sid) else {"result": 1168})
            if what == "effect":
                ids = body.get("ids") or ([body["id"]] if body.get("id") else [])
                return self._send(self.chroma.use(sid, ids) if method == "PUT" else self.chroma.drop(sid, ids))
            if what in ("keyboard", "mouse", "mousepad", "headset", "keypad", "chromalink") and method in ("PUT", "POST"):
                return self._send(self.chroma.put(sid, what, body, create=method == "POST"))
        self._send({"result": 87}, 404)

    def do_GET(self):
        self._route("GET")

    def do_POST(self):
        self._route("POST")

    def do_PUT(self):
        self._route("PUT")

    def do_DELETE(self):
        self._route("DELETE")


def gsi_config(kind: str) -> str:
    """The file that tells Counter-Strike 2 or Dota 2 to send its game state to Huginn."""
    data = {"cs2": ["provider", "map", "round", "player_id", "player_state", "bomb"],
            "dota2": ["provider", "map", "player", "hero", "abilities"]}[kind]
    return ('"Huginn lighting"\n{\n'
            f' "uri" "http://127.0.0.1:{PORT}/gsi/{kind}"\n "timeout" "1.0"\n "buffer" "0.05"\n "throttle" "0.05"\n "heartbeat" "10.0"\n'
            ' "auth"\n {\n' f'  "token" "{gsi_token()}"\n }}\n'
            ' "data"\n {\n' + "".join(f'  "{d}" "1"\n' for d in data) + ' }\n}\n')


def gsi_places(games: list) -> dict:
    """Where each game wants the file, from Games' list of installed Steam games: {kind: path}."""
    out = {}
    for g in games:
        kind = GSI_GAMES.get(str(g.get("appid", "")))
        folder = Path(g.get("folder") or "")
        if kind == "cs2" and (folder / "game/csgo").is_dir():
            out[kind] = folder / "game/csgo/cfg/gamestate_integration_huginn.cfg"
        elif kind == "dota2" and (folder / "game/dota").is_dir():
            out[kind] = folder / "game/dota/cfg/gamestate_integration/gamestate_integration_huginn.cfg"
    return out


def gsi_state(kind: str, body: dict, old: dict) -> dict:
    """What matters for the lights from one Game State Integration message."""
    st = {"kind": kind, "seen": time.monotonic()}
    if kind == "cs2":
        ps = (body.get("player") or {}).get("state") or {}
        st.update(health=ps.get("health", old.get("health", 100)), flashed=ps.get("flashed", 0), burning=ps.get("burning", 0) > 0)
        bomb = (body.get("round") or {}).get("bomb") or (body.get("bomb") or {}).get("state")
        st["bomb"] = bomb or ""
        st["bomb_age"] = (old.get("bomb_age", 0) + 0.1) if bomb == "planted" else 0
    elif kind == "dota2":
        h = body.get("hero") or {}
        st.update(health=h.get("health_percent", old.get("health", 100)), mana=h.get("mana_percent", 0),
                  burning=bool(h.get("burning")), flashed=0, alive=h.get("alive", True))
        if h.get("alive") is False:
            st["health"] = 0
    return st


# ---------------------------------------------------------------------------------------------- sound
class Sound:
    """What's playing, as a level and twelve bands, from PipeWire's default output (pw-record of its monitor)."""

    def __init__(self):
        self.level, self.bands, self.proc, self.thread = 0.0, [], None, None

    def start(self) -> None:
        if self.proc:
            return
        try:
            self.proc = subprocess.Popen(["pw-record", "-P", "{ stream.capture.sink = true node.name = huginn-lighting-ear }", "--rate", "24000",
                                          "--channels", "1", "--format", "s16", "--raw", "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError:
            self.proc = None
            return
        self.thread = threading.Thread(target=self._read, daemon=True)
        self.thread.start()

    def stop(self) -> None:
        if self.proc:
            self.proc.terminate()
            self.proc = None
        self.level, self.bands = 0.0, []

    def _read(self) -> None:
        import numpy as np
        proc = self.proc
        edges = np.geomspace(40, 10000, 13)
        freqs = np.fft.rfftfreq(1024, 1 / 24000)
        win = np.hanning(1024)
        while proc and proc.poll() is None:
            raw = proc.stdout.read(2048)
            if not raw or len(raw) < 2048:
                break
            x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768
            self.level = 0.7 * self.level + 0.3 * float(np.sqrt(np.mean(x * x)) * 3)
            mag = np.abs(np.fft.rfft(x * win))
            bands = []
            for i in range(12):
                sel = mag[(freqs >= edges[i]) & (freqs < edges[i + 1])]
                bands.append(float(sel.mean()) if sel.size else 0.0)
            top = max(1e-3, max(bands))
            self.bands = [min(1.0, (b / top) * min(1.0, self.level * 3)) for b in bands]


# ---------------------------------------------------------------------------------------------- the engine
class Writer(threading.Thread):
    """Sends one device its newest frame, dropping any it couldn't keep up with."""

    def __init__(self, dev):
        super().__init__(daemon=True)
        self.dev, self.want, self.sent, self.shown = dev, None, None, False
        self.cv = threading.Condition()
        self.alive = True

    def give(self, frame) -> None:
        with self.cv:
            self.want = frame
            self.cv.notify()

    def release(self) -> None:
        with self.cv:
            self.want, self.shown, self.sent = None, False, None

    def stop(self) -> None:
        self.alive = False
        self.give(None)

    def run(self) -> None:
        while self.alive:
            with self.cv:
                while self.alive and (self.want is None or self.want == self.sent):
                    self.cv.wait(1)
                frame = self.want
            if not self.alive or frame is None:
                continue
            try:
                self.dev.frame(frame, show=not self.shown)
                self.shown, self.sent = True, frame
            except Exception:                                         # noqa: BLE001  (asleep, unplugged: try with the next one)
                time.sleep(0.5)


class Engine:
    def __init__(self, mgr, chroma: Chroma = None, fps: float = 20):
        self.mgr, self.fps = mgr, fps
        self.chroma = chroma or Chroma()
        self.gsi = {}
        self.sound = Sound()
        self.writers = {}             # node -> Writer
        self.taken = set()            # nodes the engine is drawing on (released back to their own effect after)
        self.game, self.game_checked = "", 0.0
        self.server = None
        self.lock = threading.Lock()

    def start(self) -> None:
        Handler.chroma, Handler.gsi = self.chroma, self._gsi
        try:
            self.server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
            threading.Thread(target=self.server.serve_forever, daemon=True).start()
        except OSError as e:
            print(f"huginn-devices: Chroma's address is taken ({e}); games' own lighting won't come through", flush=True)
        threading.Thread(target=self._loop, daemon=True).start()

    def _gsi(self, kind: str, body: dict) -> None:
        if kind in ("cs2", "dota2"):
            self.gsi[kind] = gsi_state(kind, body, self.gsi.get(kind, {}))

    def devices_changed(self) -> None:
        with self.lock:
            for node in [n for n in self.writers if n not in self.mgr.devices]:
                self.writers.pop(node).stop()
                self.taken.discard(node)

    def scope(self) -> dict:
        now = time.monotonic()
        if now - self.game_checked > 3:
            self.game_checked = now
            self.game = running_game() if GAME_MARK.exists() else ""
        return scope_for(hd.load_config(self.mgr.config), self.game)

    def frame_for(self, dev, scope: dict, t: float):
        """The picture for this device now, or None for its own effect."""
        m = dev.model
        mode = scope["mode"]
        fx = self.chroma.active() if scope.get("chroma") else {}
        if fx:
            return draw_chroma(m.rows, m.cols, m.kind, fx, t)
        if mode == "keys":
            return draw_keys(m.rows, m.cols, scope)
        if mode == "sound":
            return draw_sound(m.rows, m.cols, self.sound.level, self.sound.bands, t)
        if mode == "game" and scope.get("gsi"):
            st = self.gsi.get(scope["gsi"])
            if st and time.monotonic() - st["seen"] < 20:
                return draw_game(m.rows, m.cols, st, t)
        return None

    def tick(self, t: float) -> None:
        scope = self.scope()
        if scope["mode"] == "sound":
            self.sound.start()
        else:
            self.sound.stop()
        with self.lock:
            for node, dev in list(self.mgr.devices.items()):
                if dev.model.kind == "headset":                          # (its lights are a colour of its own, for now)
                    continue
                frame = self.frame_for(dev, scope, t)
                w = self.writers.get(node)
                if frame is None:
                    if node in self.taken:                               # back to its own effect
                        self.taken.discard(node)
                        if w:
                            w.release()
                        threading.Thread(target=self.mgr.apply, args=(node, ("light",)), daemon=True).start()
                    continue
                if w is None:
                    w = self.writers[node] = Writer(dev)
                    w.start()
                self.taken.add(node)
                w.give(frame)

    def _loop(self) -> None:
        t0 = time.monotonic()
        while True:
            try:
                self.tick(time.monotonic() - t0)
            except Exception as e:                                     # noqa: BLE001
                print(f"huginn-devices: lighting: {e}", flush=True)
            time.sleep(1 / self.fps)
