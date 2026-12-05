# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.11.6"

NOTES = """**1.11.6: точные дистанции прыжков Carrier route**

- Координаты систем берутся из EDSM и кэшируются на диск; расчёт по id64 —
  только резерв. Раньше ошибка давала «499.7 ly» там, где в игре 507 ly.
- Для систем без точных координат прыжок планируется с запасом, поэтому
  маршрут не обрывается на недостижимом плече.
- Тесты больше не показывают окна поверх игры.

Version 1.11.6."""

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
