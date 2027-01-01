#!/bin/bash
# What really started, in two forms: machine-readable on the serial port,
# plain words on the screen.
SELECTED=$(sed -n 's/^[0-9]*-\(.*\)\.squashfs$/\1/p' /run/live/medium/live/frankenstein.module | grep -vx base)
net=none
for _ in $(seq 1 20); do ip -4 route show default | grep -q . && { net=ok; break; }; sleep 1; done
fw=bios; [ -d /sys/firmware/efi ] && fw=uefi
sb=off; v=$(ls /sys/firmware/efi/efivars/SecureBoot-* 2>/dev/null | head -1)
[ -n "$v" ] && [ "$(od -An -t u1 -j4 -N1 "$v" | tr -d ' ')" = 1 ] && sb=on
lines="" result=ok
for l in $SELECTED; do
  state=FAIL
  check=/usr/lib/frankenstein/layers/$l.check
  for _ in $(seq 1 30); do [ -s "$check" ] && sh "$check" && { state=OK; break; }; sleep 1; done
  [ $state = OK ] || result=fail
  lines="$lines\nFK LAYER $l $state"
done
pk() { dpkg-query -W -f '${db:Status-Status}' "$1" 2>/dev/null | grep -qx installed && echo present || echo absent; }
bad=$(dpkg --audit | wc -l)
failed=$(systemctl --failed --no-legend --plain | awk '{print $1}' | paste -sd, -)
mem=$(awk '/MemAvailable/{print int($2/1024)}' /proc/meminfo)
disks=$(awk '$1 ~ "^/dev/" {print $1":"$4}' /proc/mounts | cut -d, -f1 | sort -u | paste -sd' ' -)
if [ $result = fail ] && [ -c /dev/ttyS0 ]; then journalctl -b --no-pager -o cat -n 120 > /dev/ttyS0 || true; fi
if [ -c /dev/ttyS0 ]; then
  { echo; echo "FK BEGIN"; echo "FK FIRMWARE $fw"; echo "FK SECUREBOOT $sb"; echo "FK NET $net"; printf '%b\n' "$lines"
    echo "FK PKG firefox-esr $(pk firefox-esr)"; echo "FK PKG iwd $(pk iwd)"; echo "FK DPKG_PROBLEMS $bad"
    echo "FK FAILED_UNITS ${failed:-none}"; echo "FK MEM_AVAILABLE_MB $mem"; echo "FK MOUNTS $disks"; echo "FK END $result"; } > /dev/ttyS0 2>/dev/null || true
fi
mkdir -p /run/frankenstein
{ echo; echo "  Frankenstein is running from the USB stick."; echo "  Nothing was written to your disk."; echo
  echo "  Parts in this system: $(echo "${SELECTED:-base only}" | paste -sd" " -)"; echo "  Wired network:        $net"; echo "  Free memory:          $mem MB"; echo; } > /run/frankenstein/summary.tmp
mv /run/frankenstein/summary.tmp /run/frankenstein/summary
