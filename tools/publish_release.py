# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.15.4"

NOTES = """**1.15.4: настройки больше не могут потеряться**

Критично: прогон тестов сотёр рабочие настройки. Тест создавал `App(Config())`
и вызывал `shutdown()`, а `shutdown()` сохранял конфиг — дефолты записались
поверх настоящего `config.json` (ключи EDSM/INARA, раскладка, тема, сеть).

Что исправлено:

- Приложение сохраняет настройки только если конфиг **прочитан с диска**
  (флаг `from_disk`). Тестовый `App` на свежем `Config()` больше ничего не пишет.
- `Config.save()` перед перезаписью копирует прошлый файл в `config.json.bak` —
  восстановить настройки теперь можно даже после сбоя.
- Тесты, создающие `App`, перенаправляют свой `app_dir`, сохранение настроек,
  статистику и кэш систем во временный каталог. Проверено: после полного
  прогона 566 тестов хэш рабочего `config.json` не меняется.

Если настройки всё же пропали: рядом лежит `config.json.bak` — это последняя
рабочая версия.

Version 1.15.4."""

ASSETS = [
    rf"dist\EDHUD-portable-{VERSION}.zip",
    rf"dist\EDHUD-{VERSION}-windows.zip",
    rf"dist\EDHUD-Setup-{VERSION}.exe",
]
cmd = [
    "gh",
    "release",
    "create",
    f"v{VERSION}",
    *ASSETS,
    "--repo",
    "PTah/edhub",
    "--title",
    f"EDHUD {VERSION}",
    "--notes",
    NOTES,
]
result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
print("exit:", result.returncode)
print(result.stdout.strip())
print(result.stderr.strip())
sys.exit(result.returncode)
