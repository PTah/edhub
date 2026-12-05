# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.12.1"

NOTES = """**1.12.1: Carrier route — только наши формулы**

- По умолчанию расчёт идёт **без внешних сервисов**: свои формулы + координаты
  из журнала игры и локального кэша. Ни Spansh, ни EDSM не запрашиваются.
- Добавлена отдельная галочка «Координаты из EDSM» (по умолчанию снята).
  «Через Spansh» — тоже только по галочке.
- Покрыто тестами: по умолчанию сеть не дёргается вообще.

Version 1.12.1."""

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
