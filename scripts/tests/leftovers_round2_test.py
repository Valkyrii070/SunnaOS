"""The everyday apps' leftovers, second part (2026-12-05): Files, Archives and Photos, Terminal, the framework's shared
pieces, and the Tier-2 apps (Books, Calendar, Clock, Contacts, Feeds, Podcasts, Weather, Maps, Games, Monitor, Money).
    python3 leftovers_round2_test.py <kit root>"""
import datetime as dt, json, os, shutil, subprocess, sys, tempfile, time, zipfile
ROOT = sys.argv[1] if len(sys.argv) > 1 else "."
if os.geteuid() == 0:
    sys.exit("not as root: this writes and removes files")
home = tempfile.mkdtemp(prefix="lo2try-")
os.environ.update(HOME=home, QT_QPA_PLATFORM="offscreen", XDG_DATA_HOME=home + "/.local/share", XDG_STATE_HOME=home + "/.local/state",
                  XDG_CONFIG_HOME=home + "/.config", XDG_CACHE_HOME=home + "/.cache", XDG_RUNTIME_DIR=tempfile.mkdtemp(prefix="lo2run-"))
sys.path[:0] = [ROOT + "/apps", ROOT + "/shell"]
from pathlib import Path
from PySide6.QtGui import QGuiApplication
app = QGuiApplication([])
KIT = Path(ROOT).resolve()

ok = fail = 0


def check(what, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
    else:
        fail += 1
        print("FAIL", what, extra)


import huginn_app as happ

# ============================================================================================ Files
d = Path(home) / "names"
d.mkdir()
(d / "archive.tar.gz").write_text("x")
check("a second archive.tar.gz is “archive 2.tar.gz”, not “archive.tar 2.gz” (F-9)", happ.free_name(d, "archive.tar.gz").name == "archive 2.tar.gz")
(d / "real").mkdir()
os.symlink(d / "real", d / "link.tar.gz")
check("a link to a folder keeps its ending in a new name (F-8)", happ.free_name(d, "link.tar.gz").name == "link 2.tar.gz")
src_app = (KIT / "apps/huginn_app.py").read_text()
src_files = (KIT / "apps/huginn_app_files.py").read_text()
check("a Replace that fails part-way puts back what was there (F-2)", "def put_back()" in src_files and "left = put_back()" in src_files and "put_aside(target)" in src_files)
check("staging names are new each time, so a file of yours can't be the staging file (F-6)", '.{secrets.token_hex(4)}.huginn-part' in src_files and 'open(part, "xb")' in src_files)
check("Compress keeps links and says what it left out (F-3)", "kept as links" in src_files and "info.external_attr = (0o120777 << 16)" in src_files)
check("undoing a trash whose name was taken says so (F-5)", "is taken where it came from, so it stays in the Trash" in src_files)
import huginn_vcs as vcs
check("Perforce names: @ # * % written as Perforce reads them (F-4)", vcs.p4_escape("notes@2x#1*%.png") == "notes%402x%231%2A%25.png")

# ============================================================================================ Archives
z = Path(home) / "links.zip"
with zipfile.ZipFile(z, "w") as zf:
    zf.writestr("proj/real.txt", "hello")
    for name, to in (("proj/inside", "real.txt"), ("proj/outside", "../../../etc/passwd")):
        info = zipfile.ZipInfo(name)
        info.create_system = 3
        info.external_attr = 0o120777 << 16
        zf.writestr(info, to)
ar = happ.Archives(z) if "target" in happ.Archives.__init__.__code__.co_varnames or happ.Archives.__init__.__code__.co_argcount > 1 else happ.Archives()
if getattr(ar, "_path", None) is None and hasattr(ar, "open"):
    ar.open(str(z))
ar.extract("")
out = Path(home) / "links"
check("a zipped link pointing inside comes out as a link (A-5)", (out / "proj/inside").is_symlink() and (out / "proj/inside").read_text() == "hello",
      sorted(str(p.relative_to(out)) for p in out.rglob("*")) if out.exists() else "nothing unpacked")
check("…one pointing outside is left out", not os.path.lexists(out / "proj/outside"))

# ============================================================================================ Photos
from PIL import Image
pic = Path(home) / "Pictures" / "beach.jpg"
pic.parent.mkdir(parents=True)
img = Image.new("RGB", (40, 30), "orange")
ex = img.getexif()
ex[0x8825] = {1: "N", 2: (59.0, 54.0, 0.0)}
ex[0x010F] = "Camera Maker"
img.save(pic, exif=ex.tobytes())
sent = happ.without_place(str(pic))
check("a picture mailed goes without where it was taken (P-4)", sent != str(pic) and 0x8825 not in Image.open(sent).getexif(), sent)
check("…the picture itself is unchanged", 0x8825 in Image.open(pic).getexif())
plain = Path(home) / "Pictures" / "plain.png"
Image.new("RGB", (8, 8)).save(plain)
check("…and one with no location goes as it is", happ.without_place(str(plain)) == str(plain))
src_photos = (KIT / "apps/huginn_app_photos.py").read_text()
check("Photos watches its folders (P-6)", "self._watch.directoryChanged.connect" in src_photos and "def _rescan" in src_photos)
from huginn_app_thumbs import FileThumb
thumbs = Path(home) / ".cache/huginn/thumbs"
FileThumb().requestImage(str(plain), None, None)
made = list(thumbs.glob("*.png"))
check("thumbnails are private (P-7)", len(made) == 1 and made[0].stat().st_mode & 0o777 == 0o600 and thumbs.stat().st_mode & 0o777 == 0o700, made)
unused = thumbs / "unused.png"
unused.write_bytes(made[0].read_bytes())
long_ago = time.time() - 31 * 86400
os.utime(unused, (long_ago, long_ago))
FileThumb()                                                  # (Files starting clears out what hasn't been looked at)
check("…and go after 30 days unused (F-07)", not unused.exists() and made[0].exists())

# ============================================================================================ Terminal
check("a program's title is plain text (T6)", happ.plain_title("ok\x1b]0;‮evil\x07") == "ok]0;evil")
from PySide6.QtCore import Qt
check("Ctrl+] and Ctrl+\\ reach the program (T8)", happ.CTRL_PUNCT[Qt.Key_BracketRight.value] == 0x1D and happ.CTRL_PUNCT[Qt.Key_Backslash.value] == 0x1C)
src_terminal = (KIT / "apps/huginn_app_terminal.py").read_text()
check("only a leading -- is taken off a command (T4)", 'self._run = run[1:] if run[:1] == ["--"] else run' in src_terminal)
r = subprocess.run(["sh", str(KIT / "config/overlay/usr/bin/huginn-terminal"), "--workdir"], capture_output=True, text=True, timeout=10)
check("a --workdir with nothing after it is an error, not a loop for ever (T3)", r.returncode == 2 and "needs a folder" in r.stderr)
check("closing a tab hangs up on its whole session (T5)", "os.getsid(int(entry.name)) == leader" in src_terminal)

# ============================================================================================ the framework
import huginn_recent as rec
cfg = Path(home) / ".config/kdeglobals"
cfg.parent.mkdir(parents=True, exist_ok=True)
cfg.write_text("[RecentDocuments]\nUseRecent=false\n")
(Path(home) / "Documents").mkdir(exist_ok=True)
(Path(home) / "Documents/report.txt").write_text("x")
check("recent files off: none shown either (F-08)", not rec.remembering() and rec.latest() == [] and rec.for_app(["writer"], ["text/plain"]) == [])
cfg.unlink()
import huginn_clipboard as hc
hc.DIR.mkdir(parents=True, exist_ok=True)
victim = Path(home) / "Documents/keep.txt"
victim.write_text("mine")
(hc.DIR / "index.json").write_text(json.dumps([{"id": "x", "kind": "text", "file": "../../../Documents/keep.txt", "hash": "h", "at": time.time()}]))
check("the clipboard's index can't name a file outside its store (F-14)", hc.entries() == [] and victim.exists())
import huginn_extra as hx
check("this computer's own addresses aren't fetched on a feed's say-so (Feeds F-1, Podcasts P-1)",
      not hx.reachable_host("http://localhost:631/") and not hx.reachable_host("http://127.0.0.1/feed") and not hx.reachable_host("http://169.254.169.254/latest"))
check("…the web is", hx.reachable_host("https://example.org/feed.xml"))
check("a crash of an app's own is kept (F-10)", "sys.excepthook = keep_crash" in src_app)
check("--shot says when its picture wasn't saved (F-16)", "the picture couldn't be saved" in src_app)

# ============================================================================================ Tier 2
import huginn_alarms as al
cfgdir = Path(home) / ".config/huginn"
cfgdir.mkdir(parents=True, exist_ok=True)
now = dt.datetime.now().replace(second=0, microsecond=0)
when = now - dt.timedelta(minutes=40)
al.write({"alarms": [{"id": "a1", "time": when.strftime("%H:%M"), "on": True, "label": "Wake up"}], "cities": [], "rang": {}})
got = al.missed(now)
check("an alarm missed while asleep is said, once (CK-2)", got == [(when.strftime("%H:%M"), "Wake up")] and al.missed(now) == [], got)
check("…and a one-off turns off", not al.read()["alarms"][0]["on"])
import huginn_store  # noqa: E402
before, al.LOCK_WAIT = al.path().read_bytes(), 0.2
with huginn_store.locked(al.path()):                               # (another program is changing the alarms)
    try:
        al.change(lambda d: d["alarms"].clear())
        held = False
    except huginn_store.Busy:
        held = al.path().read_bytes() == before
al.change(lambda d: d["alarms"].clear())
check("alarm changes are locked against each other (CK-1)", held and al.read()["alarms"] == [])
import huginn_more as hm
cards = hm.read_vcards("BEGIN:VCARD\nVERSION:3.0\nFN:Astrid Berg\nADR;TYPE=home:;;Storgata 1;Tromsø;;9008;Norway\nADR;TYPE=work:;;Kaia 2;Tromsø;;9008;Norway\n"
                       "URL:https://one.example\nURL:https://two.example\nEND:VCARD\n")
check("a second address and site are kept for export (CT-1)", any("Kaia 2" in x for x in cards[0]["extra"]) and any("two.example" in x for x in cards[0]["extra"]), cards[0])
check("…and written back out", "Kaia 2" in hm.write_vcards(cards) and "two.example" in hm.write_vcards(cards))
src_extra = (KIT / "apps/huginn_extra.py").read_text()
check("an EPUB's parts are measured before they're unpacked (B-2)", "z.getinfo(name).file_size > most" in src_extra)
check("Books keeps its place whole (B-1)", "huginn_store.write_json(self._file, self._state, mode=0o600)" in src_extra)
src_calendar = (KIT / "apps/huginn_app_calendar.py").read_text()
check("a big calendar is imported whole or not at all (CAL-4)", "read_bytes()[:5_000_000]" not in src_calendar and "over 50 MB: nothing was added" in src_calendar)
import huginn_monitor as mon
check("Monitor never pauses the desktop's own parts (MO-1)", "huginn-compositor" in mon.Monitor.NEVER_PAUSED if hasattr(mon, "Monitor") else
      "NEVER_PAUSED" in (KIT / "apps/huginn_monitor.py").read_text())
check("GE-Proton's download can't be larger than its release says (G-1)", "larger than the release says" in (KIT / "apps/huginn_games.py").read_text())
check("Maps' places are yours alone (M-2)", 'huginn_store.write_json(self._file, {"places": self._saved, "miles": self._miles, "view": self._view}, mode=0o600)' in src_extra)
check("Feeds' store is yours alone (F-4)", 'huginn_store.write_json(self._file, {"feeds": self._feeds, "items": self._items, "size": self._size}, mode=0o600)' in (KIT / "apps/huginn_feeds.py").read_text())
import huginn_money as money
m = money.Money(demo=True) if "demo" in money.Money.__init__.__code__.co_varnames else None
if m is not None:
    cat = next(c for c in money.CATEGORIES if c not in money.NOT_SPENDING)
    m.setBudget(cat, "50")
    m.setBudget(cat, "-50")
    check("a budget of -50 takes it away, not 50 (Money M9)", cat not in m._budgets, m._budgets.get(cat))

print(f"{ok} passed, {fail} failed")
shutil.rmtree(home, ignore_errors=True)
sys.exit(1 if fail else 0)
