#!/usr/bin/env python3
"""Boot a stick image in QEMU as a USB drive and check what really started.

boot_test.py <image> --firmware bios|uefi|uefi-secure --layers wifi,browser --out DIR
Exit 0 only if the system reports exactly the chosen layers and no others.
"""
import argparse, json, os, re, shutil, socket, subprocess, sys, time
from pathlib import Path

MARK = {"browser": "firefox-esr", "wifi": "iwd"}


def light_share(ppm):
    """Share of pixels in the start page's background colour (binary PPM)."""
    magic, size, _, px = ppm.split(b"\n", 3)
    w, h = map(int, size.split())
    if magic != b"P6" or len(px) < w * h * 3: return 0.0
    dots = range(0, w * h * 3, 3 * 97)
    return sum(px[i] > 240 and px[i + 1] > 240 and px[i + 2] > 235 for i in dots) / len(dots)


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
shown = 0.0
if p.poll() is None:
    try:
        s = socket.socket(socket.AF_UNIX); s.settimeout(20); s.connect(str(qmp)); f = s.makefile("rw"); f.readline()
        def ask(name, **args):
            f.write(json.dumps({"execute": name, "arguments": args}) + "\n"); f.flush()
            while True:
                r = json.loads(f.readline())
                if "error" in r: raise OSError(r["error"])
                if "return" in r: return
        ask("qmp_capabilities")
        ppm = (out / "screen.ppm").resolve()
        # The report only proves that the browser process runs. Look at the screen too.
        for _ in range(20 if "browser" in want else 1):
            time.sleep(1)
            ask("screendump", filename=str(ppm)); shown = light_share(ppm.read_bytes())
            if shown > 0.8: break
        ask("screendump", filename=str(ppm.with_suffix(".png")), format="png"); ppm.unlink()
    except (OSError, ValueError) as e: print("screenshot failed:", e)
p.kill(); p.wait()
fk = [l.strip()[3:] for l in text.replace("\r", "\n").splitlines() if l.startswith("FK ")]
errors = []
def need(line):
    if line not in fk: errors.append("missing: " + line)
need("END ok"); need("NET ok"); need("DPKG_PROBLEMS 0"); need("FAILED_UNITS none")
need("FIRMWARE " + ("bios" if a.firmware == "bios" else "uefi"))
need("SECUREBOOT " + ("on" if a.firmware == "uefi-secure" else "off"))
for l in want: need(f"LAYER {l} OK")
if "browser" in want and shown <= 0.8: errors.append(f"browser page not visible on screen ({shown:.0%} of it)")
for l, pkg in MARK.items(): need(f"PKG {pkg} " + ("present" if l in want else "absent"))
rep = {"firmware": a.firmware, "layers": want, "kvm": kvm, "seconds_to_report": seconds, "page_on_screen": round(shown, 2), "report": fk, "errors": errors, "passed": not errors}
(out / "result.json").write_text(json.dumps(rep, indent=2)); print(json.dumps(rep, indent=2))
if errors: print("---- serial tail ----\n" + text[-6000:])
sys.exit(bool(errors))
