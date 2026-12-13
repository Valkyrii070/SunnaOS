#!/usr/bin/env python3
"""Easel opens, saves, exports, merges and works through folders with the desktop's own windows (Picker).

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/easel_picker_test.py .       (not as root)"""
import picker_window as pw
from picker_window import HOME, check

PICTURES, LOCKED = HOME / "shots #1 ", HOME / "locked"      # (a folder's name can end in a space)
RED, BLUE, LETTER = PICTURES / "red.png", PICTURES / "my.photo.PNG", PICTURES / "letter.txt"


def make_files():
    from PySide6.QtGui import QImage
    PICTURES.mkdir()
    LOCKED.mkdir()
    LOCKED.chmod(0o555)
    for path, colour in ((RED, 0xFFCC2222), (BLUE, 0xFF2222CC)):
        image = QImage(40, 30, QImage.Format.Format_RGB32)
        image.fill(colour)
        image.save(str(path), "PNG")
    LETTER.write_text("dear you\n")


def finish_saving(w):
    w.backend.leaving()
    w.spin()


def change(w):
    w.backend.addLayer("pixel")
    w.spin()


def starting(w):
    """The start page goes when a picture opens. Once, its "New picture" box then came up over the picture."""
    check("Easel starts on its start page", w.js("atStart") is True and w.backend.doc is None)
    w.backend.newDoc(40, 30, "#FFFFFF")
    w.spin()
    check("the first picture made there opens with nothing over it", w.backend.doc is not None and w.js("sheet") == "", w.js("sheet"))
    w.js('open("new")')
    check("New, over an open picture, is a box as before", w.js("atStart") is False and w.js("sheet") == "new")
    w.backend.closeDoc()
    w.js('open("new")')
    w.spin()
    check("with that picture closed, the start page is back", w.js("atStart") is True and w.backend.doc is None)


def opening(w):
    asked, said = w.asks("openPicture()")
    check("Open asks the desktop's window, for pictures", len(asked) == 1 and asked[0][0] == "OpenFile" and (0, "*.psd") in asked[0][2]["filters"].unpack()[0][1], asked)
    check("a closed window opens nothing", w.backend.doc is None and said == "")
    w.picker.will_choose(RED)
    w.asks("openPicture()")
    check("a chosen picture opens, with nothing over it", w.backend.doc is not None and w.js("sheet") == "" and w.backend.property("docW") == 40 and w.backend.suggestedName() == "red")
    first = w.backend.doc
    w.picker.will_choose(LETTER)
    _asked, said = w.asks("openPicture()")
    check("a file that isn't a picture: said, and the open one stays", "Couldn't open" in said and w.backend.doc is first, said)
    layers = len(first.layers)
    w.picker.will_choose(BLUE)
    w.asks("act('place')")
    check("Place puts a chosen picture in this one, as a layer", w.backend.doc is first and len(first.layers) == layers + 1)
    w.picker.will_choose(BLUE)
    w.asks("openPicture()")
    check("another picture isn't opened over unsaved changes: they're asked about first", w.backend.doc is first and w.js("sheet") == "discard")
    w.js('sheet = ""')


def saving(w):
    doc = w.backend.doc
    asked, said = w.asks("save(null)")
    check("saving a picture with no file yet asks the desktop's Save window, with a name ready", len(asked) == 1 and asked[0][0] == "SaveFile"
          and asked[0][2]["current_name"].unpack() == "red.easel", asked)
    check("a closed window saves nothing, and the changes are still unsaved", not doc.path and w.backend.property("dirty") and said == "", (doc.path, said))

    def refused(what, path, why, meanwhile=None):
        w.picker.will_choose(path, meanwhile)
        _asked, said = w.asks("saveAs(null)")
        finish_saving(w)
        check(what, why in said + w.js("toast.text") and not doc.path, said)
    refused("a file that isn't an .easel one is refused, even after Replace", LETTER, "has to end in .easel")
    check("…and neither it nor one named after it is written", LETTER.read_text() == "dear you\n" and not (PICTURES / "letter.txt.easel").exists())
    refused("a folder that can't be written: said, and it's still unsaved", LOCKED / "x.easel", "Couldn't save")

    kept = PICTURES / "kept.easel"
    w.picker.will_choose(PICTURES / "kept")
    w.asks("save(null)")
    finish_saving(w)
    check("a name without its ending gets it, and the picture is saved there", kept.is_file() and doc.path == str(kept) and not w.backend.property("dirty"), doc.path)
    change(w)
    asked, _said = w.asks("save(null)")
    finish_saving(w)
    check("after that, Ctrl+S saves to the same file and asks nothing", not asked and doc.path == str(kept) and not w.backend.property("dirty"), asked)

    before = kept.read_bytes()
    change(w)
    w.picker.will_choose(kept, meanwhile=lambda: w.backend.newDoc(20, 20, "#FFFFFF"))
    _asked, said = w.asks("saveAs(null)")
    finish_saving(w)
    check("another picture opened while choosing isn't saved over the one that was named", kept.read_bytes() == before and "nothing was saved" in said, said)

    w.backend.open(str(kept))
    change(w)
    w.js('replaceDoc(function () { Backend.closeDoc() })')
    check("closing with changes asks first", w.js("sheet") == "discard")
    w.backend.doc.path = ""                                 # (as a picture never saved: Save First has to ask where)
    w.asks(lambda: w.click("", "Save First"))
    check("Save First, and then the Save window closed: the picture stays open with its changes", w.backend.doc is not None and w.backend.property("dirty"))


def exporting(w):
    w.js('open("export", { format: "png" })')
    w.spin()
    _asked, _said = w.asks(lambda: w.click("", "Export…"))
    check("a closed window exports nothing, and the sheet is still there", w.js("sheet") == "export")
    w.js('sheetData = { format: "jpg" }')
    w.picker.will_choose(PICTURES / "for web")
    asked, said = w.asks(lambda: w.click("", "Export…"))
    out = PICTURES / "for web.jpg"
    check("Export asks for a name with the format's ending, and writes that format", asked[0][2]["current_name"].unpack().endswith(".jpg")
          and out.is_file() and out.read_bytes()[:2] == b"\xff\xd8" and w.js('sheet === ""'), said)
    w.js('open("export", { format: "png" })')
    w.picker.will_choose(LETTER)
    _asked, said = w.asks(lambda: w.click("", "Export…"))
    check("a file of another kind isn't written over, nor one named after it", "has to end in .png" in said and LETTER.read_text() == "dear you\n"
          and not (PICTURES / "letter.txt.png").exists(), said)
    w.js('sheet = ""')


def several(w):
    layers = len(w.backend.doc.layers)
    w.js('act("mergephotos")')
    w.spin()
    check("Merge Photos opens its sheet, and doesn't merge the layers instead", w.js("sheet") == "merge" and len(w.backend.doc.layers) == layers)
    w.asks(lambda: w.click("choosePhotos"))
    check("merging: a closed window chooses nothing", w.js("sheetData.picked") == [] and not w.find("", "Merge").property("enabled"))
    w.picker.answers.append((pw.CHOSEN, {"uris": [pw.uri(RED), pw.uri(BLUE)]}))
    asked, _said = w.asks(lambda: w.click("choosePhotos"))
    check("several photos are chosen at once, and Merge can go", asked[0][2]["multiple"].unpack() and w.js("sheetData.picked") == [str(RED), str(BLUE)]
          and w.find("", "Merge").property("enabled"), w.js("sheetData.picked"))
    change(w)
    before = w.backend.doc
    w.click("", "Merge")
    w.spin()
    check("the merged photos don't take the place of unsaved changes without asking", w.backend.doc is before and w.js("sheet") == "discard")
    w.js('sheet = ""')

    w.backend.startRecording()
    w.backend.imageSize(20, 15)
    w.backend.stopRecording("Half")
    w.js('open("batch", { action: 0, name: "Half" })')
    w.spin()
    w.asks(lambda: w.click("", "Choose a Folder…"))
    check("an action on a folder: a closed window does nothing", not (PICTURES / "Edited by Easel").exists() and w.js("sheet") == "batch")
    w.picker.will_choose(PICTURES)
    asked, _said = w.asks(lambda: w.click("", "Choose a Folder…"))
    for _ in range(80):
        if not w.backend.property("batchState")["on"]:
            break
        w.spin(50)
    check("…and a chosen folder is worked through, exactly as it's named", asked[0][2]["directory"].unpack() and (PICTURES / "Edited by Easel" / "red.png").is_file())


def demo(w):
    w.js('sheet = ""')
    before = sorted(HOME.rglob("*.easel"))
    asked, said = w.asks("saveAs(null)")
    check("the demo saves nothing and says so", not asked and "demo" in said and sorted(HOME.rglob("*.easel")) == before, said)


def outside():
    import huginn_easel_ui
    page = (pw.ROOT / "apps/qml/Easel.qml").read_text()
    check("Easel's own file browser is gone", "browseAt" not in page and not any(hasattr(huginn_easel_ui.Easel, name) for name in ("browse", "suggestedFolder", "fileExists")))


pw.run("easel", make_files, [starting, opening, saving, exporting, several], [demo], outside)
