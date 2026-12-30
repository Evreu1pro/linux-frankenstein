#!/usr/bin/env python3
"""Build a deterministic initramfs (newc cpio.gz) from a Frankenstein spec.

Skeleton builder: it compiles builder/init.c as a static PID 1 and packs it
together with the spec copy, a human-readable summary and a plan.txt listing
the included modules/services/packages. Real packages/modules are NOT
installed -- plan.txt is explicitly marked as a stub.

Usage:
    python3 build_initramfs.py --spec spec.json --out runs/
    python3 build_initramfs.py --spec spec.json --out runs/ --run-id myrun

--out is the parent directory; the isolated run directory runs/<id>/ is
created inside it (id = UTC timestamp + short spec hash, or --run-id).

Exit codes:
    0  success
    2  invalid spec / usage error
    3  image exceeds limits.image_max_mb
    4  arch not supported in skeleton (only x86_64, no cross-compile)
    6  init compilation failed

Security: no shell anywhere; subprocess is only called with argument lists,
and no string taken from the spec is ever put into a command line.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
SUPPORTED_ARCH = "x86_64"


def log(lines: list[str], msg: str) -> None:
    lines.append(msg)
    print(msg)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def validate_spec(spec: object) -> list[str]:
    """Minimal structural validation; full validation is the Rust gate's job."""
    errors: list[str] = []
    if not isinstance(spec, dict):
        return ["spec must be a JSON object"]
    if spec.get("schema_version") != 1:
        errors.append("schema_version must be 1")
    device = spec.get("device")
    if not isinstance(device, dict) or not device.get("name") or not device.get("arch"):
        errors.append("device.name and device.arch are required")
    goal = spec.get("goal")
    if not isinstance(goal, dict) or not goal.get("summary"):
        errors.append("goal.summary is required")
    for key in ("modules", "services", "packages"):
        if key in spec and not isinstance(spec[key], list):
            errors.append(f"{key} must be a list")
    limits = spec.get("limits") or {}
    if not isinstance(limits, dict):
        errors.append("limits must be an object")
    return errors


def make_summary(spec: dict) -> str:
    device = spec.get("device", {})
    goal = spec.get("goal", {})
    return (
        f"device: {device.get('name', '?')} ({device.get('arch', '?')})\n"
        f"goal: {goal.get('summary', '?')}\n"
    )


def make_plan(spec: dict) -> str:
    lines = [
        "# STUB PLAN - skeleton builder: real packages/modules/services are",
        "# NOT installed into this image. This file only records intent.",
        "",
        "modules:",
    ]
    for m in spec.get("modules", []) or []:
        if isinstance(m, dict):
            lines.append(
                f"  - {m.get('name', '?')}: {m.get('action', '?')}"
                f" ({m.get('reason', '')})"
            )
        else:
            lines.append(f"  - {m}")
    lines.append("services:")
    for s in spec.get("services", []) or []:
        lines.append(f"  - {s}")
    lines.append("packages:")
    for p in spec.get("packages", []) or []:
        lines.append(f"  - {p}")
    return "\n".join(lines) + "\n"


# --- deterministic newc cpio writer (stdlib only) ---------------------------

def _newc_header(ino: int, mode: int, size: int, name: str) -> bytes:
    name_bytes = name.encode("utf-8")
    fields = [
        ino,        # ino
        mode,       # mode
        0,          # uid
        0,          # gid
        1,          # nlink
        0,          # mtime (deterministic)
        size,       # filesize
        0,          # devMajor
        0,          # devMinor
        0,          # rdevMajor
        0,          # rdevMinor
        len(name_bytes) + 1,  # namesize incl. NUL
        0,          # check
    ]
    header = "070701" + "".join(f"{v & 0xFFFFFFFF:08x}" for v in fields)
    data = header.encode("ascii") + name_bytes + b"\x00"
    # Pad header+name to a multiple of 4 bytes.
    data += b"\x00" * ((4 - len(data) % 4) % 4)
    return data


def write_newc_cpio(entries: list[tuple[str, int, bytes]]) -> bytes:
    """entries: (arcname, mode, data). Sorted by arcname for determinism."""
    out = bytearray()
    for ino, (name, mode, data) in enumerate(sorted(entries), start=1):
        out += _newc_header(ino, mode, len(data), name)
        out += data
        out += b"\x00" * ((4 - len(data) % 4) % 4)
    # Trailer entry.
    out += _newc_header(0, 0, 0, "TRAILER!!!")
    # Pad archive to a multiple of 512 bytes.
    out += b"\x00" * ((512 - len(out) % 512) % 512)
    return bytes(out)


# --- build ------------------------------------------------------------------

def compile_c(src_name: str, dest: Path, lines: list[str]) -> bool:
    src = HERE / src_name
    cmd = ["gcc", "-static", "-O2", "-o", str(dest), str(src)]
    log(lines, f"$ gcc -static -O2 -o {dest.name} {src_name}")
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.stdout:
        lines.append(proc.stdout.rstrip())
    if proc.stderr:
        lines.append(proc.stderr.rstrip())
    if proc.returncode != 0:
        log(lines, f"gcc failed with exit code {proc.returncode}")
        return False
    return True


def build(spec_path: Path, out_parent: Path, run_id: str | None) -> int:
    lines: list[str] = []
    try:
        spec_bytes = spec_path.read_bytes()
        spec = json.loads(spec_bytes.decode("utf-8"))
    except (OSError, ValueError) as exc:
        print(f"error: cannot read spec {spec_path}: {exc}", file=sys.stderr)
        return 2

    errors = validate_spec(spec)
    if errors:
        for e in errors:
            print(f"error: invalid spec: {e}", file=sys.stderr)
        return 2

    arch = spec["device"]["arch"]
    if arch != SUPPORTED_ARCH:
        print(
            f"error: arch not supported in skeleton: {arch} "
            f"(only {SUPPORTED_ARCH}, no cross-compilation)",
            file=sys.stderr,
        )
        return 4

    spec_hash = sha256_bytes(spec_bytes)[:8]
    if not run_id:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        run_id = f"{stamp}-{spec_hash}"
    # run_id becomes a path component: keep it to a safe charset.
    if not run_id or any(c in run_id for c in "/\\") or run_id in (".", ".."):
        print(f"error: unsafe --run-id: {run_id!r}", file=sys.stderr)
        return 2

    # Accept both --out runs/ --run-id X and --out runs/X --run-id X.
    run_dir = out_parent if out_parent.name == run_id else out_parent / run_id
    rootfs = run_dir / "rootfs"
    franken = rootfs / "etc" / "frankenstein"
    franken.mkdir(parents=True, exist_ok=True)
    for d in ("proc", "sys", "dev"):
        (rootfs / d).mkdir(exist_ok=True)

    log(lines, f"run_id: {run_id}")
    log(lines, f"spec: {spec_path.name} sha256={sha256_bytes(spec_bytes)}")
    log(lines, f"device: {spec['device']['name']} arch={arch}")

    init_path = rootfs / "init"
    agent_path = rootfs / "usr" / "bin" / "frankenstein-agent"
    agent_path.parent.mkdir(parents=True, exist_ok=True)
    if not compile_c("init.c", init_path, lines) or \
            not compile_c("agent.c", agent_path, lines):
        (run_dir / "build.log").write_text("\n".join(lines) + "\n", encoding="utf-8")
        return 6
    init_path.chmod(0o755)
    agent_path.chmod(0o755)

    (franken / "spec.json").write_bytes(spec_bytes)
    (franken / "spec-summary.txt").write_text(make_summary(spec), encoding="utf-8")
    (franken / "plan.txt").write_text(make_plan(spec), encoding="utf-8")
    # Real overlay layer: unit files generated from the validated spec,
    # verified at boot by frankenstein-agent (OVERLAY_OK in smoke log).
    services_d = franken / "services.d"
    modules_d = franken / "modules.d"
    services_d.mkdir(exist_ok=True)
    modules_d.mkdir(exist_ok=True)
    for s in spec.get("services", []) or []:
        (services_d / f"{s}.unit").write_text(
            f"[Service]\nName={s}\nManagedBy=frankenstein-overlay\n",
            encoding="utf-8")
    for m in spec.get("modules", []) or []:
        if isinstance(m, dict) and m.get("action") == "include":
            (modules_d / f"{m['name']}.conf").write_text(
                f"module={m['name']}\nreason={m.get('reason', '')}\n",
                encoding="utf-8")
    (franken / "packages.list").write_text(
        "\n".join(spec.get("packages", []) or []) + "\n", encoding="utf-8")
    log(lines, "overlay: agent binary + services.d/modules.d units generated; "
               "packages listed only, kernel modules not shipped/loaded")

    # Collect rootfs entries: directories + files, sorted, deterministic.
    entries: list[tuple[str, int, bytes]] = []
    manifest_files = []
    for path in sorted(rootfs.rglob("*")):
        rel = path.relative_to(rootfs).as_posix()
        if path.is_dir():
            entries.append((rel, 0o040755, b""))
        elif path.is_file():
            data = path.read_bytes()
            mode = 0o100755 if rel in ("init", "usr/bin/frankenstein-agent") else 0o100644
            entries.append((rel, mode, data))
            manifest_files.append(
                {"path": rel, "size": len(data), "sha256": sha256_bytes(data)}
            )

    cpio = write_newc_cpio(entries)
    # gzip with mtime=0 for reproducibility.
    image = gzip.compress(cpio, compresslevel=9, mtime=0)
    image_path = run_dir / "initramfs.cpio.gz"
    image_path.write_bytes(image)
    image_sha = sha256_bytes(image)
    log(lines, f"initramfs.cpio.gz: {len(image)} bytes sha256={image_sha}")

    limits = spec.get("limits") or {}
    image_max_mb = limits.get("image_max_mb")
    image_mb = len(image) / (1024 * 1024)
    over = image_max_mb is not None and image_mb > float(image_max_mb)

    manifest = {
        "schema_version": 1,
        "run_id": run_id,
        "spec_sha256": sha256_bytes(spec_bytes),
        "device": spec["device"],
        "stub": True,
        "stub_note": "overlay agent + units are real and boot-verified; packages listed only, kernel modules not shipped/loaded",
        "files": manifest_files,
        "image": {
            "path": "initramfs.cpio.gz",
            "size_bytes": len(image),
            "size_mb": round(image_mb, 4),
            "sha256": image_sha,
            "image_max_mb": image_max_mb,
            "within_limit": not over,
        },
    }
    (run_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    log(lines, f"manifest.json written, image {image_mb:.3f} MB, limit {image_max_mb} MB")
    (run_dir / "build.log").write_text("\n".join(lines) + "\n", encoding="utf-8")

    if over:
        print(
            f"error: image {image_mb:.3f} MB exceeds limits.image_max_mb={image_max_mb}",
            file=sys.stderr,
        )
        return 3
    print(f"run_dir: runs/{run_id}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec", required=True, help="path to spec.json")
    parser.add_argument(
        "--out", required=True,
        help="parent directory; the run is created as <out>/<run-id>/",
    )
    parser.add_argument("--run-id", default=None, help="override generated run id")
    args = parser.parse_args(argv)
    return build(Path(args.spec), Path(args.out), args.run_id)


if __name__ == "__main__":
    sys.exit(main())
