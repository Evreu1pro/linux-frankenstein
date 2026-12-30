# validator

Rust-валидатор спецификации Linux-сборщика. Только `std`, без внешних
крейтов: свой минимальный JSON-парсер и своя реализация SHA-256.
Собирается офлайн одним `rustc` или через cargo.

## Сборка

```sh
cargo build --release          # -> target/release/validator
# или, без cargo:
rustc -O src/main.rs -o validator
```

## Использование

```sh
validator <spec.json>          # JSON-вердикт в stdout
validator --sha256 <file>      # hex SHA-256 файла в stdout
```

Вердикт всегда печатается в stdout одной строкой JSON:

```json
{"valid":true,"errors":[],"warnings":[]}
```

Каждая ошибка содержит путь поля, например
`device.arch: must be one of x86_64, aarch64, armv7`.

## Exit codes (решение, зафиксировано здесь)

| Код | Значение |
|-----|----------|
| 0   | спецификация валидна (`valid:true`); для `--sha256` — хеш напечатан |
| 2   | спецификация невалидна (`valid:false`), **включая ошибку разбора JSON** |
| 1   | usage-ошибка (нет/лишние аргументы, неизвестный флаг) или IO-ошибка (файл не читается / не UTF-8). Для `<spec.json>` вердикт с `valid:false` всё равно печатается в stdout; для `--sha256` сообщение идёт в stderr |

То есть parse error — это невалидная спецификация (exit 2), а не сбой
инструмента: вызывающий код может одинаково обрабатывать любой
`valid:false`, а exit 1 отличает «не смогли прочитать/вызвали неверно».

## Схема и правила

```json
{
  "schema_version": 1,
  "device":  {"name": "...", "arch": "x86_64|aarch64|armv7",
              "ram_mb": 0, "storage_mb": 0},
  "goal":    {"summary": "...", "priorities": ["..."]},
  "base":    {"name": "...", "source_url": "https://...",
              "license": "GPL-2.0|GPL-3.0|LGPL-2.1|MIT|Apache-2.0|BSD-2-Clause|BSD-3-Clause|MPL-2.0"},
  "modules": [{"name": "...", "action": "include|exclude", "reason": "..."}],
  "services": ["..."],
  "packages": ["..."],
  "limits":  {"image_max_mb": 0, "build_timeout_s": 0},
  "risk":    {"brick_acknowledged": false,
              "write_target": "none|usb-user-selected"}
}
```

- `schema_version == 1`; все обязательные поля есть, типы верные;
  неизвестные поля верхнего уровня — ошибка. Дублирующиеся ключи
  в любом JSON-объекте — ошибка разбора.
- `device.ram_mb` 128..=65536; `device.storage_mb` 256..=1048576;
  `limits.image_max_mb > 0` и `<= device.storage_mb`;
  `limits.build_timeout_s` 10..=7200. Числовые поля — целые.
- `base.source_url` начинается с `https://`, без пробелов,
  управляющих символов и shell-метасимволов `; & | $ \`` и перевода строки.
- Имена `modules`/`services`/`packages` соответствуют
  `^[a-z0-9][a-z0-9._+-]*$`, без дублей внутри списка; один модуль
  не может быть одновременно `include` и `exclude`.
- `goal.summary` и `device.name`: непустые (после обрезки пробелов),
  <= 200 символов, без управляющих символов.
- `goal.priorities`: непустой список непустых строк.
- `risk.write_target != "none"` требует `brick_acknowledged == true`.

## Тесты

```sh
sh tests/run_tests.sh
```

Скрипт собирает валидатор (`cargo build --release`, при отсутствии
cargo — `rustc -O src/main.rs`), проверяет exit codes на
`tests/valid.json` и `tests/invalid-*.json` и SHA-256 на известном
векторе (`"abc"` -> `ba7816bf...20015ad`, пустой ввод -> `e3b0c442...b855`).
Если ни cargo, ни rustc нет, скрипт честно завершается с ошибкой
и сообщением, ничего не устанавливая.
