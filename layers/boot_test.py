#!/usr/bin/env python3
"""Boot a stick image in QEMU as a USB drive and check what really started.

boot_test.py <image> --firmware bios|uefi|uefi-secure --layers wifi,browser --out DIR
Exit 0 only if the system reports exactly the chosen layers and no others.
"""
import argparse, json, os, re, shutil, socket, subprocess, sys, time
from pathlib import Path

MARK = {"browser": "firefox-esr", "wifi": "iwd"}
ap = argparse.ArgumentParser()
ap.add_argument("image"); ap.add_argument("--firmware", required=True)
ap.add_argument("--layers", default=""); ap.add_argument("--out", required=True)
ap.add_argument("--timeout", type=int, default=240)
a = ap.parse_args()
want = [x for x in a.layers.split(",") if x]
out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
serial, qmp = out / "serial.log", out / "qmp.sock"
# virtio, not std: the browser layer needs a GPU driver with PRIME support.
cmd = ["qemu-system-x86_64", "-machine", "q35,smm=on", "-m", "2048", "-smp", "2", "-display", "none", "-vga", "virtio",
       "-serial", f"file:{serial}", "-qmp", f"unix:{qmp},server,nowait", "-snapshot",
       "-drive", f"if=none,id=stick,format=raw,file={a.image}", "-device", "qemu-xhci",
       "-device", "usb-storage,drive=stick,bootindex=1,removable=on", "-device", "usb-tablet",
       "-netdev", "user,id=n", "-device", "e1000e,netdev=n"]
kvm = os.access("/dev/kvm", os.R_OK | os.W_OK)
cmd += ["-accel", "kvm", "-cpu", "host"] if kvm else ["-accel", "tcg"]
if a.firmware != "bios":
    sec = a.firmware == "uefi-secure"
    code, vars_ = ("OVMF_CODE_4M.ms.fd", "OVMF_VARS_4M.ms.fd") if sec else ("OVMF_CODE_4M.fd", "OVMF_VARS_4M.fd")
    shutil.copy(f"/usr/share/OVMF/{vars_}", out / "vars.fd")
    cmd += ["-global", "driver=cfi.pflash01,property=secure,value=on"] if sec else []
    cmd += ["-drive", f"if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/{code}",
            "-drive", f"if=pflash,format=raw,snapshot=off,file={out}/vars.fd"]
start = time.time(); p = subprocess.Popen(cmd)
text = ""
while time.time() - start < a.timeout and p.poll() is None:
    time.sleep(1)
    text = serial.read_text(errors="replace") if serial.exists() else ""
    if re.search(r"^FK END", text, re.M): break
seconds = round(time.time() - start, 1)
if p.poll() is None:
    time.sleep(6 if "browser" in want else 1)
    try:
        s = socket.socket(socket.AF_UNIX); s.connect(str(qmp)); f = s.makefile("rw"); f.readline()
        for c in ({"execute": "qmp_capabilities"}, {"execute": "screendump", "arguments": {"filename": str((out / "screen.png").resolve()), "format": "png"}}):
            f.write(json.dumps(c) + "\n"); f.flush()
            while "return" not in (r := json.loads(f.readline())):
                if "error" in r: print("screenshot:", r["error"]); break
    except OSError as e: print("screenshot failed:", e)
p.kill(); p.wait()
fk = [l.strip()[3:] for l in text.replace("\r", "\n").splitlines() if l.startswith("FK ")]
errors = []
def need(line):
    if line not in fk: errors.append("missing: " + line)
need("END ok"); need("NET ok"); need("DPKG_PROBLEMS 0"); need("FAILED_UNITS none")
need("FIRMWARE " + ("bios" if a.firmware == "bios" else "uefi"))
need("SECUREBOOT " + ("on" if a.firmware == "uefi-secure" else "off"))
for l in want: need(f"LAYER {l} OK")
for l, pkg in MARK.items(): need(f"PKG {pkg} " + ("present" if l in want else "absent"))
rep = {"firmware": a.firmware, "layers": want, "kvm": kvm, "seconds_to_report": seconds, "report": fk, "errors": errors, "passed": not errors}
(out / "result.json").write_text(json.dumps(rep, indent=2)); print(json.dumps(rep, indent=2))
if errors: print("---- serial tail ----\n" + text[-6000:])
sys.exit(bool(errors))
