#!/usr/bin/env python3
"""The keyboard and the screen reader: every button, switch and choice in Huginn's apps is something Orca can name
and press, and something Tab reaches and Space or Return works.

Each app opens (as for its screenshots) and its window is walked the way a screen reader walks it (Qt's
accessibility tree): no button, switch, choice or text box may be without a name. Then keys are pressed in Settings:
Tab reaches a control and shows a ring round it, Space flips a switch.
Usage: a11y_test.py <kit root> [app ...]   (not as root; each app runs on its own)"""
import os, subprocess, sys, tempfile

if os.geteuid() == 0:
    sys.exit("not as root")
SRC = sys.argv[1] if len(sys.argv) > 1 else "/src"
ONE = len(sys.argv) > 2 and sys.argv[2] == "one"
APPS = ["settings", "games", "code", "shortcuts", "tempo", "clips", "sharing", "recorder", "camera", "maps", "store", "phone", "calendar", "music",
        "messages", "help", "monitor", "files", "easel", "passwords", "devices"] + \
    ["settings:" + p for p in ("appearance", "desktop", "notifications", "network", "bluetooth", "accounts", "ai", "displays", "sound", "power", "input",
                               "keys", "time", "language", "users", "defaults", "privacy", "updates", "sync", "about", "printers", "graphics", "controllers", "storage")] + \
    ["shell:", "shell:launcher", "shell:cc", "shell:gamebar", "shell:layouts"]
passed = failed = 0


def ok(what, cond, extra=""):
    global passed, failed
    passed, failed = (passed + 1, failed) if cond else (passed, failed + 1)
    print("ok  " if cond else "FAIL", what, "" if cond else str(extra)[:800], flush=True)


if ONE:                                                 # one app, in a process of its own
    label = sys.argv[3]
    app_key, _, page = label.partition(":")             # "settings:network" opens that page
    home = tempfile.mkdtemp(prefix="a11y-")
    os.environ.update(HOME=home, XDG_CONFIG_HOME=home + "/c", XDG_DATA_HOME=home + "/d", QT_QPA_PLATFORM="offscreen", HUGINN_SHOT_DELAY="900000")
    sys.path.insert(0, SRC + "/apps")
    from PySide6.QtCore import QTimer, Qt, QEventLoop
    from PySide6.QtGui import QAccessible, QGuiApplication
    from PySide6.QtTest import QTest
    import huginn_app as ha
    ROLES = {QAccessible.Role.Button: "button", QAccessible.Role.CheckBox: "switch", QAccessible.Role.RadioButton: "choice", QAccessible.Role.EditableText: "text box"}

    def settle(ms):
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    def walk(iface, out, depth=0):
        if iface is None or depth > 60:
            return
        if iface.role() in ROLES and not iface.state().invisible:
            o = iface.object()
            out.append((ROLES[iface.role()], iface.text(QAccessible.Text.Name), o))
        for i in range(iface.childCount()):
            walk(iface.child(i), out, depth + 1)

    class Engine(ha.QQmlApplicationEngine):
        def load(self, *a):
            super().load(*a)
            QTimer.singleShot(2500, lambda: check(self))

    def check(engine):
        try:
            from PySide6.QtQuick import QQuickWindow
            win = [o for o in engine.rootObjects() if isinstance(o, QQuickWindow)][0]
            out = []
            walk(QAccessible.queryAccessibleInterface(win), out)
            unnamed = [o for o in out if not o[1]]
            ok(f"{label}: {len(out)} controls, every one named", out and not unnamed, [(k, o.metaObject().className(), o.parentItem().metaObject().className() if o.parentItem() else "") for k, _n, o in unnamed[:8]])
            if label == "shell:":
                names = {n for _k, n, _o in out}
                ok("shell: the dock's apps button and its apps are named, with what's open", "Apps" in names and any(n.endswith(", open") for n in names), sorted(names)[:30])
            if label == "settings":
                keys(win, [o for k, _n, o in out if k == "switch" and o is not None])
            if app_key == "games":
                names = {n for _k, n, _o in out}
                ok("games: a button that's only an icon is named by it (Back, Forward)", {"Back", "Forward"} <= names, sorted(names))
        except Exception as err:                         # noqa: BLE001
            ok(f"{app_key}: walked", False, repr(err))
        QGuiApplication.instance().quit()

    def keys(win, switches):
        win.requestActivate()
        settle(200)
        seen = []
        for _ in range(12):
            QTest.keyClick(win, Qt.Key.Key_Tab)
            settle(60)
            item = win.activeFocusItem()
            if item is not None:
                seen.append(item.metaObject().className().split("_QML")[0])
        ok("settings: Tab goes from control to control", len(set(seen)) >= 2 and any(n in ("Pressable", "Toggle", "SetRow", "QQuickRectangle") for n in seen), seen)
        toggle = next((t for t in switches if t.isVisible() and t.isEnabled() and t.property("on") is not None), None)
        if toggle is None:
            ok("settings: a switch to try", False, len(switches))
            return
        def clear():                                    # what's drawn see-through round the switch: its ring when it has the keyboard
            return sum(1 for c in toggle.childItems() if c.isVisible() and c.width() >= toggle.width() and c.property("color") is not None and c.property("color").alpha() == 0)
        before_ring = clear()
        toggle.forceActiveFocus()
        settle(100)
        ring = clear() > before_ring
        before = toggle.property("on")
        QTest.keyClick(win, Qt.Key.Key_Space)
        settle(300)
        ok("settings: a switch reached by the keyboard shows its ring, and Space flips it", toggle.hasActiveFocus() and ring and toggle.property("on") != before,
           (toggle.hasActiveFocus(), ring, before, toggle.property("on")))
        iface = QAccessible.queryAccessibleInterface(toggle)
        ok("…and Orca hears a named check box with its state", iface.role() == QAccessible.Role.CheckBox and iface.text(QAccessible.Text.Name) != ""
           and iface.state().checked == bool(toggle.property("on")), (iface.text(QAccessible.Text.Name), iface.state().checked))

    if app_key == "shell":                              # the desktop itself: the dock, the start menu, the control centre, the game bar
        sys.path.insert(0, SRC + "/shell")
        import huginn_shell as hs
        hs.QQmlApplicationEngine = Engine
        sys.argv = ["huginn_shell.py", "--preview"] + (["--open", page] if page else [])
        main = hs.main
    else:
        ha.QQmlApplicationEngine = Engine
        sys.argv = ["huginn_app.py", app_key, "--demo"] + (["--page", page or "a11y"] if app_key == "settings" else [])
        main = ha.main
    try:
        main()
    except SystemExit:
        pass
    print(f"{passed} passed, {failed} failed")
    sys.exit(0)

for app in (sys.argv[2:] or APPS):
    r = subprocess.run([sys.executable, __file__, SRC, "one", app], capture_output=True, text=True, timeout=180)
    for line in r.stdout.splitlines():
        if line.startswith(("ok  ", "FAIL")):
            print(line, flush=True)
            passed, failed = (passed + 1, failed) if line.startswith("ok") else (passed, failed + 1)
    if "passed," not in r.stdout:
        failed += 1
        print("FAIL", app, "didn't finish:", r.stderr[-800:])
print(f"{passed} passed, {failed} failed")
sys.exit(1 if failed or passed < len(APPS) else 0)
