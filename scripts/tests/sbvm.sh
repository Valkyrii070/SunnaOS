#!/usr/bin/env bash
# shellcheck disable=SC2054,SC2046  # (qemu takes commas inside its arguments; -no-reboot is one word or none)
# sbvm.sh LOG SECONDS FIRMWARE MEDIA [qemu args...]
#   Starts a throwaway VM and stops it when the kernel has said whether Secure Boot is on, or after SECONDS.
#   FIRMWARE: secure (UEFI, Secure Boot on, Microsoft's keys, as PCs ship), uefi (Secure Boot off) or bios.
#   MEDIA: dvd FILE | usb FILE | disk FILE. The serial line (GRUB and the kernel talk on it) goes to LOG.
#   NOREBOOT=0 lets the VM restart (shim's fallback may, after it adds the boot entry).
# Test-only, for scripts/tests/secureboot_real_check.sh. Needs qemu-system-x86_64 and OVMF.
set -uo pipefail
LOG="$1"; SECS="$2"; FW="$3"; KIND="$4"; FILE="$5"; shift 5
OVMF=/usr/share/OVMF
vars="$(mktemp --suffix=.fd)"; trap 'rm -f "$vars"' EXIT
case "$FW" in
    secure) cp "$OVMF/OVMF_VARS_4M.ms.fd" "$vars"
            fw=(-machine q35,smm=on -global driver=cfi.pflash01,property=secure,value=on
                -drive "if=pflash,format=raw,unit=0,file=$OVMF/OVMF_CODE_4M.secboot.fd,readonly=on"
                -drive "if=pflash,format=raw,unit=1,file=$vars") ;;
    uefi)   cp "$OVMF/OVMF_VARS_4M.fd" "$vars"
            fw=(-machine q35 -drive "if=pflash,format=raw,unit=0,file=$OVMF/OVMF_CODE_4M.fd,readonly=on"
                -drive "if=pflash,format=raw,unit=1,file=$vars") ;;
    bios)   fw=(-machine q35) ;;
    *) echo "firmware: secure, uefi or bios" >&2; exit 2 ;;
esac
case "$KIND" in
    dvd)  media=(-drive "file=$FILE,format=raw,if=none,id=m,readonly=on,media=cdrom" -device ide-cd,drive=m,bootindex=0) ;;
    usb)  media=(-device qemu-xhci -drive "file=$FILE,format=raw,if=none,id=m,readonly=on" -device usb-storage,drive=m,bootindex=0) ;;
    disk) media=(-drive "file=$FILE,format=raw,if=virtio,snapshot=on") ;;
    *) echo "media: dvd, usb or disk" >&2; exit 2 ;;
esac
: > "$LOG"
qemu-system-x86_64 "${fw[@]}" "${media[@]}" -m 2048 -smp 2 -accel tcg,thread=multi -display none -vga std \
    -serial "file:$LOG" $([[ "${NOREBOOT:-1}" == 1 ]] && echo -no-reboot) -net none "$@" &
q=$!
end=$(( SECONDS + SECS ))
while (( SECONDS < end )) && kill -0 "$q" 2>/dev/null; do
    if [[ "$FW" == bios ]]; then want="Kernel command line"; else want="Secure boot (enabled|disabled)"; fi
    if grep -qaE "$want" "$LOG"; then
        sleep 4; break                                        # (a moment more, for the lockdown line)
    fi
    sleep 2
done
kill "$q" 2>/dev/null; wait "$q" 2>/dev/null
exit 0
