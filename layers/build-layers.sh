#!/bin/bash
# Build the base system and every layer. Runs as root in a throw-away
# Debian bookworm container (see .github/workflows/prototype.yml).
# build-layers.sh <out-dir> <work-dir>
set -euo pipefail
OUT=$1 WORK=$2 HERE=$(cd "$(dirname "$0")" && pwd)
export DEBIAN_FRONTEND=noninteractive LC_ALL=C
mkdir -p "$OUT" "$WORK"
apt-get update -qq
apt-get install -qq -y --no-install-recommends mmdebstrap squashfs-tools jq \
  attr grub-pc-bin grub-common grub-efi-amd64-signed shim-signed ca-certificates >/dev/null
BASE=$WORK/base
squash() { mksquashfs "$1" "$2" -comp zstd -Xcompression-level 15 -noappend -no-progress -quiet; }

echo "== base"
mmdebstrap --variant=minbase --aptopt='APT::Install-Recommends "false"' \
  --components="main non-free-firmware" \
  --include=systemd-sysv,systemd-resolved,libpam-systemd,dbus,udev,kmod,kbd,procps,iproute2,iputils-ping,ca-certificates,pciutils,zstd,live-boot,live-boot-initramfs-tools,linux-image-amd64 \
  bookworm "$BASE" http://deb.debian.org/debian
echo frankenstein > "$BASE/etc/hostname"
touch "$BASE/etc/skel/.hushlogin"
chroot "$BASE" useradd -m -s /bin/bash -G audio,video,input,render user
cp -r "$HERE/rootfs/." "$BASE/"
chmod 755 "$BASE"/usr/lib/frankenstein/*.sh
chroot "$BASE" systemctl enable -q systemd-networkd systemd-resolved frankenstein-layers frankenstein-report
: > "$BASE/etc/machine-id"
cp "$BASE"/boot/vmlinuz-* "$OUT/vmlinuz"
cp "$BASE"/boot/initrd.img-* "$OUT/initrd.img"
cp /usr/lib/grub/i386-pc/boot.img "$OUT/boot.img"
cp /usr/lib/shim/shimx64.efi.signed "$OUT/shimx64.efi"
cp /usr/lib/shim/mmx64.efi.signed "$OUT/mmx64.efi"
cp /usr/lib/grub/x86_64-efi-signed/grubx64.efi.signed "$OUT/grubx64.efi"
cat > "$WORK/early.cfg" <<'C'
search --no-floppy --file --set=root /live/frankenstein.module
set prefix=($root)/EFI/debian
configfile ($root)/EFI/debian/grub.cfg
C
grub-mkimage -O i386-pc -o "$OUT/core.img" -c "$WORK/early.cfg" -p /EFI/debian \
  biosdisk part_msdos fat search search_fs_file configfile normal linux echo test

chroot "$BASE" dpkg-query -W -f '${Package}:${Architecture}\n' | sort > "$WORK/base.pkgs"
echo '[]' > "$WORK/layers.json"
n=0
for def in "$HERE"/defs/*.sh; do
  name=$(basename "$def" .sh); n=$((n + 10)); unset -f files || true; ENABLE=""
  # shellcheck disable=SC1090
  . "$def"
  echo "== layer $name"
  UP=$WORK/$name.up M=$WORK/$name.root
  mkdir -p "$UP" "$WORK/$name.wk" "$M"
  mount -t overlay overlay -o "lowerdir=$BASE,upperdir=$UP,workdir=$WORK/$name.wk" "$M"
  mount -t proc proc "$M/proc"; mount --bind /dev "$M/dev"; mount -t tmpfs tmpfs "$M/run"
  rm -f "$M/etc/resolv.conf"; cp /etc/resolv.conf "$M/etc/resolv.conf"
  printf '#!/bin/sh\nexit 101\n' > "$M/usr/sbin/policy-rc.d"; chmod 755 "$M/usr/sbin/policy-rc.d"
  chroot "$M" apt-get update -qq
  # shellcheck disable=SC2086
  chroot "$M" apt-get install -qq -y --no-install-recommends $PACKAGES >/dev/null
  if declare -F files >/dev/null; then files "$M"; fi
  # The layer runs its own instance of this service.
  [ ! -e "$M/lib/systemd/system/seatd.service" ] || chroot "$M" systemctl disable -q seatd || true
  # shellcheck disable=SC2086
  [ -z "$ENABLE" ] || chroot "$M" systemctl enable -q $ENABLE
  for f in passwd group shadow gshadow; do
    cmp -s "$BASE/etc/$f" "$M/etc/$f" || { echo "Layer $name changes /etc/$f: add the account to the base instead" >&2; exit 1; }
  done
  # Each layer carries only its own package records; they are merged at boot.
  L=$M/usr/lib/frankenstein/layers; mkdir -p "$L"
  chroot "$M" dpkg-query -W -f '${Package}:${Architecture}\n' | sort > "$WORK/$name.pkgs"
  comm -13 "$WORK/base.pkgs" "$WORK/$name.pkgs" > "$WORK/$name.new"
  while read -r p; do chroot "$M" dpkg-query -s "$p"; echo; done < "$WORK/$name.new" > "$L/$name.status"
  printf '%s\n' "$CHECK" > "$L/$name.check"
  umount "$M/run" "$M/dev" "$M/proc" "$M"
  rm -rf "${UP:?}"/boot "${UP:?}"/initrd.img* "${UP:?}"/vmlinuz* "${UP:?}"/var/cache/* "${UP:?}"/var/log/* "${UP:?}"/var/lib/apt "${UP:?}"/tmp "${UP:?}"/run \
    "$UP"/root "$UP"/var/lib/dpkg/{status,status-old,available,lock,lock-frontend,triggers,diversions,diversions-old,statoverride,statoverride-old} \
    "$UP"/var/lib/initramfs-tools "$UP"/etc/{ld.so.cache,resolv.conf,passwd,passwd-,group,group-,shadow,shadow-,gshadow,gshadow-,.pwd.lock,machine-id} \
    "$UP"/usr/sbin/policy-rc.d
  # overlayfs marks every new directory "opaque", which would hide the same
  # directory of other layers. Keep the mark only where the base has it too.
  find "$UP" -mindepth 1 -type d -printf '%P\0' | while IFS= read -r -d '' d; do
    [ -d "$BASE/$d" ] || setfattr -x trusted.overlay.opaque "$UP/$d" 2>/dev/null || true
  done
  squash "$UP" "$OUT/$n-$name.squashfs"
  jq --arg n "$name" --arg f "$n-$name.squashfs" --argjson s "$(stat -c %s "$OUT/$n-$name.squashfs")" \
    --arg h "$(sha256sum "$OUT/$n-$name.squashfs" | cut -d' ' -f1)" --rawfile p "$WORK/$name.new" \
    '. + [{name:$n,file:$f,size:$s,sha256:$h,packages:($p|split("\n")|map(select(.!="")))}]' "$WORK/layers.json" > "$WORK/l2" && mv "$WORK/l2" "$WORK/layers.json"
done

rm -rf "${BASE:?}"/boot/* "${BASE:?}"/initrd.img* "${BASE:?}"/vmlinuz* "${BASE:?}"/var/cache/apt/* "${BASE:?}"/var/lib/apt/lists/* "${BASE:?}"/var/log/*
ln -sf /run/systemd/resolve/stub-resolv.conf "$BASE/etc/resolv.conf"
squash "$BASE" "$OUT/00-base.squashfs"
jq -n --slurpfile l "$WORK/layers.json" --argjson s "$(stat -c %s "$OUT/00-base.squashfs")" --arg h "$(sha256sum "$OUT/00-base.squashfs" | cut -d' ' -f1)" \
  '{schema:1,base:"Debian 12 bookworm",arch:"x86_64",
    boot:{bootImg:"boot.img",coreImg:"core.img",shim:"shimx64.efi",mok:"mmx64.efi",grub:"grubx64.efi",kernel:"vmlinuz",initrd:"initrd.img"},
    layers:([{name:"base",file:"00-base.squashfs",size:$s,sha256:$h,packages:[]}]+$l[0])}' > "$OUT/index.json"
ls -l "$OUT"
