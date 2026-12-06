# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.15.1"

NOTES = """**1.15.1: окна тестов больше не лезут на экран**

Прогон набора тестов создавал десятки `Tk`/`Toplevel`, и они всплывали поверх
игры. Прятание окон жило в `tests/conftest.py`, то есть работало только под
pytest — при `python -m unittest discover` окна показывались как есть.

- Прятание вынесено в библиотеку: `edhud/testing.py`,
  `hide_test_windows()`. Вызывается из `tests/__init__.py` и `conftest.py`,
  поэтому действует при любом способе запуска.
- Окна становятся прозрачными (`-alpha 0`) и не topmost, корень `Tk()` уводится
  в `withdraw()`. Окно остаётся mapped, так что тесты геометрии работают.
- `EDHUD_TEST_SHOW_WINDOWS=1` возвращает прежнее поведение, если окно нужно
  посмотреть глазами.
- Заодно убраны `TclError: bad window path name` при прогоне unittest.

**Что было в 1.15.0: свои точки поверхностной добычи (Rhino)**

Панель SAA в игре показывает состав точки PML (тритий, гелий-3 и т.д.), но в
журнал это не попадает: `SAASignalsFound` даёт только счётчик, координат точки
там нет вообще, а состав узнаётся по факту (`MiningRefined`). Поэтому EDHUD
копит свою базу залежей:

- `deposits.json`: `MiningRefined` + широта/долгота из `Status.json`
  склеиваются в залежи (радиус 200 м), тонны и время копки сохраняются между
  запусками.
- Вкладка «Добыча»: колонка «Залежи» (ресурс × тонны · т/мин) и кнопка
  «Мои точки» со сводкой по всем телам, отсортированной по выработке.
- На поверхности в верхнем HUD — курс и расстояние до самой выгодной залежи
  текущего тела: куда ехать ставить буры.
- Ранг точки — тонн/минуту × цена ресурса; в справочник добавлен гелий-3.

Version 1.15.1."""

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
