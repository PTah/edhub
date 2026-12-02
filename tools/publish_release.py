# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.10.13"

NOTES = """**1.10.13: маршрут из игры подхватывается при старте**

- Программа больше не теряет уже проложенный в карте маршрут, если была
  запущена (или перезапущена) в момент гиперпрыжка: NavRoute.json читался
  и помечался прочитанным, а сам маршрут отбрасывался — и больше не
  перечитывался, потому что игра этот файл не переписывает.
- Теперь отложенное чтение запоминается и применяется, как только прыжок
  закончился. Route и строка ROUTE в HUD заполняются без повторной прокладки.

Version 1.10.13."""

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
