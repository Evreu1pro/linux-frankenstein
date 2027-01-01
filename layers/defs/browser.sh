# One full-screen browser, no desktop around it.
COMPONENTS_NOTE="main"
PACKAGES="cage seatd xwayland firefox-esr libgl1-mesa-dri fonts-dejavu-core"
ENABLE="frankenstein-seat.service frankenstein-browser.service"
CHECK='test -x /usr/bin/firefox-esr && systemctl is-active -q frankenstein-browser && pgrep -x firefox-esr >/dev/null'
files() {
  printf 'auth required pam_unix.so nullok\naccount required pam_unix.so\nsession required pam_unix.so\nsession required pam_systemd.so\n' > "$1/etc/pam.d/cage"
  mkdir -p "$1/etc/systemd/system" "$1/usr/share/frankenstein"
  cat > "$1/usr/share/frankenstein/start.html" <<'H'
<!doctype html><meta charset="utf-8"><title>Frankenstein</title>
<style>body{margin:0;height:100vh;display:grid;place-content:center;background:#f8f7f4;color:#222;font:20px sans-serif;text-align:center}h1{font-size:44px;margin:0 0 12px}</style>
<h1>Your device is alive.</h1><p>This system runs from the USB stick. Nothing was written to your disk.</p>
H
  # Old or unusual graphics: if the normal mode dies early, use the simple one.
  cat > "$1/usr/lib/frankenstein/browser.sh" <<'B'
#!/bin/sh
simple=$RUNTIME_DIRECTORY/simple-graphics
ls /dev/dri/renderD* >/dev/null 2>&1 || touch "$simple"
if [ -e "$simple" ]; then
  echo "Starting with simple graphics"
  export WLR_RENDERER=pixman
fi
start=$(date +%s)
/usr/bin/cage -- /usr/bin/firefox-esr --kiosk file:///usr/share/frankenstein/start.html
code=$?
[ $(($(date +%s) - start)) -ge 15 ] || touch "$simple"
exit $code
B
  chmod 755 "$1/usr/lib/frankenstein/browser.sh"
  # Hands the screen and input devices to the browser without root rights.
  cat > "$1/etc/systemd/system/frankenstein-seat.service" <<'U'
[Unit]
Description=Screen and input access
[Service]
ExecStart=/usr/sbin/seatd -g video
Restart=always
[Install]
WantedBy=multi-user.target
U
  cat > "$1/etc/systemd/system/frankenstein-browser.service" <<'U'
[Unit]
Description=Full-screen browser
After=systemd-user-sessions.service dbus.socket systemd-logind.service getty@tty1.service frankenstein-seat.service
Requires=frankenstein-seat.service
Wants=dbus.socket systemd-logind.service
Conflicts=getty@tty1.service
[Service]
User=user
PAMName=cage
TTYPath=/dev/tty1
TTYReset=yes
TTYVHangup=yes
TTYVTDisallocate=yes
StandardInput=tty-fail
StandardOutput=journal
StandardError=journal
UtmpIdentifier=tty1
UtmpMode=user
Environment=LIBSEAT_BACKEND=seatd WLR_RENDERER_ALLOW_SOFTWARE=1 WLR_LIBINPUT_NO_DEVICES=1 MOZ_ENABLE_WAYLAND=1
RuntimeDirectory=frankenstein-browser
RuntimeDirectoryPreserve=yes
ExecStartPre=/bin/sh -c "until [ -S /run/seatd.sock ]; do sleep 0.2; done"
ExecStart=/usr/lib/frankenstein/browser.sh
Restart=on-failure
RestartSec=1
[Install]
WantedBy=multi-user.target
U
}
