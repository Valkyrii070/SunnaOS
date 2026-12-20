"""Drive the trial after the package check succeeds."""
import sys
import time

from driver import Driver
from guided import TAB_ROUTE, guided
from typing_trial import typing_test
from measurements import FILES, colours, completions, memory, script, startups, switches
from results import record, write


def run(report):
    interactive = sys.stdin.isatty()
    cold = interactive and input("Is this the first launch after boot? [y/N] ").strip().lower() == "y"
    try:
        startups(report, cold)
    except Exception as exc:
        report["stop"] = f"Startup failed ({exc})."
        write(report)
        return 1
    d = Driver()
    report["stop"] = "Trial incomplete."

    def drive():
        try:
            d.start(time.monotonic())
            colours(d, report)
            d.attach(FILES[0], script(0))
            d.attach(FILES[1], script(1), False)
            if interactive:
                typing_test(d, report)
            else:
                record(report, "T3", None, "No physical key input. At least 300 events required.")
            memory(d, report)
            completions(d, report)
            switches(d, report)
            if interactive:
                d.call(d.ui.bar.set_sensitive, True)
                if not guided(d, report):
                    return
            else:
                record(report, "T7", None, "No operator at the terminal.", details=[TAB_ROUTE])
                for key in ("T8", "T9"):
                    record(report, key, None, "No operator at the terminal.")
            report.pop("stop")
        except Exception as exc:
            report["stop"] = f"Trial interrupted ({exc})."
            print(report["stop"], flush=True)
        finally:
            write(report)
            d.call(d.ui.app.quit)

    d.ui.run(drive)
    if report.get("stop") == "Trial incomplete.":
        report["stop"] = "Window closed before the trial completed."
    write(report)
    return int("stop" in report)
