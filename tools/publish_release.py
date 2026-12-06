# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.15.2"

NOTES = """**1.15.2: исправлен пропавший верхний оверлей**

Главное: верхний оверлей перестал обновляться — в `error.log` было
`NameError: name 'state' is not defined`.

- В кадре приложения (`App.tick`) остались `state` и `cfg` вместо
  `self.state`/`self.cfg`: оверлей не получал новое состояние вообще, а ошибка
  тихо писалась в лог раз в 30 секунд. Исправлено.
- Поток звуков карриера падал на старте (`'bool' object has no attribute
  '_stop'`): свои поля перекрывали служебные поля `threading.Thread`.
  Переименованы — звуки снова играют, а исключение больше не обрывает кадр.
- Био-панель: в `BioPanel._sync` использовался `tk` вне области видимости
  (импорт был локальным для `__init__`) — падение при ошибке `attributes()`.
- Текст HUD: `BioLine.text` падал на числовых значениях из журнала
  (`TypeError: sequence item 1: expected str instance, int found`).

Добавлены проверки, которые ловят такой класс ошибок до запуска:

- статический анализ на необъявленные имена во всех модулях;
- реальный прогон `App.tick()` с проверкой, что оверлей обновился;
- проверка, что свои поля не перекрывают поля `threading.Thread`;
- проверка сборки текста HUD для нестроковых сегментов.

Version 1.15.2."""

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
