# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.12.2"

NOTES = """**1.12.2: звуки карриера снова играют**

- Исправлено воспроизведение встроенных WAV: `winsound.SND_MEMORY` теперь
  получает полный WAV с заголовком, а не сырой PCM (из‑за этого звуки молчали).
- Пустое поле своего файла по-прежнему берёт встроенный сэмпл из `data/sounds/`.
- ▶ в настройках и события носителя снова слышны.

Version 1.12.2."""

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
