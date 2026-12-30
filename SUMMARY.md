# SUMMARY — каркас Linux Frankenstein, цикл 2026-12-29

Собрано тремя под-агентами (LLM-клиент / Rust-валидатор / сборщик+smoke)
с интеграцией и сквозной проверкой. Боевые кредиты Nebius не тратились.

## Что собрано

- **LLM-клиент** `src/frankenstein/llm_client.py` (stdlib only): единый
  OpenAI-совместимый клиент, целевой провайдер Nebius Token Factory,
  `NEBIUS_BASE_URL` default `https://api.tokenfactory.nebius.com/v1/`,
  `NEBIUS_API_KEY`/`NEBIUS_MODEL` из env. Режимы mock (default) / replay
  (`fixtures/`) / live (только явный флаг + ключ; иначе skipped, без
  fallback). OpenRouter в runtime отсутствует (grep: нет совпадений).
- **Единая схема** `schema/spec.schema.json` + `examples/spec.example.json`,
  границы и license-enum выровнены с Rust-валидатором. Пример и replay-спека
  проходят валидатор: `{"valid":true,...}`, exit 0.
- **Rust-валидатор** `validator/`: только std, свой JSON-парсер и SHA-256,
  allowlist arch/license, лимиты RAM/storage/образа, shell-метасимволы,
  дубли и конфликты модулей, brick-ack для USB-записи.
- **Сборщик** `builder/`: статический PID 1, детерминированный newc
  `initramfs.cpio.gz` (повторная сборка той же спеки = тот же SHA-256),
  `manifest.json` с хэшами, превышение `image_max_mb` = exit 3,
  arch != x86_64 = exit 4.
- **Pipeline** `scripts/run_pipeline.py`: plan → validate → build → smoke →
  secret-scan → `runs/<id>/report.json`. **Package**
  `scripts/package.py`: воспроизводимый tar.gz для Google Drive
  (исходники + артефакты прогона + report.json + SHA256SUMS + README),
  падает при секретных паттернах.

## Команды и exit codes (проверено в этой VM)

| Проверка | Результат |
|---|---|
| `python3 -m unittest discover -s tests` | 9 тестов OK, exit 0 |
| `python3 -m unittest discover -s builder/tests` | 5 тестов OK, exit 0 |
| `sh validator/tests/run_tests.sh` (rustc 1.75, cargo нет) | ALL TESTS PASSED, exit 0: valid=0, 11 invalid=2, malformed=2, usage/IO=1, SHA-256 векторы совпали |
| `run_pipeline.py --mode mock --run-id demo-mock` | result ok, exit 0 (validator/smoke skipped: тогда не было rustc/qemu) |
| `run_pipeline.py --mode replay --run-id demo-replay` | result ok, exit 0 |
| `run_pipeline.py --mode live --run-id demo-live` (без ключа/флага) | live skipped, exit 0, сеть не дёргалась |
| `run_pipeline.py --mode mock --run-id demo-full` (после установки rustc/qemu/ядра) | **result ok, exit 0; validator built-rustc, verdict valid; smoke pass** |
| QEMU boot `runs/demo-full` | ядро 6.8.0-163-generic, `Run /init as init process`, `FRANKENSTEIN_SMOKE_OK`, power down, exit 0 |
| `validator --sha256 initramfs.cpio.gz` vs `sha256sum` | совпали: `6ba3d559…d224dabb`, образ 341032 байт |
| Secret-scan прогонов и пакета | pass, ключей/.env/блобов нет |

Окружение для полной проверки доставлено в VM: `rustc`, `qemu-system-x86`,
`linux-image-virtual` из archive.ubuntu.com (зеркала azure/cogent в
sources висли; установка только в эфемерную VM, в пакет не входит).

## Заглушки (честно)

- Модули/сервисы/пакеты НЕ ставятся: только `etc/frankenstein/plan.txt`
  (STUB) и `manifest.json` `"stub": true`. Реальная сборка базы
  (Buildroot/Armbian) — следующий этап.
- Ядро не собирается и не поставляется; smoke использует готовое ядро хоста.
  Загрузчика и дискового rootfs нет, только initramfs.
- Только x86_64, кросс-компиляции нет. Фото-идентификация устройства,
  research/trust-агенты, запись на USB — не в этом каркасе.
- Mock-спека детерминированная, но generic (не под реальное устройство).

## Требует ручного live-теста с ключом Nebius

1. Задать `NEBIUS_API_KEY` в env/защищённом хранилище (не в код/чат),
   при необходимости `NEBIUS_MODEL`.
2. `python3 scripts/run_pipeline.py --mode live --live` — проверить, что
   модель по умолчанию (`meta-llama/Llama-3.3-70B-Instruct`, доступность
   офлайн не проверена) отдаёт чистый JSON по схеме и он проходит
   Rust-валидатор.
3. Замер расхода кредитов на один plan-вызов, затем решить лимит на цикл
   repair-логов.
