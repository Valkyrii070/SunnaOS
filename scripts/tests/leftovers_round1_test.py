"""The everyday apps' leftovers (2026-12-05): backups that can be checked, the Remote Desktop viewer's fingerprint,
demo isolation, phone notices and texts, clipboard age, Privacy's history, Settings' checks, Machines and Devices limits,
and the game-lighting server's token.
    python3 leftovers_round1_test.py <kit root>"""
import json, os, shutil, stat, sys, tempfile, time
ROOT = sys.argv[1] if len(sys.argv) > 1 else "."
if os.geteuid() == 0:
    sys.exit("not as root: this writes and removes files")
home = tempfile.mkdtemp(prefix="lotry-")
os.environ.update(HOME=home, QT_QPA_PLATFORM="offscreen", XDG_DATA_HOME=home + "/.local/share", XDG_STATE_HOME=home + "/.local/state",
                  XDG_CONFIG_HOME=home + "/.config", XDG_CACHE_HOME=home + "/.cache", XDG_RUNTIME_DIR=tempfile.mkdtemp(prefix="lorun-"))
sys.path[:0] = [ROOT + "/apps", ROOT + "/shell"]
from pathlib import Path
from PySide6.QtGui import QGuiApplication
app = QGuiApplication([])

ok = fail = 0


def check(what, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
    else:
        fail += 1
        print("FAIL", what, extra)


# ============================================================================================ backups
import huginn_more as hm
src, dest = Path(home) / "Stuff", Path(home) / "Drive"
(src / "sub").mkdir(parents=True)
dest.mkdir()
(src / "a.txt").write_text("alpha")
(src / "sub" / "b.txt").write_text("beta")
os.chmod(src / "a.txt", 0o640)
r = hm.run_backup(src, str(dest))
check("a backup runs", r["ok"], r)
bk = Path(r["path"])
sums = hm.read_sums(bk)
check("each file's sum is written down with the backup", set(sums) == {"a.txt", "sub/b.txt"}, sums)
check("the file's mode is kept beside its sum", sums.get("a.txt", [None, 0])[1] & 0o777 == 0o640, sums)
check("a backed-up file can't be changed by accident (read-only)", not os.stat(bk / "a.txt").st_mode & 0o222)
c = hm.check_backup(bk)
check("a sound backup checks out", c["checked"] == 2 and not c["changed"] and not c["gone"], c)
os.chmod(bk / "sub" / "b.txt", 0o644)
(bk / "sub" / "b.txt").write_text("bitrot")
(bk / "a.txt").unlink()
c = hm.check_backup(bk)
check("a file gone bad is found", c["changed"] == ["sub/b.txt"], c)
check("a file gone missing is found", c["gone"] == ["a.txt"], c)
time.sleep(1.1)
r2 = hm.run_backup(src, str(dest))
check("the next backup still has sums for files it shared", set(hm.read_sums(Path(r2["path"]))) == {"a.txt", "sub/b.txt"}, r2)

# ============================================================================================ the Remote Desktop viewer
import huginn_sharing as hs
args = hs.viewer_args("10.0.0.5", 3389, "astrid", "pw", False, pin="ab" * 32)
cert = next((a for a in args if a.startswith("/cert:")), "")
check("a known computer is held to its fingerprint, not trusted on first sight (SH-1)", "fingerprint:sha256:" in cert and "tofu" not in cert, cert)
check("an unknown computer is still asked about", "tofu" in next((a for a in hs.viewer_args("h", 3389, "u", "p", False) if a.startswith("/cert:")), ""))
check("the fingerprint is shown short enough to compare", len(hs.short_print("AB" * 32).replace(" ", "")) <= 20)

# ============================================================================================ demo isolation
import huginn_app as happ
n = happ.Notes(None, demo=True)
check("Notes' demo isn't your Notes folder (F-01)", not str(n._folder).startswith(home), n._folder)
p = happ.Photos(None, demo=True)
check("Photos' demo isn't your Pictures (F-01)", not str(p._folder).startswith(home), p._folder)

# ============================================================================================ phone
import huginn_phoned as hp
check("phone notices show what they say unless turned off", hp.previews_on())
hp.PREFS.parent.mkdir(parents=True, exist_ok=True)
hp.PREFS.write_text(json.dumps({"previews": False}))
check("turned off, they don't (PHONE-5)", not hp.previews_on())
hp.PREFS.write_text("{broken")
check("a damaged setting shows them (the safe way round for a phone you own)", hp.previews_on())


class FakeLink:
    def __init__(self):
        self.texts = {}
        self.viewed = 0

    def _texts_view(self):
        self.viewed += 1


fake = FakeLink()
dev = type("D", (), {"id": "d1"})()
hp.Core._texts_got(fake, dev, {"messages": [{"thread_id": 1, "_id": 9, "body": "", "date": 5, "type": 1, "read": 0,
                                            "addresses": [{"address": "+4799"}], "attachments": [{"mime_type": "image/jpeg"}]}]})
msg = fake.texts["d1"][1]["messages"][9]
check("a picture sent by MMS is said, not an empty bubble (MSG-7)", "picture" in msg["body"], msg)
check("its read state comes from the phone (MSG-6)", msg["read"] is False, msg)

# ============================================================================================ clipboard history
import huginn_clipboard as hc
old, new = time.time() - 40 * 86400, time.time()
rows = [{"file": "n.txt", "at": new}, {"file": "o.txt", "at": old}, {"file": "p.txt", "at": old, "pinned": True}]
kept = [r["file"] for r in hc._trim(rows)]
check("something copied over a month ago goes (it stayed for ever)", kept == ["n.txt", "p.txt"], kept)

# ============================================================================================ Privacy
import huginn_privacy as hpr
hpr.STATE.mkdir(parents=True, exist_ok=True)
now = time.time()
hpr.LOG.write_text(json.dumps({"what": "camera", "app": "A", "start": now - 60, "end": now - 50}) + "\n" + '{"what": "mic", "end": 1' + "\n")
hpr.prune(now)
check("one damaged line no longer stops the pruning for good (PR-3)", hpr.LOG.read_text().count("\n") == 1, hpr.LOG.read_text())
hpr.record({"what": "microphone", "app": "B", "start": now - 5, "end": now - 1})
check("the history is yours alone (PR-2)", stat.S_IMODE(os.stat(hpr.LOG).st_mode) == 0o600, oct(os.stat(hpr.LOG).st_mode))
hpr.NOW.write_text("[]")
pr = hpr.Privacy()
pr.forget()
check("Forget the History forgets “right now” too (PR-1)", not hpr.NOW.exists() and not hpr.LOG.exists())
hpr.record({"what": "camera", "app": "C", "start": now - 3600, "end": time.time() + 1})
got = hpr.read_log(0)
check("a stretch open when it was forgotten counts only from then (PR-1)", got and got[0]["start"] >= int(now) - 1, got)
hpr.record({"what": "camera", "app": "D", "start": now - 3600, "end": now - 1800})
check("one that ended before it was forgotten doesn't come back", all(e["app"] != "D" for e in hpr.read_log(0)))

# ============================================================================================ Settings
import huginn_settings as hse
check("only a Bluetooth address reaches bluetoothctl (SE-6)", hse.MAC.fullmatch("AA:BB:CC:00:11:22") and not hse.MAC.fullmatch("--help"))
import huginn_store as hst
f = Path(home) / "conf" / "power.json"
hst.write_text(f, '{"a": 1}', mode=None)
check("settings files are written whole (SE-4)", json.loads(f.read_text()) == {"a": 1} and not list(f.parent.glob(".*saving")))
src_settings = (Path(ROOT) / "apps/huginn_settings.py").read_text()
helper = (Path(ROOT) / "config/overlay/usr/libexec/huginn-system-settings").read_text()
check("turning the firewall on doesn't wait on a question nobody can answer (SE-2)", '"firewall", "on" if on else "off"' in src_settings
      and "ufw --force enable" in helper and "1714:1764/tcp" in helper)

# ============================================================================================ Machines
import huginn_machines as hma
check("commas in a path are doubled for QEMU (MA-3)", hma.qe("/x/a,format=raw.iso") == "/x/a,,format=raw.iso")
iso = Path(home) / "evil,format=raw.iso"
iso.write_bytes(b"x")
cmd = hma.qemu_command({"id": "m", "name": "M", "kind": "linux", "memory": 2048, "cpus": 2, "iso": str(iso), "network": "nat", "sound": False, "firmware": "bios"},
                       Path(home) / "mfolder", Path(home) / "mrun", False, True)
cd = next((a for a in cmd if a.startswith("id=cd0")), "")
check("an ISO's name adds no options of its own (MA-3)", ",,format=raw.iso" in cd and ",format=raw.iso" not in cd.replace(",,", ""), cd)
mm = hma.Machines(demo=True)
check("memory is kept within what this computer has (MA-4)", mm._fit("memory", 10 ** 7) <= mm._limits["memory"] - 1024 or mm._fit("memory", 10 ** 7) == 1024)
check("processors too", mm._fit("cpus", 999) == mm._limits["cpus"] and mm._fit("cpus", -3) == 1)

# ============================================================================================ lighting
import huginn_lighting as hl
check("the games' config carries this computer's token (DV-2)", hl.gsi_token() in hl.gsi_config("cs2"))
check("the token is yours alone", stat.S_IMODE(os.stat(hl.TOKEN_FILE).st_mode) == 0o600)
import threading, http.client
from http.server import ThreadingHTTPServer
seen = []
hl.Handler.gsi = staticmethod(lambda kind, body: seen.append(kind))
hl.Handler.chroma = hl.Chroma()
try:
    srv = ThreadingHTTPServer(("127.0.0.1", hl.PORT), hl.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
except OSError as err:                                           # (the port taken by a real devices service)
    srv = None
    print("(lighting server not tried here:", err, ")")
if srv:

    def post(body, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", hl.PORT, timeout=5)
        c.request("POST", "/gsi/cs2", json.dumps(body), headers or {})
        return c.getresponse().status

    check("a game message without the token is refused (DV-2)", post({"map": {}}) == 403 and not seen)
    check("one with it gets through", post({"auth": {"token": hl.gsi_token()}, "map": {}}) == 200 and seen == ["cs2"])
    check("a web page can't, even with it (Origin)", post({"auth": {"token": hl.gsi_token()}}, {"Origin": "https://evil.example"}) == 403)
    check("nor through a rebound name (Host)", post({"auth": {"token": hl.gsi_token()}}, {"Host": "evil.example:54235"}) == 403)
    srv.shutdown()

print(f"{ok} passed, {fail} failed")
shutil.rmtree(home, ignore_errors=True)
sys.exit(1 if fail else 0)
