# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.14.0"

NOTES = """**1.14.0: Carrier route — только реальные системы**

- Маршрут флотоносца больше не выдумывает системы: промежуточные точки берутся
  из каталога реально открытых систем (Spansh), поэтому имена вида
  `Eord Prau CU-O a46-15` из таблицы исчезли — таких систем нет в игре.
- Каталог кэшируется в `spansh_systems.jsonl` дозаписью и с пространственным
  индексом: первый расчёт ~15 с (сеть), повторный — сотые доли секунды.
- Память под контролем: кэш ответов ограничен, системы вытесняются, журнал
  компактируется; повторные расчёты не растят потребление.
- Плечи маршрута по-прежнему тянутся к лимиту носителя (~499 ly).

Version 1.14.0."""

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
