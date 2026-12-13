"""Damaged alarms, dock preferences, calculator history and recent files (backlog 111 / audit F50).

Damaged files are moved aside and reported instead of being read as empty and overwritten with empty state;
writes are locked across processes and report failures.

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/damaged_state_safe_test.py .
"""
import datetime as dt
import errno
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("not as root: this writes and removes files")

tmp = Path(tempfile.mkdtemp(prefix="f50-state-"))
base_home = tmp / "main"
(base_home / "c").mkdir(parents=True)
(base_home / "d").mkdir(parents=True)
os.environ.update(
    HOME=str(base_home),
    XDG_CONFIG_HOME=str(base_home / "c"),
    XDG_DATA_HOME=str(base_home / "d"),
    XDG_RUNTIME_DIR=str(base_home),
    QT_QPA_PLATFORM="offscreen",
)
sys.path[:0] = [str(ROOT / "apps"), str(ROOT / "shell")]

from PySide6.QtCore import QCoreApplication  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402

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


def wait_for(pred, timeout: float = 1.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        if pred():
            return True
        time.sleep(0.01)
    QCoreApplication.processEvents()
    return bool(pred())


def make_env(home_dir: Path) -> dict:
    return {
        **os.environ,
        "HOME": str(home_dir),
        "XDG_CONFIG_HOME": str(home_dir / "c"),
        "XDG_DATA_HOME": str(home_dir / "d"),
        "XDG_RUNTIME_DIR": str(home_dir),
        "QT_QPA_PLATFORM": "offscreen",
    }


def run_together(home_dir: Path, bodies: list[str]):
    prelude = (
        f"import datetime as dt, json, os, sys, time\n"
        f"from pathlib import Path\n"
        f"sys.path[:0] = [{str(ROOT / 'apps')!r}, {str(ROOT / 'shell')!r}]\n"
        f"def ready():\n"
        f"    print('ready', flush=True)\n"
        f"    sys.stdin.readline()\n"
    )
    procs = [
        subprocess.Popen(
            [sys.executable, "-c", prelude + body],
            env=make_env(home_dir),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for body in bodies
    ]
    for p in procs:
        line = p.stdout.readline()
        if line != "ready\n":
            err = p.stderr.read()
            for other in procs:
                other.kill()
            sys.exit(f"worker failed to start: {line!r} {err}")
    for p in procs:
        p.stdin.write("go\n")
        p.stdin.flush()
    out = [p.communicate(timeout=60) for p in procs]
    return [p.returncode for p in procs], out


try:
    import huginn_alarms as alarms
    import huginn_store as store

    # ====================================================================================== 1. Alarms (huginn_alarms.py)
    clock_file = alarms.path()
    clock_file.parent.mkdir(parents=True, exist_ok=True)
    clock_file.write_text("{damaged alarms")
    got = alarms.read()
    kept = list(clock_file.parent.glob("clock.json.damaged-*"))
    check("alarms: damaged clock.json is moved aside on read(), reported, and not recreated empty",
          len(kept) == 1 and kept[0].read_text() == "{damaged alarms" and not clock_file.exists()
          and bool(alarms.problem) and got["alarms"] == [],
          (kept, clock_file.exists(), alarms.problem))
    for k in kept:
        k.unlink()

    # damaged clock.json on change() raises Damaged and never saves empty back
    clock_file.write_text("[not-a-dict]")
    raised_damaged = False
    try:
        alarms.change(lambda d: d["alarms"].append({"id": "x1", "time": "08:00", "days": [], "label": "X", "on": True}))
    except store.Damaged as err:
        raised_damaged = bool(err.kept) and Path(err.kept).read_text() == "[not-a-dict]"
    check("alarms: change() on damaged clock.json keeps it aside, raises Damaged, and writes nothing",
          raised_damaged and not clock_file.exists() and bool(alarms.problem),
          (raised_damaged, clock_file.exists(), alarms.problem))
    for k in clock_file.parent.glob("clock.json.damaged-*"):
        k.unlink()

    # damaged clock.json on due() and missed() moves aside and writes nothing
    clock_file.write_text("{broken-due")
    now = dt.datetime(2026, 12, 13, 8, 1)
    due_res = alarms.due(now, {})
    kept_due = list(clock_file.parent.glob("clock.json.damaged-*"))
    check("alarms: due() on damaged clock.json moves aside and leaves no empty file",
          due_res == [] and len(kept_due) == 1 and not clock_file.exists(), (due_res, kept_due))
    for k in kept_due:
        k.unlink()

    clock_file.write_text("{broken-missed")
    missed_res = alarms.missed(now)
    kept_m = list(clock_file.parent.glob("clock.json.damaged-*"))
    check("alarms: missed() on damaged clock.json moves aside and writes nothing",
          missed_res == [] and len(kept_m) == 1 and not clock_file.exists(), (missed_res, kept_m))
    for k in kept_m:
        k.unlink()

    # unreadable clock.json (permission error) is never moved or overwritten by change()
    clock_file.write_text(json.dumps({"alarms": [{"id": "keep1", "time": "07:00", "days": [], "label": "Keep", "on": True}], "cities": [], "rang": {}}))
    os.chmod(clock_file, 0o000)
    unreadable_refused = False
    try:
        alarms.change(lambda d: d["alarms"].clear())
    except OSError:
        unreadable_refused = True
    finally:
        os.chmod(clock_file, 0o600)
    check("alarms: unreadable clock.json is never overwritten by change()",
          unreadable_refused and json.loads(clock_file.read_text())["alarms"][0]["id"] == "keep1",
          (unreadable_refused, clock_file.read_text()))

    # failed save reports problem and keeps old file intact
    os.chmod(clock_file.parent, 0o500)
    save_failed = False
    try:
        alarms.change(lambda d: d["alarms"].append({"id": "z1", "time": "09:00", "days": [], "label": "Z", "on": True}))
    except OSError:
        save_failed = True
    finally:
        os.chmod(clock_file.parent, 0o700)
    check("alarms: failed save raises OSError, sets problem, and preserves existing clock.json",
          save_failed and bool(alarms.problem) and [a["id"] for a in json.loads(clock_file.read_text())["alarms"]] == ["keep1"],
          (save_failed, alarms.problem))

    # network share without flock still works (huginn_store.locked degrades gracefully)
    import fcntl
    with patch.object(fcntl, "flock", side_effect=OSError(errno.ENOTSUP, "Operation not supported")):
        alarms.change(lambda d: d.update(extraFutureKey="kept"))
    check("alarms: change() works when flock is unsupported and preserves unknown keys",
          json.loads(clock_file.read_text()).get("extraFutureKey") == "kept")

    # real multi-process concurrency: shell (rang/missed) + Clock (saveAlarm/addCity/setAlarmOn) at once
    mp_home = tmp / "alarms_mp"
    (mp_home / "c/huginn").mkdir(parents=True)
    mp_clock = mp_home / "c/huginn/clock.json"
    seed_alarms = [
        {"id": f"shell{i}", "time": "07:00", "days": [], "label": f"S{i}", "on": True}
        for i in range(6)
    ]
    mp_clock.write_text(json.dumps({"alarms": seed_alarms, "cities": [["Reykjavík", "Atlantic/Reykjavik"]], "rang": {}}))
    clock_worker = """
from PySide6.QtGui import QGuiApplication
app = QGuiApplication([])
from huginn_app_clock import Clock
c = Clock(False)
ready()
for i in range(6):
    c.saveAlarm("", f"{10 + i:02d}:15", [0, 1, 2, 3, 4], f"Clock {i}")
c.addCity("Tokyo", "Asia/Tokyo")
"""
    shell_worker = """
import huginn_alarms as ha
ready()
now = dt.datetime(2026, 12, 13, 7, 1)
for i in range(6):
    ha.rang(f"shell{i}@2026-12-13T07:00", snooze=(i % 2 == 0), now=now)
"""
    city_worker = """
import huginn_alarms as ha
ready()
for city, zone in [("London", "Europe/London"), ("Paris", "Europe/Paris"), ("Berlin", "Europe/Berlin")]:
    ha.change(lambda d, c=city, z=zone: d["cities"].append([c, z]) if [c, z] not in d["cities"] else None)
"""
    codes, outs = run_together(mp_home, [clock_worker, shell_worker, city_worker])
    final_clock = json.loads(mp_clock.read_text())
    by_label = {a["label"]: a for a in final_clock["alarms"]}
    by_id = {a["id"]: a for a in final_clock["alarms"]}
    city_names = {c[0] for c in final_clock["cities"]}
    check("alarms: real Clock and shell processes changing clock.json at once lose nothing",
          codes == [0, 0, 0]
          and all(f"Clock {i}" in by_label for i in range(6))
          and all(by_id[f"shell{i}"].get("snooze") for i in range(0, 6, 2))
          and all(not by_id[f"shell{i}"].get("on") for i in range(1, 6, 2))
          and {"Reykjavík", "Tokyo", "London", "Paris", "Berlin"}.issubset(city_names),
          (codes, outs, len(final_clock["alarms"]), city_names))

    # ====================================================================================== 2. Dock preferences (huginn_deskprefs.py)
    import huginn_deskprefs as dp

    dp_dir = tmp / "deskprefs"
    dp_dir.mkdir()
    dp.CONFIG = dp_dir
    dp.STACKS = dp_dir / "stacks.json"
    dp.TODAY = dp_dir / "today.json"

    dp.STACKS.write_text("{damaged-stacks")
    dp.TODAY.write_text("{damaged-today")
    dp_errors = []
    prefs = dp.DeskPrefs()
    prefs.failed.connect(dp_errors.append)
    QCoreApplication.processEvents()
    kept_st = list(dp_dir.glob("stacks.json.damaged-*"))
    kept_td = list(dp_dir.glob("today.json.damaged-*"))
    check("deskprefs: damaged stacks.json and today.json are kept aside, reported, and not saved empty",
          len(kept_st) == 1 and kept_st[0].read_text() == "{damaged-stacks"
          and len(kept_td) == 1 and kept_td[0].read_text() == "{damaged-today"
          and not dp.STACKS.exists() and not dp.TODAY.exists()
          and len(dp_errors) >= 2 and bool(prefs.problem),
          (kept_st, kept_td, dp_errors, prefs.problem))
    for k in kept_st + kept_td:
        k.unlink()

    # corrupted while running: known folders stay, damaged copy kept, error reported
    dp.STACKS.write_text(json.dumps({"folders": ["/custom/A", "/custom/B"], "sort": "date", "view": "list", "clear30": False}))
    dp.TODAY.write_text(json.dumps({"islands": {"month": True, "weather": False, "agenda": True, "clocks": True}, "clocks": ["Tokyo"]}))
    prefs2 = dp.DeskPrefs()
    dp_errors2 = []
    prefs2.failed.connect(dp_errors2.append)
    dp.STACKS.write_text("{corrupted-later")
    prefs2.setStack("sort", "name")
    settled = prefs2._stacks_file.settle(5.0)
    wait_for(lambda: len(dp_errors2) >= 1)
    saved_st = json.loads(dp.STACKS.read_text()) if dp.STACKS.exists() else {}
    kept_st2 = list(dp_dir.glob("stacks.json.damaged-*"))
    check("deskprefs: stacks.json corrupted while running is kept aside, reported, and preserves known folders",
          settled and len(kept_st2) == 1 and kept_st2[0].read_text() == "{corrupted-later"
          and saved_st.get("folders") == ["/custom/A", "/custom/B"] and saved_st.get("sort") == "name"
          and len(dp_errors2) >= 1,
          (settled, kept_st2, saved_st, dp_errors2))
    for k in kept_st2:
        k.unlink()

    # unreadable stacks.json on startup blocks overwriting
    dp.STACKS.write_text(json.dumps({"folders": ["/secret"], "sort": "date"}))
    os.chmod(dp.STACKS, 0o000)
    prefs3 = dp.DeskPrefs()
    dp_errors3 = []
    prefs3.failed.connect(dp_errors3.append)
    QCoreApplication.processEvents()
    prefs3.setStack("sort", "kind")
    prefs3._stacks_file.settle(5.0)
    QCoreApplication.processEvents()
    os.chmod(dp.STACKS, 0o600)
    check("deskprefs: unreadable stacks.json is reported and never overwritten",
          json.loads(dp.STACKS.read_text())["folders"] == ["/secret"] and len(dp_errors3) >= 1,
          (dp.STACKS.read_text(), dp_errors3))

    # failed save on read-only dir reports failure
    os.chmod(dp_dir, 0o500)
    dp_errors4 = []
    prefs2.failed.connect(dp_errors4.append)
    prefs2.setStack("view", "grid")
    res_ro = prefs2._stacks_file.settle(5.0)
    wait_for(lambda: len(dp_errors4) >= 1)
    os.chmod(dp_dir, 0o700)
    check("deskprefs: failed save reports via failed signal and leaves file intact",
          not res_ro and len(dp_errors4) >= 1 and json.loads(dp.STACKS.read_text())["folders"] == ["/secret"],
          (res_ro, dp_errors4))

    # ====================================================================================== 3. Calculator (huginn_app_calculator.py)
    from huginn_app_calculator import Calculator

    calc_file = base_home / "d/huginn/calculator.json"
    calc_file.parent.mkdir(parents=True, exist_ok=True)
    calc_file.write_text("{broken-calc")
    calc = Calculator(False)
    calc_errs = []
    calc.failed.connect(calc_errs.append)
    QCoreApplication.processEvents()
    kept_c = list(calc_file.parent.glob("calculator.json.damaged-*"))
    check("calculator: damaged calculator.json is moved aside on load, reported, and not saved empty",
          len(kept_c) == 1 and kept_c[0].read_text() == "{broken-calc"
          and not calc_file.exists() and len(calc_errs) >= 1 and bool(calc.problem),
          (kept_c, calc_file.exists(), calc_errs, calc.problem))
    for k in kept_c:
        k.unlink()

    # wrong shape ({"history": "not-a-list"}) is also moved aside
    calc_file.write_text(json.dumps({"history": "bad-shape", "degrees": True}))
    calc_bad = Calculator(False)
    calc_bad_errs = []
    calc_bad.failed.connect(calc_bad_errs.append)
    QCoreApplication.processEvents()
    kept_cb = list(calc_file.parent.glob("calculator.json.damaged-*"))
    check("calculator: wrong-shape calculator.json is kept aside and reported",
          len(kept_cb) == 1 and not calc_file.exists() and len(calc_bad_errs) >= 1, (kept_cb, calc_bad_errs))
    for k in kept_cb:
        k.unlink()

    # unreadable calculator.json blocks overwrite
    calc_file.write_text(json.dumps({"history": [{"sum": "9+9", "result": "18"}], "degrees": False}))
    os.chmod(calc_file, 0o000)
    calc_un = Calculator(False)
    un_errs = []
    calc_un.failed.connect(un_errs.append)
    QCoreApplication.processEvents()
    calc_un.solve("1+1")
    calc_un._later.settle(5.0)
    QCoreApplication.processEvents()
    os.chmod(calc_file, 0o600)
    check("calculator: unreadable calculator.json is reported and never overwritten by solve()",
          json.loads(calc_file.read_text())["history"][0]["sum"] == "9+9" and len(un_errs) >= 1,
          (calc_file.read_text(), un_errs))

    # corrupted while running preserves known history
    calc_live = Calculator(False)
    live_errs = []
    calc_live.failed.connect(live_errs.append)
    calc_file.write_text("{corrupted-midrun")
    calc_live.solve("4+4")
    settled_c = calc_live._later.settle(5.0)
    wait_for(lambda: len(live_errs) >= 1)
    saved_c = json.loads(calc_file.read_text())
    kept_cl = list(calc_file.parent.glob("calculator.json.damaged-*"))
    check("calculator: file corrupted while running is kept aside, reported, and preserves history",
          settled_c and len(kept_cl) == 1 and [h["sum"] for h in saved_c["history"]] == ["4+4", "9+9"]
          and saved_c["degrees"] is False and len(live_errs) >= 1,
          (settled_c, kept_cl, saved_c, live_errs))
    for k in kept_cl:
        k.unlink()

    # failed save reports error and keeps old file
    os.chmod(calc_file.parent, 0o500)
    ro_errs = []
    calc_live.failed.connect(ro_errs.append)
    calc_live.solve("7+7")
    res_c_ro = calc_live._later.settle(5.0)
    wait_for(lambda: len(ro_errs) >= 1)
    os.chmod(calc_file.parent, 0o700)
    check("calculator: failed save reports error and preserves existing history",
          not res_c_ro and len(ro_errs) >= 1 and [h["sum"] for h in json.loads(calc_file.read_text())["history"]] == ["4+4", "9+9"],
          (res_c_ro, ro_errs))

    # concurrent real Calculator processes keep all sums
    calc_mp = tmp / "calc_mp"
    (calc_mp / "d/huginn").mkdir(parents=True)
    calc_bodies = [
        f"""
from PySide6.QtGui import QGuiApplication
app = QGuiApplication([])
from huginn_app_calculator import Calculator
c = Calculator(False)
ready()
for j in range(5):
    c.solve(f"{w * 10 + 1} + {{j + 1}}")
c._later.settle(10.0)
"""
        for w in range(4)
    ]
    c_codes, c_outs = run_together(calc_mp, calc_bodies)
    mp_hist = json.loads((calc_mp / "d/huginn/calculator.json").read_text())["history"]
    got_sums = {h["sum"] for h in mp_hist}
    expected_sums = {f"{w * 10 + 1} + {j + 1}" for w in range(4) for j in range(5)}
    check("calculator: four real processes solving sums at once lose none",
          c_codes == [0] * 4 and expected_sums.issubset(got_sums), (c_codes, len(got_sums), c_outs))

    # ====================================================================================== 4. Recent files (huginn_recent.py)
    import huginn_recent as recent

    if recent.GLib is None:
        check("recent: GLib available for testing", False, "PyGObject GLib missing")
    else:
        r_dir = tmp / "recent"
        r_dir.mkdir()
        recent.XBEL = r_dir / "recently-used.xbel"
        sample1 = r_dir / "doc1.txt"
        sample1.write_text("hello")

        # damaged XBEL on read (latest / for_app) moves aside and writes nothing
        recent.XBEL.write_text("<not valid xml")
        rows = recent.latest(3)
        kept_r = list(r_dir.glob("recently-used.xbel.damaged-*"))
        check("recent: damaged recently-used.xbel is moved aside on read, reported, and not saved empty",
              len(kept_r) == 1 and kept_r[0].read_text() == "<not valid xml"
              and not recent.XBEL.exists() and bool(recent.problem),
              (kept_r, recent.XBEL.exists(), recent.problem, rows))
        for k in kept_r:
            k.unlink()

        # damaged XBEL on note() moves damaged copy aside before writing the new entry
        recent.XBEL.write_text("<corrupt-before-note")
        recent.note(str(sample1), "huginn-writer", "huginn-writer %u")
        kept_rn = list(r_dir.glob("recently-used.xbel.damaged-*"))
        check("recent: damaged recently-used.xbel on note() is kept aside, reported, and new entry saved",
              len(kept_rn) == 1 and kept_rn[0].read_text() == "<corrupt-before-note"
              and recent.XBEL.exists() and sample1.name in recent.XBEL.read_text()
              and bool(recent.problem),
              (kept_rn, recent.problem))
        for k in kept_rn:
            k.unlink()

        # unreadable XBEL is never overwritten by note()
        before_xbel = recent.XBEL.read_text()
        os.chmod(recent.XBEL, 0o000)
        sample2 = r_dir / "doc2.txt"
        sample2.write_text("second")
        recent.problem = ""
        recent.note(str(sample2), "huginn-writer", "huginn-writer %u")
        os.chmod(recent.XBEL, 0o600)
        check("recent: unreadable recently-used.xbel is reported and never overwritten by note()",
              recent.XBEL.read_text() == before_xbel and bool(recent.problem),
              (recent.problem, sample2.name in recent.XBEL.read_text()))

        # failed save on read-only dir reports problem, leaves old file intact and no leftovers
        os.chmod(r_dir, 0o500)
        recent.problem = ""
        recent.note(str(sample2), "huginn-writer", "huginn-writer %u")
        os.chmod(r_dir, 0o700)
        leftovers = [p.name for p in r_dir.glob(".*recently-used*")]
        check("recent: failed save reports problem, keeps existing file, leaves no temp files",
              bool(recent.problem) and recent.XBEL.read_text() == before_xbel and not leftovers,
              (recent.problem, leftovers))

        # fsync called on both temp file and parent dir
        fsyncs = []
        real_fsync = os.fsync
        with patch("os.fsync", side_effect=lambda fd: (fsyncs.append(fd), real_fsync(fd))[1]):
            recent.note(str(sample2), "huginn-writer", "huginn-writer %u")
        check("recent: note() fsyncs both temp file and parent folder",
              len(fsyncs) == 2 and sample2.name in recent.XBEL.read_text(), fsyncs)

        # concurrent real processes calling note() lose no entries
        rmp = tmp / "recent_mp"
        (rmp / "d").mkdir(parents=True)
        (rmp / "c").mkdir(parents=True)
        files = []
        for i in range(6):
            p = rmp / f"file_{i}.txt"
            p.write_text(f"content {i}")
            files.append(p)
        r_bodies = [
            f"""
import huginn_recent as hr
ready()
hr.note({str(p)!r}, "huginn-writer", "huginn-writer %u")
"""
            for p in files
        ]
        r_codes, r_outs = run_together(rmp, r_bodies)
        xbel_text = (rmp / "d/recently-used.xbel").read_text() if (rmp / "d/recently-used.xbel").exists() else ""
        check("recent: six real processes calling note() at once lose no entries",
              r_codes == [0] * 6 and all(p.name in xbel_text for p in files),
              (r_codes, [p.name for p in files if p.name not in xbel_text], r_outs))
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print(f"{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
