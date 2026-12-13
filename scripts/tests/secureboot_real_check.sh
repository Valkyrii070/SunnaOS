#!/usr/bin/env bash
# shellcheck disable=SC2034  # (some variables are only read inside check's eval strings and build.sh's menu)
# Secure Boot, checked for real: throwaway VMs whose firmware is a PC's (OVMF with Microsoft's keys enrolled and
# Secure Boot on), started from
#   1. an ISO made by scripts/iso-boot.sh exactly as the build makes it, around the image's own kernel, as a DVD and as
#      a USB stick, and also with Secure Boot off and on an old BIOS PC (the same ISO has to start everywhere);
#   2. the control: the same files made into an ISO the old way (grub-mkrescue, unsigned GRUB), which Secure Boot
#      must refuse, so the check can tell the two apart;
#   3. a disk laid out the way the installer leaves one: GPT, an EFI partition with shim and the signed GRUB where
#      grub-install --uefi-secure-boot puts them (EFI/ubuntu, and EFI/BOOT for firmware with no entry), the
#      installer's own pointer files (huginn_install_engine.grub_pointers), and the system on btrfs in subvolume @.
#      Twice: with GRUB in EFI/BOOT (the installer's erase mode), and with only shim's fallback there, which adds the
#      boot entry and starts EFI/ubuntu (as on a PC where the entry was lost).
# Each VM is stopped as soon as the kernel has said whether Secure Boot was on. The kernel's own words are the proof:
# "Secure boot enabled" and "Kernel is locked down from EFI Secure Boot mode".
# Needs root, qemu-system-x86_64, OVMF, xorriso, mtools, mkfs.vfat, sfdisk, mkfs.btrfs (and btrfs mounts), python3,
# and the build's chroot (for the signed files and the kernel). About five minutes without KVM.
# Usage: secureboot_real_check.sh [CHROOT]
set -uo pipefail
KIT="${HUGINN_KIT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}"   # (HUGINN_KIT: when run from a copy)
CHROOT="${1:-/var/tmp/hb/work/chroot}"
VM="$KIT/scripts/tests/sbvm.sh"
W="$(mktemp -d /var/tmp/sbcheck.XXXXXX)"
ok=0; bad=0
check() { if eval "$2"; then ok=$((ok + 1)); echo "ok   $1"; else bad=$((bad + 1)); echo "FAIL $1"; fi; }
cleanup() { mountpoint -q "$W/mnt" && umount "$W/mnt"; rm -rf "$W"; }
trap cleanup EXIT
said() { tr -d '\r' < "$1" | grep -qaE "$2"; }
grub_quiet() {   # no GRUB error before the kernel started (a missing module, a menu it couldn't read...)
    # One is expected from a USB stick: the signed GRUB first looks for /boot/ in the EFI partition it started from (it
    # can't read FAT), then finds the ISO beside it by .disk/info. The menu's first drawing wipes it, nobody waits.
    local known='file `/boot/'"'"' not found'
    [[ "${2:-}" == usb ]] || known='^$'
    ! tr -d '\r' < "$1" | sed '/Linux version/,$d' | grep -a "error:" | grep -qv -- "$known"
}

kernel="$(find "$CHROOT/boot" -maxdepth 1 -name 'vmlinuz-*' | sort -V | tail -1)"
initrd="$(find "$CHROOT/boot" -maxdepth 1 -name 'initrd.img-*' | sort -V | tail -1)"
[[ -n "$kernel" && -n "$initrd" ]] || { echo "no kernel in $CHROOT" >&2; exit 2; }
echo "kernel: $(basename "$kernel")"
check "the kernel is signed by Canonical" 'chroot "$CHROOT" sbverify --list "/boot/$(basename "$kernel")" 2>/dev/null | grep -q "Canonical Ltd. Master Certificate Authority"'

# The menu: the build's own, read from scripts/build.sh, with the serial line on, a mark, no waiting, and the kernel's
# messages shown (quiet would hide the lines this check reads)
SERIAL='serial --unit=0 --speed=115200
terminal_input console serial
terminal_output console serial'
mkdir -p "$W/img/casper" "$W/img/boot/grub" "$W/img/.disk"
cp "$kernel" "$W/img/casper/vmlinuz"; cp "$initrd" "$W/img/casper/initrd"
echo "Huginn OS 0.1 \"check\" - amd64 (secure boot check)" > "$W/img/.disk/info"
DISTRO_NAME="Huginn OS"
menu="$(eval "cat <<GRUB
$(sed -n '/cat > "\$IMAGE\/boot\/grub\/grub.cfg" <<GRUB/,/^GRUB$/p' "$KIT/scripts/build.sh" | sed '1d;$d')
GRUB")"
[[ "$menu" == *menuentry* ]] || { echo "couldn't read the menu in scripts/build.sh" >&2; exit 2; }
{ echo "$SERIAL"; echo 'echo "huginn-check: the live menu"'
  sed -e 's/^set timeout=.*/set timeout=0/' -e 's/ quiet splash / console=ttyS0,115200 loglevel=7 /' <<< "$menu"; } > "$W/img/boot/grub/grub.cfg"
cp -a "$W/img" "$W/img-unsigned"
bash "$KIT/scripts/iso-boot.sh" "$CHROOT" "$W/img" "$W/sb.iso" HUGINN_CHECK 1764300000 > "$W/iso.log" 2>&1
report="$(xorriso -indev "$W/sb.iso" -report_el_torito plain 2>/dev/null)"
check "the ISO starts on BIOS and on UEFI (El Torito for both)" '[[ "$report" == *"BIOS  y"* && "$report" == *"UEFI  y"* ]]'
check "…with an EFI partition, for USB sticks" 'sfdisk -l "$W/sb.iso" 2>/dev/null | grep -q "EFI System"'
esp_at() {      # where the EFI partition starts in an image, in bytes
    sfdisk -J "$1" | python3 -c 'import json, sys
t = json.load(sys.stdin)["partitiontable"]
print(next(p["start"] for p in t["partitions"] if p["type"].upper() in ("C12A7328-F81F-11D2-BA4B-00A0C93EC93B", "EF")) * t.get("sectorsize", 512))'
}
esp_files="$(mdir -/ -b -i "$W/sb.iso@@$(esp_at "$W/sb.iso")" ::/EFI 2>/dev/null)"
check "…which holds shim (Microsoft's signature), the signed GRUB and MokManager" \
    '[[ "$esp_files" == *"/EFI/BOOT/BOOTX64.EFI"* && "$esp_files" == *"/EFI/BOOT/grubx64.efi"* && "$esp_files" == *"/EFI/BOOT/mmx64.efi"* ]] &&
     chroot "$CHROOT" sbverify --list /usr/lib/shim/shimx64.efi.signed.latest 2>/dev/null | grep -q "Microsoft Corporation UEFI CA"'

for run in "secure dvd" "secure usb" "uefi dvd" "bios dvd" "bios usb"; do
    set -- $run
    log="$W/$1-$2.log"; media="$2"     # (check's eval has its own $1 and $2)
    bash "$VM" "$log" 300 "$1" "$2" "$W/sb.iso"
    case "$1" in
        secure) check "Secure Boot on, from a $2: shim, the signed GRUB and the signed kernel start" 'said "$log" "huginn-check: the live menu" && said "$log" "secureboot: Secure boot enabled"'
                check "…the kernel locks itself down, as under Secure Boot it should" 'said "$log" "Kernel is locked down from EFI Secure Boot mode"'
                check "…and GRUB had no errors on the way" 'grub_quiet "$log" "$media"' ;;
        uefi)   check "Secure Boot off, from a $2: starts as before, with no GRUB errors" 'said "$log" "huginn-check: the live menu" && said "$log" "secureboot: Secure boot disabled" && grub_quiet "$log" "$media"' ;;
        bios)   check "an old BIOS PC, from a $2: starts as before, with no GRUB errors" 'said "$log" "huginn-check: the live menu" && said "$log" "Linux version" && grub_quiet "$log" "$media"' ;;
    esac
done

# The control: unsigned GRUB (grub-mkrescue, how the ISO used to be made) is refused by Secure Boot
if command -v grub-mkrescue >/dev/null; then
    grub-mkrescue -o "$W/unsigned.iso" "$W/img-unsigned" > /dev/null 2>&1
    bash "$VM" "$W/control.log" 150 secure dvd "$W/unsigned.iso"
    check "the control: an ISO with unsigned GRUB never reaches the kernel under Secure Boot" '! said "$W/control.log" "Linux version"'
else
    echo "(no grub-mkrescue here: the control is skipped)"
fi

# An installed disk, laid out as the installer leaves it
truncate -s 1124M "$W/root.img"
mkfs.btrfs -f -q -L "Huginn OS" "$W/root.img"
mkdir -p "$W/mnt"; mount -o loop "$W/root.img" "$W/mnt"
btrfs subvolume create "$W/mnt/@" > /dev/null
mkdir -p "$W/mnt/@/boot/grub"
cp "$kernel" "$W/mnt/@/boot/vmlinuz"; cp "$initrd" "$W/mnt/@/boot/initrd.img"
uuid="$(blkid -s UUID -o value "$W/root.img")"
cat > "$W/mnt/@/boot/grub/grub.cfg" <<GRUB
$SERIAL
echo "huginn-check: the installed system's menu"
set default=0
set timeout=0
menuentry "Huginn OS" {
    search --no-floppy --fs-uuid --set=root $uuid
    linux /@/boot/vmlinuz root=UUID=$uuid rootflags=subvol=@ ro console=ttyS0,115200 loglevel=7 panic=5
    initrd /@/boot/initrd.img
}
GRUB
umount "$W/mnt"
for layout in removable fallback; do
    esp="$W/esp-$layout"; mkdir -p "$esp/EFI/ubuntu" "$esp/EFI/BOOT"
    # where grub-install --uefi-secure-boot --bootloader-id=ubuntu puts the signed files
    cp "$CHROOT/usr/lib/shim/shimx64.efi.signed.latest" "$esp/EFI/ubuntu/shimx64.efi"
    cp "$CHROOT/usr/lib/grub/x86_64-efi-signed/grubx64.efi.signed" "$esp/EFI/ubuntu/grubx64.efi"
    cp "$CHROOT/usr/lib/shim/mmx64.efi" "$esp/EFI/ubuntu/mmx64.efi"
    cp "$CHROOT/usr/lib/shim/BOOTX64.CSV" "$esp/EFI/ubuntu/BOOTX64.CSV"
    cp "$CHROOT/usr/lib/shim/shimx64.efi.signed.latest" "$esp/EFI/BOOT/BOOTX64.EFI"
    cp "$CHROOT/usr/lib/shim/mmx64.efi" "$esp/EFI/BOOT/mmx64.efi"
    if [[ "$layout" == removable ]]; then                          # grub-install --removable (the erase mode)
        cp "$CHROOT/usr/lib/grub/x86_64-efi-signed/grubx64.efi.signed" "$esp/EFI/BOOT/grubx64.efi"
    else                                                           # shim's fallback: adds the entry, starts EFI/ubuntu
        cp "$CHROOT/usr/lib/shim/fbx64.efi" "$esp/EFI/BOOT/fbx64.efi"
    fi
    PYTHONPATH="$KIT/apps" python3 -c "import sys, pathlib, huginn_install_engine as E; print(*E.grub_pointers(pathlib.Path(sys.argv[1]), sys.argv[2], '/@/boot/grub'))" \
        "$esp/EFI" "$uuid" > "$W/pointers-$layout.txt"
    mkfs.vfat -C -F 32 -n EFI "$W/esp-$layout.img" 204800 > /dev/null
    mcopy -s -i "$W/esp-$layout.img" "$esp/EFI" ::/
    disk="$W/disk-$layout.img"
    truncate -s 1340M "$disk"
    printf 'label: gpt\nstart=2048, size=409600, type=C12A7328-F81F-11D2-BA4B-00A0C93EC93B, name="EFI"\nstart=411648, size=2301952, type=0FC63DAF-8483-4772-8E79-3D69D8477DE4, name="Huginn OS"\n' \
        | sfdisk -q "$disk"
    dd if="$W/esp-$layout.img" of="$disk" bs=512 seek=2048 conv=notrunc,sparse status=none
    dd if="$W/root.img" of="$disk" bs=512 seek=411648 conv=notrunc,sparse status=none
    rm -f "$W/esp-$layout.img"
    log="$W/disk-$layout.log"
    NOREBOOT=0 bash "$VM" "$log" 360 secure disk "$disk"
    rm -f "$disk"
    what=$([[ "$layout" == removable ]] && echo "GRUB beside shim in EFI/BOOT (erase mode)" || echo "shim's fallback, which adds the entry and starts EFI/ubuntu")
    check "an installed disk, $what: the installer's pointer leads the signed GRUB to the menu" \
        'grep -q "EFI/ubuntu/grub.cfg" "$W/pointers-$layout.txt" && said "$log" "huginn-check: the installed system'"'"'s menu"'
    check "…and the system starts with Secure Boot on" 'said "$log" "secureboot: Secure boot enabled" && said "$log" "locked down from EFI Secure Boot mode"'
done

echo "$ok passed, $bad failed"
[[ -n "${KEEP_LOGS:-}" ]] && { mkdir -p "$KEEP_LOGS"; cp "$W"/*.log "$KEEP_LOGS"/; }
exit $(( bad > 0 ))
