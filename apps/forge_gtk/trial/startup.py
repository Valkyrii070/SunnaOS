"""A single fresh interpreter for each cold and warm launch."""
import json
import sys

from driver import Driver


def main():
    d = Driver()

    def measure():
        try:
            sample = d.start(float(sys.argv[1]))
            print("START " + json.dumps(sample), flush=True)
        finally:
            d.call(d.ui.app.quit)

    d.ui.run(measure)


if __name__ == "__main__":
    main()
