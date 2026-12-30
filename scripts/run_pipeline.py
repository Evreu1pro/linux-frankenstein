#!/usr/bin/env python3
"""End-to-end skeleton pipeline: plan -> validate -> build -> smoke -> report.

Modes: mock (default, offline), replay (offline fixture), live (explicit
--live flag + NEBIUS_API_KEY in env; otherwise live is reported skipped).
No third-party router is ever used. Secrets are never written to runs/.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from frankenstein.llm_client import LLMClient, LiveNotConfigured, validate_spec  # noqa: E402

SECRET_PATTERNS = [
    re.compile(rb"NEBIUS_API_KEY\s*=\s*\S+"),
    re.compile(rb"Authorization:\s*Bearer\s+[A-Za-z0-9._\-]{8,}"),
    re.compile(rb"\bsk-[A-Za-z0-9]{16,}"),
]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def _rel(part: str) -> str:
    try:
        return str(Path(part).relative_to(ROOT))
    except ValueError:
        return Path(part).name if part.startswith("/") else part


def run_step(name: str, cmd: list[str], log: Path) -> dict:
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    shown = [_rel(c) for c in cmd]
    log.write_text(f"$ {' '.join(shown)}\n{proc.stdout}\n{proc.stderr}", encoding="utf-8")
    return {"step": name, "cmd": shown, "exit_code": proc.returncode,
            "stdout_tail": proc.stdout.strip()[-500:]}


def find_or_build_validator(run_dir: Path) -> tuple[Path | None, dict]:
    env = os.environ.get("FRANKENSTEIN_VALIDATOR")
    candidates = [Path(env)] if env else []
    candidates += [ROOT / "validator/target/release/validator",
                   ROOT / "validator/validator"]
    for c in candidates:
        if c.is_file() and os.access(c, os.X_OK):
            return c, {"status": "found", "path": _rel(str(c))}
    rustc = shutil.which("rustc")
    cargo = shutil.which("cargo")
    out = run_dir / "validator-bin"
    if cargo:
        step = run_step("validator-build",
                        [cargo, "build", "--release", "--manifest-path",
                         str(ROOT / "validator/Cargo.toml")],
                        run_dir / "validator-build.log")
        built = ROOT / "validator/target/release/validator"
        if step["exit_code"] == 0 and built.is_file():
            return built, {"status": "built-cargo", **step}
        return None, {"status": "build-failed", **step}
    if rustc:
        step = run_step("validator-build",
                        [rustc, "-O", str(ROOT / "validator/src/main.rs"),
                         "-o", str(out)], run_dir / "validator-build.log")
        if step["exit_code"] == 0 and out.is_file():
            return out, {"status": "built-rustc", **step}
        return None, {"status": "build-failed", **step}
    return None, {"status": "skipped", "reason": "no rustc/cargo in PATH"}


def secret_scan(run_dir: Path) -> dict:
    hits = []
    key = os.environ.get("NEBIUS_API_KEY", "")
    for p in sorted(run_dir.rglob("*")):
        if not p.is_file():
            continue
        if p.name == ".env" or p.suffix in (".key", ".pem"):
            hits.append(f"{p.relative_to(run_dir)}: forbidden file")
            continue
        data = p.read_bytes()
        if key and key.encode() in data:
            hits.append(f"{p.relative_to(run_dir)}: contains NEBIUS_API_KEY value")
        for pat in SECRET_PATTERNS:
            if pat.search(data):
                hits.append(f"{p.relative_to(run_dir)}: matches {pat.pattern!r}")
    return {"status": "fail" if hits else "pass", "hits": hits}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["mock", "replay", "live"], default="mock")
    ap.add_argument("--live", action="store_true",
                    help="explicit opt-in required together with --mode live")
    ap.add_argument("--device", default="generic x86_64 mini-PC, 2 GB RAM, 8 GB storage")
    ap.add_argument("--goal", default="Minimal local-first home server image")
    ap.add_argument("--kernel", default=None)
    ap.add_argument("--run-id", default=None)
    args = ap.parse_args()

    run_id = args.run_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = ROOT / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    report: dict = {"run_id": run_id, "mode": args.mode,
                    "started_utc": datetime.now(timezone.utc).isoformat(),
                    "steps": [], "live": {"status": "skipped",
                                           "reason": "mode is not live"}}

    # 1. Plan
    if args.mode == "live":
        if not args.live or not os.environ.get("NEBIUS_API_KEY"):
            report["live"] = {"status": "skipped",
                              "reason": "live needs --live flag and NEBIUS_API_KEY in env"}
            report["result"] = "skipped-live-not-configured"
            (run_dir / "report.json").write_text(json.dumps(report, indent=2))
            print(json.dumps(report, indent=2))
            return 0
        report["live"] = {"status": "attempted"}
    try:
        client = LLMClient(mode=args.mode, live=args.live,
                           fixtures_dir=ROOT / "fixtures")
        spec = client.plan_spec(args.device, args.goal)
    except LiveNotConfigured as e:
        report["live"] = {"status": "skipped", "reason": str(e)}
        report["result"] = "skipped-live-not-configured"
        (run_dir / "report.json").write_text(json.dumps(report, indent=2))
        print(json.dumps(report, indent=2))
        return 0
    validate_spec(spec)
    spec_path = run_dir / "spec.json"
    spec_path.write_text(json.dumps(spec, indent=2, sort_keys=True) + "\n")
    report["steps"].append({"step": "plan", "mode": args.mode, "exit_code": 0,
                            "spec_sha256": sha256(spec_path)})

    # 2. Rust validation (honest skip if no toolchain)
    validator, vinfo = find_or_build_validator(run_dir)
    report["validator_build"] = vinfo
    if validator:
        step = run_step("validate", [str(validator), str(spec_path)],
                        run_dir / "validate.log")
        try:
            step["verdict"] = json.loads(step["stdout_tail"])
        except json.JSONDecodeError:
            step["verdict"] = None
        report["steps"].append(step)
        if step["exit_code"] != 0:
            report["result"] = "fail-validation"
            (run_dir / "report.json").write_text(json.dumps(report, indent=2))
            print(json.dumps(report, indent=2))
            return 2
    else:
        report["steps"].append({"step": "validate", "status": "skipped",
                                "reason": vinfo.get("reason", vinfo["status"]),
                                "fallback": "python validate_spec passed"})

    # 3. Build initramfs into runs/<id>/build/
    step = run_step("build",
                    [sys.executable, str(ROOT / "builder/build_initramfs.py"),
                     "--spec", str(spec_path), "--out", str(run_dir),
                     "--run-id", "build"],
                    run_dir / "build-step.log")
    report["steps"].append(step)
    if step["exit_code"] != 0:
        report["result"] = "fail-build"
        (run_dir / "report.json").write_text(json.dumps(report, indent=2))
        print(json.dumps(report, indent=2))
        return step["exit_code"]
    build_dir = run_dir / "build"
    manifest = json.loads((build_dir / "manifest.json").read_text())
    report["artifact"] = {"initramfs": "build/initramfs.cpio.gz",
                          "sha256": sha256(build_dir / "initramfs.cpio.gz"),
                          "manifest": manifest}

    # 4. VM smoke (skipped honestly without qemu/kernel)
    cmd = [sys.executable, str(ROOT / "builder/smoke_qemu.py"),
           "--run", str(build_dir)]
    if args.kernel:
        cmd += ["--kernel", args.kernel]
    step = run_step("smoke", cmd, run_dir / "smoke-step.log")
    smoke = json.loads((build_dir / "smoke-report.json").read_text())
    step["smoke_status"] = smoke.get("status")
    step["smoke_reason"] = smoke.get("reason")
    report["steps"].append(step)

    # 5. Secret scan + report
    report["secret_scan"] = secret_scan(run_dir)
    ok = step["exit_code"] == 0 and report["secret_scan"]["status"] == "pass"
    report["result"] = "ok" if ok else "fail"
    report["finished_utc"] = datetime.now(timezone.utc).isoformat()
    (run_dir / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"run_id": run_id, "result": report["result"],
                      "smoke": smoke.get("status"),
                      "validator": vinfo["status"],
                      "live": report["live"]["status"],
                      "report": f"runs/{run_id}/report.json"}, indent=2))
    return 0 if ok else 5


if __name__ == "__main__":
    raise SystemExit(main())
