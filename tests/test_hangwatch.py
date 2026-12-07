"""Сторож зависаний пишет стеки только при настоящем зависании.

Регресс от 07.12.2026: `faulthandler.dump_traceback_later(20, repeat=True)`
дампнул 53 раза за 17 минут работы и на 54-м уронил процесс внутри
`_Py_DumpTracebackThreads` (`0xc0000005`, чтение по нулевому указателю) —
EDHUD «сам закрылся». Здесь проверяется, что новый сторож:

* молчит, пока `beat()` тикает (живой главный цикл);
* пишет один дамп на зависание, а не каждый опрос;
* не мешает старту, даже если старт долгий (кэши на 30 с).
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("EDHUD_LANG", "ru")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from edhud import hangwatch  # noqa: E402


class FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class HangWatchdogTests(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = FakeClock()
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "hang_trace.log"
        hangwatch.beat(self.clock())
        self.watchdog = hangwatch.HangWatchdog(
            self.path,
            stall=20.0,
            poll=5.0,
            repeat=60.0,
            grace=60.0,
            clock=self.clock,
        )

    def tearDown(self) -> None:
        hangwatch.beat()
        self._tmp.cleanup()

    def test_quiet_while_ticks_arrive(self) -> None:
        """10 минут работы с кадрами — ни одной записи (это и был баг)."""
        for _ in range(120):
            self.clock.advance(5.0)
            hangwatch.beat(self.clock())
            self.assertFalse(self.watchdog.check(), "сторож сработал на живом цикле")
        self.assertFalse(self.path.exists())

    def test_slow_start_is_not_a_hang(self) -> None:
        """Долгая загрузка (кэши, база Spansh) не должна выглядеть зависанием."""
        self.clock.advance(55.0)
        self.assertFalse(self.watchdog.check())
        self.assertFalse(self.path.exists())

    def test_dumps_once_per_stall(self) -> None:
        self.clock.advance(120.0)  # прошли grace, цикл молчит
        self.assertTrue(self.watchdog.check())
        text = self.path.read_text(encoding="utf-8")
        self.assertIn("главный цикл молчит", text)
        self.assertIn("most recent call first", text)
        # в дампе есть хотя бы этот тест
        self.assertIn("test_hangwatch", text)

        # следующий опрос через 5 с — писать снова рано
        self.clock.advance(5.0)
        self.assertFalse(self.watchdog.check())
        self.assertEqual(self.path.read_text(encoding="utf-8").count("главный цикл молчит"), 1)

        # через минуту всё ещё висим — второй дамп
        self.clock.advance(60.0)
        self.assertTrue(self.watchdog.check())
        self.assertEqual(self.path.read_text(encoding="utf-8").count("главный цикл молчит"), 2)

    def test_recovery_then_new_stall(self) -> None:
        self.clock.advance(120.0)
        self.assertTrue(self.watchdog.check())
        hangwatch.beat(self.clock())
        self.clock.advance(5.0)
        self.assertFalse(self.watchdog.check(), "после оживления писать нечего")

    def test_install_writes_no_files_by_itself(self) -> None:
        """install() только запускает поток и не создаёт мусор в каталоге."""
        watchdog = hangwatch.install(self.path.with_name("other.log"), grace=600)
        self.assertIsNotNone(watchdog)
        watchdog.stop()
        watchdog.join(timeout=2)
        self.assertFalse(self.path.with_name("other.log").exists())


if __name__ == "__main__":
    unittest.main()
