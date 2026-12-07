# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.16.2"

NOTES = """**1.16.2: программа больше не закрывается сама**

Приложение падало не по своей вине в логике — его ронял собственный «сторож
зависаний». В `run.py` стоял `faulthandler.dump_traceback_later(20,
repeat=True)`. У `repeat` смысл не «повторить, если всё ещё висит», а
«дампить каждые 20 секунд всегда».

7 декабря за 17 минут работы в `hang_trace.log` легло **53 дампа по 12
потоков**, хотя главный цикл всё это время был жив (48 дампов показывают
обычный `tkinter.mainloop`, один — отрисовку окна Summary, один — `glob` в
edpilot). На 54-м дампе CPython упал внутри `_Py_DumpTracebackThreads`:
инструкция `mov rax, qword ptr [rsi + 0x70]` при `rsi = 0`. Windows записала
это как `APPCRASH`, код `0xc0000005` в `python312.dll` по смещению
`0x27e990` — программа просто исчезла, без окна и без записи в `edhud.log`.
Тот же класс падений был 6 декабря (два дампа подряд) и 14 ноября (сбой в
`tk86t.dll`).

**Как теперь.** Сторож (`edhud/hangwatch.py`) сравнивает метку последнего
кадра с часами: `App.tick` ставит её через `hangwatch.beat()` пять раз в
секунду, а сторож просыпается раз в 5 с и пишет стеки только если главный
цикл молчит дольше 20 с — не чаще одного дампа на зависание и не чаще раза
в минуту. Дампы собираются через `sys._current_frames()`, то есть на чистом
Python: обход чужих потоков в C, на котором падал `faulthandler`, больше не
используется. Первые 60 секунд после старта сторож молчит — загрузка кэшей и
базы Spansh намеренно долгая. В терминальном режиме (`--tui`) он не
включается вовсе.

Файл `hang_trace.log` теперь значит ровно то, что написано: в нём только
настоящие зависания. Тесты `tests/test_hangwatch.py` держат правило «живой
цикл = тишина» и «одно зависание = один дамп».

Version 1.16.2."""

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
