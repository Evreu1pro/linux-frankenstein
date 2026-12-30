# Linux Frankenstein — каркас

AI-исследователь-хирург Linux-сборок для Nebius AI Builder Hackathon.
Каркас: спецификация → Rust-валидатор → сборщик initramfs → QEMU smoke.
Модельные вызовы финального runtime идут напрямую в Nebius Token Factory
(OpenAI-совместимый API), без сторонних роутеров.

## Быстрый старт (офлайн, без ключа и кредитов)

```sh
python3 scripts/run_pipeline.py --mode mock     # или --mode replay
python3 scripts/package.py --run runs/<id>      # пакет для Google Drive
```

Прогон изолирован в `runs/<id>/`: `spec.json`, `report.json`, логи,
`build/initramfs.cpio.gz`, `build/manifest.json`, `build/smoke-report.json`.

## LLM-клиент

`src/frankenstein/llm_client.py`, Python stdlib only.

- `mock` — по умолчанию, детерминированная валидная спецификация, офлайн.
- `replay` — парсит `fixtures/replay_plan.json` тем же путём, что live.
- `live` — только `--mode live --live` и `NEBIUS_API_KEY` в env.
  Без ключа/флага live честно помечается `skipped`, fallback нет.

Env: `NEBIUS_BASE_URL` (default `https://api.tokenfactory.nebius.com/v1/`),
`NEBIUS_API_KEY` (только env/защищённое хранилище, никогда в код/логи/архивы),
`NEBIUS_MODEL` (настраиваемая модель).

## Единая схема

`schema/spec.schema.json` + `examples/spec.example.json`. Ту же схему
проверяют Python `validate_spec()` и Rust-валидатор (глубже: allowlist
архитектур/лицензий, лимиты, shell-метасимволы, конфликты модулей,
brick-acknowledgement для записи на USB).

## Rust-валидатор

`validator/`, только std, без внешних крейтов, свой JSON-парсер и SHA-256.

```sh
sh validator/tests/run_tests.sh        # cargo или rustc fallback
validator <spec.json>                  # exit 0 valid / 2 invalid / 1 usage-IO
validator --sha256 <file>
```

## Сборщик и smoke

`builder/`: статический PID 1 (`init.c`), детерминированный newc
`initramfs.cpio.gz` (свой writer, mtime=0), manifest с SHA-256.
Stub, честно: модули/сервисы/пакеты пока только перечислены в
`etc/frankenstein/plan.txt`, ядро не собирается и не поставляется,
поддерживается только x86_64.

`builder/smoke_qemu.py`: реальный boot в QEMU с ядром
(`--kernel`, env `FRANKENSTEIN_KERNEL` или `/boot/vmlinuz-*`), маркер
`FRANKENSTEIN_SMOKE_OK`. Нет qemu/ядра — `status: skipped`, не фейковый pass.

## Тесты

```sh
python3 -m unittest discover -s tests          # LLM-клиент
python3 -m unittest discover -s builder/tests  # сборщик/smoke
sh validator/tests/run_tests.sh                # Rust-валидатор
```

## Безопасность

Ключи, токены, `.env` и закрытые блобы запрещены в коде, логах и архивах:
pipeline и package сканируют прогон/пакет на секретные паттерны и падают
при находке. Shell из данных спецификации не исполняется.
