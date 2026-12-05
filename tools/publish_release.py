# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.13.1"

NOTES = """**1.13.1: Carrier route — прыжки ближе к 499 ly**

- Локальный плоттер выбирает максимально длинное безопасное плечо (как Spansh).
- Предпочитает мелкие боксели (mass code 0–1), чтобы не резать маршрут до ~467 ly.
- Несколько целевых точек на луче к финишу; среди безопасных — самый длинный прыжок.

Version 1.13.1."""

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
