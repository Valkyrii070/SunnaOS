#!/usr/bin/env bash
# Ubuntu 24.04 runner or WSL. Run these as your ordinary user:
#   bash scripts/setup-test-env.sh system
#   bash scripts/setup-test-env.sh python /path/to/test-venv
#   bash scripts/setup-test-env.sh run /path/to/test-venv/bin/python ship_test
set -eu

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
case "${1:-}" in
    system)
        sudo apt-get update
        sudo apt-get install -y --no-install-recommends python3-venv python3-gi gir1.2-glib-2.0 python3-numpy python3-scipy \
            python3-cryptography python3-pil python3-regex python3-pyte libegl1 libgl1 libxkbcommon0 libfontconfig1 libdbus-1-3 fonts-noto-core \
            libpulse0 libpulse-mainloop-glib0 libva2 libva-drm2 libdrm2 \
            build-essential gdb dbus-daemon pipewire pipewire-bin pipewire-pulse wireplumber pulseaudio-utils
        ;;
    python)
        venv=${2:?Pass a path for the test virtual environment}
        python3 -m venv --system-site-packages "$venv"
        "$venv/bin/python" -m pip install --require-hashes -r "$root/scripts/ci-smoke-requirements.txt" -r "$root/scripts/ci-test-requirements.txt"
        ;;
    run)
        python=${2:?Pass the test Python executable}
        suite=${3:?Pass the suite name without .py}
        if [ "$(id -u)" = 0 ]; then
            echo "Run test suites as an ordinary user." >&2
            exit 1
        fi
        home=$(mktemp -d)
        trap 'rm -rf -- "$home"' EXIT
        # Forge invokes python3 by name when it probes for the debugger.
        export PATH="$(dirname -- "$python"):$PATH"
        export HOME="$home" QT_QPA_PLATFORM=offscreen PYTHONUNBUFFERED=1
        unset XDG_CACHE_HOME XDG_CONFIG_HOME XDG_DATA_HOME XDG_STATE_HOME
        "$python" "$root/scripts/tests/$suite.py" "$root" "${@:4}"
        ;;
    *)
        echo "Usage: $0 {system | python VENV | run PYTHON SUITE [ARGS...]}" >&2
        exit 2
        ;;
esac
