# Edited by nc.ai 1.2.11 on Papasha 2026-11-14 19:52:08
"""Чтение журналов Elite Dangerous: Journal*.log, Status.json, NavRoute.json, Cargo.json.

Подход тот же, что в EDMarketConnector/monitor.py: находим самый свежий файл
Journal*.log, читаем его целиком при старте (чтобы восстановить состояние), а
дальше читаем только новые строки. Status.json / NavRoute.json / Cargo.json
опрашиваются по mtime — они перезаписываются игрой целиком.
"""
from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from typing import Callable

from .model import GameState
from .route import Route

LOG_RE = re.compile(r"^Journal(Alpha|Beta)?\.[0-9]{2,4}(-)?[0-9]{2}(-)?[0-9]{2}(T)?[0-9]{2}[0-9]{2}[0-9]{2}")


def journal_files(folder: Path) -> list[Path]:
    try:
        files = [p for p in folder.iterdir() if LOG_RE.match(p.name) and p.suffix == ".log"]
    except OSError:
        return []
    return sorted(files, key=lambda p: (p.stat().st_mtime, p.name))


def newest_journal(folder: Path) -> Path | None:
    files = journal_files(folder)
    return files[-1] if files else None


class JournalWatcher(threading.Thread):
    """Фоновый поток: журнал + Status/NavRoute/Cargo.json -> GameState."""

    def __init__(
        self,
        folder: Path,
        state: GameState,
        poll_journal: float = 0.25,
        poll_status: float = 0.5,
        on_event: Callable[[dict], None] | None = None,
        on_status: Callable[[], None] | None = None,
        on_catchup_done: Callable[[], None] | None = None,
        replay: bool = True,
        error_log: Path | None = None,
    ) -> None:
        super().__init__(name="edhud-journal", daemon=True)
        self.folder = Path(folder)
        self.state = state
        self.poll_journal = poll_journal
        self.poll_status = poll_status
        self.on_event = on_event
        self.on_status = on_status
        self.on_catchup_done = on_catchup_done
        self.replay = replay
        self._stop = threading.Event()
        self._file: Path | None = None
        self._offset = 0
        self._status_mtime = 0.0
        self._navroute_mtime = 0.0
        self._cargo_mtime = 0.0
        self._navroute_deferred = False
        self._partial = ""
        self._catchup_pending = bool(replay)
        self.error_log = error_log
        self.errors: list[str] = []

    # ------------------------------------------------------------------ API
    @property
    def catchup_pending(self) -> bool:
        """True, пока идёт первичный replay журнала — на диск писать рано."""
        return bool(self._catchup_pending)

    @property
    def status_mtime(self) -> float:
        """mtime Status.json: игра пишет его каждую секунду, пока запущена."""
        return float(getattr(self, "_status_mtime", 0.0))

    @property
    def current_file(self) -> str | None:
        """Имя текущего файла журнала — ключ сессии для статистики."""
        return self._file.name if self._file else None

    def stop(self) -> None:
        self._stop.set()

    def run(self) -> None:
        while not self._stop.is_set():
            try:
                self.poll()
            except Exception as exc:  # поток не должен падать
                self.errors.append(f"{type(exc).__name__}: {exc}")
            self._stop.wait(self.poll_journal)

    def poll(self) -> None:
        self.read_journal()
        self.read_status()
        self.read_navroute()
        self.read_cargo()

    # -------------------------------------------------------------- журнал
    def read_journal(self) -> None:
        latest = newest_journal(self.folder)
        if latest is None:
            self._finish_catchup()  # нечего replay — сразу live
            return
        if self._file != latest:
            self._file = latest
            self._offset = 0 if self.replay else latest.stat().st_size
            self._partial = ""
            if self.replay:
                self._catchup_pending = True
        try:
            size = latest.stat().st_size
        except OSError:
            return
        if size < self._offset:  # файл обрезали/пересоздали
            self._offset = 0
            self._partial = ""
            self._catchup_pending = True
        if size == self._offset:
            self._finish_catchup()
            return
        try:
            with latest.open("r", encoding="utf-8", errors="replace") as handle:
                handle.seek(self._offset)
                chunk = handle.read()
                self._offset = handle.tell()
        except OSError:
            return
        data = self._partial + chunk
        lines = data.split("\n")
        self._partial = lines.pop() if lines else ""
        for line in lines:
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError as exc:
                self._record_error({"event": "?"}, exc)
                continue
            # Построчные try/except: одно плохое событие не должно съедать
            # остаток файла (offset уже сдвинут на весь прочитанный кусок).
            try:
                self.state.apply(event)
            except Exception as exc:  # noqa: BLE001 — журнал важнее одной ошибки
                self._record_error(event, exc)
                continue
            if self.on_event:
                try:
                    self.on_event(event)
                except Exception as exc:  # noqa: BLE001 — колбэк не должен ломать чтение
                    self._record_error(event, exc)
        if self._offset >= size and not self._partial:
            self._finish_catchup()

    def _record_error(self, event: dict, exc: BaseException) -> None:
        name = event.get("event") if isinstance(event, dict) else "?"
        text = f"{name}: {type(exc).__name__}: {exc}"
        self.errors.append(text)
        del self.errors[:-50]
        if self.error_log is None:
            return
        # error_log теперь указывает на лог текущей сессии: одна дата и один
        # файл на всё, что случилось за запуск, а не отдельный error.log.
        try:
            self.error_log.parent.mkdir(parents=True, exist_ok=True)
            with self.error_log.open("a", encoding="utf-8") as handle:
                handle.write(time.strftime("%Y-%m-%d %H:%M:%S ") + text + "\n")
        except OSError:
            pass

    def _finish_catchup(self) -> None:
        if not self._catchup_pending:
            return
        self._catchup_pending = False
        if self.on_catchup_done:
            try:
                self.on_catchup_done()
            except Exception:
                pass

    # -------------------------------------------------------------- status
    def read_status(self) -> None:
        path = self.folder / "Status.json"
        try:
            stat = path.stat()
        except OSError:
            return
        mtime = stat.st_mtime
        if mtime == self._status_mtime:
            return
        data = self._read_json_atomic(path)
        if data is None:
            # mtime НЕ запоминаем: файл могли прочитать в момент перезаписи
            # игрой. Иначе битая версия осталась бы «последней» до следующего
            # изменения файла и координаты замерли бы.
            return
        # Файл мог измениться, пока мы его читали, — тогда прочитанное
        # принадлежит уже другому кадру Status.json. Повторим на следующем тике.
        try:
            if path.stat().st_mtime != mtime:
                return
        except OSError:
            return
        self._status_mtime = mtime
        self.state.apply_status(data)
        if self.on_status:
            self.on_status()

    @staticmethod
    def _read_json_atomic(path: Path) -> dict | None:
        """Прочитать JSON, который игру пишет целиком и очень часто.

        `read_text` может поймать файл посреди записи: тогда приходит обрезанный
        JSON. Второй попытки достаточно — игра переписывает `Status.json`
        каждую секунду, и следующий тик всё равно его прочитает.
        """
        for _attempt in range(2):
            try:
                raw = path.read_bytes()
            except OSError:
                return None
            if not raw:
                return None
            try:
                data = json.loads(raw.decode("utf-8-sig"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue
            return data if isinstance(data, dict) else None
        return None

    # ------------------------------------------------------------- navroute
    def read_navroute(self) -> None:
        path = self.folder / "NavRoute.json"
        try:
            mtime = path.stat().st_mtime
        except OSError:
            return
        stale = bool(self.state.navroute_stale)
        if mtime == self._navroute_mtime and not stale and not self._navroute_deferred:
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            # mtime не трогаем: при частичной записи игры повторим на следующем poll
            return
        # Во время гиперпрыжка игра часто чистит/урезает NavRoute.json —
        # не трогаем hop'ы, пока корабль не проявится в новой системе.
        # mtime запоминаем ТОЛЬКО после применения: иначе файл, прочитанный
        # в прыжке при старте программы, больше не перечитается (игра его не
        # переписывает) и маршрут останется пустым до повторной прокладки.
        if self.state.jumping_away:
            self._navroute_deferred = True
            return
        self._navroute_deferred = False
        self._navroute_mtime = mtime
        self.state.navroute_stale = False
        route = Route.from_navroute(data)
        if self.state.route.locked and not self.state.route.yields_to_game(route, mtime):
            # Обход шара залочен автоматически: новый маршрут, проложенный в игре
            # после него (цель вне обхода), заменяет обход; остальные залоченные
            # маршруты игра не трогает.
            return
        if route.hops:
            self.state.route = route
            self.state.sync_route_discoverers()
        elif self.state.route.source == "game" and not self.state.route.locked:
            self.state.route = Route()

    # ---------------------------------------------------------------- cargo
    def read_cargo(self) -> None:
        """`Cargo.json` — полный снимок трюма; событие `Cargo` иногда опаздывает."""
        path = self.folder / "Cargo.json"
        try:
            stat = path.stat()
        except OSError:
            return
        mtime = stat.st_mtime
        if mtime == self._cargo_mtime:
            return
        data = self._read_json_atomic(path)
        if data is None:
            return
        try:
            if path.stat().st_mtime != mtime:
                return
        except OSError:
            return
        self._cargo_mtime = mtime
        event = dict(data)
        event.setdefault("event", "Cargo")
        try:
            self.state.apply(event)
        except Exception as exc:  # noqa: BLE001 — как у строк журнала
            self._record_error(event, exc)


def load_snapshot(folder: Path) -> GameState:
    """Одноразовое чтение журнала/статуса (для --dump и тестов)."""
    state = GameState()
    watcher = JournalWatcher(folder, state)
    watcher.read_journal()
    watcher.read_status()
    watcher.read_navroute()
    watcher.read_cargo()
    return state
