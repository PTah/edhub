# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.11.0"

NOTES = """**1.11.0: вкладка Carrier route в Summary**

- После «Добычи» — Carrier route: плоттер маршрута флотоносца через Spansh.
- Старт/куда, занятость трюма, тритий, дозаправки; «В маршрут» → Route/HUD.
- Ошибки Spansh показываются сразу (не зависает на queued); бак трития ≤ 1000 т.
- Снятие лока био-планеты снова показывает все биосистемы системы.

Version 1.11.0."""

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
