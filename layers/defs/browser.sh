# One full-screen browser, no desktop around it.
COMPONENTS_NOTE="main"
PACKAGES="cage firefox-esr libgl1-mesa-dri fonts-dejavu-core"
ENABLE="frankenstein-browser.service"
CHECK='test -x /usr/bin/firefox-esr && systemctl is-active -q frankenstein-browser && pgrep -x firefox-esr >/dev/null'
files() {
  mkdir -p "$1/etc/systemd/system" "$1/usr/share/frankenstein"
  cat > "$1/usr/share/frankenstein/start.html" <<'H'
<!doctype html><meta charset="utf-8"><title>Frankenstein</title>
<style>body{margin:0;height:100vh;display:grid;place-content:center;background:#f8f7f4;color:#222;font:20px sans-serif;text-align:center}h1{font-size:44px;margin:0 0 12px}</style>
<h1>Your device is alive.</h1><p>This system runs from the USB stick. Nothing was written to your disk.</p>
H
  cat > "$1/etc/systemd/system/frankenstein-browser.service" <<'U'
[Unit]
Description=Full-screen browser
After=systemd-user-sessions.service frankenstein-layers.service
[Service]
User=user
PAMName=login
TTYPath=/dev/tty7
StandardInput=tty
StandardOutput=journal
StandardError=journal
UtmpIdentifier=tty7
UtmpMode=user
ExecStartPre=+/bin/chvt 7
Environment=WLR_RENDERER_ALLOW_SOFTWARE=1 MOZ_ENABLE_WAYLAND=1 WLR_LIBINPUT_NO_DEVICES=1
ExecStart=/usr/bin/cage -- /usr/bin/firefox-esr --kiosk file:///usr/share/frankenstein/start.html
Restart=on-failure
RestartSec=3
[Install]
WantedBy=multi-user.target
U
}
