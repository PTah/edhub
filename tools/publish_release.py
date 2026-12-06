# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.15.6"

NOTES = """**1.15.6: край окна легко поймать мышью**

Курсор изменения размера появлялся только когда самый кончик стрелки касался
пиксельной рамки — попасть было почти невозможно.

- Зона ресайза расширена до **10 px** (с поправкой на DPI монитора) внутрь окна
  через перехват `WM_NCHITTEST`. Системная рамка Windows давала ~7 px, и только
  у самого внешнего края.
- Работает по всем сторонам и углам: левый/правый/верх/низ и четыре угла.
- У развёрнутого на весь экран окна зона отключается — там тянуть нечего.
- Перехват ставится один раз, повторные вызовы безопасны.

Version 1.15.6."""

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
