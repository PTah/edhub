# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.11.1"

NOTES = """**1.11.1: локальный Carrier route (procgen)**

- Маршрут флотоносца считается локально (прыжок ≤500 ly, тритий как в игре).
- Spansh — опция «Через Spansh» / запасной движок; без сети локальный расчёт работает.
- Пример: Kyloalz ML-B c2-64 → BH-U b49-7 (~994 ly) строится без Spansh.

Version 1.11.1."""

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
