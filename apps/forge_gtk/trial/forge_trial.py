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
    write(report)
    if missing or args.preflight:
        return 1 if missing else 0
    from session import run
    return run(report)


if __name__ == "__main__":
    sys.exit(main())
