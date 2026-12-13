"""The compositor's round-3 findings: logind's unlock only from a console signed in to since the lock, the lock screen
run isolated with a cleared environment, the bus's window, screen and input methods only for Huginn's own programs,
the degamma curve taken off the hardware path, half-set profiles undone, extended linear only as scRGB, XWayland's
window manager asked for when there's none, a minimised window maximised where it waits, and the ready-built
compositor matching. (The compositor's own `cargo test` covers the lock screen's environment and scRGB.)
    python3 compositor_round3_test.py <kit root>"""
import re
import sys
from pathlib import Path
ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
sys.path.insert(0, str(ROOT / "apps"))
SRC = ROOT / "compositor/src"
SMITHAY = ROOT / "third_party/smithay/src"
ok = fail = 0


def check(what, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
        print("ok  ", what)
    else:
        fail += 1
        print("FAIL", what, extra)


def body(src: str, head: str) -> str:
    """A function's text, from its head to the next function at the same indent."""
    at = src.find(head)
    if at < 0:
        return ""
    indent = src.rfind("\n", 0, at) + 1
    pad = src[indent:at]
    end = re.search(r"\n" + re.escape(pad) + r"(pub )?(async )?fn ", src[at + len(head):])
    return src[at:at + len(head) + (end.start() if end else len(src))]


huginn = (SRC / "huginn.rs").read_text()
dbus = (SRC / "dbus.rs").read_text()
udev = (SRC / "udev.rs").read_text()
color = (SRC / "color.rs").read_text()
xdg = (SRC / "shell/xdg.rs").read_text()
x11 = (SRC / "shell/x11.rs").read_text()

# ================================================================ NF-1: logind's unlock
unlock = body(huginn, "pub fn unlock_now(")
check("logind's unlock carries whether it came from a console", "Unlock { console_since: Option<std::time::SystemTime> }" in dbus
      and "Request::Unlock { console_since: console_session(&system, &session) }" in dbus)
check("…honoured only from a console signed in to since the lock began", "console_since.is_none_or(|t| t < lock.since)" in unlock)
check("…the lock screen failing (or being stopped) no longer lets it through", "broken < 3" not in unlock and "broken >= 3" not in unlock)
console = body(dbus, "fn console_session(")
check("a console: the active session on our seat, a text one, on this computer, the same person, not ours",
      all(k in console for k in ('state == "active"', 'kind == "tty"', "!remote", "s.1 == *uid", "s.3 == *seat", "s.4.as_str() != ours.as_str()")))
check("…and when it was signed in to (logind's Timestamp)", '"Timestamp"' in console and "Duration::from_micros(began)" in console)
check("a lock knows when it began", "since: std::time::SystemTime::now()" in huginn)
start = body(huginn, "fn start_locker(")
check("the lock screen runs as the system's Python, isolated (-I)", 'Command::new("/usr/bin/python3")' in start and 'cmd.arg("-I")' in start)
check("…with a cleared environment, only who and where it is passed on", ".env_clear()" in start and "locker_env(&name)" in start
      and '.env("PATH", "/usr/bin:/bin")' in start)
env = body(huginn, "fn locker_env(")
check("…nothing that could load other code", not any(k in env for k in ("PYTHONPATH", "LD_PRELOAD", "QT_PLUGIN_PATH", '"PATH"', "QML")))
check("HUGINN_LOCKER is honoured only in a development build", "locker_path(std::env::var(\"HUGINN_LOCKER\").ok(), cfg!(debug_assertions))" in start
      and "chosen.filter(|_| dev)" in huginn)
locker = (ROOT / "shell/huginn_locker.py").read_text()
check("the lock screen finds its own modules when run isolated", "sys.path.insert(0, str(HERE))" in locker)

# ================================================================ NF-2: who may use the bus
for name, what in (("windows", "Windows"), ("overview_do", "OverviewDo"), ("space_do", "SpaceDo"), ("set_glass", "SetGlass"),
                   ("dock_layout", "DockLayout"), ("window_do", "WindowDo"), ("activate_app", "ActivateApp"),
                   ("window_action", "WindowAction"), ("blank", "Blank"), ("set_pointer", "SetPointer"),
                   ("set_keyboard_layout", "SetKeyboardLayout"), ("pause_shortcuts", "PauseShortcuts"),
                   ("night_light", "NightLight"), ("judge_colour", "JudgeColour")):
    b = body(dbus, f"async fn {name}(")
    check(f"{what}: only for Sunna's own programs", b and f'allowed(conn, &hdr, "{what}")' in b, name)
for name in ("idle_time", "locked", "lock", "frame_stats", "displays", "keyboard_layout"):
    check(f"{name} stays open (it only reads, or locks)", f"    fn {name}(&self" in dbus)

# ================================================================ R3-1, R3-2: the hardware colour path
colour = body(udev, "fn colour(&mut self)")
check("off the hardware path, the degamma curve is taken off", "clear_degamma(drm, *crtc);" in colour
      and colour.find("clear_degamma(drm, *crtc);") < colour.find("drm.set_gamma("))
clear = body(udev, "fn clear_degamma<")
check("…set to nothing when it's set, and its blob freed", '"DEGAMMA_LUT"' in clear and "drm.set_property(crtc, h, 0)" in clear
      and 'remove(&("hw-degamma", key))' in clear)
hw = body(udev, "fn hw_profile<")
check("a profile that can't all be set: what was set is taken off again", "for (prop, _, kind) in &sets[..i]" in hw
      and "drm.set_property(crtc, *prop, 0)" in hw)

# ================================================================ R3-3: extended linear
check("extended linear is accepted only as scRGB (sRGB primaries, reference 80)",
      "tf == Tf::ExtLinear && !(prim == Primaries::SRGB && lum.2 == 80)" in color and "failed(data_init, image_description" in color)
check("…and only scRGB is drawn as it", "self.tf == Tf::ExtLinear && self.prim == Primaries::SRGB && self.lum.2 == 80" in color
      and "is_some_and(|(d, _)| d.is_scrgb())" in color)

# ================================================================ XWayland and maximising
check("XWayland's window manager asked for when there's none: no panic", "fn xwm_state(&mut self, _xwm: XwmId) -> Option<&mut X11Wm>" in x11
      and ".expect(" not in body(x11, "fn xwm_state("))
uses = []
for f in SMITHAY.rglob("*.rs"):
    for line in f.read_text().splitlines():
        if "xwm_state(" in line and "fn xwm_state" not in line and not line.strip().startswith("//"):
            uses.append(line.strip())
check("…each place Smithay asks lets go when there's none", uses and all(u.startswith("let Some(xwm)") or u.endswith(")?;") for u in uses), uses)
mx = body(xdg, "fn maximize_request(")
check("a minimised window asking to be maximised: maximised where it waits", "self.huginn.minimised" in mx
      and "self.huginn.minimised[i].1 = geometry.loc" in mx and "State::Maximized" in mx)
check("…not brought forward by its own asking", "activate_window" not in mx)

# ================================================================ the ready-built compositor
import huginn_osupdate as o  # noqa: E402
note = (ROOT / "prebuilt/huginn-compositor.for").read_text()
check("the ready-built compositor is for exactly these sources", o.tree_hash(ROOT / "compositor", ROOT / "third_party/smithay") in note)
print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
