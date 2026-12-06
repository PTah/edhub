# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.14.2"

NOTES = """**1.14.2: тесты больше не звонят в колонки**

- Тест звуков карриера реально проигрывал встроенный сэмпл через `winsound`,
  из-за чего при каждом прогоне набора раздавался корабельный колокол из
  динамиков. Теперь проверяется подготовка WAV (нормализация и заголовок),
  а сам вызов `PlaySound` подменяется.
- Прогон набора ускорился примерно на 7 секунд.

Version 1.14.2."""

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
