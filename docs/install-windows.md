# Установка и запуск (Windows)

## Что получится

Оверлей исследователя Elite Dangerous сверху экрана, иконка в трее, опциональная
отправка данных в EDSM / EDDN / INARA. Настройки и кэш:
`%LOCALAPPDATA%\EliteDangerousHUD\`.

| Что | Куда |
|---|---|
| Релизы | https://github.com/PTah/edhub/releases |
| Конфиг | `%LOCALAPPDATA%\EliteDangerousHUD\config.json` |
| Журналы игры | `%USERPROFILE%\Saved Games\Frontier Developments\Elite Dangerous` |

## Что нужно заранее

* Windows 10/11
* Один из вариантов:
  * **Релиз** (рекомендуется): Python не нужен
  * **Из исходников**: Python 3.10+ с python.org с галочкой **tcl/tk**

## Путь A — релиз (установщик или portable)

1. Откройте https://github.com/PTah/edhub/releases (актуальная ветка — **1.10.x**).
2. Скачайте один файл последнего релиза:
   * `EDHUD-Setup-<ver>.exe` — установщик
   * `EDHUD-portable-<ver>.zip` — портативная версия
   * `EDHUD-<ver>-windows.zip` — папочная сборка
3. Запустите Setup **или** распакуйте zip и запустите `EDHUD.exe`.
4. Запустите Elite Dangerous в режиме **Borderless** / Windowed
   (exclusive fullscreen скрывает оверлеи).
5. Проверьте иконку в трее; если журнал не нашёлся — укажите путь в **Настройки**.

**Проверка:** после входа в игру в космосе оверлей показывает текущую систему.

English version: [install-windows.en.md](install-windows.en.md).

## Путь B — из исходников (для разработчиков)

```bat
cd edhub
python run.py
```

Или двойной клик по `run.pyw` (без консольного окна).

Опционально:

```bat
python run.py run --journal-dir "%USERPROFILE%\Saved Games\Frontier Developments\Elite Dangerous"
python run.py run --offline
python run.py dump
```

**Проверка:** как в пути A; либо `python run.py dump` печатает один кадр HUD.

## Сборка у себя

```bat
build_windows.bat
```

Для `Setup.exe` нужен Inno Setup 6. Артефакты появляются в `dist\`.

## Если не работает

| Симптом | Вероятная причина | Что сделать |
|---|---|---|
| Нет оверлея в игре | Exclusive fullscreen | Graphics → Display Mode → Borderless |
| Пустая / чужая система | Неверный каталог журналов | Настройки → путь к журналу; смотрите `edhud.log` |
| Нет EDSM/EDDN/INARA | Сеть / ключи / галочки | См. [data-uploads.md](data-uploads.md) |
| INARA `no access allowed` | Приложение не в whitelist | INARA должна разрешить `appName` `EDHUD` |
