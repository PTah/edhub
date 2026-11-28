# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.8.28"

NOTES = """**1.8.28: итог био только по сданным материалам**

- Как только на планете сдан хотя бы один биоматериал, «итого по планете» и
  общий `total` по системе считают только точные выплаты за сданное — без
  прибавления прогнозов по оставшимся сигналам.
- Пока ничего не сдано, по-прежнему показывается примерная вилка (≈).
- Цена сданного био в списке теперь зелёная, как и название строки «готово».

Version 1.8.28."""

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
