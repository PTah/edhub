# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.10.21"

NOTES = """**1.10.21: голос для NSP / мегашипов / редких звёзд / турмаяков**

- Новые галочки в настройках голоса:
  - Codex / NSP, мегашипы, таргоиды / Стражи (по умолчанию вкл.)
  - Нейтронка, ЧД, Вольф—Райе, белый карлик (по умолчанию вкл.)
  - Туристический маяк (по умолчанию выкл.)
- Разбор `FSSSignalDiscovered` и NSP-`CodexEntry`; FleetCarrier и пр. шум не озвучиваются.

Version 1.10.21."""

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
