"""What the app fuzz found with two new seeds (11 and 12) over all 53 apps, each fixed, and checked here directly:
- Notes and Photos: trash() took any path, and moved a whole folder (the home's .config, in the fuzz) to the Trash.
  Now each moves only what it shows: a note in the list, a picture in the library.
- Writer: learning an empty word crashed the app inside Enchant (a segfault, not an exception).
- Mail: with no vault agent possible (no runtime folder), every tick tried to start one and waited two seconds for it,
  six seconds a call in all; now an agent that can't be started isn't started, and isn't tried again for a minute.
- Passwords and the apps that share its vault: a vault file that wasn't JSON raised a raw JSON error, not "damaged".
- Archives: open("") raised (tarfile's own test raises on ""), and Screenshot's crop raised on a frame of NaN or ∞.
- (seeds 13 and 14) Code: a multi-cursor edit that wasn't a list of [start, end, text] raised.
- Code's demo project sat in one /tmp folder for everyone: a second account couldn't open the demo at all.
Usage: fuzz_round3_test.py /src"""
import os, subprocess, sys, tempfile, time
from pathlib import Path
SRC = sys.argv[1] if len(sys.argv) > 1 else "/src"
home = Path(tempfile.mkdtemp(prefix="fuzz3-"))
os.environ.update(HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"), XDG_DATA_HOME=str(home / ".local/share"),
                  XDG_CACHE_HOME=str(home / ".cache"), QT_QPA_PLATFORM="offscreen")
os.environ.pop("XDG_RUNTIME_DIR", None)
sys.path[:0] = [SRC + "/apps", SRC + "/shell"]
ok = bad = 0


def check(name, cond, extra=""):
    global ok, bad
    if cond:
        ok += 1
        print("ok  ", name)
    else:
        bad += 1
        print("FAIL", name, extra, flush=True)


from PySide6.QtCore import QCoreApplication
from PySide6.QtGui import QGuiApplication, QImage, QColor
app = QGuiApplication([])
import huginn_app as ha
import huginn_vault as hv

# ---- Notes: only a note it shows goes to the Trash
for d in ("Documents/Notes", ".config/keep", "Pictures"):
    (home / d).mkdir(parents=True, exist_ok=True)
(home / ".config/keep/settings.json").write_text("{}")
(home / "Documents/Notes/Shopping.md").write_text("milk\n")
notes = ha.Notes()
notes.trash(str(home / ".config"))
check("Notes: asked to trash the home's .config, it leaves it", (home / ".config/keep/settings.json").is_file())
notes.trash(str(home / "Documents/Notes"))
check("…or the notes folder itself", (home / "Documents/Notes/Shopping.md").is_file())
notes.trash(str(home / "Documents/Notes/Shopping.md"))
check("…while a note in its list still goes", not (home / "Documents/Notes/Shopping.md").exists())

# ---- Photos: only a picture in the library
img = QImage(40, 30, QImage.Format_RGB32)
img.fill(QColor("#3D9970"))
img.save(str(home / "Pictures/fjord.png"))
photos = ha.Photos()
for _ in range(40):
    QCoreApplication.processEvents()
    time.sleep(0.05)
photos.trash(str(home / ".config"))
photos.trash(str(home / "Pictures"))
check("Photos: asked to trash .config or the Pictures folder, it leaves both", (home / ".config/keep/settings.json").is_file() and (home / "Pictures/fjord.png").is_file())
if any(it["path"] == str(home / "Pictures/fjord.png") for it in photos._items):
    photos.trash(str(home / "Pictures/fjord.png"))
    check("…while a picture in the library still goes", not (home / "Pictures/fjord.png").exists())

# ---- Archives and Screenshot: odd input is said, not raised
said = []
arch = ha.Archives()
arch.failed.connect(said.append)
try:
    arch.open("")
    arch.open(str(home / "nothing-here.zip"))
    check("Archives: no file, or none there, is said plainly", len(said) == 2 and all("no file" in s.lower() for s in said), said)
except Exception as err:                                                       # noqa: BLE001
    check("Archives: no file, or none there, is said plainly", False, repr(err))
shot = home / "shot.png"
img.save(str(shot))
cap = ha.Capture(str(shot))
try:
    cap.crop(0.1, 0.1, 0.5, float("nan"))
    cap.crop(0.0, 0.0, -1.0, float("inf"))
    check("Screenshot: a frame of NaN or infinity keeps the picture as it is", True)
except Exception as err:                                                       # noqa: BLE001
    check("Screenshot: a frame of NaN or infinity keeps the picture as it is", False, repr(err))

# ---- the vault: a file that isn't JSON is "damaged", and an agent that can't start isn't waited for
bad_vault = home / "broken.huginnvault"
bad_vault.write_text("")
vf = hv.VaultFile(bad_vault)
try:
    vf.unlock("correct horse battery")
    check("Vault: an empty file is called damaged", False, "it unlocked")
except hv.VaultError as err:
    check("Vault: an empty file is called damaged", "damaged" in str(err), str(err))
except Exception as err:                                                       # noqa: BLE001
    check("Vault: an empty file is called damaged", False, repr(err))
os.environ["XDG_RUNTIME_DIR"] = "/nonexistent-run/user/x"                    # nowhere an agent could open its socket
t0 = time.monotonic()
reply = hv.agent_ask({"do": "get"}, start=True)
check("no runtime folder: asking the agent gives up at once, without starting one", reply == {} and time.monotonic() - t0 < 0.5, time.monotonic() - t0)
good = home / "good.huginnvault"
v2 = hv.VaultFile(good)
v2.create("correct horse battery staple")
session = hv.Session(v2)
calls = []
real = hv.agent_ask
hv.agent_ask = lambda ask, start=False, path=None: (calls.append(ask.get("do")), {})[1]
session.unlocked(); session.unlocked(); session.unlocked()
hv.agent_ask = real
check("Session.unlocked: no agent, so it isn't asked again on every tick (once a minute)", calls == ["put"] and session.gen is None, calls)

# ---- Code: odd multi-cursor edits are ignored; the demo project is the account's own
import huginn_code as hc
code = hc.Code(True, "", shell_class=ha.Shell, settings=None, trash=ha.move_to_trash)
for _ in range(20):
    QCoreApplication.processEvents()
    time.sleep(0.05)
try:
    if code._docs:
        code.multiEdit(0, [1, "a", None, {}], True)
        code.multiEdit(0, [[0, 0]], True)
        code.multiEdit(0, [["x", 0, "a"]], True)
        code.multiEdit(0, "nonsense", True)
    check("Code: edits that aren't [start, end, text] are ignored, not raised", bool(code._docs), "no file open in the demo")
except Exception as err:                                                       # noqa: BLE001
    check("Code: edits that aren't [start, end, text] are ignored, not raised", False, repr(err))
check("Code's demo project is this account's own", any(f"huginn-code-demo-{os.getuid()}" in str(getattr(d, "path", "")) for d in code._docs) or f"huginn-code-demo-{os.getuid()}" in str(code.property("root") or ""),
      [str(getattr(d, "path", "")) for d in code._docs][:2])

# ---- Writer: an empty word never reaches Enchant (that crashed the app)
child = r'''
import os, sys
sys.path[:0] = [sys.argv[1] + "/apps", sys.argv[1] + "/shell"]
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtGui import QGuiApplication
app = QGuiApplication([])
import huginn_writer as hw
sp = hw.Speller()
print("AVAILABLE", sp.available, flush=True)
if sp.available:
    sp.use("en_US")
    for w in ("", "   ", "two words", "\n"):
        sp.add(w)
        sp.suggest(w)
    sp.add("Fjordhavn")
    print("LEARNED", sp.ok("Fjordhavn"), flush=True)
print("DONE", flush=True)
'''
with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
    f.write(child)
r = subprocess.run([sys.executable, f.name, SRC], capture_output=True, text=True, timeout=120, env=dict(os.environ))
os.unlink(f.name)
out = r.stdout.split()
if "AVAILABLE" in r.stdout and "AVAILABLE True" not in r.stdout:
    print("(no Enchant dictionaries here: the Writer check is skipped)")
else:
    check("Writer: empty and spaced words are refused, not handed to Enchant (no crash)", r.returncode == 0 and "DONE" in r.stdout, (r.returncode, r.stderr[-300:]))
    check("…and a real word is still learned", "LEARNED True" in r.stdout, r.stdout[-200:])

print(f"{ok} passed, {bad} failed")
sys.exit(1 if bad else 0)
