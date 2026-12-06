# Edited by nc.ai 1.2.15 on Papasha 2026-11-15 15:28:45
import subprocess
import sys

VERSION = "1.15.8"

NOTES = """**1.15.8: настройки больше не сбрасываются при запуске с флагами**

Второй раз пропали настройки. Причина: ключи командной строки
(`--offline`, `--no-remote`, `--no-eddn`, `--journal-dir`, `--width`,
`--no-click-through`) записывались прямо в конфиг, и при выходе сохранялись
в `config.json`. Один запуск с `--offline` навсегда выключал сеть.

- Флаги командной строки теперь разовые (`config.ephemeral`) и **не попадают
  в файл**: при сохранении они откатываются к тому, что лежит на диске.
- Служебные поля (`from_disk`, `ephemeral`, `_disk_values`) не сериализуются.
- Настоящие правки в настройках сохраняются как раньше.
- 4 новых регресс-теста: `--offline` не выключает сеть в файле, разовый
  `--journal-dir` не записывается, пользовательские изменения сохраняются.

**Восстановление настроек.** Если настройки всё же слетели, откройте
`%LOCALAPPDATA%\\EliteDangerousHUD\\cfg_backup\\` и скопируйте нужный
`config-N.json` поверх `config.json` (предварительно закрыв EDHUD).
Файлов там до семи — это предыдущие версии ваших настроек.

Version 1.15.8."""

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
