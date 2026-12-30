#!/usr/bin/env python3
"""Verify a personalized bundle locally: expiry + spec hash.

Exit 0 ok, 7 expired (unless --ignore-expiry), 8 hash mismatch, 2 unreadable.
Expiry is a soft limit (local clock can be changed); hard subscription
enforcement needs a signed license token, verified offline with an
embedded public key. No server is contacted here.
"""
from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    args = [a for a in sys.argv[1:] if a != "--ignore-expiry"]
    ignore_expiry = "--ignore-expiry" in sys.argv[1:]
    root = Path(args[0]) if args else Path(".")
    try:
        bundle = json.loads((root / "bundle.json").read_text(encoding="utf-8"))
        spec_bytes = (root / "spec.json").read_bytes()
    except (OSError, ValueError) as e:
        print(f"unreadable bundle: {e}", file=sys.stderr)
        return 2
    digest = hashlib.sha256(spec_bytes).hexdigest()
    if digest != bundle["spec_sha256"]:
        print("hash mismatch: spec was modified after download", file=sys.stderr)
        return 8
    expires = datetime.fromisoformat(bundle["expires_utc"])
    if not ignore_expiry and datetime.now(timezone.utc) > expires:
        print(f"bundle expired at {bundle['expires_utc']}; "
              "request a new one on the web page", file=sys.stderr)
        return 7
    print(json.dumps({"status": "ok", "bundle_id": bundle["bundle_id"],
                      "spec_sha256": digest, "device": bundle["device"],
                      "goal": bundle["goal"],
                      "expires_utc": bundle["expires_utc"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
