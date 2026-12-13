"""Clips: closing while jobs are still going on threads of their own (backlog item 14, the crash while closing). A job
(thumbnails, waveforms, saving a frame, finding shots…) that finished after the window had closed sent its answer to a
window Qt had already freed: "RuntimeError: Signal source has been deleted" on that thread, and the error, written
while Python was shutting down, could abort Clips ("could not acquire lock for <stderr> at interpreter shutdown").
Checked twice: in this process, a job ending after leaving() and after the window is freed says nothing and raises
nothing; and the real app (huginn_app.py clips) closed while 8 jobs end around the moment it quits, several times, each
in a process of its own, so a crash is a failure. Usage: clips_close_test.py /src"""
import os, subprocess, sys, tempfile, threading
if os.geteuid() == 0:
    sys.exit("not as root")
SRC = sys.argv[1] if len(sys.argv) > 1 else "/src"
ok = bad = 0


def check(name, cond, extra=""):
    global ok, bad
    ok, bad = (ok + 1, bad) if cond else (ok, bad + 1)
    print("ok  " if cond else "FAIL", name, "" if cond else extra, flush=True)


home = tempfile.mkdtemp(prefix="clipsclose-")
os.environ.update(HOME=home, XDG_DATA_HOME=home + "/data", XDG_CACHE_HOME=home + "/cache", XDG_CONFIG_HOME=home + "/config",
                  QT_QPA_PLATFORM="offscreen")
os.makedirs(home + "/Videos")
sys.path[:0] = [SRC + "/apps", SRC + "/shell"]
from PySide6.QtGui import QGuiApplication     # noqa: E402  (after the paths and the offscreen platform are set)
import shiboken6                              # noqa: E402
app = QGuiApplication(["x"])
import huginn_clips as hc                     # noqa: E402

errors = []
threading.excepthook = lambda a: errors.append(f"{a.exc_type.__name__}: {a.exc_value}")
c = hc.Clips(False, "")
go, ran = threading.Event(), []
before = set(threading.enumerate())
c._bg(lambda: go.wait(10), lambda r: ran.append(r), always=True)
jobs = set(threading.enumerate()) - before
c.leaving()
shiboken6.delete(c)                           # the window freed by Qt as the app shuts down, the job still going
go.set()
for t in jobs:
    t.join(10)
check("a job that ends after the window has closed raises nothing on its thread", not errors, errors)
check("…and its answer isn't run", not ran, ran)

CHILD = r'''
import os, sys, time, faulthandler
faulthandler.enable()
sys.path[:0] = [sys.argv[1] + "/apps", sys.argv[1] + "/shell"]
D = int(sys.argv[2]) / 1000
import huginn_app
from PySide6.QtCore import QTimer
from PySide6.QtGui import QGuiApplication
import huginn_clips as hc
made = []
_init = hc.Clips.__init__
def init(self, *a, **k):
    _init(self, *a, **k)
    made.append(self)
hc.Clips.__init__ = init

class App(QGuiApplication):
    def exec(self):
        def close():
            c = made.pop()
            t0 = time.monotonic()
            for k in range(8):                      # jobs ending one after another around the moment it closes
                c._bg(lambda k=k: time.sleep(max(0, D * (k + 1) / 8 - (time.monotonic() - t0))), lambda r: None, always=True)
            del c
            self.quit()
        QTimer.singleShot(200, close)
        return super().exec()
huginn_app.QGuiApplication = App
sys.argv = ["huginn_app.py", "clips"]
code = huginn_app.main()
print("CLOSED", code, flush=True)
sys.exit(code)
'''
with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
    f.write(CHILD)
runs = []
for d in (40, 80, 120, 160, 200, 300, 400, 600):
    r = subprocess.run([sys.executable, "-X", "faulthandler", f.name, SRC, str(d)], capture_output=True, text=True, timeout=120)
    trouble = [x for x in r.stderr.splitlines() if any(w in x for w in ("Traceback", "Error", "Fatal", "Aborted", "another thread"))]
    runs.append((d, r.returncode, "CLOSED 0" in r.stdout, trouble[:4]))
os.unlink(f.name)
failed = [x for x in runs if x[1] != 0 or not x[2] or x[3]]
check(f"the real app closes cleanly with jobs still going ({len(runs) - len(failed)} of {len(runs)} runs)", not failed, failed)
print(f"{ok} passed, {bad} failed")
sys.exit(1 if bad else 0)
