#!/usr/bin/env python3
"""An ISO whose desktop can't start is never made (scripts/check-image.sh), and the packages Qt only recommends are named.

On 2026-12-13 an image without Qt's Wayland part was built, and could only flicker. Nothing here is built: the check is
given a made-up system, whole and with each of its parts taken out in turn.

    python3 scripts/tests/check_image_test.py .       (not as root)"""
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

repo = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("not as root")
script = repo / "scripts/check-image.sh"
text = script.read_text(encoding="utf-8")
QT = re.search(r"^qt=(\S+)$", text, re.M)[1]
needed = [name.replace("$qt", QT) for name in re.findall(r'^    "([^"|]+)\|', text, re.M)]


def check(root):
    return subprocess.run(["bash", str(script), str(root)], capture_output=True, text=True, timeout=60)


assert f"{QT}/plugins/platforms/libqwayland.so" in needed and "usr/bin/huginn-compositor" in needed, needed
with tempfile.TemporaryDirectory(prefix="check-image-") as tmp:
    root = Path(tmp)
    for name in needed:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text("x")
    whole = check(root)
    assert whole.returncode == 0, whole.stderr
    for name in needed:
        (root / name).unlink()
        gone = check(root)
        assert gone.returncode != 0 and f"/{name}" in gone.stderr, (name, gone.stdout, gone.stderr)
        (root / name).write_text("")                       # (there, but empty: a copy that was cut short)
        assert check(root).returncode != 0, f"an empty {name} was let through"
        (root / name).write_text("x")

# build.sh asks before it packs a system, whichever stage it began from
image_stage = re.search(r"^stage_image\(\) \{.*?^\}", (repo / "scripts/build.sh").read_text(encoding="utf-8"), re.M | re.S)[0]
asked = re.search(r'^    "\$ROOT/scripts/check-image\.sh" "\$CHROOT" \|\| die ', image_stage, re.M)
assert asked and asked.start() < image_stage.index("mksquashfs"), "build.sh packs a system that wasn't looked at"

# nothing else brings these in: they must be in a list by name
listed = {line.split("#")[0].strip() for f in (repo / "config/package-lists").glob("*.list") for line in f.read_text(encoding="utf-8").splitlines()}
for package in ("qt6-wayland", "qt6-svg-plugins", "sound-theme-freedesktop"):
    assert package in listed, f"{package} isn't in config/package-lists: the image would be built without it"
unwanted = {line.split("#")[0].strip() for line in (repo / "config/not-wanted.list").read_text(encoding="utf-8").splitlines()}
assert not unwanted & {"qt6-wayland", "qt6-svg-plugins", "sound-theme-freedesktop"}
print(f"An image without any one of {len(needed)} vital parts is refused, and the packages that bring them are named")
