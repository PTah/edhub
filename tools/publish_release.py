# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.9.0"

NOTES = """**1.9.0: triage богатых био-планет и точные id64→XYZ**

- Ожидаемая вилка Vista Genomics (min–max) по критериям × число сигналов;
  ×5 first footfall, если шаг ещё свободен. Тела ранжируются по ценности
  в HUD, панели био и таблице Bodies (`био≈`).
- Координаты процедурных систем из id64 — placement внутри бокселя
  (порт ED-Procgen_ID64-XYZ), с откатом к центру коробки.
- Идеи triage — EDEXO (без их кода/данных); таблицы procgen — GPL-3.0.

Version 1.9.0."""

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
