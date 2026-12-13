"""System Open window (Picker) migration and untrusted-file checks (backlog 154).

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/picker_open_safe_test.py .
"""
import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("not as root: this writes and removes files")

tmp = Path(tempfile.mkdtemp(prefix="b154-picker-"))
home = tmp / "home"
for sub in ("Documents", "Downloads", "Desktop", "Pictures", "c", "d", "cache", "rt"):
    (home / sub).mkdir(parents=True)
os.chmod(home / "rt", 0o700)
os.environ.update(
    HOME=str(home),
    XDG_CONFIG_HOME=str(home / "c"),
    XDG_DATA_HOME=str(home / "d"),
    XDG_CACHE_HOME=str(home / "cache"),
    XDG_RUNTIME_DIR=str(home / "rt"),
    QT_QPA_PLATFORM="offscreen",
)
sys.path[:0] = [str(ROOT / "apps"), str(ROOT / "shell")]

from PySide6.QtCore import QCoreApplication, QObject, QUrl, Slot  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtQml import QJSValue, QQmlApplicationEngine  # noqa: E402

app = QGuiApplication([])

ok = fail = 0


def check(what, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
        print("ok  ", what)
    else:
        fail += 1
        print("FAIL", what, extra)


class StubPicker(QObject):
    """Records Picker calls from QML and returns canned paths without needing a D-Bus portal."""

    def __init__(self, engine):
        super().__init__()
        self.engine = engine
        self.calls = []
        self.next_paths = []

    def _run(self, kind, title, filters, done):
        self.calls.append((kind, title, filters))
        if done is not None and done.isCallable():
            done.call([self.engine.toScriptValue(list(self.next_paths))])

    @Slot(str, "QVariantList", QJSValue)
    def open(self, title, filters, done):
        self._run("open", title, filters, done)

    @Slot(str, "QVariantList", QJSValue)
    def openMany(self, title, filters, done):
        self._run("openMany", title, filters, done)

    @Slot(str, QJSValue)
    def openFolder(self, title, done):
        self._run("openFolder", title, [], done)


def load_page(qml_name: str, backend, *, app_key: str = "", demo: bool = False):
    import huginn_live
    import huginn_shell as sh
    eng = QQmlApplicationEngine()
    warnings = []
    eng.warnings.connect(lambda ws: warnings.extend(str(w.toString()) for w in ws))
    picker = StubPicker(eng)
    key = app_key or qml_name.removesuffix(".qml").lower()
    _, settings, theme = sh.make_theme(True, False, None, persist=False, app=key)
    live = huginn_live.LiveReport(qml_name, quiet=True)
    ctx = eng.rootContext()
    ctx.setContextProperty("Backend", backend)
    ctx.setContextProperty("Theme", theme)
    ctx.setContextProperty("Settings", settings)
    ctx.setContextProperty("Picker", picker)
    ctx.setContextProperty("LiveIsland", live)
    ctx.setContextProperty("Mpris", None)
    ctx.setContextProperty("demo", demo)
    ctx.setContextProperty("startPage", "")
    ctx.setContextProperty("startHidden", True)
    ctx.setContextProperty("osLogo", "")
    eng.addImportPath(str(ROOT / "apps" / "qml"))
    eng.load(QUrl.fromLocalFile(str(ROOT / "apps" / "qml" / qml_name)))
    QCoreApplication.processEvents()
    win = eng.rootObjects()[0] if eng.rootObjects() else None
    eng._refs = (settings, theme, live, picker)
    return eng, win, picker, warnings


try:
    # ====================================================================================== 1. Fonts
    import huginn_fonts as hf
    hf.MINE = home / "d" / "fonts"
    hf.STATE = home / "d" / "huginn" / "fonts.json"

    check("fonts: old fileChoices() backend helper is removed", not hasattr(hf.Fonts, "fileChoices"))

    fonts_qml = (ROOT / "apps" / "qml" / "Fonts.qml").read_text(encoding="utf-8")
    check("fonts: QML uses Picker.open and has no fileChoices list",
          "Picker.open(" in fonts_qml and "fileChoices" not in fonts_qml)

    fb = hf.Fonts(demo=False)
    eng, win, picker, warns = load_page("Fonts.qml", fb, demo=False)
    check("fonts: Fonts.qml loads cleanly", win is not None and not warns, warns)

    # Cancel (empty paths) changes nothing
    picker.next_paths = []
    win.addFonts()
    QCoreApplication.processEvents()
    check("fonts: addFonts opens Picker with font filters and cancel changes nothing",
          len(picker.calls) == 1 and picker.calls[0][0] == "open"
          and any("*.ttf" in str(f) for f in picker.calls[0][2])
          and not fb.trying,
          (picker.calls, fb.trying))

    # Demo mode does not touch portal
    fb_demo = hf.Fonts(demo=True)
    eng_d, win_d, picker_d, warns_d = load_page("Fonts.qml", fb_demo, demo=True)
    win_d.addFonts()
    QCoreApplication.processEvents()
    check("fonts: --demo addFonts works without calling Picker",
          win_d is not None and not warns_d and len(picker_d.calls) == 0,
          (warns_d, picker_d.calls))

    # Choosing a real system font loads preview via Picker
    sys_ttf = next(Path("/usr/share/fonts").rglob("*.ttf"), None)
    if sys_ttf is not None:
        picker.next_paths = [str(sys_ttf)]
        win.addFonts()
        QCoreApplication.processEvents()
        check("fonts: choosing a font via Picker opens Try preview",
              bool(fb.trying.get("family")), fb.trying)
        fb.stopTrying()

    # Hostile / invalid files: plain error message and MINE stays clean
    before_mine = sorted(p.name for p in hf.MINE.rglob("*")) if hf.MINE.exists() else []
    bad_dir = tmp / "a_folder"
    bad_dir.mkdir()
    empty_ttf = tmp / "empty.ttf"
    empty_ttf.write_bytes(b"")
    wrong_ext = tmp / "notes.txt"
    wrong_ext.write_text("not a font", encoding="utf-8")
    corrupt_ttf = tmp / "broken.ttf"
    corrupt_ttf.write_bytes(b"NOT-A-FONT-HEADER-123456")
    huge_ttf = tmp / "huge.ttf"
    with open(huge_ttf, "wb") as fh:
        os.truncate(fh.fileno(), hf.MAX_FONT_BYTES + 4096)
    bad_zip = tmp / "corrupt.zip"
    bad_zip.write_bytes(b"not a zip archive")
    no_font_zip = tmp / "nofonts.zip"
    with zipfile.ZipFile(no_font_zip, "w") as z:
        z.writestr("readme.txt", "hello")
    bomb_zip = tmp / "bomb.zip"
    with zipfile.ZipFile(bomb_zip, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("huge.ttf", b"\x00" * (hf.MAX_FONT_BYTES + 1024 * 1024))

    for label, candidate in (
        ("missing", str(tmp / "nope.ttf")),
        ("directory", str(bad_dir)),
        ("empty", str(empty_ttf)),
        ("wrong extension", str(wrong_ext)),
        ("corrupt ttf", str(corrupt_ttf)),
        ("huge ttf", str(huge_ttf)),
        ("corrupt zip", str(bad_zip)),
        ("zip with no fonts", str(no_font_zip)),
        ("zip bomb", str(bomb_zip)),
    ):
        err_try = fb.tryFile(candidate)
        err_inst = fb.install(candidate)
        check(f"fonts: rejects {label} with plain error and no state change",
              bool(err_try) and bool(err_inst) and not fb.trying,
              (label, err_try, err_inst, fb.trying))

    after_mine = sorted(p.name for p in hf.MINE.rglob("*")) if hf.MINE.exists() else []
    check("fonts: hostile inputs leave MINE unchanged", before_mine == after_mine, (before_mine, after_mine))
    win.close()
    win_d.close()
    del eng, eng_d
    QCoreApplication.processEvents()
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print(f"{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
