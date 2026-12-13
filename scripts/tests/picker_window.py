"""For tests of apps that ask for files through Picker: an app's real window and the real Picker, with a stand-in portal.

    import picker_window as pw                      # before anything that reads HOME: it gives the test a home of its own

    def asks(w):                                    # w: a Window
        w.picker.will_choose(pw.HOME / "a.txt")
        w.js("openIt()")
        pw.check("it opened", …)
    pw.run("notes", make_files, [asks], demo=[asks_in_demo])

The test runs itself again for each window, since a program can only have one of them. Not a test itself.
"""
import os
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path
from urllib.parse import quote

if os.geteuid() == 0:
    sys.exit("not as root: this writes and removes files")
ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
IN_WINDOW = len(sys.argv) > 3                               # run again by run(): "window" or "demo", and the home to use
HOME = Path(sys.argv[3] if IN_WINDOW else tempfile.mkdtemp(prefix="picker-window-"))
os.environ.update(HOME=str(HOME), XDG_CONFIG_HOME=str(HOME / "config"), XDG_CACHE_HOME=str(HOME / "cache"), XDG_DATA_HOME=str(HOME / "data"),
                  XDG_STATE_HOME=str(HOME / "state"), QT_QPA_PLATFORM="offscreen",
                  HUGINN_SHOT_DELAY="900000",               # the window stays until the checks are done
                  PATH="/usr/bin:/bin")                     # apps look for a lot of tools: not through Windows' folders, under WSL
sys.path[:0] = [str(ROOT / "apps"), str(ROOT / "shell")]
CHOSEN, CLOSED = 0, 1                                       # the portal's answers
passed = failed = 0


def check(what, good, extra=""):
    global passed, failed
    passed, failed = passed + bool(good), failed + (not good)
    print("ok  " if good else "FAIL", what, "" if good else str(extra)[:500].replace("\n", " / "), flush=True)


def uri(path):
    """A file as the portal gives it."""
    return "file://" + quote(str(path))


def stand_in_picker():
    """The real Picker, with only its question to the portal answered here: closed, unless an answer is waiting."""
    import huginn_picker

    class StandIn(huginn_picker.Picker):
        questions, answers = [], []

        def _request(self, method, title, options, answered):
            self.questions.append((method, title, options))
            answer = self.answers.pop(0) if self.answers else (CLOSED, {})
            answered(*(answer() if callable(answer) else answer))

        def will_choose(self, path, meanwhile=None):
            """The next answer is this path. meanwhile: called first, for what happens in the app while the window is open."""
            def answer():
                if meanwhile:
                    meanwhile()
                return CHOSEN, {"uris": [uri(path)]}
            self.answers.append(answer)
    return StandIn


class Window:
    """An app's window, worked through the functions its page has."""

    def __init__(self, engine):
        self.root = engine.rootObjects()[0]
        self.backend, self.picker = (engine.rootContext().contextProperty(name) for name in ("Backend", "Picker"))

    def spin(self, ms=120):
        from PySide6.QtCore import QEventLoop, QTimer
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    def js(self, text):
        from PySide6.QtQml import QJSValue, QQmlEngine, QQmlExpression
        expression = QQmlExpression(QQmlEngine.contextForObject(self.root), self.root, text)
        value = expression.evaluate()
        if expression.hasError():
            check("a step in the window runs", False, expression.error().toString())
        value = value[0] if isinstance(value, tuple) else value
        return value.toVariant() if isinstance(value, QJSValue) else value

    def asks(self, act):
        """Does `act` (page code, or something to call). Gives what the portal was asked meanwhile, and what the toast says."""
        before = len(self.picker.questions)
        self.js('toast.text = ""')
        act() if callable(act) else self.js(act)
        self.spin()
        return self.picker.questions[before:], self.js("toast.text")

    def find(self, name, text=None):
        """The first item showing with this objectName (and this text)."""
        left = [self.root.contentItem()]
        while left:
            item = left.pop(0)
            if item.objectName() == name and item.isVisible() and text in (None, item.property("text")):
                return item
            left += item.childItems()
        return None

    def click(self, name, text=None):
        item = self.find(name, text)
        if item is None:
            check(f"“{text or name}” is there to click", False)
        else:
            item.clicked.emit()


def _in_window(app, parts):
    import huginn_app
    import huginn_picker
    from PySide6.QtCore import QCoreApplication, QTimer, qInstallMessageHandler
    complaints = []
    qInstallMessageHandler(lambda _kind, _where, message: complaints.append(message) if ".qml:" in message else None)
    huginn_picker.Picker = stand_in_picker()

    def drive(engine):
        try:
            window = Window(engine)
            for part in parts:
                part(window)
        except Exception:                                   # noqa: BLE001 (whatever it was, the window must still close)
            check("the window's checks ran through", False, traceback.format_exc()[-500:])
        check("no complaints from the page", not complaints, complaints[:3])
        QCoreApplication.exit(0)                            # (not quit: a window with unsaved work may say no to that)

    class Engine(huginn_app.QQmlApplicationEngine):
        def load(self, *where):
            super().load(*where)
            QTimer.singleShot(900, lambda: drive(self))
    huginn_app.QQmlApplicationEngine = Engine
    sys.argv = ["huginn_app.py", app, "--shot", str(HOME / "shot.png")] + (["--demo"] if sys.argv[2] == "demo" else [])
    huginn_app.main()


def run(app, make_files, window, demo=(), outside=lambda: None):
    """Runs the checks: `window` in the app's window, `demo` in its --demo window, `outside` with no window. Ends the program."""
    global passed, failed
    if IN_WINDOW:
        try:
            _in_window(app, demo if sys.argv[2] == "demo" else window)
        finally:
            print("DONE", flush=True)
        sys.exit(0)
    make_files()
    for mode in ["window"] + (["demo"] if demo else []):
        done = subprocess.run([sys.executable, sys.argv[0], str(ROOT), mode, str(HOME)], capture_output=True, text=True, timeout=300)
        lines = [line for line in done.stdout.splitlines() if line.startswith(("ok  ", "FAIL"))]
        print("\n".join(lines), flush=True)
        passed += sum(line.startswith("ok") for line in lines)
        failed += sum(line.startswith("FAIL") for line in lines)
        if "DONE" not in done.stdout or not lines:
            check(f"the window ({mode}) was checked to the end", False, done.stderr[-800:])
    outside()
    print(f"{passed} passed, {failed} failed")
    sys.exit(1 if failed else 0)
