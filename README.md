# touchlink

Расширение для Home Assistant: Touchlink (ZLL inter-PAN) через ZHA.
**Цель — отвязка (Reset to Factory New) уже привязанных устройств**, чтобы их
можно было заново привязать к ZHA штатным сопряжением.

Статус: Этап 0/1 — библиотека протокола, EZSP-транспорт (bellows), сценарии
scan/identify/factory_reset, сервисы HA. На реальном Sonoff-E не проверялось.

## Структура

- `src/touchlink/`:
  - `const.py` — константы ZLL (ID команд, frame control 0x11)
  - `frames.py` — ZCL-заголовок и payload'ы (Scan/Identify/Reset)
  - `mac.py` — Ember raw frame заголовки для EZSP
  - `transport.py` — абстракция транспорта + FakeTransport
  - `scenarios.py` — `scan`, `identify`, `factory_reset`
  - `backends/ezsp.py` — транспорт через bellows (sendRawMessage*, смена канала, приём ZLL)
- `custom_components/touchlink/` — интеграция HA, сервисы `touchlink.scan`,
  `touchlink.identify`, `touchlink.factory_reset`
- `scripts/spike_scan.py` — `--fake` офлайн-демо
- `tests/` — 24 unit-теста (stdlib `unittest`)

## Установка и использование

Сценарий безопасной поштучной отвязки: [docs/safe-reset.html](docs/safe-reset.html).

## Тесты

```
python -m unittest discover -s tests -v
```

## Установка на HAOS

1. Скопировать `custom_components/touchlink` → `/config/custom_components/touchlink`
   и `src/touchlink` → `/config/src/touchlink`.
2. Перезапустить HA.
3. `touchlink.scan` → событие `touchlink_scan_result` со списком устройств
   (extended_address, channel, factory_new, ...).
4. `touchlink.identify` / `touchlink.factory_reset` с полями
   `extended_address` и `channel` из результата scan.
   **factory_reset необратим**: устройство отвязывается от текущей сети и
   становится factory-new; после этого привяжите его в ZHA обычным сопряжением.
