"""Сторож зависаний: стеки Python пишутся только когда кадр реально встал.

Раньше в `run.py` стоял `faulthandler.dump_traceback_later(20, repeat=True)`.
`repeat` означает не «повторить, если всё ещё висит», а «дампить каждые 20 с
всегда»: за 17 минут работы 7 декабря в `hang_trace.log` легло 53 дампа по
12 потоков, хотя главный цикл был жив (48 дампов показывают обычный
`tkinter.mainloop`). На 54-м CPython упал внутри `_Py_DumpTracebackThreads` —
`mov rax, qword ptr [rsi + 0x70]` при `rsi = 0` — и утащил процесс:
`EDHUD.exe` «сам закрылся» (0xc0000005 в python312.dll).

Здесь метку времени ставит сам главный цикл (`App.tick` -> `beat()`), а
сторож сравнивает её с текущим временем. Дамп собирается на чистом Python
через `sys._current_frames()`, поэтому обход чужих потоков в C, на котором
падал `faulthandler`, не используется вовсе.
"""

from __future__ import annotations

import sys
import threading
import time
import traceback
from pathlib import Path

STALL_SEC = 20.0  # столько молчания главного цикла — уже зависание
POLL_SEC = 5.0  # как часто сторож просыпается
REPEAT_SEC = 60.0  # не чаще одного дампа на одно зависание
GRACE_SEC = 60.0  # старт (кэши, база Spansh) намеренно долгий — не считаем его


_clock = time.monotonic
_last_beat = _clock()


def beat(now: float | None = None) -> None:
    """Отметить, что главный цикл жив. Зовётся из `App.tick`."""
    global _last_beat
    _last_beat = _clock() if now is None else now


def idle(now: float | None = None) -> float:
    """Сколько секунд главный цикл не подавал признаков жизни."""
    return (_clock() if now is None else now) - _last_beat


class HangWatchdog(threading.Thread):
    """Поток, который пишет стеки всех потоков при настоящем зависании."""

    def __init__(
        self,
        path: Path,
        stall: float = STALL_SEC,
        poll: float = POLL_SEC,
        repeat: float = REPEAT_SEC,
        grace: float = GRACE_SEC,
        clock=_clock,
    ) -> None:
        super().__init__(name="edhud-hang-watchdog", daemon=True)
        self.path = Path(path)
        self.stall = stall
        self.poll = poll
        self.repeat = repeat
        self.grace = grace
        self._clock = clock
        self._start = clock()
        self._last_dump: float | None = None
        self._halt = threading.Event()
        self._file_lock = threading.Lock()

    # ------------------------------------------------------------------ логика
    def check(self, now: float | None = None) -> bool:
        """Один проход. True — если стеки записаны."""
        now = self._clock() if now is None else now
        if now - self._start < self.grace:
            return False
        stalled = now - _last_beat
        if stalled < self.stall:
            return False
        if self._last_dump is not None and now - self._last_dump < self.repeat:
            return False
        self._last_dump = now
        return self._dump(stalled)

    def _dump(self, stalled: float) -> bool:
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        head = f"\n=== зависание {stamp}: главный цикл молчит {stalled:.0f} с ===\n"
        parts = [head]
        for tid, frame in sys._current_frames().items():
            parts.append(f"Thread {tid:#010x} (most recent call first):\n")
            parts.extend(traceback.format_stack(frame))
            parts.append("\n")
        try:
            with self._file_lock:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as handle:
                    handle.write("".join(parts))
        except (OSError, ValueError):
            return False
        return True

    # -------------------------------------------------------------------- поток
    def run(self) -> None:  # pragma: no cover - проверяется через check()
        while not self._halt.wait(self.poll):
            self.check()

    def stop(self) -> None:
        self._halt.set()


def install(path: Path, **kwargs) -> HangWatchdog | None:
    """Запустить сторож. Молча вернуть None, если поток поднять не удалось."""
    beat()
    try:
        watchdog = HangWatchdog(path, **kwargs)
        watchdog.start()
        return watchdog
    except (OSError, RuntimeError, ValueError):
        return None
