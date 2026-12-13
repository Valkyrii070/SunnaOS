"""Clips' footage, captions and looks are chosen in the desktop's own Open window, and what's chosen there is checked: a
damaged look or a captions file that isn't one changes nothing, and an answer that comes when another project is open is
dropped. The portal is a stand-in (picker_window.py).

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/clips_choose_ui.py .
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import picker_window as pw  # noqa: E402

HOME, check = pw.HOME, pw.check
LOOK = "TITLE \"Warm\"\nLUT_3D_SIZE 2\n" + "\n".join("0.5 0.5 0.5" for _ in range(8)) + "\n"


def make_files():
    from PySide6.QtGui import QColor, QImage
    for name in ("One.png", "Two.png"):
        img = QImage(64, 48, QImage.Format.Format_RGB32)
        img.fill(QColor("#336699"))
        img.save(str(HOME / name))
    (HOME / "said.srt").write_text("1\n00:00:00,500 --> 00:00:02,000\nHello there\n")
    (HOME / "empty.srt").write_text("nothing here")
    (HOME / "Warm.cube").write_text(LOOK)
    (HOME / "half.cube").write_text(LOOK[:-40])
    (HOME / "words.cube").write_text("not a look")
    os.mkfifo(HOME / "pipe.cube")


def wait(w, test, tries=60):
    for _ in range(tries):
        if test():
            return True
        w.spin(50)
    return test()


def footage(w):
    b = w.backend
    w.picker.will_choose(HOME / "One.png")
    asked, _ = w.asks("chooseFootage()")
    check("Import asks in the Open window, for several files at once", len(asked) == 1 and asked[0][0] == "OpenFile" and asked[0][2]["multiple"].unpack() is True, asked)
    kinds = asked[0][2]["filters"].unpack()
    check("…and offers videos, sounds and pictures, in capital letters too", {"*.mp4", "*.MP4", "*.wav", "*.png"} <= {glob for _type, glob in kinds[0][1]}, kinds[0])
    check("what's chosen is in the library", wait(w, lambda: [m["name"] for m in b._root["media"]] == ["One.png"]), b._root["media"])
    asked, _ = w.asks("chooseFootage()")
    check("closed without choosing: nothing changes", len(asked) == 1 and len(b._root["media"]) == 1)
    here = b.projectPath
    w.picker.will_choose(HOME / "Two.png", meanwhile=lambda: b.newProject("Another", ""))
    w.asks("chooseFootage()")
    w.spin(600)
    check("an answer for a project that isn't open any more goes nowhere", not b._root["media"], b._root["media"])
    b.openProject(here)


def captions(w):
    b = w.backend
    w.js('ask("captions", { tool: "" })')
    w.picker.will_choose(HOME / "empty.srt")
    asked, toast = w.asks(lambda: w.click("chooseCaptionsBtn"))
    check("captions are chosen in the Open window", len(asked) == 1 and asked[0][1] == "Bring in captions", asked)
    check("a file with none in it: said, and the card stays", "No captions" in toast and w.js("sheet.kind") == "captions", toast)
    w.picker.will_choose(HOME / "said.srt")
    w.asks(lambda: w.click("chooseCaptionsBtn"))
    check("a good one is on the captions track", [c["text"] for c in b.captions] == ["Hello there"] and not w.js("!!sheet"), b.captions)
    check("a folder or a file that isn't there is said", "isn't a file" in b.importCaptions(str(HOME), True) and "couldn't be read" in b.importCaptions("/not/there.srt", True))


def looks(w):
    b = w.backend
    b.place(b._root["media"][0]["id"], "", -1)
    cid = next(c["id"] for c in b._p["clips"] if c.get("media"))
    b.pick(cid, False)

    def look():
        return next(c for c in b._p["clips"] if c["id"] == cid)["colour"]["lut"]
    for name, words in (("half.cube", "damaged"), ("words.cube", "isn't a look"), ("pipe.cube", "isn't a file")):
        w.picker.will_choose(HOME / name)
        _, toast = w.asks("chooseLook()")
        check(f"{name}: said, and the clip is as it was", words in toast and look() == "", (toast, look()))
    w.picker.will_choose(HOME / "Warm.cube")
    w.asks("chooseLook()")
    check("a good look is on the clip", look() == str(HOME / "Warm.cube"), look())
    w.js('tab = "colour"')
    w.spin()
    check("…and its name is shown", w.find("chooseLookBtn") is not None and any(i.property("text") == "Warm" for i in w.find("chooseLookBtn").parentItem().childItems()))


pw.run("clips", make_files, [footage, captions, looks])
