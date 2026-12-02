# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.10.18"

NOTES = """**1.10.18: тесты/сборка больше не всплывают окном поверх игры**

- MainWindow создаётся скрытым (`withdraw`); окно появляется только после
  явного `show()` (как при обычном запуске из App).
- Раньше каждый GUI-тест открывал сводку поверх Elite — это выглядело как
  «спам окнами при компиляции». Сама сборка PyInstaller программу не
  запускала и не запускает.

Version 1.10.18."""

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
