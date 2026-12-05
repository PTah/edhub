# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.12.0"

NOTES = """**1.12.0: звуки флотоносца**

- Четыре события: готовится к прыжку (двойная склянка), прыжок (ревун),
  прибытие в новую систему (аплодисменты), конец кулдауна (выпуск пара).
- Звуки встроенные (сгенерированы нами, WAV), по умолчанию **выключены**.
- В настройках каждое событие можно включить отдельно и подставить свой файл
  из компьютера; «▶» прослушивает выбранный звук.
- Carrier route: свой расчёт работает и при пустом кэше — координаты берутся
  из EDSM, а без сети маршрут всё равно строится по mass-code запасу.

Version 1.12.0."""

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
