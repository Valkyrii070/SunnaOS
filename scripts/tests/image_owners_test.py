#!/usr/bin/env python3
"""The installation image keeps each file's own group (backlog 152). Runs the lines of scripts/build.sh that pack it on
a small made-up system: as they are, then with the password check in the wrong group, which must stop the build. Nothing
here is root, so mksquashfs is told the owners (-p) and chown only says what it was asked. Needs squashfs-tools."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

repo = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("not as root")
if not (shutil.which("mksquashfs") and shutil.which("unsquashfs")):
    sys.exit("needs squashfs-tools")

build = (repo / "scripts/build.sh").read_text(encoding="utf-8")
code = "\n".join(line for line in build.splitlines() if not line.lstrip().startswith("#"))
assert "-all-root" not in code, "every file would be given to the group root"
pack = re.search(r"^    find \"\$CHROOT\" -xdev .*?^        \|\| die [^\n]*\n", build, re.M | re.S)
assert pack, "the lines that pack the image weren't found in build.sh"

START = """set -euo pipefail
comp_opts=(-comp gzip)
die() { echo "DIE: $*" >&2; exit 1; }
mksquashfs() { command mksquashfs "$1" "$2" -quiet -no-progress -p "usr/sbin/unix_chkpwd m 2755 0 $HELPER_GROUP" -p "etc/shadow m 640 0 42" -p "var/lib/polkit-1 m 700 983 983" "${@:3}"; }
"""


def packed(helper_group):
    with tempfile.TemporaryDirectory(prefix="image-owners-") as tmp:
        chroot, image, tools = Path(tmp) / "chroot", Path(tmp) / "image", Path(tmp) / "bin"
        for folder in ("usr/sbin", "etc", "var/lib/polkit-1"):
            (chroot / folder).mkdir(parents=True)
        (image / "casper").mkdir(parents=True)
        tools.mkdir()
        (chroot / "usr/sbin/unix_chkpwd").write_text("x")
        (chroot / "etc/shadow").write_text("x")
        (chroot / "etc/group").write_text("root:x:0:\nshadow:x:42:\n")
        (tools / "chown").write_text(f'#!/bin/sh\necho "$@" >> {tmp}/chowned\n')
        (tools / "chown").chmod(0o755)
        done = subprocess.run(["bash", "-c", START + pack.group(0) + "echo packed\n"], capture_output=True, text=True, timeout=60,
                              env={**os.environ, "PATH": f"{tools}:{os.environ['PATH']}", "CHROOT": str(chroot), "IMAGE": str(image), "HELPER_GROUP": helper_group})
        listing = subprocess.run(["unsquashfs", "-lln", str(image / "casper/filesystem.squashfs")], capture_output=True, text=True, timeout=60).stdout
        asked = (Path(tmp) / "chowned").read_text() if (Path(tmp) / "chowned").exists() else ""
        return done, listing, asked, str(chroot)


done, listing, asked, chroot = packed("42")
assert done.returncode == 0 and "packed" in done.stdout, done.stderr
assert re.search(r"^-rwxr-sr-x 0/42 .*/usr/sbin/unix_chkpwd$", listing, re.M), listing
assert re.search(r"^-rw-r----- 0/42 .*/etc/shadow$", listing, re.M), listing
assert re.search(r"^drwx------ 983/983 .*/var/lib/polkit-1$", listing, re.M), listing
if os.getuid() > 999:                                              # (this account stands in for the builder's own)
    assert asked.startswith("-h root:root ") and f"{chroot}/etc/shadow" in asked, asked

done, _listing, _asked, _chroot = packed("0")
assert done.returncode != 0 and "DIE:" in done.stderr and "packed" not in done.stdout, (done.stdout, done.stderr)
print("The image keeps each file's group, and a wrong one on the password check stops the build")
