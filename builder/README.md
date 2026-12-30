# builder/ — Linux-сборщик (каркас) + VM smoke-тест

Скелет: статический PID 1 + детерминированный initramfs + QEMU smoke.
Python stdlib + gcc, пакеты не ставятся, секретов/блобов нет.

## Файлы

- `init.c` — минимальный PID 1: монтирует proc/sys/dev (ошибки не фатальны),
  печатает `FRANKENSTEIN_SMOKE_OK` и содержимое
  `/etc/frankenstein/spec-summary.txt`, затем `sync` + `reboot(RB_POWER_OFF)`;
  если poweroff не сработал — пауза-цикл.
- `build_initramfs.py` — сборка образа из спецификации.
- `smoke_qemu.py` — QEMU smoke-тест собранного run.
- `tests/test_builder.py` — unittest.

## Спецификация (вход)

```json
{
  "schema_version": 1,
  "device": {"name": "test-box", "arch": "x86_64", "ram_mb": 256, "storage_mb": 512},
  "goal": {"summary": "smoke test image", "priorities": ["boot"]},
  "base": {"name": "Buildroot", "source_url": "https://buildroot.org/", "license": "GPL-2.0"},
  "modules": [{"name": "e1000", "action": "include", "reason": "network"}],
  "services": ["sshd"],
  "packages": ["busybox"],
  "limits": {"image_max_mb": 64, "build_timeout_s": 120},
  "risk": {"brick_acknowledged": true, "write_target": "usb-user-selected"}
}
```

## Сборка

```sh
python3 builder/build_initramfs.py --spec spec.json --out runs/
# необязательно: --run-id myrun   (иначе id = UTC timestamp + короткий хэш spec)
# также принимается --out runs/myrun --run-id myrun
```

Создаёт изолированный `runs/<id>/`:

- `rootfs/` — `init` (gcc -static), `etc/frankenstein/spec.json` (копия),
  `etc/frankenstein/spec-summary.txt`, `etc/frankenstein/plan.txt`,
  пустые `proc/ sys/ dev/`.
- `initramfs.cpio.gz` — newc cpio, пишется своим кодом на stdlib,
  детерминированно: сортировка имён, mtime=0, uid/gid=0, gzip mtime=0.
- `manifest.json` — файлы rootfs (путь, размер, sha256), размер/хэш образа,
  `image_max_mb` и `within_limit`, флаг `stub: true`.
- `build.log`.

**Stub, честно:** реальные модули/сервисы/пакеты НЕ ставятся. Они только
перечислены в `plan.txt` (помечен STUB) и в manifest (`stub: true`).

Exit codes: `0` ок · `2` невалидная спецификация/аргументы ·
`3` образ больше `limits.image_max_mb` ·
`4` `arch not supported in skeleton` (только x86_64, кросс-компиляции нет) ·
`6` gcc не собрал init.

Безопасность: shell не используется, subprocess только списком аргументов,
строки из спецификации в командные строки не подставляются.

## Smoke-тест

```sh
python3 builder/smoke_qemu.py --run runs/<id>/ [--kernel PATH] [--timeout 60]
```

Ищет `qemu-system-x86_64` в PATH и ядро: `--kernel`, env
`FRANKENSTEIN_KERNEL`, `/boot/vmlinuz-*`.

- Нет qemu или ядра: `smoke-report.json` со `status: "skipped"` и причиной,
  exit 0. Это НЕ pass.
- Есть: `qemu -kernel … -initrd initramfs.cpio.gz
  -append "console=ttyS0 panic=-1" -nographic -m 256 -no-reboot`,
  ищет `FRANKENSTEIN_SMOKE_OK` в выводе. Пишет `smoke.log` и
  `smoke-report.json` `{status: pass|fail|timeout, exit_code, marker_found,
  log_tail}`. Exit 0 только при pass, иначе 5 (skipped — 0).

## Тесты

```sh
python3 -m unittest discover -s builder/tests -v
```

Покрывают: сборку + manifest + сходимость sha256, чтение cpio обратно
(newc magic, `init` внутри, ELF, executable), превышение `image_max_mb`
(exit 3), неподдерживаемую arch (exit 4), smoke=skipped без qemu/ядра
(подмена PATH/env).

## Ограничения каркаса

- Только x86_64, только initramfs (без rootfs на диске, без загрузчика).
- Ядро не собирается и не поставляется: smoke требует внешнее ядро.
- Пакеты/модули/сервисы — stub-план, не установка.
