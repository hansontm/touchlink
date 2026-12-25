# touchlink

Расширение для Home Assistant: Touchlink (ZLL inter-PAN) через ZHA.
**Цель — отвязка (Reset to Factory New) уже привязанных устройств**, чтобы их
можно было заново привязать к ZHA штатным сопряжением.

Статус: библиотека протокола, EZSP-транспорт (bellows), сценарии
scan/identify/factory_reset, сервисы HA, установка через HACS. На реальном
Sonoff-E не проверялось.

## Структура

- `custom_components/touchlink/` — самодостаточная интеграция (ставится HACS):
  - `__init__.py` — сервисы `touchlink.scan`, `touchlink.identify`, `touchlink.factory_reset`
  - `manifest.json`, `config_flow.py`, `services.yaml`, `strings.json`, `translations/`
  - `touchlink/` — библиотека: `const.py`, `frames.py`, `mac.py`, `transport.py`,
    `scenarios.py`, `backends/ezsp.py`
- `hacs.json` — метаданные для HACS
- `scripts/spike_scan.py` — `--fake` офлайн-демо
- `tests/` — тесты `unittest`, включая декодирование кадров через bellows
- `docs/safe-reset.html` — схема безопасной поштучной отвязки

## Установка

Через HACS: Integrations → Custom repositories → URL репозитория,
категория Integration → Download → перезапуск HA → добавить интеграцию
Touchlink (ZLL).

## Тесты

Для локальной проверки нужны zigpy и bellows из группы `dev`. Тесты не открывают порт координатора.

```
python -m pip install -e ".[dev]"
python -m unittest discover -s tests -v
```

Для проверки панели откройте `tests/panel.html` в браузере. Страница
подставляет ответы Home Assistant без доступа к радио и выводит `PASS` либо `FAIL`.
