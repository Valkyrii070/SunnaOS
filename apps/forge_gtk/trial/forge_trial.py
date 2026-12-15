"""Run the local Forge trial from a terminal."""
import argparse
import sys

from results import new_report, preflight, write


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--all", action="store_true", help="run the measurements and guided checks")
    mode.add_argument("--preflight", action="store_true", help="check packages only")
    args = parser.parse_args()
    report = new_report()
    report["preflight"], missing = preflight()
    print(report["preflight"], flush=True)
    if missing:
        report["stop"] = "Preflight failed. Install the missing packages before measuring."
    elif args.all:
        report["stop"] = "This preflight build does not yet include the GTK window."
        print(report["stop"])
    write(report)
    return 1 if "stop" in report else 0


if __name__ == "__main__":
    sys.exit(main())
