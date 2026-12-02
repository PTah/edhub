# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.10.12"

NOTES = """**1.10.12: плотность атмосферы в списке тел**

- Колонка «Атмосфера» показывает не только газ, но и степень:
  «Thin Neon», «Thick Carbon dioxide rich», «Hot thick Ammonia».
- Раньше thin/thick/hot терялись при разборе строки журнала, оставался
  только газ — теперь степень берётся из `Atmosphere` (в `AtmosphereType` её нет).
- Подсказка на ячейке: полная строка журнала и состав газов в процентах,
  для безвоздушных — явное «Атмосферы нет».

Version 1.10.12."""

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
