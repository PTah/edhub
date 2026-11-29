# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.10.2"

NOTES = """**1.10.2: Worth Next — только реальные системы EDSM**

- Вкладка Worth больше не предлагает выдуманные serial’ы бокселя
  (типа Coetls PU-N b39-15), которых нет на карте галактики.
- Next / список целины: системы из EDSM sphere (~50 ly) минус локальный кэш.
- Имена можно копировать в карту — они существуют в каталоге.

Version 1.10.2."""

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
