"""Логи: имя по дате старта, строчка о старте и выходе, ротация в полночь.

Регресс-повод: до этого всё писалось в один `edhud.log` без даты. После
«программа сама закрылась» нельзя было понять, был ли это штатный выход, а
сессия «с 23:00 до 02:00» лежала в одном файле, где не найти границу суток.
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

os.environ.setdefault("EDHUD_LANG", "ru")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from edhud import applog  # noqa: E402


class FakeNow:
    """Часы, которые можно двигать вперёд — в том числе через полночь."""

    def __init__(self, moment: datetime) -> None:
        self.moment = moment

    def __call__(self) -> datetime:
        return self.moment

    def advance(self, **kwargs) -> None:
        self.moment += timedelta(**kwargs)


class SessionLogTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.now = FakeNow(datetime(2026, 12, 7, 23, 58, 12))
        self.log = applog.SessionLog(self.dir, now=self.now)

    def tearDown(self) -> None:
        self.log.close()
        applog.set_current(None)
        self._tmp.cleanup()

    def test_file_name_is_start_datetime(self) -> None:
        self.log.start("старт")
        self.assertEqual(self.log.path.name, "edhud-2026-12-07_23-58-12.log")
        text = self.log.path.read_text(encoding="utf-8")
        self.assertIn("2026-12-07 23:58:12 старт", text)

    def test_second_start_same_second_does_not_overwrite(self) -> None:
        """После обновления перезапуск может случиться в ту же секунду."""
        self.log.start("первый")
        first = self.log.path
        other = applog.SessionLog(self.dir, now=self.now)
        other.start("второй")
        other.close()
        self.assertNotEqual(first, other.path)
        self.assertIn("первый", first.read_text(encoding="utf-8"))
        second = [f for f in self.dir.glob("edhud-*.log") if f != first][0]
        self.assertIn("второй", second.read_text(encoding="utf-8"))

    def test_midnight_rollover_writes_new_file(self) -> None:
        self.log.start("старт")
        first = self.log.path
        self.log.info("играем")

        self.now.advance(hours=2, minutes=1)  # 01:59 следующего дня
        self.log.info("всё ещё играем")

        files = sorted(self.dir.glob("edhud-*.log"))
        self.assertEqual(len(files), 2, "в полночь должен появиться второй файл")
        second = [f for f in files if f != first][0]
        old_text = first.read_text(encoding="utf-8")
        new_text = second.read_text(encoding="utf-8")

        self.assertIn("смена даты: 2026-12-08", old_text)
        self.assertIn("ротация логов", old_text)
        self.assertIn("сессия продолжается", old_text)
        self.assertEqual(second.name, "edhud-2026-12-08_01-59-12.log")
        self.assertIn("ротация логов: продолжили сессию, начатую 2026-12-07 23:58:12", new_text)
        self.assertIn("всё ещё играем", new_text)
        # в старый файл после полуночи ничего не дописывается
        self.assertNotIn("всё ещё играем", old_text)

    def test_close_writes_exit_line_and_closes(self) -> None:
        self.log.start("старт")
        path = self.log.path
        self.log.close("корректный выход: работали 2 ч 5 мин")
        text = path.read_text(encoding="utf-8")
        self.assertIn("корректный выход", text)
        self.assertIsNone(self.log.path, "файл должен быть закрыт")
        # после закрытия писать некуда — но и падать нельзя
        self.log.info("после выхода")

    def test_rotation_keeps_only_recent_files(self) -> None:
        for hour in range(6):
            moment = datetime(2026, 11, 1 + hour, 12, 0, 0)
            stale = self.dir / f"edhud-2026-11-0{hour + 1}_12-00-00.log"
            stale.write_text("старый\n", encoding="utf-8")
        self.log = applog.SessionLog(self.dir, keep=3, now=self.now)
        self.log.start("старт")
        remaining = sorted(self.dir.glob("edhud-*.log"))
        self.assertEqual(len(remaining), 3, f"осталось {[f.name for f in remaining]}")


class UptimeTests(unittest.TestCase):
    def test_formats(self) -> None:
        self.assertEqual(applog.uptime_text(45), "45 с")
        self.assertEqual(applog.uptime_text(125), "2 мин 5 с")
        self.assertEqual(applog.uptime_text(3 * 3600 + 14 * 60), "3 ч 14 мин")
        self.assertEqual(applog.uptime_text(-5), "0 с")


class ResolveDirTests(unittest.TestCase):
    def test_empty_means_default(self) -> None:
        from edhud import config as config_mod

        self.assertEqual(applog.resolve_dir(""), config_mod.app_dir())
        self.assertEqual(applog.resolve_dir(None), config_mod.app_dir())

    def test_custom_path_is_used(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(applog.resolve_dir(tmp), Path(tmp))


class CurrentLogTests(unittest.TestCase):
    def test_log_without_session_is_noop(self) -> None:
        applog.set_current(None)
        self.assertFalse(applog.log("некуда"))
        self.assertFalse(applog.log_error("некуда", RuntimeError("x")))

    def test_start_registers_current(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log = applog.SessionLog(Path(tmp))
            self.addCleanup(log.close)
            log.start("старт")
            self.assertIs(applog.current(), log)
            self.assertTrue(applog.log("строка из расширения"))
            log.close()
            self.assertIsNone(applog.current())
            self.assertIn(
                "строка из расширения",
                next(Path(tmp).glob("edhud-*.log")).read_text(encoding="utf-8"),
            )


if __name__ == "__main__":
    unittest.main()
