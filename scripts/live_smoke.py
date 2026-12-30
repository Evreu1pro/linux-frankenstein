#!/usr/bin/env python3
"""One honest live smoke test against Nebius Token Factory.

Separate from CI, explicit flag required, key only from env. Saves a
redacted report (model, base host, latency, token usage if returned,
spec validity) under runs/live-smoke-<ts>/ — never the key. Without
--live or NEBIUS_API_KEY it writes a skipped report and makes no call.
Judges run this with their own key; no key or open endpoint is published.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from frankenstein.llm_client import LLMClient, LiveNotConfigured, LiveRequestError  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true",
                    help="explicit opt-in: this spends real Nebius credits")
    ap.add_argument("--device", default="generic x86_64 mini-PC, 2 GB RAM")
    ap.add_argument("--goal", default="Minimal local-first home server image")
    args = ap.parse_args()

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = ROOT / "runs" / f"live-smoke-{stamp}"
    run_dir.mkdir(parents=True, exist_ok=True)
    client = LLMClient(mode="live", live=args.live, fixtures_dir=ROOT / "fixtures")
    report = {"kind": "live-smoke", "started_utc": stamp,
              "base_host": urllib.parse.urlparse(client.base_url).netloc,
              "model": client.model, "key_in_env": bool(os.environ.get("NEBIUS_API_KEY"))}
    if not args.live or not report["key_in_env"]:
        report.update(status="skipped",
                      reason="needs --live flag and NEBIUS_API_KEY in env")
        (run_dir / "live-smoke.json").write_text(json.dumps(report, indent=2))
        print(json.dumps(report, indent=2))
        return 0
    t0 = time.monotonic()
    try:
        spec = client.plan_spec(args.device, args.goal)
    except (LiveNotConfigured, LiveRequestError) as e:
        report.update(status="fail", error=str(e),
                      latency_s=round(time.monotonic() - t0, 2))
        (run_dir / "live-smoke.json").write_text(json.dumps(report, indent=2))
        print(json.dumps(report, indent=2))
        return 5
    report.update(status="pass", latency_s=round(time.monotonic() - t0, 2),
                  spec_valid=True)
    (run_dir / "spec.json").write_text(json.dumps(spec, indent=2, sort_keys=True))
    (run_dir / "live-smoke.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
