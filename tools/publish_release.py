# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.15.5"

NOTES = """**1.15.5: история настроек — 7 бэкапов в cfg_backup/**

При каждом сохранении конфига предыдущая версия складывается в `cfg_backup/`
рядом с `config.json` (в рабочей папке приложения):

- Хранятся последние **7** версий: `config-0.json` … `config-6.json`.
- Ротация по времени: самый старый файл уходит, его номер занимает свежая копия.
- Одинаковые состояния не дублируются, битый файл слот не занимает.
- Изменения только геометрии/раскладки (окно таскается и сохраняется каждые
  400 мс) не создают новых копий — обновляется последняя, чтобы семь слотов
  не вытеснились за секунды.

Восстановление: закройте EDHUD, скопируйте нужный файл из `cfg_backup/`
поверх `config.json`.

Version 1.15.5."""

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
