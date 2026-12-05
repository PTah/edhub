# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.11.7"

NOTES = """**1.11.7: Carrier route — только свой расчёт, без ошибок дистанций**

- Spansh вызывается ТОЛЬКО при галочке «Через Spansh». Раньше режим `auto`
  молча откатывался на Spansh при ошибке локального расчёта — убрано.
- Дистанции больше не «впритык»: раньше считалось до 499.7 ly там, где в игре
  507 ly (и прыжок не проходил). Запас по mass code: B/C — 25/50 ly, D — 100 ly.
- Координаты систем сверяются с EDSM и кэшируются; где их нет — прыжок режется
  с гарантированным запасом, а не «ровно 500».

Version 1.11.7."""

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
