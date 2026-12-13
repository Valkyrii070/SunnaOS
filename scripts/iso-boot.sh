#!/usr/bin/env bash
# iso-boot.sh CHROOT IMAGE ISO VOLID [EPOCH]
#
# Makes the ISO from the tree in IMAGE so that it starts on every kind of PC, Secure Boot included:
#   - UEFI, Secure Boot on or off: the firmware starts Ubuntu's shim (signed by Microsoft, which every Secure Boot PC
#     trusts), shim starts Ubuntu's signed GRUB for CDs (signed by Canonical, whom shim trusts), and GRUB checks the
#     kernel's signature (Canonical's too) before starting it. MokManager rides along for keys a person adds later.
#     These files sit in an EFI system partition appended to the image (for USB sticks and DVDs) and in EFI/BOOT.
#   - BIOS: GRUB's El Torito image for CDs, and a hybrid MBR for USB sticks, as grub-mkrescue made them before.
# The signed GRUB finds the menu by looking for .disk/info, then reads boot/grub/grub.cfg: the same menu as BIOS.
# Everything signed comes from the image's own packages (shim-signed, grub-efi-amd64-signed), never re-signed here:
# a changed byte would break the signature. Nothing about Huginn OS itself needs signing (it's all after the kernel).
set -euo pipefail
CHROOT="$1"; IMAGE="$2"; ISO="$3"; VOLID="$4"; EPOCH="${5:-${SOURCE_DATE_EPOCH:-0}}"

need() { [[ -e "$1" ]] || { echo "iso-boot: $1 is missing ($2)" >&2; exit 1; }; }
SHIM="$CHROOT/usr/lib/shim/shimx64.efi.signed.latest"
[[ -e "$SHIM" ]] || SHIM="$CHROOT/usr/lib/shim/shimx64.efi.signed"
need "$SHIM" "install shim-signed in the image"
need "$CHROOT/usr/lib/shim/mmx64.efi" "install shim-signed in the image"
GRUB_CD="$CHROOT/usr/lib/grub/x86_64-efi-signed/gcdx64.efi.signed"
need "$GRUB_CD" "install grub-efi-amd64-signed in the image"
BIOS="$CHROOT/usr/lib/grub/i386-pc"
need "$BIOS/boot_hybrid.img" "install grub-pc-bin in the image"
need "$IMAGE/.disk/info" "the signed GRUB finds the ISO by it"
need "$IMAGE/boot/grub/grub.cfg" "the menu"

work="$(mktemp -d)"; trap 'rm -rf "$work"' EXIT

# ---- UEFI: shim, the signed GRUB and MokManager, in EFI/BOOT (in the tree, and in the appended partition)
mkdir -p "$IMAGE/EFI/BOOT"
cp "$SHIM" "$IMAGE/EFI/BOOT/BOOTX64.EFI"
cp "$GRUB_CD" "$IMAGE/EFI/BOOT/grubx64.efi"
cp "$CHROOT/usr/lib/shim/mmx64.efi" "$IMAGE/EFI/BOOT/mmx64.efi"
touch -h -d "@$EPOCH" "$IMAGE/EFI" "$IMAGE/EFI/BOOT" "$IMAGE"/EFI/BOOT/*
efi="$work/efi.img"
size=$(( ( $(du -sk --apparent-size "$IMAGE/EFI" | cut -f1) + 2048 ) / 1024 * 1024 + 1024 ))   # KiB, with room
mkfs.vfat -C -n "HUGINN_EFI" -i "$(printf '%08X' $(( EPOCH & 0xFFFFFFFF )))" "$efi" "$size" >/dev/null
mmd -i "$efi" ::/EFI ::/EFI/BOOT
mcopy -m -i "$efi" "$IMAGE"/EFI/BOOT/* ::/EFI/BOOT/

# ---- BIOS: GRUB's El Torito image and its modules (from the image's own GRUB, so the two match)
mkdir -p "$IMAGE/boot/grub/i386-pc"
cp "$BIOS"/*.mod "$BIOS"/*.lst "$IMAGE/boot/grub/i386-pc/"
cp "$BIOS/boot_hybrid.img" "$work/boot_hybrid.img"
chroot "$CHROOT" grub-mkimage -d /usr/lib/grub/i386-pc -O i386-pc-eltorito -p /boot/grub -o /tmp/huginn-eltorito.img \
    biosdisk iso9660 part_msdos part_gpt normal configfile search echo test linux all_video gfxterm
mv "$CHROOT/tmp/huginn-eltorito.img" "$IMAGE/boot/grub/i386-pc/eltorito.img"
find "$IMAGE/boot/grub/i386-pc" -exec touch -h -d "@$EPOCH" {} +

# ---- every file's sum, for casper's check at start-up (Secure Boot vouches for the boot files only: this is what
# notices a changed or damaged filesystem.squashfs on the drive). Written last, so it lists what's really there.
rm -f "$IMAGE/md5sum.txt"
(cd "$IMAGE" && find . -type f ! -name md5sum.txt -print0 | LC_ALL=C sort -z | xargs -0 md5sum > "$work/md5sum.txt")
mv "$work/md5sum.txt" "$IMAGE/md5sum.txt"
touch -h -d "@$EPOCH" "$IMAGE/md5sum.txt"

# ---- the image: ISO 9660 with El Torito for both, a hybrid MBR, and the EFI partition appended as a GPT partition
rm -f "$ISO"
xorriso -as mkisofs \
    -r -J -joliet-long -l -iso-level 3 -V "$VOLID" \
    --grub2-mbr "$work/boot_hybrid.img" \
    -partition_offset 16 \
    --mbr-force-bootable \
    -append_partition 2 0xEF "$efi" \
    -appended_part_as_gpt \
    -c /boot.catalog \
    -b /boot/grub/i386-pc/eltorito.img -no-emul-boot -boot-load-size 4 -boot-info-table --grub2-boot-info \
    -eltorito-alt-boot \
    -e '--interval:appended_partition_2:::' -no-emul-boot \
    -o "$ISO" "$IMAGE" \
    -- -volume_date all_file_dates "=$EPOCH" 2>&1 | grep -v "^xorriso : UPDATE\|^Drive current\|^Media current\|^Media status\|^Media summary\|^Added to ISO\|^Writing to\|^libisofs\|^$" || true
[[ -s "$ISO" ]] || { echo "iso-boot: xorriso made no image" >&2; exit 1; }
