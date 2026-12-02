# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.10.15"

NOTES = """**1.10.15: сортировка списка тел**

- В таблице Bodies клик по шапке **Имя**, **Цена картографии** или **ls**
  сортирует список; повторный клик меняет направление, в шапке стрелка ▲/▼.
- Выбор запоминается в настройках: порядок и стрелка восстанавливаются
  сразу при запуске.
- Тела без значения (нет ls, цена не считается) всегда остаются в конце.

Version 1.10.15."""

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
