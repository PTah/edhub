# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.10.20"

NOTES = """**1.10.20: Summary снова помнит размер окна**

- После старта со скрытым MainWindow размер больше не сбрасывался
  в 200×200 / minsize 720×360: геометрия берётся из `main_geometry`,
  а не из текущего `win.geometry()` до map.
- Размер заново применяется при `show()`; запись layout в конфиг
  включается только после открытия окна.

Version 1.10.20."""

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
