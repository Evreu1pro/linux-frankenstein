# Demo video script (< 3 min, English audio/subtitles)

Anchor for judges who will not raise their own Nebius key: the video must
show one real live Token Factory call and the diff it produces. Record
after the first successful `scripts/live_smoke.py --live`; never show the
key on screen (env already set, terminal history cleared).

| Time | Screen | Voiceover |
|---|---|---|
| 0:00-0:20 | Slow/tracking device, then the built image booting | "Good hardware, bad stock software. Linux Frankenstein researches an open-source base and rebuilds it for your device and goal." |
| 0:20-0:50 | Terminal: `live_smoke.py --live`, redacted report, model name, latency | "The plan comes from Nebius Token Factory, called directly. No router in between." |
| 0:50-1:20 | spec.json diff: modules include/exclude, services, limits; validator verdict `valid:true`; one hostile spec rejected exit 2 | "The model proposes. A std-only Rust validator disposes: shell injection, incompatible modules and USB writes without consent are rejected." |
| 1:20-1:50 | Pipeline run: build manifest, image size, SHA-256 | "The build runs locally, deterministically. Same spec, same image hash." |
| 1:50-2:20 | QEMU boot: FRANKENSTEIN_SMOKE_OK, SERVICE_OK, OVERLAY_OK | "And it boots. The overlay agent verifies the services the spec asked for." |
| 2:20-2:50 | Honest limits slide + repo README | "Today: one architecture, overlay units, packages listed not installed. Next: real base builds and guided USB install. Judges can run it offline in replay mode, or live with their own Nebius key." |

Rules: no third-party music/trademarks, English audio or subtitles,
show only what the project really does, key never visible.
