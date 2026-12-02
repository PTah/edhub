# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.10.16"

NOTES = """**1.10.16: номер точки маршрута одинаковый в HUD и таблице**

- HUD писал «ROUTE 10/93» (пройденные прыжки), а таблица Route помечала
  тот же момент как 11-ю точку — расхождение на единицу.
- Теперь HUD показывает номер текущей точки и их общее число: «12/94»,
  ровно та строка, что подсвечена в таблице.
- Убран лишний знаменатель в «осталось N прыжков из 93», из-за которого
  в строке соседствовали два разных числа.
- Для маршрута из игры общее число прыжков считается как «систем − 1»:
  раньше шапка писала «~94 jumps» для 93 прыжков.

Version 1.10.16."""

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
