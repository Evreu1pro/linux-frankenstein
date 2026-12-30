#!/usr/bin/env python3
"""Pre-publish hygiene scan: secrets, local paths, work traces.

Scans the publishable tree (everything except runs/, dist/, .git/) plus,
with --archives, tar.gz packages in dist/. Also scans git history if this
is a git repository. Exit 3 on any finding. Run before making the repo
public; runs/ and dist/ are gitignored and must stay unpublished.
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PATTERNS = {
    "api key assignment": re.compile(rb"NEBIUS_API_KEY\s*=\s*[A-Za-z0-9]"),
    "bearer token": re.compile(rb"Authorization:\s*Bearer\s+[A-Za-z0-9._\-]{8,}"),
    "openai-style key": re.compile(rb"\bsk-[A-Za-z0-9]{16,}"),
    "private key": re.compile(rb"BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY"),
    "local home path": re.compile(rb"/home/[a-z0-9_-]+/"),
    "windows user path": re.compile(rb"[A-Za-z]:\\\\Users\\\\"),
}
SKIP_DIRS = {"runs", "dist", ".git", "__pycache__", "target", ".bin"}


def scan_bytes(name: str, data: bytes, findings: list[str]) -> None:
    key = os.environ.get("NEBIUS_API_KEY", "")
    if key and key.encode() in data:
        findings.append(f"{name}: contains NEBIUS_API_KEY value")
    for label, pat in PATTERNS.items():
        if pat.search(data):
            findings.append(f"{name}: {label}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--archives", action="store_true",
                    help="also scan dist/*.tar.gz contents")
    args = ap.parse_args()
    findings: list[str] = []
    for p in sorted(ROOT.rglob("*")):
        if set(p.relative_to(ROOT).parts) & SKIP_DIRS or not p.is_file():
            continue
        if p.name == ".env" or p.suffix in (".key", ".pem"):
            findings.append(f"{p.relative_to(ROOT)}: forbidden file")
            continue
        scan_bytes(str(p.relative_to(ROOT)), p.read_bytes(), findings)
    if args.archives:
        for arc in sorted((ROOT / "dist").glob("*.tar.gz")):
            with tarfile.open(arc) as tar:
                for m in tar.getmembers():
                    if m.isfile():
                        scan_bytes(f"{arc.name}:{m.name}",
                                   tar.extractfile(m).read(), findings)
    if (ROOT / ".git").is_dir():
        log = subprocess.run(["git", "-C", str(ROOT), "log", "-p", "--all"],
                             capture_output=True)
        scan_bytes("git-history", log.stdout, findings)
        staged = subprocess.run(["git", "-C", str(ROOT), "diff", "--cached"],
                                capture_output=True)
        scan_bytes("git-staged", staged.stdout, findings)
        names = subprocess.run(
            ["git", "-C", str(ROOT), "diff", "--cached", "--name-only"],
            capture_output=True, text=True).stdout.splitlines()
        for n in names:
            if n.split("/")[0] in ("runs", "dist") or n == ".env":
                findings.append(f"git-staged: forbidden path {n}")
        print(f"git: history + staged diff scanned ({len(names)} staged files)")
    else:
        print("note: not a git repository yet, history scan skipped")
    if findings:
        print("PUBLISH CHECK FAILED:")
        for f in findings:
            print(" -", f)
        return 3
    print("publish check clean: no secrets, local paths or key files")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
