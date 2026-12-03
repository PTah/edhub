# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.10.22"

NOTES = """**1.10.22: снятие лока планеты возвращает сводку всех био**

- Сняли лок с био-планеты — слева снова все биосигналы системы,
  а не карточка прошлой планеты (даже если Status ещё держит BodyID/lat).
- Одна планета остаётся при посадке/SRV/глиде, активном локе или
  сразу после взлёта, пока рядом с телом.

Version 1.10.22."""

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
