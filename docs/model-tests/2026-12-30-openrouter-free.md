# OpenRouter free model test, 2026-12-30

Development-only test through OpenRouter (final runtime stays Nebius
Token Factory). Same anonymised user problem for both models: old
x86_64 mini-PC, 2 GB RAM, minimal home server, wired file exchange
with a phone, SSH, no telemetry, no Bluetooth. Required output: spec
JSON in the project schema, nothing else.

- particle-ai/particle-1:free (ctx 1048576): valid JSON, Rust
  validator exit 0. Base Alpine, licence MIT. Modules generic
  (minimal-base, wired-ethernet, openssh-sftp; bluetooth/telemetry/
  wifi/desktop excluded). Packages openssh, iproute2, e2fsprogs,
  ca-certificates. Weak point: module names are concepts, not real
  kernel modules.
- nvidia/nemotron-3.5-super-vl:free (ctx 1000000): valid JSON, Rust
  validator exit 0. Base Alpine, licence GPL-2.0. Excludes bluez,
  telemetry, desktop-environment, network-manager; includes
  kernel-firmware. Package dropbear only. Weak point: no Ethernet
  module included, file-exchange service thin.
- z-ai/glm-5.3:free also available in the free list (15 free models
  total at test time), not run in this round.

Both free models produced schema-valid, validator-passing plans for a
typical user problem. Neither refused. Quality gap is grounding:
real module/package names and licence accuracy need the research
layer, not just the planning model.
