# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.16.0"

NOTES = """**1.16.0: участки добычи, покрытие сканером, номер точки PML и матрица «минерал × элемент»**

Взяты идеи и формулы из PlanetarySurvey/StratumScan (без Qt и без Pillow —
EDHUD по-прежнему на стандартной библиотеке).

**Исправлен справочник грейдов сырья** — он был неполным и перепутанным:
Chromium, Manganese и Zinc стояли в G1 (они G2), Cadmium/Niobium/Molybdenum/
Tin/Tungsten — в G2 (они G3), Selenium/Tellurium — в G3 (они G4). Не хватало
Lead, Rhenium (G1) и Boron (G3). Теперь 28 элементов по семь на грейд, как в
семи линиях обмена Material Trader.

**Номер точки PML.** Игра всё-таки отдаёт номер точки добычи — в
`Status.json`, поле `Destination.Name` (`$PlanetaryMiningLocation_Name;:#index=7;`).
HUD знает, на какой из точек тела вы стоите; номер принимается только для
текущего тела, иначе в Status висит старая цель.

**Участки и покрытие сканером** (новый `edhud/sites.py`). Участок = система,
тело, номер PML + записанные вручную центр и граница. Трек ТРП пишется точками
через 5 м, разрыв больше 500 м начинает новый сегмент (коридор не
дорисовывается). Покрытие — сетка 161×161 по радиусу сканера, считается
построчно в `bytearray`: 20 000 точек трека за ~0.02 с. На Canvas ~160
прямоугольников вместо 20 000. Вкладка «Добыча» → «Участки»: список, карта,
трек, радиус сканера; в верхнем HUD — `участок №7 · покрыто 42.3%`.
Файл `sites.json` пишется атомарно.

**Матрица «минерал × элемент».** `MaterialCollected` связывается с
`MiningRefined` по времени (±2 с) внутри одного сеанса копки; неоднозначные и
несвязанные элементы считаются отдельно — связь не выдумывается. Раньше
обработчика `MaterialCollected` не было вовсе, события терялись.

**Надёжность.** Атомарная запись JSON (`config.write_json_atomic`) для
`deposits.json`, `stats.json`, `config.json` и `sites.json`: раньше обрыв
посреди записи уничтожал базу и настройки. Чтение `Status.json` больше не
запоминает mtime до разбора — битый кадр раньше оставался «прочитанным», и
координаты замирали. В `run.py` включён watchdog: если GUI не отвечает 20 с,
стеки Python уходят в `hang_trace.log`.

81 новый тест (659 → 665 в наборе, вместе со старыми), полный набор зелёный.

Version 1.16.0."""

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
