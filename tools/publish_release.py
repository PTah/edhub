# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.16.3"

NOTES = """**1.16.3: скачанные обновления больше не копятся на диске**

`stage_update()` качал архив обновления в `updates/incoming`, распаковывал его
в `staging` и запускал подмену. Удалить скачанный zip было некому, и он
оставался навсегда: за полтора месяца накопилось **75 архивов на 0,9 ГБ** —
с `EDHUD-portable-1.3.10.zip` по `1.16.1.zip`, включая десятки версий
1.8.x–1.10.x, которые давно не нужны ни программе, ни пользователю.

Теперь `cleanup_staging()` при старте убирает и распаковку, и архивы старше
суток. Свежий файл не трогается: если обновление скачивается прямо сейчас,
его удаление оборвало бы загрузку. Ошибки чистки не влияют на запуск —
каталог может быть занят или недоступен, программа этого не заметит.

Вместе с этим освобождено 0,9 ГБ в `updates/incoming` и 228 МБ в `%TEMP%`
(13 брошенных распаковок `_MEI*` от прежних падений — их после краша тоже
никто не убирал).

Version 1.16.3."""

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
