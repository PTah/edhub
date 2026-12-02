# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.10.19"

NOTES = """**1.10.19: остывание карриера после прыжка в шапке Route/Bodies**

- После прыжка носителя рядом с остатком трития показывается таймер
  остывания (~5 минут), пока нельзя заложить следующий прыжок.
- Таймер тикает в той же строке, что и топливо; при новом JumpRequest
  сбрасывается. Значение переживает перезапуск через carrier.json.

Version 1.10.19."""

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
