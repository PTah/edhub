# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.12.4"

NOTES = """**1.12.4: звуки карриера в T=0 / после прыжка / после кулдауна**

- Ревун теперь в момент, когда таймер до старта становится 0 (раньше ждали
  снятия pending, а оно опаздывало на десятки секунд).
- Прибытие — при смене системы носителя; кулдаун — один раз при окончании
  (раньше мог повторяться каждый тик или не попадать в момент).
- Перенос системы по DepartureTime через ~2 с, не через 30 с.
- Встроенные prepare/arrive — bell.mp3 / applause.mp3 (из 1.12.3).

Version 1.12.4."""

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
