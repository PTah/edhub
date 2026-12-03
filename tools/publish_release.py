# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.10.23"

NOTES = """**1.10.23: вкладка Carrier route — маршрут флотоносца через Spansh**

- В Summary после «Добычи» новая вкладка Carrier route.
- Плоттер Spansh Fleet Carrier: старт/куда, занятость трюма, тритий,
  опция «посчитать нужный тритий», таблица прыжков с дозаправками.
- «В маршрут» загружает точки в Route/HUD и копирует следующую систему.

Version 1.10.23."""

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
