#!/usr/bin/env python3
"""Build a reproducible upload package (for Google Drive) from a run.

Package = dist/linux-frankenstein-<run_id>.tar.gz containing the project
sources (no .env, no keys, no target/, no __pycache__), the run artifacts,
report.json, SHA256SUMS and README. Fails if a secret pattern is found.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INCLUDE_DIRS = ["src", "schema", "examples", "fixtures", "builder",
                "validator", "tests", "scripts"]
INCLUDE_FILES = ["README.md", "README.en.md", "SUMMARY.md", "REQUIREMENTS-TEST.md", "VIDEO-SCRIPT.md", ".gitignore"]
EXCLUDE_PARTS = {"__pycache__", "target", ".git", ".bin"}
SECRET_PATTERNS = [re.compile(rb"NEBIUS_API_KEY\s*=\s*\S+"),
                   re.compile(rb"Authorization:\s*Bearer\s+[A-Za-z0-9._\-]{8,}"),
                   re.compile(rb"\bsk-[A-Za-z0-9]{16,}")]


def collect(run_dir: Path) -> list[Path]:
    files: list[Path] = []
    for d in INCLUDE_DIRS:
        for p in sorted((ROOT / d).rglob("*")):
            if p.is_file() and not (set(p.parts) & EXCLUDE_PARTS):
                files.append(p)
    for f in INCLUDE_FILES:
        if (ROOT / f).is_file():
            files.append(ROOT / f)
    for p in sorted(run_dir.rglob("*")):
        if p.is_file() and p.name != "validator-bin":
            files.append(p)
    return files


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True, help="runs/<id> directory")
    args = ap.parse_args()
    run_dir = (ROOT / args.run).resolve() if not Path(args.run).is_absolute() \
        else Path(args.run)
    if not (run_dir / "report.json").is_file():
        print(f"no report.json in {run_dir}", file=sys.stderr)
        return 2
    files = collect(run_dir)
    key = os.environ.get("NEBIUS_API_KEY", "")
    sums, bad = [], []
    for p in files:
        rel = p.relative_to(ROOT) if p.is_relative_to(ROOT) else Path(p.name)
        if p.name == ".env" or p.suffix in (".key", ".pem"):
            bad.append(str(rel))
            continue
        data = p.read_bytes()
        if (key and key.encode() in data) or \
                any(pat.search(data) for pat in SECRET_PATTERNS):
            bad.append(str(rel))
            continue
        sums.append(f"{hashlib.sha256(data).hexdigest()}  {rel}")
    if bad:
        print("secret scan failed, not packaging: " + ", ".join(bad),
              file=sys.stderr)
        return 3
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    out = dist / f"linux-frankenstein-{run_dir.name}.tar.gz"
    sums_text = "\n".join(sums) + "\n"
    with tarfile.open(out, "w:gz") as tar:
        for p in files:
            rel = p.relative_to(ROOT) if p.is_relative_to(ROOT) else Path(p.name)
            info = tar.gettarinfo(str(p), arcname=str(rel))
            info.mtime = 0
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            with p.open("rb") as fh:
                tar.addfile(info, fh)
        info = tarfile.TarInfo("SHA256SUMS")
        data = sums_text.encode()
        info.size = len(data)
        info.mtime = 0
        import io
        tar.addfile(info, io.BytesIO(data))
    digest = hashlib.sha256(out.read_bytes()).hexdigest()
    print(json.dumps({"package": str(out), "sha256": digest,
                      "files": len(files), "size_bytes": out.stat().st_size},
                     indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
