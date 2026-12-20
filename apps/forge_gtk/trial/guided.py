"""Operator observations stay separate from what the editor actually reported."""
from results import ROOT, record
from window import FILES

TAB_ROUTE = "With editor focus, the page keymap sends Ctrl+Tab to Adw.TabView. Its built-in shortcuts are disabled."
KEYS = (
    ("Ctrl+Shift+P", "palette", "Look for Command palette opened."),
    ("Ctrl+D", "add-cursor", "Look for two selected occurrences of health."),
    ("Escape", "single-cursor", "After Ctrl+D, look for one cursor."),
    ("Ctrl+/", "comment", "Look for # on the line, removed on the second pass."),
    ("Ctrl+Tab", "next", "Look for camera.gd at the front."),
    ("Ctrl+S", "save", "Look for the save stub."),
)


def ask(step):
    print(step, flush=True)
    answer = input("Seen as described? [y/n] Optional note after a space: ").strip()
    while answer.split(maxsplit=1)[:1] not in (["y"], ["n"]):
        answer = input("Please enter y or n, then any note: ").strip()
    return answer.startswith("y"), answer


def stop(report, key, notes):
    report["stop"] = f"{key} failed. Stop here for the human decision about Path A."
    record(report, key, False, notes[-1], details=notes)
    return False


def snapshot(d):
    # The operator can switch tabs while the driver is reading the terminal.
    # Drain paint notifications before directing a request to the active tab.
    d.barrier()
    page = d.request("snapshot")
    copy = d.ui.copies[page["doc"]]
    return page["text"], copy.text == page["text"]


def select_player(d):
    if d.doc != FILES[0]:
        d.switch(FILES[0])


def shortcuts(d, report):
    layout = ""
    while not layout:
        layout = input("T7 — Active keyboard layout, including any variant: ").strip()
    notes = ["Layout " + layout, TAB_ROUTE]
    original = (ROOT / FILES[0]).read_text()
    d.attach(FILES[1], (ROOT / FILES[1]).read_text(), False)
    for key, action, hint in KEYS:
        select_player(d)
        d.attach(FILES[0], original)
        for attempt in (1, 2):
            select_player(d)
            before, _ = snapshot(d)
            at = before.index("health :=")
            d.position(at, at + len("health") if action in ("add-cursor", "single-cursor") else at)
            d.request("snapshot")
            d.actions.clear()
            expected = []
            if attempt == 1:
                focus = "Double-click health in the export_range line." if action in (
                    "add-cursor", "single-cursor") else "Click inside health in the export_range line."
            else:
                focus = "Alt+Tab to the editor. Press Ctrl+Tab then Ctrl+Shift+Tab to return. Do not click."
                expected.extend(["next", "previous"])
            if action == "single-cursor":
                focus += " Press Ctrl+D to add a second cursor."
                expected.append("add-cursor")
            if action == "save":
                focus += " Type x."
            seen, answer = ask(f"T7 {attempt}/2 — {focus} Press {key} once. {hint} Alt+Tab back here.")
            after, matched = snapshot(d)
            expected.append(action)
            ok = seen and matched
            if action == "save":
                expected.extend(["flush", f"flushed v{d.ui.copies[d.doc].version}"])
                ok &= after != before and after.count("x") == before.count("x") + 1
            elif action == "next":
                ok &= d.doc == FILES[1]
            elif action == "comment":
                ok &= after == (original.replace("@export_range", "# @export_range") if attempt == 1 else original)
            elif action in ("add-cursor", "single-cursor"):
                ok &= len(d.ranges) == (2 if action == "add-cursor" else 1)
            notes.append(f"{key} {attempt}/2 — {answer}. Actions {d.actions!r}, expected {expected!r}. "
                         f"Selections {len(d.ranges)}. Copy matches {matched}.")
            if not ok or d.actions != expected:
                return stop(report, "T7", notes)
            record(report, "T7", None, "Shortcut checks in progress.", details=notes)
    record(report, "T7", True, f"All six worked twice on {layout}.", details=notes)
    return True


def inputs(d, report):
    notes = []
    cases = [
        ("GNOME emoji picker (Ctrl+. or Super+.)", "😀", "Insert 😀."),
        ("GNOME joined family", "👩‍👩‍👧", "Use the picker to insert 👩‍👩‍👧."),
        ("IBus Pinyin", "你好", "Type nihao, see underlined composition at the caret, choose 你好."),
        ("IBus Mozc or Anthy", "日本語", "Type nihongo, see composition at the caret, choose 日本語."),
    ]
    for i, (name, target, instruction) in enumerate(cases):
        steps = [(instruction, target)]
        if i == 0:
            steps.append(("Press Backspace once. The whole emoji should disappear.", ""))
        elif i >= 2:
            word = "nihao" if i == 2 else "nihongo"
            steps.append((f"Compose {word} again and press Escape. Only the previous commit should remain.", target))
        for index, (prompt, expected) in enumerate(steps):
            if index == 0:
                d.attach(FILES[0], "")
            seen, answer = ask(f"T8 — {name}. Alt+Tab to the editor. {prompt} Alt+Tab back here.")
            text, matches = snapshot(d)
            notes.append(f"{name} — {answer}. Expected {expected!r}, received {ascii(text[:80])}. Copy matches {matches}.")
            if not seen or text != expected or not matches:
                return stop(report, "T8", notes)
            record(report, "T8", None, "Input checks in progress.", details=notes)
    record(report, "T8", True, "All four inputs, deletion and cancellations matched.", details=notes)
    return True


def guided(d, report):
    if not shortcuts(d, report) or not inputs(d, report):
        return False
    d.attach(FILES[0], "extends Node\nvar score = 3\nvar lives = 2")
    d.position(0)
    notes = []
    passed = True
    for prompt in ("Turn on Orca with Super+Alt+S. Move down and up through all three lines. Does it read each current line?",
                   "Move left and right along one line. Does it read each character? Note any stray numbers or arrows."):
        seen, answer = ask("T9 — " + prompt)
        notes.append(answer)
        passed &= seen
    record(report, "T9", passed, "Line and character observations.", details=notes)
    return True
