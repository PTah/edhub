# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.15.7"

NOTES = """**1.15.7: срочно — приложение запускается и больше не закрывается**

В 1.15.6 EDHUD падал сразу после старта. Причина: ctypes-колбэк WndProc
(перехват края окна) не сохранялся в Python-ссылке. Сборщик мусора освобождал
функцию, Windows вызывала освобождённую память — окно падало, процесс умирал.

- Ссылка на колбэк теперь держится в `_PROCS` до закрытия окна.
- Ссылка снимается, если установить подкласс не удалось.
- Добавлен регресс-тест: 30 принудительных сборок мусора + дёргание окна,
  окно остаётся живым и перехват края продолжает работать.

Проверено на собранном exe: с настоящим конфигом и журналами работает 8 секунд
без падений и без новых записей в error.log.

Зона ресайза (10 px вместо тонкой рамки) из 1.15.6 сохранена.

Version 1.15.7."""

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
