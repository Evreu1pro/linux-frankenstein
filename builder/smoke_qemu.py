#!/usr/bin/env python3
"""QEMU smoke test for a Frankenstein run directory.

Usage:
    python3 smoke_qemu.py --run runs/<id>/ [--kernel PATH] [--timeout 60]

Looks for qemu-system-x86_64 in PATH and a kernel from, in order:
--kernel, env FRANKENSTEIN_KERNEL, /boot/vmlinuz-* (newest name wins).

If qemu or a kernel is missing, writes smoke-report.json with
status "skipped" and the reason, exit 0 -- never a fake pass.

Otherwise boots:
    qemu-system-x86_64 -kernel <kernel> -initrd initramfs.cpio.gz
        -append "console=ttyS0 panic=-1" -nographic -m 256 -no-reboot
and looks for FRANKENSTEIN_SMOKE_OK in the console output.
Writes runs/<id>/smoke.log and smoke-report.json
{status: pass|fail|timeout, exit_code, marker_found, log_tail}.
Exit 0 only on pass, 5 otherwise (skipped exits 0).
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

MARKER = "FRANKENSTEIN_SMOKE_OK"
OVERLAY_MARKER = "OVERLAY_OK"


def find_kernel(explicit: str | None) -> Path | None:
    candidates: list[str] = []
    if explicit:
        candidates.append(explicit)
    env_kernel = os.environ.get("FRANKENSTEIN_KERNEL")
    if env_kernel:
        candidates.append(env_kernel)
    candidates.extend(sorted(glob.glob("/boot/vmlinuz-*"), reverse=True))
    for c in candidates:
        if Path(c).is_file():
            return Path(c)
    return None


def write_report(run_dir: Path, report: dict) -> None:
    (run_dir / "smoke-report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False))


def smoke(run_dir: Path, kernel_arg: str | None, timeout: int) -> int:
    if not run_dir.is_dir():
        print(f"error: run dir not found: {run_dir}", file=sys.stderr)
        return 2
    initrd = run_dir / "initramfs.cpio.gz"
    if not initrd.is_file():
        print(f"error: initramfs not found: {initrd}", file=sys.stderr)
        return 2

    qemu = shutil.which("qemu-system-x86_64")
    kernel = find_kernel(kernel_arg)
    if not qemu or kernel is None:
        missing = []
        if not qemu:
            missing.append("qemu-system-x86_64 not found in PATH")
        if kernel is None:
            missing.append(
                "no kernel found (--kernel, FRANKENSTEIN_KERNEL, /boot/vmlinuz-*)"
            )
        report = {
            "status": "skipped",
            "reason": "; ".join(missing),
            "exit_code": None,
            "marker_found": False,
            "overlay_found": False,
            "log_tail": "",
        }
        (run_dir / "smoke.log").write_text(
            f"skipped: {report['reason']}\n", encoding="utf-8"
        )
        write_report(run_dir, report)
        return 0

    cmd = [
        qemu,
        "-kernel", str(kernel),
        "-initrd", str(initrd),
        "-append", "console=ttyS0 panic=-1",
        "-nographic",
        "-m", "256",
        "-no-reboot",
    ]
    status = "fail"
    exit_code: int | None = None
    output = ""
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout,
            stdin=subprocess.DEVNULL,
        )
        exit_code = proc.returncode
        output = (proc.stdout or "") + (proc.stderr or "")
    except subprocess.TimeoutExpired as exc:
        status = "timeout"
        out = exc.stdout or ""
        err = exc.stderr or ""
        if isinstance(out, bytes):
            out = out.decode("utf-8", "replace")
        if isinstance(err, bytes):
            err = err.decode("utf-8", "replace")
        output = out + err

    marker_found = MARKER in output
    overlay_found = OVERLAY_MARKER in output
    if status != "timeout":
        status = "pass" if (marker_found and overlay_found) else "fail"

    (run_dir / "smoke.log").write_text(output, encoding="utf-8", errors="replace")
    report = {
        "status": status,
        "reason": None,
        "exit_code": exit_code,
        "marker_found": marker_found,
        "overlay_found": overlay_found,
        "kernel": str(kernel),
        "qemu": qemu,
        "log_tail": "\n".join(output.splitlines()[-20:]),
    }
    write_report(run_dir, report)
    return 0 if status == "pass" else 5


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True, help="run directory runs/<id>/")
    parser.add_argument("--kernel", default=None, help="path to kernel image")
    parser.add_argument("--timeout", type=int, default=60)
    args = parser.parse_args(argv)
    return smoke(Path(args.run), args.kernel, args.timeout)


if __name__ == "__main__":
    sys.exit(main())
