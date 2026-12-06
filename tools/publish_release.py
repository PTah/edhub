# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.15.10"

NOTES = """**1.15.10: тесты больше не показывают окна EDHUD на экране**

Прогон тестов и отладка поднимали окно EDHUD поверх игры: оно забирало фокус
и мешало работать за компьютером (окно можно было случайно закрыть).

- Удалён обходной флаг `EDHUD_TEST_SHOW_WINDOWS=1`: вернуть показ окон
  больше нечем. `edhud.testing.hide_test_windows()` теперь всегда делает все
  окна прозрачными (`-alpha 0.0`), не topmost, без `lift`/`focus_force`.
- Новый `tools/snapshot_window.py` снимает окно **не показывая его**:
  содержимое забирается через `PrintWindow(PW_RENDERFULLCONTENT)`, окно
  остаётся прозрачным. Пример:
  `python tools/snapshot_window.py out.png --tab bodies --font 12`.
- 3 новых теста-стража (`tests/test_no_visible_windows.py`): флага нет,
  окна прозрачны даже после `deiconify`/`lift`/`focus_force`, API «показать»
  отсутствует.
- Правило `.cursor/rules/no-visible-windows.mdc`: не поднимать окна, не
  снимать рабочий стол, смотреть вид только через `snapshot_window.py`.

Version 1.15.10."""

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
