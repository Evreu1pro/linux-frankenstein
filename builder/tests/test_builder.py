#!/usr/bin/env python3
"""Tests for builder/build_initramfs.py and builder/smoke_qemu.py.

Run: python3 -m unittest discover -s builder/tests -v
"""
import gzip
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

BUILDER = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BUILDER))


def make_spec(**overrides):
    spec = {
        "schema_version": 1,
        "device": {"name": "test-box", "arch": "x86_64", "ram_mb": 256,
                   "storage_mb": 512},
        "goal": {"summary": "smoke test image", "priorities": ["boot"]},
        "base": {"name": "none", "source_url": "", "license": "n/a"},
        "modules": [
            {"name": "e1000", "action": "include", "reason": "network"},
            {"name": "snd", "action": "exclude", "reason": "no audio"},
        ],
        "services": ["sshd"],
        "packages": ["busybox"],
        "limits": {"image_max_mb": 64, "build_timeout_s": 120},
        "risk": {"brick_acknowledged": True, "write_target": "usb"},
    }
    spec.update(overrides)
    return spec


def run_cli(script, args, env=None):
    full_env = dict(os.environ)
    if env:
        full_env.update(env)
    return subprocess.run(
        [sys.executable, str(BUILDER / script), *args],
        capture_output=True, text=True, env=full_env,
    )


def read_newc(data: bytes):
    """Parse a newc cpio archive into {name: (mode, bytes)}."""
    entries = {}
    offset = 0
    while offset + 110 <= len(data):
        header = data[offset:offset + 110]
        assert header[:6] == b"070701", f"bad newc magic: {header[:6]!r}"
        fields = [int(header[6 + i * 8:14 + i * 8], 16) for i in range(13)]
        mode, size, namesize = fields[1], fields[6], fields[11]
        name_start = offset + 110
        name = data[name_start:name_start + namesize - 1].decode("utf-8")
        data_start = name_start + namesize
        data_start += (4 - (110 + namesize) % 4) % 4
        entries[name] = (mode, data[data_start:data_start + size])
        if name == "TRAILER!!!":
            break
        offset = data_start + size + ((4 - size % 4) % 4)
    return entries


class BuilderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write_spec(self, spec):
        path = self.root / "spec.json"
        path.write_text(json.dumps(spec), encoding="utf-8")
        return path

    def build(self, spec, run_id="testrun"):
        spec_path = self.write_spec(spec)
        proc = run_cli("build_initramfs.py",
                       ["--spec", str(spec_path), "--out", str(self.root / "runs"),
                        "--run-id", run_id])
        return proc, self.root / "runs" / run_id

    def test_build_produces_image_and_manifest(self):
        proc, run_dir = self.build(make_spec())
        self.assertEqual(proc.returncode, 0, proc.stderr)
        image = run_dir / "initramfs.cpio.gz"
        manifest_path = run_dir / "manifest.json"
        self.assertTrue(image.is_file())
        self.assertTrue(manifest_path.is_file())
        self.assertTrue((run_dir / "build.log").is_file())
        self.assertTrue((run_dir / "rootfs" / "init").is_file())
        self.assertTrue(
            (run_dir / "rootfs" / "etc" / "frankenstein" / "plan.txt").is_file())

        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        # Image hash/size in manifest match reality.
        image_bytes = image.read_bytes()
        self.assertEqual(manifest["image"]["sha256"],
                         hashlib.sha256(image_bytes).hexdigest())
        self.assertEqual(manifest["image"]["size_bytes"], len(image_bytes))
        self.assertTrue(manifest["image"]["within_limit"])
        self.assertTrue(manifest["stub"])
        # Every manifest file hash matches the file on disk.
        for entry in manifest["files"]:
            data = (run_dir / "rootfs" / entry["path"]).read_bytes()
            self.assertEqual(entry["sha256"], hashlib.sha256(data).hexdigest(),
                             entry["path"])
            self.assertEqual(entry["size"], len(data), entry["path"])

    def test_cpio_reads_back_with_init(self):
        proc, run_dir = self.build(make_spec())
        self.assertEqual(proc.returncode, 0, proc.stderr)
        raw = gzip.decompress((run_dir / "initramfs.cpio.gz").read_bytes())
        self.assertEqual(raw[:6], b"070701")  # newc magic
        entries = read_newc(raw)
        self.assertIn("init", entries)
        mode, data = entries["init"]
        self.assertTrue(mode & 0o100000)       # regular file
        self.assertTrue(mode & 0o111)          # executable
        self.assertTrue(data.startswith(b"\x7fELF"))
        self.assertIn("etc/frankenstein/spec.json", entries)
        self.assertIn("etc/frankenstein/spec-summary.txt", entries)
        summary = entries["etc/frankenstein/spec-summary.txt"][1].decode()
        self.assertIn("test-box", summary)
        plan = entries["etc/frankenstein/plan.txt"][1].decode()
        self.assertIn("STUB", plan)
        self.assertIn("busybox", plan)
        self.assertIn("TRAILER!!!", entries)

    def test_image_over_limit_fails_exit_3(self):
        spec = make_spec(limits={"image_max_mb": 0.0001, "build_timeout_s": 120})
        proc, run_dir = self.build(spec)
        self.assertEqual(proc.returncode, 3, proc.stdout + proc.stderr)
        manifest = json.loads((run_dir / "manifest.json").read_text())
        self.assertFalse(manifest["image"]["within_limit"])

    def test_unsupported_arch_exit_4(self):
        spec = make_spec()
        spec["device"]["arch"] = "aarch64"
        proc, _ = self.build(spec)
        self.assertEqual(proc.returncode, 4, proc.stdout + proc.stderr)
        self.assertIn("arch not supported in skeleton", proc.stderr)

    def test_smoke_skipped_without_qemu_or_kernel(self):
        proc, run_dir = self.build(make_spec())
        self.assertEqual(proc.returncode, 0, proc.stderr)
        # Empty PATH hides qemu; bogus kernel env + no --kernel.
        # (Even if /boot has a kernel, missing qemu alone forces skipped.)
        smoke = run_cli(
            "smoke_qemu.py", ["--run", str(run_dir), "--timeout", "5"],
            env={"PATH": str(self.root / "empty-bin"),
                 "FRANKENSTEIN_KERNEL": str(self.root / "no-such-kernel")},
        )
        self.assertEqual(smoke.returncode, 0, smoke.stdout + smoke.stderr)
        report = json.loads((run_dir / "smoke-report.json").read_text())
        self.assertEqual(report["status"], "skipped")
        self.assertFalse(report["marker_found"])
        self.assertTrue(report["reason"])
        self.assertTrue((run_dir / "smoke.log").is_file())


if __name__ == "__main__":
    unittest.main()
