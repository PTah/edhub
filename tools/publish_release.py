# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.8.29"

NOTES = """**1.8.29: тритий после офлайн-прыжка авианосца**

- После прыжка носителя (в том числе пока командир был не в игре) остаток
  трития больше не залипает на значении из последнего `CarrierStats`.
- Расход считается по формуле Spansh/сообщества из дистанции и занятости
  трюма (`SpaceUsage`), а при старте EDHUD дополнительно сверяется с журналом.
- Когда снова открывается управление авианосцем, `CarrierStats` по-прежнему
  задаёт точное значение.

Version 1.8.29."""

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
