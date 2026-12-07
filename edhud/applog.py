"""Логи приложения: файл на сессию, ротация в полночь, корректный выход.

Раньше всё писалось в один `edhud.log` без даты, который рос бесконечно и не
сообщал ни о старте, ни о выходе: после «само закрылось» нельзя было даже
понять, штатный это был выход или падение. Здесь:

* имя файла — дата и время старта: `edhud-2026-12-07_23-58-12.log`;
* в файл сразу пишется строка старта (версия, система, каталог журналов);
* в полночь файл закрывается и открывается следующий — с записью о ротации,
  чтобы сессия «с 23:00 до 02:00» осталась двумя читаемыми файлами;
* при штатном выходе пишется итог (сколько прожили, что накопили) и файл
  закрывается — по последней строке видно, что программа не упала.

Каталог по умолчанию — тот же, что и раньше (`app_dir()`), но его можно
сменить в настройках (`log_dir`).
"""

from __future__ import annotations

import sys
import threading
import time
import traceback
from datetime import date, datetime
from pathlib import Path

DEFAULT_PREFIX = "edhud"
# Сколько файлов логов держим. Один длинный вечер — 1-2 файла, так что 40
# покрывает месяц ежедневной игры; больше просто жалко диска.
KEEP_FILES = 40


def _stamp(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%d_%H-%M-%S")


def session_name(moment: datetime, prefix: str = DEFAULT_PREFIX) -> str:
    """Имя файла лога по дате и времени старта."""
    return f"{prefix}-{_stamp(moment)}.log"


class SessionLog:
    """Потокобезопасный лог одной сессии с ротацией по календарной дате."""

    def __init__(
        self,
        directory: Path,
        *,
        prefix: str = DEFAULT_PREFIX,
        keep: int = KEEP_FILES,
        clock=time.localtime,
        now=datetime.now,
    ) -> None:
        self.directory = Path(directory)
        self.prefix = prefix
        self.keep = keep
        self._clock = clock
        self._now = now
        self._lock = threading.Lock()
        self._handle = None
        self._path: Path | None = None
        self._day: date | None = None
        self._started = now()

    # ------------------------------------------------------------------ файлы
    @property
    def path(self) -> Path | None:
        """Текущий файл лога (None, пока не открыт)."""
        return self._path

    def _open(self, moment: datetime) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.directory / session_name(moment, self.prefix)
        # Сессия, начатая в ту же секунду (перезапуск после обновления),
        # не должна затирать предыдущий файл.
        index = 1
        while path.exists():
            path = self.directory / (
                f"{self.prefix}-{_stamp(moment)}-{index}.log"
            )
            index += 1
        self._handle = path.open("a", encoding="utf-8", newline="\n")
        self._path = path
        self._day = moment.date()

    def prune(self) -> int:
        """Оставить только `keep` свежих файлов своих сессий. Возвращает число удалённых."""
        try:
            files = sorted(
                (
                    item
                    for item in self.directory.iterdir()
                    if item.is_file()
                    and item.name.startswith(self.prefix + "-")
                    and item.suffix == ".log"
                ),
                key=lambda item: item.name,
            )
        except OSError:
            return 0
        extra = len(files) - max(1, self.keep)
        removed = 0
        for item in files[: max(0, extra)]:
            try:
                item.unlink()
                removed += 1
            except OSError:
                continue
        return removed

    # ------------------------------------------------------------------- запись
    def _write(self, text: str, moment: datetime) -> None:
        if self._handle is None:
            return
        stamp = moment.strftime("%Y-%m-%d %H:%M:%S")
        try:
            self._handle.write(f"{stamp} {text}\n")
            self._handle.flush()
        except (OSError, ValueError):
            pass

    def _rollover(self, moment: datetime) -> None:
        """Полночь: закрыть текущий файл и открыть новый с пометкой."""
        previous = self._path.name if self._path else "—"
        try:
            if self._handle is not None:
                self._write(
                    f"смена даты: {moment:%Y-%m-%d}, ротация логов "
                    f"({previous} -> новый файл), сессия продолжается",
                    moment,
                )
                self._handle.flush()
                self._handle.close()
        except (OSError, ValueError):
            pass
        self._handle = None
        self._path = None
        try:
            self._open(moment)
        except OSError:
            return
        self._write(
            f"ротация логов: продолжили сессию, начатую "
            f"{self._started:%Y-%m-%d %H:%M:%S} (прошлый файл {previous})",
            moment,
        )
        self.prune()

    def _ensure_day(self, moment: datetime) -> None:
        """Перед каждой записью: не сменились ли сутки."""
        if self._handle is None:
            return
        if self._day is not None and moment.date() != self._day:
            self._rollover(moment)

    # --------------------------------------------------------------- публичное
    def start(self, message: str) -> None:
        """Открыть лог сессии и записать первую строку."""
        moment = self._now()
        with self._lock:
            if self._handle is None:
                try:
                    self._open(moment)
                except OSError:
                    return
            self._write(message, moment)
            self.prune()
        set_current(self)

    def info(self, message: str) -> None:
        moment = self._now()
        with self._lock:
            self._ensure_day(moment)
            self._write(message, moment)

    def error(self, message: str, exc: BaseException | None = None) -> None:
        text = message
        if exc is not None:
            detail = "".join(
                traceback.format_exception(type(exc), exc, exc.__traceback__)
            ).rstrip()
            text = f"{message}\n{detail}"
        self.info(text)

    def close(self, message: str | None = None) -> None:
        """Записать итог и закрыть файл: последняя строка = штатный выход."""
        moment = self._now()
        with self._lock:
            self._ensure_day(moment)
            if message:
                self._write(message, moment)
            try:
                if self._handle is not None:
                    self._handle.flush()
                    self._handle.close()
            except (OSError, ValueError):
                pass
            self._handle = None
            self._path = None
        if _current is self:
            set_current(None)

    def __enter__(self) -> "SessionLog":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()


def default_dir():
    from . import config as config_mod

    return config_mod.app_dir()


def resolve_dir(configured: str | None) -> Path:
    """Каталог логов из настроек; пусто — как раньше, рядом с данными."""
    text = (configured or "").strip()
    if not text:
        return default_dir()
    try:
        return Path(text).expanduser()
    except (OSError, ValueError):
        return default_dir()


def uptime_text(seconds: float) -> str:
    """«2 ч 14 мин» — для строки о выходе."""
    total = max(0, int(seconds))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours} ч {minutes} мин"
    if minutes:
        return f"{minutes} мин {secs} с"
    return f"{secs} с"


def app_version() -> str:
    try:
        from . import __version__

        return __version__
    except Exception:  # noqa: BLE001 — лог не должен падать из-за версии
        return "?"


def platform_text() -> str:
    return f"{sys.platform}, Python {sys.version.split()[0]}"


# Текущий лог процесса: через него пишут модули, у которых нет ссылки на App
# (расширения, наблюдатель журналов). None — до старта сессии или в тестах.
_current: SessionLog | None = None


def set_current(log: SessionLog | None) -> None:
    global _current
    _current = log


def current() -> SessionLog | None:
    return _current


def log(message: str) -> bool:
    """Записать строку в лог текущей сессии. False — лога ещё нет."""
    active = _current
    if active is None:
        return False
    active.info(message)
    return True


def log_error(message: str, exc: BaseException | None = None) -> bool:
    active = _current
    if active is None:
        return False
    active.error(message, exc)
    return True
