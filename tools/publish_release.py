# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.13.0"

NOTES = """**1.13.0: Rhino — залежи и оценка после копки**

- В SRV/Rhino каждый `MiningRefined` с lat/lon пишет залежь (склейка в 200 м).
- HUD и вкладка «Добыча» показывают число залежей, тонны, ≈стоимость (рынок/средние).
- Без OCR: состав сайта по-прежнему только после фактической добычи.
- Ранее в 1.12.9: био-панель скрыта при локе карриера/звезды.

Version 1.13.0."""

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
