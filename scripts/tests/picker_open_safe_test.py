"""System Open window (Picker) migration and untrusted-file checks (backlog 154).

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/picker_open_safe_test.py .
"""
import asyncio
import os
import shutil
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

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
from PySide6.QtGui import QColor, QGuiApplication, QImage  # noqa: E402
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


_KEEP = []  # keep context objects alive until engines finish tearing down


def load_page(qml_name: str, backend, *, app_key: str = "", demo: bool = False, providers=None):
    import huginn_live
    import huginn_shell as sh
    eng = QQmlApplicationEngine()
    warnings = []
    eng.warnings.connect(lambda ws: warnings.extend(str(w.toString()) for w in ws))
    for pname, prov in (providers or {}).items():
        eng.addImageProvider(pname, prov)
        _KEEP.append(prov)
    picker = StubPicker(eng)
    key = app_key or qml_name.removesuffix(".qml").lower()
    _, settings, theme = sh.make_theme(True, False, None, persist=False, app=key)
    live = huginn_live.LiveReport(qml_name, quiet=True)
    _KEEP.extend((settings, theme, live, picker, backend))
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

    # A failed .zip install with the same name must never delete or overwrite an already-installed font
    keep_dir = hf.MINE / "mypack"
    keep_dir.mkdir(parents=True, exist_ok=True)
    keep_font = keep_dir / "keep.ttf"
    keep_font.write_bytes(b"ORIGINAL-INSTALLED-FONT")
    bad_overwrite_zip = tmp / "mypack.zip"
    with zipfile.ZipFile(bad_overwrite_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("keep.ttf", b"\x00" * (hf.MAX_FONT_BYTES + 1024 * 1024))
    err_overwrite = fb.install(str(bad_overwrite_zip))
    check("fonts: failed .zip with colliding font name keeps already-installed font intact",
          bool(err_overwrite) and keep_font.exists() and keep_font.read_bytes() == b"ORIGINAL-INSTALLED-FONT",
          (err_overwrite, keep_font.exists(), keep_font.read_bytes() if keep_font.exists() else None))
    bad_second_zip = tmp / "mypack.zip"
    with zipfile.ZipFile(bad_second_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("keep.ttf", b"REPLACEMENT-FROM-BAD-ZIP")
        zf.writestr("second.ttf", b"\x00" * (hf.MAX_FONT_BYTES + 1024 * 1024))
    err_second = fb.install(str(bad_second_zip))
    check("fonts: .zip failing on a later entry leaves earlier colliding font untouched",
          bool(err_second) and keep_font.exists() and keep_font.read_bytes() == b"ORIGINAL-INSTALLED-FONT",
          (err_second, keep_font.read_bytes() if keep_font.exists() else None))
    shutil.rmtree(keep_dir, ignore_errors=True)
    win.close()
    win_d.close()
    del eng, eng_d
    QCoreApplication.processEvents()

    # ====================================================================================== 2. Feeds
    import huginn_feeds as hfe
    hfe.DATA_HOME = home / "d" / "huginn"

    check("feeds: old opmlChoices() backend helper is removed", not hasattr(hfe.Feeds, "opmlChoices"))
    feeds_qml = (ROOT / "apps" / "qml" / "Feeds.qml").read_text(encoding="utf-8")
    check("feeds: QML uses Picker.open and has no opmlChoices list",
          "Picker.open(" in feeds_qml and "opmlChoices" not in feeds_qml)

    feb = hfe.Feeds(demo=False)
    feb._timer.stop()
    said_feeds = []
    feb.said.connect(lambda m, w: said_feeds.append((m, w)))
    eng_fe, win_fe, picker_fe, warns_fe = load_page("Feeds.qml", feb, demo=False)
    check("feeds: Feeds.qml loads cleanly", win_fe is not None and not warns_fe, warns_fe)

    # Cancel (empty paths) does nothing
    picker_fe.next_paths = []
    win_fe.importFeeds()
    QCoreApplication.processEvents()
    check("feeds: importFeeds opens Picker with OPML filters and cancel changes nothing",
          len(picker_fe.calls) == 1 and picker_fe.calls[0][0] == "open"
          and any("*.opml" in str(f) for f in picker_fe.calls[0][2])
          and len(feb._feeds) == 0,
          (picker_fe.calls, len(feb._feeds)))

    # --demo works without portal
    feb_demo = hfe.Feeds(demo=True)
    eng_fed, win_fed, picker_fed, warns_fed = load_page("Feeds.qml", feb_demo, demo=True)
    win_fed.importFeeds()
    QCoreApplication.processEvents()
    check("feeds: --demo importFeeds works without calling Picker",
          win_fed is not None and not warns_fed and len(picker_fed.calls) == 0,
          (warns_fed, picker_fed.calls))

    # Valid OPML via Picker imports feeds (mock refresh so no network calls)
    good_opml = tmp / "subs.opml"
    good_opml.write_text(
        '<?xml version="1.0"?><opml version="2.0"><body>'
        '<outline text="Fjord" xmlUrl="https://example.org/rss.xml" htmlUrl="https://example.org"/>'
        '</body></opml>',
        encoding="utf-8",
    )
    picker_fe.next_paths = [str(good_opml)]
    with patch.object(feb, "refresh"):
        win_fe.importFeeds()
        QCoreApplication.processEvents()
    check("feeds: valid OPML via Picker adds feeds",
          len(feb._feeds) == 1 and feb._feeds[0]["url"] == "https://example.org/rss.xml",
          feb._feeds)

    # Hostile OPML files emit plain error and leave feeds unchanged
    empty_opml = tmp / "empty.opml"
    empty_opml.write_bytes(b"")
    huge_opml = tmp / "huge.opml"
    with open(huge_opml, "wb") as fh:
        os.truncate(fh.fileno(), hfe.MAX_OPML_BYTES + 4096)
    xxe_opml = tmp / "xxe.opml"
    xxe_opml.write_text('<?xml version="1.0"?><!DOCTYPE opml [<!ENTITY x SYSTEM "file:///etc/passwd">]><opml/>', encoding="utf-8")
    wrong_xml = tmp / "not_opml.xml"
    wrong_xml.write_text("<html/>", encoding="utf-8")
    broken_xml = tmp / "broken.opml"
    broken_xml.write_bytes(b"\x89PNG\r\n\x1a\nnot-xml")
    no_feeds_opml = tmp / "nofeeds.opml"
    no_feeds_opml.write_text('<opml version="2.0"><body/></opml>', encoding="utf-8")

    before_feeds = list(feb._feeds)
    for label, candidate in (
        ("missing", str(tmp / "nope.opml")),
        ("directory", str(bad_dir)),
        ("empty", str(empty_opml)),
        ("huge", str(huge_opml)),
        ("XXE entity", str(xxe_opml)),
        ("wrong XML root", str(wrong_xml)),
        ("binary/damaged", str(broken_xml)),
        ("OPML with no feeds", str(no_feeds_opml)),
    ):
        said_feeds.clear()
        feb.importOpml(candidate)
        check(f"feeds: rejects {label} with plain error and no state change",
              bool(said_feeds) and said_feeds[-1][1] is True and feb._feeds == before_feeds,
              (label, said_feeds))

    win_fe.close()
    win_fed.close()
    del eng_fe, eng_fed
    QCoreApplication.processEvents()

    # ====================================================================================== 3. Money
    import huginn_money as hmo
    hmo.DATA_HOME = home / "d" / "huginn"

    check("money: old statementChoices() backend helper is removed", not hasattr(hmo.Money, "statementChoices"))
    money_qml = (ROOT / "apps" / "qml" / "Money.qml").read_text(encoding="utf-8")
    check("money: QML uses Picker.open and has no statementChoices list",
          "Picker.open(" in money_qml and "statementChoices" not in money_qml)

    mob = hmo.Money(demo=False)
    said_money = []
    mob.said.connect(lambda m, w: said_money.append((m, w)))
    eng_mo, win_mo, picker_mo, warns_mo = load_page("Money.qml", mob, demo=False)
    check("money: Money.qml loads cleanly", win_mo is not None and not warns_mo, warns_mo)

    # Cancel (empty paths) changes nothing
    picker_mo.next_paths = []
    win_mo.importStatement()
    QCoreApplication.processEvents()
    check("money: importStatement opens Picker with CSV/OFX/QFX filters and cancel changes nothing",
          len(picker_mo.calls) == 1 and picker_mo.calls[0][0] == "open"
          and any("*.csv" in str(f) and "*.ofx" in str(f) for f in picker_mo.calls[0][2])
          and len(mob._txns) == 0 and len(mob._accounts) == 0,
          (picker_mo.calls, len(mob._txns), len(mob._accounts)))

    # --demo works without portal
    mob_demo = hmo.Money(demo=True)
    eng_mod, win_mod, picker_mod, warns_mod = load_page("Money.qml", mob_demo, demo=True)
    win_mod.importStatement()
    QCoreApplication.processEvents()
    check("money: --demo importStatement works without calling Picker",
          win_mod is not None and not warns_mod and len(picker_mod.calls) == 0,
          (warns_mod, picker_mod.calls))

    # Valid CSV via Picker imports transactions
    good_csv = tmp / "bank.csv"
    good_csv.write_text("Date,Description,Amount\n2026-12-01,Nordic Coffee,-4.50\n", encoding="utf-8")
    picker_mo.next_paths = [str(good_csv)]
    win_mo.importStatement()
    QCoreApplication.processEvents()
    check("money: valid CSV via Picker adds transactions",
          len(mob._txns) == 1 and mob._txns[0]["amount"] == -450, mob._txns)

    # Hostile statement files emit plain error and leave accounts/txns unchanged
    empty_csv = tmp / "empty.csv"
    empty_csv.write_bytes(b"")
    huge_csv = tmp / "huge.csv"
    with open(huge_csv, "wb") as fh:
        os.truncate(fh.fileno(), hmo.MAX_STATEMENT_BYTES + 4096)
    bin_file = tmp / "pic.png"
    bin_file.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00")
    junk_csv = tmp / "junk.csv"
    junk_csv.write_text("hello,world\nfoo,bar\n", encoding="utf-8")

    before_txns = list(mob._txns)
    before_accts = list(mob._accounts)
    for label, candidate in (
        ("missing", str(tmp / "nope.csv")),
        ("directory", str(bad_dir)),
        ("empty", str(empty_csv)),
        ("huge", str(huge_csv)),
        ("binary/NUL file", str(bin_file)),
        ("non-statement CSV", str(junk_csv)),
    ):
        said_money.clear()
        mob.importFile(candidate, mob._accounts[0]["id"])
        check(f"money: rejects {label} with plain error and no state change",
              bool(said_money) and said_money[-1][1] is True
              and mob._txns == before_txns and mob._accounts == before_accts,
              (label, said_money))

    win_mo.close()
    win_mod.close()
    del eng_mo, eng_mod
    QCoreApplication.processEvents()

    # ====================================================================================== 4. Scan
    import huginn_scan as hsc
    hsc.DATA = home / "d" / "huginn" / "scan"

    check("scan: old photoChoices() backend helper is removed", not hasattr(hsc.Scan, "photoChoices"))
    scan_qml = (ROOT / "apps" / "qml" / "Scan.qml").read_text(encoding="utf-8")
    check("scan: QML uses Picker.openMany and has no photoChoices grid",
          "Picker.openMany(" in scan_qml and "photoChoices" not in scan_qml)

    scb = hsc.Scan(demo=False)
    said_scan = []
    scb.said.connect(lambda m, w: said_scan.append((m, w)))
    eng_sc, win_sc, picker_sc, warns_sc = load_page("Scan.qml", scb, demo=False, providers={"scan": hsc.ScanImages(scb)})
    check("scan: Scan.qml loads cleanly", win_sc is not None and not warns_sc, warns_sc)

    # Cancel (empty paths) changes nothing
    picker_sc.next_paths = []
    win_sc.addPhotos()
    QCoreApplication.processEvents()
    check("scan: addPhotos opens Picker.openMany with picture filters and cancel changes nothing",
          len(picker_sc.calls) == 1 and picker_sc.calls[0][0] == "openMany"
          and any("*.png" in str(f) and "*.jpg" in str(f) for f in picker_sc.calls[0][2])
          and len(scb._doc["pages"]) == 0,
          (picker_sc.calls, len(scb._doc["pages"])))

    # --demo works without portal
    scb_demo = hsc.Scan(demo=True)
    eng_scd, win_scd, picker_scd, warns_scd = load_page("Scan.qml", scb_demo, demo=True, providers={"scan": hsc.ScanImages(scb_demo)})
    win_scd.addPhotos()
    QCoreApplication.processEvents()
    check("scan: --demo addPhotos works without calling Picker",
          win_scd is not None and not warns_scd and len(picker_scd.calls) == 0,
          (warns_scd, picker_scd.calls))

    # Valid photo via Picker adds a page
    good_pic = tmp / "page1.png"
    im = QImage(160, 220, QImage.Format.Format_RGB888)
    im.fill(QColor("#F4F2EE"))
    im.save(str(good_pic), "PNG")
    picker_sc.next_paths = [str(good_pic)]
    win_sc.addPhotos()
    QCoreApplication.processEvents()
    check("scan: valid photo via Picker adds a page", len(scb._doc["pages"]) == 1, len(scb._doc["pages"]))

    # Hostile files emit plain error and leave pages unchanged
    import huginn_dropin as hdrop
    empty_pic = tmp / "empty.png"
    empty_pic.write_bytes(b"")
    broken_pic = tmp / "broken.png"
    broken_pic.write_bytes(b"NOT-A-VALID-PNG")
    huge_pic = tmp / "huge.png"
    with open(huge_pic, "wb") as fh:
        os.truncate(fh.fileno(), hdrop.MOST_PICTURE_BYTES + 4096)

    before_pages = len(scb._doc["pages"])
    for label, candidate in (
        ("missing", str(tmp / "nope.png")),
        ("empty", str(empty_pic)),
        ("damaged PNG", str(broken_pic)),
        ("huge file", str(huge_pic)),
        ("text file", str(wrong_ext)),
    ):
        said_scan.clear()
        scb.addFiles([candidate])
        check(f"scan: rejects {label} with plain error and no state change",
              bool(said_scan) and said_scan[-1][1] is True and len(scb._doc["pages"]) == before_pages,
              (label, said_scan))

    # Mix of valid and unreadable pictures reports how many couldn't be read
    said_scan.clear()
    scb.addFiles([str(good_pic), str(broken_pic), str(empty_pic)])
    check("scan: mixed batch adds valid pages and reports how many couldn't be read",
          len(scb._doc["pages"]) == before_pages + 1 and bool(said_scan)
          and "2" in said_scan[-1][0] and "couldn't be read" in said_scan[-1][0],
          (len(scb._doc["pages"]), said_scan))

    # Folder with more than MAX_PHOTO_BATCH (64) pictures reports how many were left out
    tiny_pic = tmp / "tiny.png"
    im_tiny = QImage(24, 24, QImage.Format.Format_RGB888)
    im_tiny.fill(QColor("#F4F2EE"))
    im_tiny.save(str(tiny_pic), "PNG")
    tiny_bytes = tiny_pic.read_bytes()
    many_dir = tmp / "many_pages"
    many_dir.mkdir()
    for i in range(hsc.MAX_PHOTO_BATCH + 3):
        (many_dir / f"p{i:03d}.png").write_bytes(tiny_bytes)
    before_many = len(scb._doc["pages"])
    said_scan.clear()
    scb.addFiles([str(many_dir)])
    check("scan: batch over 64 adds 64 pages and says how many were left out",
          len(scb._doc["pages"]) == before_many + hsc.MAX_PHOTO_BATCH and bool(said_scan)
          and "3" in said_scan[-1][0] and "left out" in said_scan[-1][0],
          (len(scb._doc["pages"]) - before_many, said_scan))

    win_sc.close()
    win_scd.close()
    del eng_sc, eng_scd
    QCoreApplication.processEvents()

    # ====================================================================================== 5. Messages
    import huginn_messages as hmsg
    hmsg.HOME = home / "d" / "huginn" / "messages"

    check("messages: old fileChoices() backend helper is removed", not hasattr(hmsg.Messages, "fileChoices"))
    msg_qml = (ROOT / "apps" / "qml" / "Messages.qml").read_text(encoding="utf-8")
    check("messages: QML uses Picker.open and has no fileChoices list",
          "Picker.open(" in msg_qml and "fileChoices" not in msg_qml)

    mgb = hmsg.Messages(demo=False)
    mgb._open = "!room1:example.org"
    said_msg = []
    mgb.said.connect(lambda m, w: said_msg.append((m, w)))
    eng_mg, win_mg, picker_mg, warns_mg = load_page("Messages.qml", mgb, demo=False)
    check("messages: Messages.qml loads cleanly", win_mg is not None and not warns_mg, warns_mg)

    # Cancel (empty paths) does nothing
    picker_mg.next_paths = []
    with patch.object(mgb, "sendFile") as mock_send:
        win_mg.chooseFile()
        QCoreApplication.processEvents()
        check("messages: chooseFile opens Picker and cancel changes nothing",
              len(picker_mg.calls) == 1 and picker_mg.calls[0][0] == "open" and mock_send.call_count == 0,
              (picker_mg.calls, mock_send.call_count))

    # --demo works without portal
    mgb_demo = hmsg.Messages(demo=True)
    eng_mgd, win_mgd, picker_mgd, warns_mgd = load_page("Messages.qml", mgb_demo, demo=True)
    win_mgd.chooseFile()
    QCoreApplication.processEvents()
    check("messages: --demo chooseFile works without calling Picker",
          win_mgd is not None and not warns_mgd and len(picker_mgd.calls) == 0,
          (warns_mgd, picker_mgd.calls))

    # Choosing a file via Picker calls Backend.sendFile(path)
    sample_doc = tmp / "hello.txt"
    sample_doc.write_text("hi", encoding="utf-8")
    picker_mg.next_paths = [str(sample_doc)]
    with patch.object(mgb, "sendFile") as mock_send:
        win_mg.chooseFile()
        QCoreApplication.processEvents()
        check("messages: choosing a file via Picker forwards path to Backend.sendFile",
              mock_send.call_count == 1 and mock_send.call_args[0][0] == str(sample_doc),
              mock_send.call_args)

    # Hostile files emit plain error and do not start an upload, and read_file runs off the main thread
    bg_loop = asyncio.new_event_loop()
    bg_thread = threading.Thread(target=bg_loop.run_forever, daemon=True)
    bg_thread.start()
    fake_client = SimpleNamespace(rooms={}, olm=None, upload=AsyncMock(), room_send=AsyncMock())
    mgb._loop = bg_loop
    mgb._client = fake_client

    def wait_msg_done():
        deadline = time.monotonic() + 3.0
        while (mgb._busy or not said_msg) and time.monotonic() < deadline:
            QCoreApplication.processEvents()
            time.sleep(0.01)
        QCoreApplication.processEvents()

    huge_msg = tmp / "huge_attach.bin"
    with open(huge_msg, "wb") as fh:
        os.truncate(fh.fileno(), hmsg.FILE_LIMIT + 4096)
    empty_msg = tmp / "empty_attach.bin"
    empty_msg.write_bytes(b"")
    main_tid = threading.get_ident()
    read_tids = []
    real_read_file = hdrop.read_file

    def tracked_read_file(path, most):
        read_tids.append(threading.get_ident())
        return real_read_file(path, most)

    with patch.object(hdrop, "read_file", side_effect=tracked_read_file):
        for label, candidate in (
            ("missing", str(tmp / "nope.bin")),
            ("directory", str(bad_dir)),
            ("empty", str(empty_msg)),
            ("over 100 MB", str(huge_msg)),
        ):
            said_msg.clear()
            fake_client.upload.reset_mock()
            fake_client.room_send.reset_mock()
            mgb.sendFile(candidate)
            wait_msg_done()
            check(f"messages: rejects {label} with plain error and no upload",
                  bool(said_msg) and said_msg[-1][1] is True
                  and fake_client.upload.call_count == 0 and fake_client.room_send.call_count == 0
                  and mgb._busy == "",
                  (label, said_msg, fake_client.upload.call_count, mgb._busy))

    check("messages: sendFile reads file off the main (window) thread",
          len(read_tids) >= 4 and all(tid != main_tid for tid in read_tids),
          (main_tid, read_tids))

    win_mg.close()
    win_mgd.close()
    del eng_mg, eng_mgd
    QCoreApplication.processEvents()

    # ====================================================================================== 6. Mail
    import huginn_mail as hmail
    hmail.DATA_HOME = home / "d" / "huginn"
    hmail.MAIL_HOME = hmail.DATA_HOME / "mail"

    check("mail: old attachChoices() backend helper is removed", not hasattr(hmail.Mail, "attachChoices"))
    mail_qml = (ROOT / "apps" / "qml" / "Mail.qml").read_text(encoding="utf-8")
    check("mail: QML uses Picker.openMany and has no attachChoices popup",
          "Picker.openMany(" in mail_qml and "attachChoices" not in mail_qml)

    mlb = hmail.Mail(demo=False)
    eng_ml, win_ml, picker_ml, warns_ml = load_page("Mail.qml", mlb, demo=False)
    check("mail: Mail.qml loads cleanly", win_ml is not None and not warns_ml, warns_ml)

    def js_list(value):
        """Convert a QML JS array property (QJSValue or list) into a Python list."""
        raw = value.toVariant() if hasattr(value, "toVariant") else value
        return list(raw) if raw else []

    # Cancel (empty paths) attaches nothing
    picker_ml.next_paths = []
    win_ml.chooseAttachments()
    QCoreApplication.processEvents()
    check("mail: chooseAttachments opens Picker.openMany and cancel changes nothing",
          len(picker_ml.calls) == 1 and picker_ml.calls[0][0] == "openMany"
          and len(js_list(win_ml.property("files"))) == 0,
          (picker_ml.calls, js_list(win_ml.property("files"))))

    # --demo works without portal
    mlb_demo = hmail.Mail(demo=True)
    eng_mld, win_mld, picker_mld, warns_mld = load_page("Mail.qml", mlb_demo, demo=True)
    win_mld.chooseAttachments()
    QCoreApplication.processEvents()
    check("mail: --demo chooseAttachments works without calling Picker",
          win_mld is not None and not warns_mld and len(picker_mld.calls) == 0,
          (warns_mld, picker_mld.calls))

    # Choosing valid files via Picker attaches them without reading file content
    att1 = tmp / "report.pdf"
    att1.write_bytes(b"%PDF-1.4\nhello\n")
    picker_ml.next_paths = [str(att1)]
    read_during_attach = []
    with patch.object(hdrop, "read_file", side_effect=lambda *a, **kw: (read_during_attach.append(a), real_read_file(*a, **kw))[1]):
        win_ml.chooseAttachments()
        QCoreApplication.processEvents()
    attached_now = js_list(win_ml.property("files"))
    check("mail: choosing a file via Picker attaches it to compose files",
          len(attached_now) == 1 and attached_now[0]["name"] == "report.pdf"
          and attached_now[0]["bytes"] == len(b"%PDF-1.4\nhello\n"), attached_now)
    check("mail: attaching a file checks size without reading file content",
          len(read_during_attach) == 0, read_during_attach)

    # Hostile files rejected cleanly by fileInfo() and do not get attached
    huge_mail = tmp / "huge_mail.bin"
    with open(huge_mail, "wb") as fh:
        os.truncate(fh.fileno(), hmail.MAX_ATTACH_BYTES + 4096)
    for label, candidate in (
        ("missing", str(tmp / "nope.pdf")),
        ("directory", str(bad_dir)),
        ("empty", str(empty_msg)),
        ("over 25 MB", str(huge_mail)),
    ):
        info = mlb.fileInfo(candidate)
        win_ml.attach(candidate)
        QCoreApplication.processEvents()
        now_files = js_list(win_ml.property("files"))
        check(f"mail: rejects {label} with plain error and leaves attachments unchanged",
              bool(info.get("error")) and not info.get("name") and len(now_files) == 1,
              (label, info, now_files))

    win_ml.close()
    win_mld.close()
    del eng_ml, eng_mld
    QCoreApplication.processEvents()

    # ====================================================================================== 7. Passwords
    import huginn_more as hmore
    import huginn_vault as hvault
    hmore.DATA_HOME = home / "d" / "huginn"

    check("passwords: old importChoices() backend helper is removed", not hasattr(hmore.Vault, "importChoices"))
    pw_qml = (ROOT / "apps" / "qml" / "Passwords.qml").read_text(encoding="utf-8")
    check("passwords: QML uses Picker.open and has no importChoices sheet",
          "Picker.open(" in pw_qml and "importChoices" not in pw_qml)

    with patch.object(hvault, "sharing_on", return_value=False):
        pwb = hmore.Vault(tmp / "test.vault", demo=False)
        pwb._step.stop()
        # Wait briefly for any initial background check to settle before creating the vault.
        import time as _t
        deadline = _t.monotonic() + 3.0
        while pwb._check_token is not None and _t.monotonic() < deadline:
            QCoreApplication.processEvents()
            _t.sleep(0.01)
        created_err = pwb.create("sunna-test-master-pass", "sunna-test-master-pass")
        check("passwords: test vault created and unlocked", created_err == "" and not pwb.locked, created_err)

        pw_failed = []
        pwb.failed.connect(pw_failed.append)

        eng_pw, win_pw, picker_pw, warns_pw = load_page("Passwords.qml", pwb, demo=False)
        check("passwords: Passwords.qml loads cleanly", win_pw is not None and not warns_pw, warns_pw)

        # Cancel (empty paths) imports nothing
        picker_pw.next_paths = []
        win_pw.importPasswords()
        QCoreApplication.processEvents()
        check("passwords: importPasswords opens Picker with CSV filter and cancel changes nothing",
              len(picker_pw.calls) == 1 and picker_pw.calls[0][0] == "open"
              and any("*.csv" in pat for _, pat in picker_pw.calls[0][2])
              and len(pwb.entries) == 0,
              (picker_pw.calls, len(pwb.entries)))

        # --demo works without portal
        pwb_demo = hmore.Vault(tmp / "demo.vault", demo=True)
        eng_pwd, win_pwd, picker_pwd, warns_pwd = load_page("Passwords.qml", pwb_demo, demo=True)
        win_pwd.importPasswords()
        QCoreApplication.processEvents()
        check("passwords: --demo importPasswords works without calling Picker",
              win_pwd is not None and not warns_pwd and len(picker_pwd.calls) == 0,
              (warns_pwd, picker_pwd.calls))

        # Valid CSV via Picker imports logins
        good_pw_csv = tmp / "logins.csv"
        good_pw_csv.write_text(
            "name,url,username,password,note\n"
            "Example,https://example.com,alice,S3cr3t!Pass,imported\n",
            encoding="utf-8",
        )
        picker_pw.next_paths = [str(good_pw_csv)]
        win_pw.importPasswords()
        QCoreApplication.processEvents()
        check("passwords: valid CSV via Picker adds entries",
              len(pwb.entries) == 1 and pwb.entries[0]["title"] == "Example", pwb.entries)

        # Hostile files rejected cleanly without changing vault entries
        empty_pw = tmp / "empty_pw.csv"
        empty_pw.write_bytes(b"")
        huge_pw = tmp / "huge_pw.csv"
        with open(huge_pw, "wb") as fh:
            os.truncate(fh.fileno(), hmore.MAX_PASSWORD_CSV_BYTES + 4096)
        bin_pw = tmp / "bin_pw.csv"
        bin_pw.write_bytes(b"name,username,password\n\x00\xff\xfe\x00")
        wrong_cols_pw = tmp / "notes.csv"
        wrong_cols_pw.write_text("date,amount,memo\n2026-01-01,10.00,coffee\n", encoding="utf-8")
        headers_only_pw = tmp / "headers_only.csv"
        headers_only_pw.write_text("name,url,username,password\n", encoding="utf-8")
        for label, candidate in (
            ("missing", str(tmp / "nope.csv")),
            ("directory", str(bad_dir)),
            ("empty", str(empty_pw)),
            ("over 10 MB", str(huge_pw)),
            ("binary/NUL", str(bin_pw)),
            ("wrong CSV columns", str(wrong_cols_pw)),
            ("headers only", str(headers_only_pw)),
        ):
            pw_failed.clear()
            count = pwb.importCsv(candidate)
            check(f"passwords: rejects {label} with plain error and no state change",
                  count == 0 and bool(pw_failed) and len(pwb.entries) == 1,
                  (label, count, pw_failed, len(pwb.entries)))

        win_pw.close()
        win_pwd.close()
        del eng_pw, eng_pwd
        QCoreApplication.processEvents()

    # ====================================================================================== 8. Contacts
    check("contacts: old importChoices() backend helper is removed", not hasattr(hmore.Contacts, "importChoices"))
    check("contacts: unused recent_files() helper is removed from huginn_more", not hasattr(hmore, "recent_files"))
    ct_qml = (ROOT / "apps" / "qml" / "Contacts.qml").read_text(encoding="utf-8")
    check("contacts: QML uses Picker.open and has no importChoices sheet",
          "Picker.open(" in ct_qml and "importChoices" not in ct_qml)

    ctb = hmore.Contacts(demo=False)
    ct_failed = []
    ctb.failed.connect(ct_failed.append)

    eng_ct, win_ct, picker_ct, warns_ct = load_page("Contacts.qml", ctb, demo=False)
    check("contacts: Contacts.qml loads cleanly", win_ct is not None and not warns_ct, warns_ct)

    # Cancel (empty paths) imports nothing
    picker_ct.next_paths = []
    win_ct.importContacts()
    QCoreApplication.processEvents()
    check("contacts: importContacts opens Picker with vCard filter and cancel changes nothing",
          len(picker_ct.calls) == 1 and picker_ct.calls[0][0] == "open"
          and any("*.vcf" in pat for _, pat in picker_ct.calls[0][2])
          and ctb.count == 0,
          (picker_ct.calls, ctb.count))

    # --demo works without portal
    ctb_demo = hmore.Contacts(demo=True)
    eng_ctd, win_ctd, picker_ctd, warns_ctd = load_page("Contacts.qml", ctb_demo, demo=True)
    win_ctd.importContacts()
    QCoreApplication.processEvents()
    check("contacts: --demo importContacts works without calling Picker",
          win_ctd is not None and not warns_ctd and len(picker_ctd.calls) == 0,
          (warns_ctd, picker_ctd.calls))

    # Valid .vcf via Picker imports a contact
    good_vcf = tmp / "friends.vcf"
    good_vcf.write_text(
        "BEGIN:VCARD\nVERSION:3.0\nFN:Ada Lovelace\nEMAIL:ada@example.com\nTEL:+15551234\nEND:VCARD\n",
        encoding="utf-8",
    )
    picker_ct.next_paths = [str(good_vcf)]
    win_ct.importContacts()
    QCoreApplication.processEvents()
    assert ctb._later.settle()
    check("contacts: valid vCard via Picker adds contact",
          ctb.count == 1 and ctb.people[0]["name"] == "Ada Lovelace", ctb.people)

    # Hostile files rejected cleanly without modifying contacts
    empty_vcf = tmp / "empty.vcf"
    empty_vcf.write_bytes(b"")
    huge_vcf = tmp / "huge.vcf"
    with open(huge_vcf, "wb") as fh:
        os.truncate(fh.fileno(), hmore.Contacts.MAX_VCARD_BYTES + 4096)
    bin_vcf = tmp / "bin.vcf"
    bin_vcf.write_bytes(b"BEGIN:VCARD\n\x00\xff\xfe\x00END:VCARD\n")
    junk_vcf = tmp / "not_a_vcard.txt"
    junk_vcf.write_text("just a plain note, no vcards here\n", encoding="utf-8")
    for label, candidate in (
        ("missing", str(tmp / "nope.vcf")),
        ("directory", str(bad_dir)),
        ("empty", str(empty_vcf)),
        ("over 50 MB", str(huge_vcf)),
        ("binary/NUL", str(bin_vcf)),
        ("non-vCard text", str(junk_vcf)),
    ):
        ct_failed.clear()
        added_ct = ctb.importFile(candidate)
        check(f"contacts: rejects {label} with plain error and no state change",
              added_ct == 0 and bool(ct_failed) and ctb.count == 1,
              (label, added_ct, ct_failed, ctb.count))

    win_ct.close()
    win_ctd.close()
    del eng_ct, eng_ctd
    QCoreApplication.processEvents()

    # ====================================================================================== 9. Shared huginn_dropin checks + FIFO
    for mod_name, needle in (
        ("huginn_feeds.py", "huginn_dropin.read_file"),
        ("huginn_money.py", "huginn_dropin.read_file"),
        ("huginn_scan.py", "huginn_dropin.read_picture"),
        ("huginn_messages.py", "huginn_dropin.read_file"),
        ("huginn_mail.py", "huginn_dropin.read_file"),
        ("huginn_more.py", "huginn_dropin.read_file"),
    ):
        src_text = (ROOT / "apps" / mod_name).read_text(encoding="utf-8")
        check(f"dropin: {mod_name} delegates file checks to {needle}", needle in src_text)

    fifo = tmp / "trap.fifo"
    os.mkfifo(fifo)
    said_feeds.clear()
    feb.importOpml(str(fifo))
    check("dropin: Feeds refuses a named pipe immediately", bool(said_feeds) and said_feeds[-1][1] is True, said_feeds)
    said_money.clear()
    mob.importFile(str(fifo), mob._accounts[0]["id"])
    check("dropin: Money refuses a named pipe immediately", bool(said_money) and said_money[-1][1] is True, said_money)
    said_scan.clear()
    scb.addFiles([str(fifo)])
    check("dropin: Scan refuses a named pipe immediately", bool(said_scan) and said_scan[-1][1] is True, said_scan)
    said_msg.clear()
    fake_client.upload.reset_mock()
    mgb.sendFile(str(fifo))
    wait_msg_done()
    check("dropin: Messages refuses a named pipe immediately",
          bool(said_msg) and said_msg[-1][1] is True and fake_client.upload.call_count == 0, said_msg)
    fifo_info = mlb.fileInfo(str(fifo))
    check("dropin: Mail refuses a named pipe immediately", bool(fifo_info.get("error")), fifo_info)
    pw_failed.clear()
    check("dropin: Passwords refuses a named pipe immediately", pwb.importCsv(str(fifo)) == 0 and bool(pw_failed), pw_failed)
    ct_failed.clear()
    check("dropin: Contacts refuses a named pipe immediately", ctb.importFile(str(fifo)) == 0 and bool(ct_failed), ct_failed)

    # Direct check_file() tests: returns size without calling .read() and refuses hostile files
    has_check_file = hasattr(hdrop, "check_file")
    check("dropin: check_file helper exists", has_check_file)
    if has_check_file:
        read_called = []
        real_open_checked = hdrop._open_checked

        def spy_open_checked(path, most):
            fh, sz = real_open_checked(path, most)

            class NoReadProxy:
                def __enter__(self):
                    return self

                def __exit__(self, *exc):
                    fh.close()

                def read(self, *a, **kw):
                    read_called.append(True)
                    return fh.read(*a, **kw)

                def close(self):
                    fh.close()

            return NoReadProxy(), sz

        with patch.object(hdrop, "_open_checked", side_effect=spy_open_checked):
            measured = hdrop.check_file(str(att1), hmail.MAX_ATTACH_BYTES)
        check("dropin: check_file returns exact size without reading bytes",
              measured == len(b"%PDF-1.4\nhello\n") and not read_called, (measured, read_called))

        for label, bad_path in (
            ("missing", str(tmp / "no_such_file.bin")),
            ("directory", str(bad_dir)),
            ("empty", str(empty_msg)),
            ("oversized", str(huge_mail)),
            ("relative", "relative/path.txt"),
            ("named pipe", str(fifo)),
        ):
            refused = False
            try:
                hdrop.check_file(bad_path, hmail.MAX_ATTACH_BYTES)
            except hdrop.Refused:
                refused = True
            check(f"dropin: check_file refuses {label}", refused, (label, bad_path))
finally:
    if "bg_loop" in locals():
        bg_loop.call_soon_threadsafe(bg_loop.stop)
        bg_thread.join(timeout=2)
    shutil.rmtree(tmp, ignore_errors=True)

print(f"{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
