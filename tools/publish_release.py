# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.10.3"

NOTES = """**1.10.3: Worth Next — Spansh max-serial (как SrvSurvey)**

- Next больше не выдумывает serial’ы: берём max из Spansh prefix* /
  локального кэша / текущей системы и перечисляем только 0…max.
- Имена и XYZ — через procgen; «дыра» = есть в Forge, нет в каталоге Spansh.
- Без сети — только 0…n2 текущей системы (точное правило Stellar Forge).

Version 1.10.3."""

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
