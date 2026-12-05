# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.12.7"

NOTES = """**1.12.7: Rhino / PML во вкладке Добыча**

- Локальные Planetary Mining Location появляются в «Добыча» отдельными строками (не смешиваются с геологией).
- Подсказка по деплою Rhino; HUD показывает PML ×N у тела.
- Сортировка: больше PML и rocky/metal выше icy; подписи Spansh — PML (Rhino).

Version 1.12.7."""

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
