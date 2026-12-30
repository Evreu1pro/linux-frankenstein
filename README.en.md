# Linux Frankenstein

An AI researcher-surgeon for Linux builds, built for the Nebius AI Builder
Hackathon. Nebius Token Factory (OpenAI-compatible API, called directly,
no third-party router) turns a device description and a goal into a
structured build specification; a std-only Rust validator gates hostile or
incompatible plans; a local builder produces a deterministic initramfs;
QEMU smoke-tests the boot. Compilation and testing run on the user's own
machine.

## Judge / local run (offline, no key, no credits)

Requirements: Python 3.10+, gcc. Optional for full path: `rustc`,
`qemu-system-x86_64`, a kernel image (`/boot/vmlinuz-*`).

```sh
# Ubuntu/Debian, optional full path:
sudo apt install rustc qemu-system-x86 linux-image-virtual

python3 scripts/run_pipeline.py --mode mock     # or --mode replay
cat runs/<id>/report.json
python3 scripts/package.py --run runs/<id>      # reproducible tar.gz
python3 scripts/make_personal_bundle.py --spec examples/spec.example.json
python3 scripts/verify_bundle.py <unzipped-bundle> [--ignore-expiry]
```

Without rustc/qemu/kernel the pipeline still runs and reports those steps
as `skipped` in `report.json` — never as a fake pass.

## Two modes: offline demo and BYOK live

- **Offline / Replay Demo** — works immediately, no key: preset fixtures
  drive the same plan → validate → build → QEMU path.
- **Live with your NEBIUS_API_KEY (BYOK)** — bring your own key; it is
  used only locally/in your browser and never stored by the project.
  There is deliberately no proxy spending the author's credits.

## Live Nebius mode

```sh
export NEBIUS_API_KEY  # from tokenfactory.nebius.com, env only
# optional: NEBIUS_BASE_URL (default https://api.tokenfactory.nebius.com/v1/)
# optional: NEBIUS_MODEL
python3 scripts/run_pipeline.py --mode live --live
```

Live requires both the explicit `--live` flag and the key; otherwise it is
reported `skipped` and no network call is made. Keys are never written to
code, logs, runs, or packages (pipeline and packaging scan for secrets).
Judges: use your own `NEBIUS_API_KEY`, or the offline replay mode; no key
or open endpoint is published. One-shot check: `python3 scripts/live_smoke.py --live`.

## Tests

```sh
python3 -m unittest discover -s tests           # LLM client + requirements
python3 -m unittest discover -s builder/tests   # builder / smoke
sh validator/tests/run_tests.sh                 # Rust validator
```

## Honest stub status

An overlay agent binary plus generated service/module unit files are in
the image and verified at boot (`OVERLAY_OK`); packages are listed in
`etc/frankenstein/packages.list`, not installed, and kernel modules are
not shipped or loaded; the kernel
is not built or shipped; only x86_64 is supported. Real base builds
(Buildroot/Armbian), device photo identification, research agents and USB
writing are the next stages. This is a skeleton with a verified end-to-end
offline path: plan → validate → build → QEMU boot (`FRANKENSTEIN_SMOKE_OK`).
