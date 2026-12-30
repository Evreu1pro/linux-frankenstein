#!/usr/bin/env python3
"""Personalized, serverless download bundle.

The web page generates the specification, then this bundle is assembled
at download time (in the browser or by a stateless function): helper
sources + the embedded spec + expiry. No server stores the session;
state travels inside the bundle. The spec hash is shown on the web page
so the user can compare it with what the helper prints.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import secrets
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INCLUDE = ["src", "builder", "validator", "schema", "scripts"]
SKIP = {"__pycache__", "target", ".bin"}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", required=True)
    ap.add_argument("--ttl-minutes", type=int, default=7*24*60,
                    help="bundle lifetime; default 7 days for judging, "
                         "10 for the production short-session option")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    spec_bytes = Path(args.spec).read_bytes()
    spec = json.loads(spec_bytes)
    now = datetime.now(timezone.utc)
    bundle = {
        "bundle_id": secrets.token_hex(16),
        "created_utc": now.isoformat(),
        "expires_utc": (now + timedelta(minutes=args.ttl_minutes)).isoformat(),
        "spec_sha256": hashlib.sha256(spec_bytes).hexdigest(),
        "device": spec["device"]["name"],
        "goal": spec["goal"]["summary"],
    }
    out = Path(args.out) if args.out else \
        ROOT / "dist" / f"frankenstein-bundle-{bundle['bundle_id'][:8]}.zip"
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("bundle.json", json.dumps(bundle, indent=2))
        z.writestr("spec.json", spec_bytes)
        z.writestr("INSTRUCTIONS.txt",
                   "1. Unzip. 2. Run: python3 scripts/verify_bundle.py .\n"
                   "3. Compare the printed spec hash with the web page.\n"
                   f"4. Bundle expires at {bundle['expires_utc']}; "
                   "after that, request a new one on the web page.\n")
        for d in INCLUDE:
            for p in sorted((ROOT / d).rglob("*")):
                if p.is_file() and not (set(p.parts) & SKIP):
                    z.write(p, p.relative_to(ROOT))
    print(json.dumps({"bundle": out.name, **bundle}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
