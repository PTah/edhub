# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.18.0"

NOTES = """**1.18.0: тип ТРП, Loadout и Cargo.json**

По следам сверки Journal Reference с данными исследователей (Status при езде
на ТРП / Rhino): закрыли четыре дыры штатных файлов, без лезания в клиент.

**Тип ТРП.** `LaunchSRV` / `DockSRV` сохраняют `SRVType`: Rhino (`mev_rhino`),
Scarab (`testbuggy`), Scorpion (`combat_multicrew_srv_01`). В строке тела HUD
вместо голого `[SRV]` — `[Rhino]` / `[Scarab]` / … . `LaunchSRV` также рвёт
сеанс статистики «минерал × элемент», как уже делал `DockSRV`.

**Status ТРП.** Читаем `Pips`, `FireGroup` и явные биты: ручник, башня,
ассист, дальний свет. Исправлено чтение бака: игра пишет `FuelReservoir`,
а не `FuelReserve` — резервуар больше не всегда ноль.

**Loadout.Modules.** Из снаряжения корабля видно, есть ли Planetary Vehicle
Hangar и mining laser / инструменты кольцевой добычи. Подсказка на вкладке
«Добыча».

**Cargo.json.** Файл трюма опрашивается по mtime рядом со Status/NavRoute —
событие `Cargo` в журнале иногда опаздывает, снимок файла нет.

Version 1.18.0."""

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
