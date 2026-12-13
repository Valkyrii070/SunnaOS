"""Hostile tests for Picker.save as used by Flipbook (Animate.qml) and Easel (EaselPlaces.qml / Easel.qml).

Probes stale callbacks after switching documents, vanished target folders, target becoming a symlink or
directory after "Replace", read-only folders, odd filenames, cancel/problem paths, and hostile portal URIs.

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/picker_save_hostile_test.py .
"""
import fcntl
import os
import shutil
import sys
import tempfile
import time
import traceback
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("run this as an ordinary user")

home = Path(tempfile.mkdtemp(prefix="picker-save-hostile-"))
for sub in ("config", "cache", "data", "Documents", "Pictures", "Videos", "rt"):
    (home / sub).mkdir(parents=True, exist_ok=True)
os.chmod(home / "rt", 0o700)
os.environ.update(
    HOME=str(home),
    XDG_CONFIG_HOME=str(home / "config"),
    XDG_CACHE_HOME=str(home / "cache"),
    XDG_DATA_HOME=str(home / "data"),
    XDG_RUNTIME_DIR=str(home / "rt"),
    QT_QPA_PLATFORM="offscreen",
    DBUS_SESSION_BUS_ADDRESS=f"unix:path={home}/none",
)
ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
sys.path[:0] = [str(ROOT / "apps"), str(ROOT / "shell")]

from PySide6.QtCore import QCoreApplication, QObject, QUrl, Slot  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtQml import QJSValue, QQmlApplicationEngine, QQmlExpression, qmlContext, qmlRegisterType  # noqa: E402

import huginn_animate as ha  # noqa: E402
import huginn_easel_ui as eu  # noqa: E402
import huginn_live  # noqa: E402
import huginn_picker as hp  # noqa: E402
import huginn_shell as sh  # noqa: E402

app = QGuiApplication([])
qmlRegisterType(ha.AnimStage, "Huginn.Animate", 1, 0, "AnimStage")
qmlRegisterType(eu.EaselView, "Huginn.Easel", 1, 0, "EaselView")

ok_count = 0
failures = []


def check(name, cond, extra=""):
    global ok_count
    if cond:
        ok_count += 1
        print(f"ok   {name}", flush=True)
    else:
        failures.append((name, extra))
        print(f"FAIL {name}   {extra}", flush=True)


def until(pred, seconds=10.0):
    end = time.monotonic() + seconds
    while not pred() and time.monotonic() < end:
        QCoreApplication.processEvents()
        time.sleep(0.005)
    return bool(pred())


class DeferredPicker(QObject):
    """Stand-in Picker whose save() queues the callback so tests can mutate disk or open another doc first."""

    def __init__(self):
        super().__init__()
        self.pending = []

    @Slot(str, "QVariantList", QJSValue)
    def open(self, title, filters, done):
        self.pending.append(("open", title, filters, done))

    @Slot(str, "QVariantList", QJSValue)
    def openMany(self, title, filters, done):
        self.pending.append(("openMany", title, filters, done))

    @Slot(str, QJSValue)
    def openFolder(self, title, done):
        self.pending.append(("openFolder", title, [], done))

    @Slot(str, str, "QVariantList", QJSValue)
    def save(self, title, suggested, kinds, done):
        self.pending.append(("save", title, suggested, kinds, done))

    def answer_last_save(self, path: str, problem: str = ""):
        assert self.pending and self.pending[-1][0] == "save", self.pending
        entry = self.pending.pop()
        done = entry[-1]
        if done.isCallable():
            done.call([path, problem])
        QCoreApplication.processEvents()


_KEEP = []  # keep context objects alive until engines tear down


def load_qml(qml_name: str, backend, app_key: str, providers=None):
    eng = QQmlApplicationEngine()
    warns = []
    eng.warnings.connect(lambda ws: warns.extend(str(w.toString()) for w in ws))
    for pid, prov in (providers or {}).items():
        eng.addImageProvider(pid, prov)
        _KEEP.append(prov)
    picker = DeferredPicker()
    _, settings, theme = sh.make_theme(True, False, None, persist=False, app=app_key)
    live = huginn_live.LiveReport(qml_name, quiet=True)
    _KEEP.extend((settings, theme, live, picker, backend))
    ctx = eng.rootContext()
    ctx.setContextProperty("Backend", backend)
    ctx.setContextProperty("Theme", theme)
    ctx.setContextProperty("Settings", settings)
    ctx.setContextProperty("Picker", picker)
    ctx.setContextProperty("LiveIsland", live)
    ctx.setContextProperty("Mpris", None)
    ctx.setContextProperty("demo", False)
    ctx.setContextProperty("startPage", "")
    ctx.setContextProperty("startHidden", True)
    ctx.setContextProperty("osLogo", "")
    eng.addImportPath(str(ROOT / "apps" / "qml"))
    eng.load(QUrl.fromLocalFile(str(ROOT / "apps" / "qml" / qml_name)))
    QCoreApplication.processEvents()
    root = eng.rootObjects()[0] if eng.rootObjects() else None
    return eng, root, picker, warns


def test_picker_saved_path_hostile_uris():
    """huginn_picker.saved_path rejects hostile URIs, pipes, folders, and missing parents."""
    d = home / "picker-uri-dir"
    d.mkdir()
    fifo = d / "pipe.hanim"
    os.mkfifo(fifo)
    sub = d / "subdir.hanim"
    sub.mkdir()
    for label, uris in (
        ("empty list", []),
        ("multiple uris", [f"file://{d}/a.hanim", f"file://{d}/b.hanim"]),
        ("http address", ["http://example.com/a.hanim"]),
        ("remote file host", ["file://otherhost/tmp/a.hanim"]),
        ("query string", [f"file://{d}/a.hanim?x=1"]),
        ("fragment", [f"file://{d}/a.hanim#frag"]),
        ("dot-dot traversal", [f"file://{d}/../escape.hanim"]),
        ("invalid UTF-8 percent bytes", [f"file://{d}/bad%ff.hanim"]),
        ("NUL byte", [f"file://{d}/bad%00.hanim"]),
        ("named pipe", [f"file://{fifo}"]),
        ("directory", [f"file://{sub}"]),
        ("vanished parent folder", [f"file://{d}/no_such_dir/a.hanim"]),
    ):
        refused = False
        try:
            hp.saved_path(uris)
        except hp.BadPlace:
            refused = True
        check(f"picker.saved_path refuses {label}", refused, (label, uris))


def test_flipbook_picker_save_hostile():
    """Hostile Picker.save scenarios in Flipbook (Animate.qml saveAs + Animate.saveAs)."""
    work = home / "flipbook-work"
    work.mkdir()
    an = ha.Animate(demo=False)
    said = []
    an.said.connect(lambda m, b: said.append((m, b)))
    eng, win, picker, warns = load_qml("Animate.qml", an, "animate")
    check("flipbook: Animate.qml loads cleanly", win is not None and not warns, warns)

    # Create and save Animation A
    an.newDoc()
    doc_a = work / "AnimA.hanim"
    check("flipbook: initial AnimA saved", an.saveAs(str(doc_a), True) and doc_a.is_file())
    doc_a_before = doc_a.read_bytes()

    # Create Animation B on disk
    an.newDoc()
    doc_b = work / "AnimB.hanim"
    an._doc["title"] = "Second Animation"
    check("flipbook: initial AnimB saved", an.saveAs(str(doc_b), True) and doc_b.is_file())

    # 1. Cancel and portal problem leave everything untouched
    said.clear()
    win.saveAs()
    picker.answer_last_save("", "")
    check("flipbook: cancelled Picker.save changes nothing and emits no error", not said and an._path == doc_b, (said, an._path))

    said.clear()
    win.saveAs()
    picker.answer_last_save("", "The Save window stopped before you chose a place, so nothing was saved.")
    check("flipbook: portal problem shows toast and changes nothing",
          an._path == doc_b, (an._path,))

    # 2. Stale callback: Picker.save answer arrives AFTER another animation was opened
    an.open(str(doc_a))
    said.clear()
    stale_target = work / "stale_overwrite.hanim"
    stale_target.write_text("KEEP-ORIGINAL", encoding="utf-8")
    win.saveAs()
    an.open(str(doc_b))
    picker.answer_last_save(str(stale_target), "")
    check(
        "flipbook: stale Picker.save after opening another animation does not overwrite target",
        stale_target.read_text(encoding="utf-8") == "KEEP-ORIGINAL" and an._path == doc_b,
        (stale_target.read_text(encoding="utf-8"), an._path),
    )

    # Also test stale callback after newDoc()
    stale_new = work / "stale_after_new.hanim"
    win.saveAs()
    an.newDoc()
    picker.answer_last_save(str(stale_new), "")
    check(
        "flipbook: stale Picker.save after newDoc() does not write target",
        not stale_new.exists(),
        stale_new.exists(),
    )

    # 3. Target folder vanished after Picker.save: refused without recreating folder, unsaved work stays open & dirty
    an.open(str(doc_a))
    an._dirty = True
    said.clear()
    vanished = work / "vanished_dir"
    vanished.mkdir()
    vanished_target = vanished / "gone.hanim"
    win.saveAs()
    shutil.rmtree(vanished)
    picker.answer_last_save(str(vanished_target), "")
    check(
        "flipbook: vanished folder after Picker.save refuses without recreating folder and keeps unsaved work open",
        not vanished.exists() and bool(said) and said[-1][1] is True and an._path == doc_a and an._dirty,
        (vanished.exists(), said, an._path, an._dirty),
    )

    # 4. Target became a live symlink to an outside file after Replace: refused, outside untouched, no '2' copy
    an.open(str(doc_a))
    an._dirty = True
    said.clear()
    outside_victim = home / "flipbook_victim.txt"
    outside_victim.write_text("VICTIM-UNTOUCHED", encoding="utf-8")
    link_target = work / "became_link.hanim"
    link_target.write_text("old", encoding="utf-8")
    win.saveAs()
    link_target.unlink()
    link_target.symlink_to(outside_victim)
    picker.answer_last_save(str(link_target), "")
    check(
        "flipbook: target replaced by live symlink refuses cleanly, never modifies outside target or writes '2' copy",
        outside_victim.read_text(encoding="utf-8") == "VICTIM-UNTOUCHED"
        and not (work / "became_link 2.hanim").exists()
        and bool(said) and said[-1][1] is True and an._path == doc_a and an._dirty
        and not list(work.glob("*.saving*")),
        (outside_victim.read_text(encoding="utf-8"), sorted(p.name for p in work.iterdir()), said, an._path, an._dirty),
    )

    # 5. Target became a broken symlink pointing outside after Replace: refused, no outside file, no '2' copy
    an.open(str(doc_a))
    an._dirty = True
    said.clear()
    outside_ghost = home / "flipbook_ghost.hanim"
    broken_link = work / "became_broken_link.hanim"
    broken_link.write_text("old", encoding="utf-8")
    win.saveAs()
    broken_link.unlink()
    broken_link.symlink_to(outside_ghost)
    picker.answer_last_save(str(broken_link), "")
    check(
        "flipbook: target replaced by broken symlink refuses cleanly, never creates outside file or '2' copy",
        not outside_ghost.exists() and not (work / "became_broken_link 2.hanim").exists()
        and bool(said) and said[-1][1] is True and an._path == doc_a and an._dirty,
        (outside_ghost.exists(), sorted(p.name for p in work.iterdir()), said, an._path, an._dirty),
    )

    # 6. Target became a folder after Replace: refused with plain error, folder untouched, no '2' copy, still unsaved
    an.open(str(doc_a))
    an._dirty = True
    said.clear()
    dir_target = work / "became_dir.hanim"
    dir_target.write_text("old", encoding="utf-8")
    win.saveAs()
    dir_target.unlink()
    dir_target.mkdir()
    (dir_target / "inside.txt").write_text("keep", encoding="utf-8")
    picker.answer_last_save(str(dir_target), "")
    check(
        "flipbook: target replaced by folder refuses with plain error, does not write '2' copy, keeps unsaved work open",
        dir_target.is_dir() and (dir_target / "inside.txt").read_text(encoding="utf-8") == "keep"
        and not (work / "became_dir 2.hanim").exists()
        and bool(said) and said[-1][1] is True and an._path == doc_a and an._dirty,
        (sorted(p.name for p in work.iterdir()), said, an._path, an._dirty),
    )

    # 7. Target became a named pipe (FIFO) after Replace: refused immediately, no '2' copy, still unsaved
    an.open(str(doc_a))
    an._dirty = True
    said.clear()
    fifo_target = work / "became_fifo.hanim"
    fifo_target.write_text("old", encoding="utf-8")
    win.saveAs()
    fifo_target.unlink()
    os.mkfifo(fifo_target)
    picker.answer_last_save(str(fifo_target), "")
    check(
        "flipbook: target replaced by named pipe refuses cleanly without hanging or writing '2' copy",
        not (work / "became_fifo 2.hanim").exists()
        and bool(said) and said[-1][1] is True and an._path == doc_a and an._dirty,
        (sorted(p.name for p in work.iterdir()), said, an._path, an._dirty),
    )

    # After refusal, the unsaved animation can immediately be saved somewhere valid
    elsewhere = work / "saved_elsewhere.hanim"
    said.clear()
    win.saveAs()
    picker.answer_last_save(str(elsewhere), "")
    check(
        "flipbook: after refusal, unsaved animation stays open and can be saved elsewhere",
        elsewhere.is_file() and an._path == elsewhere and not an._dirty and not said,
        (elsewhere.is_file(), an._path, an._dirty, said),
    )

    # Flipbook's own default folder (Videos/Flipbook) is still created automatically when missing
    own_dir = an._docs_dir()
    shutil.rmtree(own_dir, ignore_errors=True)
    an.newDoc()
    an._dirty = True
    check(
        "flipbook: own default folder is still created when missing on plain save()",
        an.save() and own_dir.is_dir() and an._path is not None and an._path.parent == own_dir,
        (own_dir.is_dir(), an._path),
    )

    # 8. Target folder read-only -> plain error, original untouched, no leftover
    an.open(str(doc_a))
    doc_a_before = doc_a.read_bytes()
    said.clear()
    ro_dir = work / "readonly_dir"
    ro_dir.mkdir()
    ro_target = ro_dir / "ro.hanim"
    win.saveAs()
    os.chmod(ro_dir, 0o500)
    try:
        picker.answer_last_save(str(ro_target), "")
        check(
            "flipbook: read-only destination refuses with plain error and leaves original untouched",
            not ro_target.exists() and bool(said) and said[-1][1] is True
            and an._path == doc_a and doc_a.read_bytes() == doc_a_before,
            (said, an._path),
        )
    finally:
        os.chmod(ro_dir, 0o700)

    # 8. Target locked by another window -> refused cleanly, existing content untouched
    an.open(str(doc_a))
    said.clear()
    locked_target = work / "locked_other.hanim"
    locked_target.write_text("LOCKED-CONTENT", encoding="utf-8")
    lock_file = work / ".locked_other.hanim.lock"
    lfd = os.open(str(lock_file), os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(lfd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        win.saveAs()
        picker.answer_last_save(str(locked_target), "")
        check(
            "flipbook: Replace on file locked by another window refuses and keeps file untouched",
            locked_target.read_text(encoding="utf-8") == "LOCKED-CONTENT"
            and bool(said) and said[-1][1] is True and an._path == doc_a,
            (locked_target.read_text(encoding="utf-8"), said, an._path),
        )
    finally:
        os.close(lfd)

    win.close()
    del eng
    QCoreApplication.processEvents()


def test_easel_picker_save_hostile():
    """Hostile Picker.save scenarios in Easel (EaselPlaces.qml + Easel.qml + keepAs/exportAs)."""
    work = home / "easel-work"
    work.mkdir()
    eb = eu.Easel(demo=False)
    said = []
    eb.said.connect(lambda m, b: said.append((m, b)))
    eng, win, picker, warns = load_qml("Easel.qml", eb, "easel")
    check("easel: Easel.qml loads cleanly", win is not None and not warns, warns)

    # Create Picture A (red) and Picture B (blue)
    eb.newDoc(32, 32, "#ff0000")
    pic_a = work / "PicA.easel"
    check("easel: initial PicA saved", eb.saveAs(str(pic_a)) and pic_a.is_file())
    pic_a_before = pic_a.read_bytes()

    eb.newDoc(32, 32, "#0000ff")
    pic_b = work / "PicB.easel"
    check("easel: initial PicB saved", eb.saveAs(str(pic_b)) and pic_b.is_file())

    def wait_easel():
        eb._wait_saves()
        QCoreApplication.processEvents()

    # 1. Cancel and portal problem
    said.clear()
    win.saveAs(None)
    picker.answer_last_save("", "")
    wait_easel()
    check("easel: cancelled Picker.save changes nothing", eb.doc.path == str(pic_b) and not said, (eb.doc.path, said))

    # 2. Stale savePicture answer arrives AFTER another picture was opened
    eb.open(str(pic_a))
    said.clear()
    stale_easel = work / "stale_pic.easel"
    stale_easel.write_text("DO-NOT-OVERWRITE", encoding="utf-8")
    win.saveAs(None)
    eb.open(str(pic_b))
    picker.answer_last_save(str(stale_easel), "")
    wait_easel()
    check(
        "easel: stale savePicture after opening another picture refuses and keeps target untouched",
        stale_easel.read_text(encoding="utf-8") == "DO-NOT-OVERWRITE" and eb.doc.path == str(pic_b),
        (stale_easel.read_text(encoding="utf-8"), eb.doc.path),
    )

    # 3. Stale exportPicture answer arrives AFTER another picture was opened
    eb.open(str(pic_a))
    stale_png = work / "stale_export.png"
    stale_png.write_text("KEEP-PNG", encoding="utf-8")
    QQmlExpression(qmlContext(win), win, 'places.exportPicture("png", function (p) { Backend.exportAs(p, 90) })').evaluate()
    eb.open(str(pic_b))
    picker.answer_last_save(str(stale_png), "")
    wait_easel()
    check(
        "easel: stale exportPicture after opening another picture refuses and keeps target untouched",
        stale_png.read_text(encoding="utf-8") == "KEEP-PNG",
        stale_png.read_text(encoding="utf-8"),
    )

    # 4. Stale savePicture answer arrives AFTER closing the picture
    eb.open(str(pic_a))
    stale_closed = work / "stale_closed.easel"
    stale_closed.write_text("KEEP-CLOSED", encoding="utf-8")
    win.saveAs(None)
    eb.closeDoc()
    picker.answer_last_save(str(stale_closed), "")
    wait_easel()
    check(
        "easel: stale savePicture after closeDoc refuses and keeps target untouched",
        stale_closed.read_text(encoding="utf-8") == "KEEP-CLOSED" and eb.doc is None,
        (stale_closed.read_text(encoding="utf-8"), eb.doc),
    )

    # 5. Target folder vanished after Picker.save (savePicture AND exportPicture for every format)
    eb.open(str(pic_a))
    eb.addLayer("pixel")
    said.clear()
    vanished_e = work / "vanished_easel"
    vanished_e.mkdir()
    vanished_easel_file = vanished_e / "gone.easel"
    win.saveAs(None)
    shutil.rmtree(vanished_e)
    picker.answer_last_save(str(vanished_easel_file), "")
    wait_easel()
    check(
        "easel: vanished folder on savePicture refuses without recreating folder and keeps unsaved work open",
        not vanished_e.exists() and bool(said) and said[-1][1] is True
        and eb.doc is not None and eb.doc.path == str(pic_a) and eb.dirty,
        (vanished_e.exists(), said, eb.doc.path if eb.doc else None, eb.dirty),
    )

    # After vanished-folder refusal, unsaved picture can still be saved somewhere valid
    elsewhere_ez = work / "easel_saved_elsewhere.easel"
    said.clear()
    win.saveAs(None)
    picker.answer_last_save(str(elsewhere_ez), "")
    wait_easel()
    check(
        "easel: after vanished-folder refusal, unsaved picture can be saved elsewhere",
        elsewhere_ez.is_file() and eb.doc.path == str(elsewhere_ez) and not eb.dirty,
        (elsewhere_ez.is_file(), eb.doc.path, eb.dirty, said),
    )

    for ext in ("png", "svg", "pdf", "psd", "ora"):
        eb.open(str(pic_a))
        eb.addLayer("pixel")
        said.clear()
        vanished_p = work / f"vanished_export_{ext}"
        vanished_p.mkdir()
        vanished_exp_file = vanished_p / f"gone.{ext}"
        QQmlExpression(qmlContext(win), win, f'places.exportPicture("{ext}", function (p) {{ Backend.exportAs(p, 90) }})').evaluate()
        shutil.rmtree(vanished_p)
        picker.answer_last_save(str(vanished_exp_file), "")
        wait_easel()
        check(
            f"easel: vanished folder on exportPicture (.{ext}) refuses without recreating folder and keeps work unsaved",
            not vanished_p.exists() and bool(said) and said[-1][1] is True and eb.doc is not None and eb.dirty,
            (ext, vanished_p.exists(), said, eb.dirty),
        )

    # Easel's own recovery folder is still created on demand when missing
    shutil.rmtree(eu.RECOVERY, ignore_errors=True)
    eb.open(str(pic_a))
    eb.addLayer("pixel")
    eb._autosave()
    wait_easel()
    check(
        "easel: own recovery folder is still created when missing during autosave",
        eu.RECOVERY.is_dir() and bool(list(eu.RECOVERY.glob("*.easel"))),
        (eu.RECOVERY.is_dir(), list(eu.RECOVERY.glob("*")) if eu.RECOVERY.is_dir() else []),
    )

    # 6. Target became a live symlink pointing outside after Replace (.easel AND .png/.svg/.pdf/.psd/.ora)
    outside_victim = home / "easel_victim.txt"
    outside_victim.write_text("EASEL-VICTIM-SAFE", encoding="utf-8")
    eb.open(str(pic_a))
    link_ez = work / "link_art.easel"
    link_ez.write_text("old", encoding="utf-8")
    win.saveAs(None)
    link_ez.unlink()
    link_ez.symlink_to(outside_victim)
    picker.answer_last_save(str(link_ez), "")
    wait_easel()
    check(
        "easel: savePicture on target replaced by symlink never modifies outside victim",
        outside_victim.read_text(encoding="utf-8") == "EASEL-VICTIM-SAFE"
        and not list(work.glob("*.saving*")),
        (outside_victim.read_text(encoding="utf-8"), sorted(p.name for p in work.iterdir())),
    )

    for ext in ("png", "svg", "pdf", "psd", "ora"):
        eb.open(str(pic_a))
        link_exp = work / f"link_exp.{ext}"
        link_exp.write_text("old", encoding="utf-8")
        QQmlExpression(qmlContext(win), win, f'places.exportPicture("{ext}", function (p) {{ Backend.exportAs(p, 90) }})').evaluate()
        link_exp.unlink()
        link_exp.symlink_to(outside_victim)
        picker.answer_last_save(str(link_exp), "")
        wait_easel()
        check(
            f"easel: exportPicture (.{ext}) on target replaced by symlink never modifies outside victim",
            outside_victim.read_text(encoding="utf-8") == "EASEL-VICTIM-SAFE"
            and not list(work.glob("*.saving*")),
            (ext, outside_victim.read_text(encoding="utf-8")),
        )

    # 6. Target became a folder after Replace (.easel AND .png)
    eb.open(str(pic_a))
    said.clear()
    dir_ez = work / "became_dir.easel"
    dir_ez.write_text("old", encoding="utf-8")
    win.saveAs(None)
    dir_ez.unlink()
    dir_ez.mkdir()
    (dir_ez / "keep.txt").write_text("keep", encoding="utf-8")
    picker.answer_last_save(str(dir_ez), "")
    wait_easel()
    check(
        "easel: savePicture on target replaced by folder refuses with plain error and leaves folder & original intact",
        dir_ez.is_dir() and (dir_ez / "keep.txt").read_text(encoding="utf-8") == "keep"
        and bool(said) and said[-1][1] is True and eb.doc.path == str(pic_a)
        and not list(work.glob("*.saving*")),
        (said, eb.doc.path, sorted(p.name for p in work.iterdir())),
    )

    eb.open(str(pic_a))
    said.clear()
    dir_png = work / "became_dir.png"
    dir_png.write_text("old", encoding="utf-8")
    QQmlExpression(qmlContext(win), win, 'places.exportPicture("png", function (p) { Backend.exportAs(p, 90) })').evaluate()
    dir_png.unlink()
    dir_png.mkdir()
    (dir_png / "keep.txt").write_text("keep", encoding="utf-8")
    picker.answer_last_save(str(dir_png), "")
    wait_easel()
    check(
        "easel: exportPicture on target replaced by folder refuses with plain error and leaves no temp file",
        dir_png.is_dir() and (dir_png / "keep.txt").read_text(encoding="utf-8") == "keep"
        and bool(said) and said[-1][1] is True and not list(work.glob("*.saving*")),
        (said, sorted(p.name for p in work.iterdir())),
    )

    # 7. Read-only folder -> plain error, original untouched, no leftover
    eb.open(str(pic_a))
    said.clear()
    ro_e = work / "ro_easel"
    ro_e.mkdir()
    ro_file = ro_e / "cant.easel"
    win.saveAs(None)
    os.chmod(ro_e, 0o500)
    try:
        picker.answer_last_save(str(ro_file), "")
        wait_easel()
        check(
            "easel: read-only folder refuses with plain error and leaves original intact",
            not ro_file.exists() and bool(said) and said[-1][1] is True
            and eb.doc.path == str(pic_a) and pic_a.read_bytes() == pic_a_before,
            (said, eb.doc.path),
        )
    finally:
        os.chmod(ro_e, 0o700)

    # 8. Uppercase .EASEL extension accepted or cleanly refused?
    eb.open(str(pic_a))
    said.clear()
    upper_ez = work / "UPPER.EASEL"
    win.saveAs(None)
    picker.answer_last_save(str(upper_ez), "")
    wait_easel()
    check(
        "easel: uppercase .EASEL filename handled without silently appending .easel",
        not (work / "UPPER.EASEL.easel").exists(),
        (upper_ez.exists(), (work / "UPPER.EASEL.easel").exists(), said),
    )

    win.close()
    del eng
    QCoreApplication.processEvents()


try:
    for fn in (
        test_picker_saved_path_hostile_uris,
        test_flipbook_picker_save_hostile,
        test_easel_picker_save_hostile,
    ):
        try:
            fn()
        except Exception:
            traceback.print_exc()
            failures.append((fn.__name__, "unhandled exception"))
finally:
    shutil.rmtree(home, ignore_errors=True)

print(f"\n{ok_count} passed, {len(failures)} failed")
sys.exit(1 if failures else 0)
