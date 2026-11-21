# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.8.27"

NOTES = """**1.8.27: остаток трития у авианосца больше не пропадает**

- Причина: остаток трития игра сообщает только в событии `CarrierStats`, а оно
  появляется лишь когда открыть управление авианосцем. В новом журнале такого
  события нет — и после перезапуска игры/EDHUD число исчезало и в шапке
  «Сводки», и в дашборде.
- Теперь последнее известное значение сохраняется в `carrier.json`
  (%LOCALAPPDATA%\\EliteDangerousHUD) и подставляется при старте. Если файла ещё
  нет, EDHUD один раз ищет `CarrierStats` в свежих журналах (до 6 последних).
- В `CarrierStats` нет ёмкости бака — считаем её равной 1000 т (паспортная
  ёмкость авианосца), поэтому показывается «тритий 882/1 000 т» вместо
  «тритий 882 т».
- Дозалив топлива (`CarrierDepositFuel`) тоже обновляет сохранённое значение.
- В верхнем дашборде тритий теперь есть в строке авианосца (раньше его там не
  было вовсе) — и при обычном полёте, и во время подготовки прыжка.
- Попутно поправлены два устаревших теста (строка авианосца и название вкладки
  «Оформление и локализация»).
- Тесты: 387 passed.

Version 1.8.27."""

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
