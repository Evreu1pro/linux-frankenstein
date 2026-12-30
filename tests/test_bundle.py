"""Personal bundle roundtrip: hash integrity, expiry, ignore-expiry."""
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def make_and_unzip(tmp: Path, ttl: int) -> Path:
    out = tmp / "bundle.zip"
    r = subprocess.run(
        [sys.executable, str(ROOT / "scripts/make_personal_bundle.py"),
         "--spec", str(ROOT / "examples/spec.example.json"),
         "--ttl-minutes", str(ttl), "--out", str(out)],
        capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    dest = tmp / "unzipped"
    zipfile.ZipFile(out).extractall(dest)
    return dest


def verify(dest: Path, *extra: str) -> int:
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts/verify_bundle.py"),
         str(dest), *extra], capture_output=True).returncode


class TestBundle(unittest.TestCase):
    def test_fresh_bundle_ok(self):
        with tempfile.TemporaryDirectory() as td:
            self.assertEqual(verify(make_and_unzip(Path(td), 60)), 0)

    def test_expired_rejected_but_ignore_expiry_passes(self):
        with tempfile.TemporaryDirectory() as td:
            dest = make_and_unzip(Path(td), -1)
            self.assertEqual(verify(dest), 7)
            self.assertEqual(verify(dest, "--ignore-expiry"), 0)

    def test_tampered_spec_rejected_even_with_ignore_expiry(self):
        with tempfile.TemporaryDirectory() as td:
            dest = make_and_unzip(Path(td), 60)
            (dest / "spec.json").write_text('{"tampered": true}')
            self.assertEqual(verify(dest), 8)
            self.assertEqual(verify(dest, "--ignore-expiry"), 8)


if __name__ == "__main__":
    unittest.main()
