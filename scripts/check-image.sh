#!/usr/bin/env bash
# check-image.sh <root>: is everything in this system that the desktop can't come up without? Says what's missing, and
# fails. build.sh asks it just before a system is packed, so an ISO that could only flicker is never made.
#
# Qt doesn't depend on these parts, it only recommends them, and the image is built without recommends: one that no
# package list names is lost without a word. On 2026-12-13 that was Qt's Wayland part. Every program of the desktop
# stopped as it started, and the installation drive signed in again and again.
set -euo pipefail
root="${1:?usage: check-image.sh <root of the system>}"
qt=usr/lib/x86_64-linux-gnu/qt6

# a file, and the package or the step of build.sh that brings it
needed=(
    "$qt/plugins/platforms/libqwayland.so|qt6-wayland (programs reach the screen through it)"
    "$qt/plugins/wayland-shell-integration/libxdg-shell.so|libqt6wlshellintegration6 (windows)"
    "$qt/plugins/wayland-graphics-integration-client/libqt-plugin-wayland-egl.so|qt6-wayland (drawing with the graphics card)"
    "$qt/plugins/imageformats/libqsvg.so|qt6-svg-plugins (pictures in SVG, as the logo)"
    "$qt/plugins/iconengines/libqsvgicon.so|qt6-svg-plugins (icons)"
    "$qt/plugins/platformthemes/libhuginntheme.so|build_qt in build.sh (Sunna's look)"
    "$qt/qml/org/huginn/layershell/libhuginnlayershell.so|build_qt in build.sh (the bar and the dock)"
    "usr/bin/huginn-compositor|build_compositor in build.sh"
    "usr/share/huginn-shell/huginn_shell.py|stage_customise in build.sh"
    "usr/share/huginn-apps/huginn_app.py|stage_customise in build.sh"
)
missing=0
for line in "${needed[@]}"; do
    file="${line%%|*}" from="${line#*|}"
    if [[ ! -s "$root/$file" ]]; then
        echo "missing from the image: /$file, from $from" >&2
        missing=$((missing + 1))
    fi
done
if (( missing )); then
    echo "The desktop can't start without these ($missing). Is the package in config/package-lists?" >&2
    exit 1
fi
echo "The image has what the desktop needs to start."
