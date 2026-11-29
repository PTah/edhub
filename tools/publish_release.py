# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.10.0"

NOTES = """**1.10.0: вкладка Worth, шансы видов, охота по бокселям**

- Новая вкладка **Worth** в сводке: тела системы по ожидаемой био-ценности,
  вилка и expected, виды с эвристическим % шанса.
- Шансы: равномерно среди подходящих по bio-criteria (после DSS — внутри рода;
  до DSS — P(род)=signals/кандидаты). Не калибровка EDEXO.
- Соседние боксели и список нехоженых процедурных систем (локальный кэш =
  «уже были»); Next + копирование имени для карты галактики.

Version 1.10.0."""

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
