#!/usr/bin/env python3
"""Pack a tiny image with the build's real ownership and compression settings (backlog 152 and 153).
Nothing runs as root. mksquashfs is told the owners (-p) and chown only says what it was asked. Needs squashfs-tools."""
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
pack = re.search(r"^    local comp_opts=.*?(?=^    du -sx --block-size=1 )", build, re.M | re.S)
assert pack, "the lines that pack the image weren't found in build.sh"

START = """set -euo pipefail
source "$BUILD_CONFIG"
if [[ -n "$COMP_OVERRIDE" ]]; then SQUASHFS_COMP="$COMP_OVERRIDE"; fi
die() { echo "DIE: $*" >&2; exit 1; }
mksquashfs() {
    local src="$1" dest="$2"
    shift 2
    local options=()
    if [[ "$FORCE_GZIP" == 1 ]]; then
        options=(-comp gzip)
        while (( $# )); do
            case "$1" in
                -comp|-Xcompression-level) shift 2 ;;
                *) options+=("$1"); shift ;;
            esac
        done
    else
        options=("$@")
    fi
    command mksquashfs "$src" "$dest" -quiet -no-progress -processors 1 -p "usr/sbin/unix_chkpwd m 2755 0 $HELPER_GROUP" \
        -p "etc/shadow m 640 0 42" -p "var/lib/polkit-1 m 700 983 983" "${options[@]}"
}
"""


def packed(helper_group, comp_override="", force_gzip=False):
    with tempfile.TemporaryDirectory(prefix="image-owners-") as tmp:
        chroot, image, tools = Path(tmp) / "chroot", Path(tmp) / "image", Path(tmp) / "bin"
        for folder in ("usr/sbin", "etc", "var/lib/polkit-1", "boot"):
            (chroot / folder).mkdir(parents=True)
        (image / "casper").mkdir(parents=True)
        tools.mkdir()
        (chroot / "usr/sbin/unix_chkpwd").write_text("x")
        (chroot / "etc/shadow").write_text("x")
        (chroot / "etc/group").write_text("root:x:0:\nshadow:x:42:\n")
        (chroot / "boot/vmlinuz-fixture").write_text("kernel")
        (chroot / "boot/initrd.img-fixture").write_text("initrd")
        (tools / "chown").write_text(f'#!/bin/sh\necho "$@" >> {tmp}/chowned\n')
        (tools / "chown").chmod(0o755)
        done = subprocess.run(["bash", "-c", START + "pack_image() {\n" + pack.group(0) + "}\npack_image\necho packed\n"],
                              capture_output=True, text=True, timeout=60,
                              env={**os.environ, "PATH": f"{tools}:{os.environ['PATH']}", "CHROOT": str(chroot), "IMAGE": str(image),
                                   "HELPER_GROUP": helper_group, "BUILD_CONFIG": str(repo / "config/build.conf"), "LC_ALL": "C",
                                   "COMP_OVERRIDE": comp_override, "FORCE_GZIP": str(int(force_gzip))})
        squashfs = str(image / "casper/filesystem.squashfs")
        listing = subprocess.run(["unsquashfs", "-lln", squashfs], capture_output=True, text=True, timeout=60).stdout
        stats = subprocess.run(["unsquashfs", "-s", squashfs], capture_output=True, text=True, timeout=60).stdout
        asked = (Path(tmp) / "chowned").read_text() if (Path(tmp) / "chowned").exists() else ""
        return done, listing, stats, asked, str(chroot)


done, listing, stats, asked, chroot = packed("42")
assert done.returncode == 0 and "packed" in done.stdout, done.stderr
assert re.search(r"^Compression zstd$", stats, re.M) and re.search(r"^\s+compression-level 19$", stats, re.M), stats
assert "/boot/vmlinuz-fixture\n" in listing and "/boot/initrd.img-fixture\n" in listing, listing
assert re.search(r"^-rwxr-sr-x 0/42 .*/usr/sbin/unix_chkpwd$", listing, re.M), listing
assert re.search(r"^-rw-r----- 0/42 .*/etc/shadow$", listing, re.M), listing
assert re.search(r"^drwx------ 983/983 .*/var/lib/polkit-1$", listing, re.M), listing
if os.getuid() > 999:                                              # (this account stands in for the builder's own)
    assert asked.startswith("-h root:root ") and f"{chroot}/etc/shadow" in asked, asked

done, _listing, _stats, _asked, _chroot = packed("0")
assert done.returncode != 0 and "DIE:" in done.stderr and "packed" not in done.stdout, (done.stdout, done.stderr)
done, _listing, stats, _asked, _chroot = packed("42", comp_override="lz4")
assert done.returncode == 0 and re.search(r"^Compression lz4$", stats, re.M), (done.stderr, stats)
done, _listing, stats, _asked, _chroot = packed("42", force_gzip=True)
assert re.search(r"^Compression gzip$", stats, re.M), stats
assert done.returncode != 0 and "uses gzip compression, but zstd was requested" in done.stderr and "packed" not in done.stdout, done
print("The image keeps owners and boot files, uses zstd level 19 or lz4, and rejects wrong compression")
