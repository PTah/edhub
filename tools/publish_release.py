# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.12.3"

NOTES = """**1.12.3: дистанции прыжков карриера — по бокселю, не все 473.6**

- Раньше для приблизительных координат вычитали фиксированный запас по mass code
  (для mc=1 → потолок ~474 ly), и **все** плечи в таблице выглядели как 473.6.
- Теперь безопасность считается по реальному бокселю системы: прыжки снова
  разные и ближе к лимиту игры (до ~498 ly), когда это безопасно.
- Неточные дистанции помечаются «≈» (система ещё не в журнале/EDSM) — в игре
  может отличаться на несколько ly (пример: Moihia JH-B b33-3 → Eord Prau VU-B
  b19-13: игра 478.78, оценка ≈473.6, пока нет точных координат назначения).

Version 1.12.3."""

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
