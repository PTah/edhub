# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.15.3"

NOTES = """**1.15.3: таблицы Bodies/Route и автопереключение вкладок**

Почему в Summary не было данных и не работало переключение: обновление
верхнего HUD и окна стояло в **одном** `try` кадра. Любая ошибка отрисовки HUD
обрывала кадр до `mainwindow.update_state()`, поэтому таблицы Bodies/Route не
заполнялись, а вкладки не переключались.

- Отрисовка HUD и окно теперь обновляются **раздельно**, каждый в своём `try`:
  сбой одной части больше не блокирует другую.
- В логе источник ошибки помечается: `[tick]`, `[overlay]`, `[window]`, и у
  каждой части свой интервал записи.
- `update_state` больше не фиксирует ключ снимка до отрисовки: раньше одна
  неудачная отрисовка «запоминала» состояние как нарисованное, и таблица
  замирала до следующего изменения в журнале.

Если после обновления таблицы всё ещё пусты — проверьте, что запущен новый
`EDHUD.exe` (13:0x и позже). В логе `%LOCALAPPDATA%\\EliteDangerousHUD\\error.log`
ошибки от старых сборок идут без меток в квадратных скобках.

Version 1.15.3."""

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
