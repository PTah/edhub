"""Кадр приложения (`App.tick`) обязан доводить состояние до оверлея.

Регресс: в `tick` остались `state` и `cfg` вместо `self.state`/`self.cfg`.
Исключение ловилось и писалось в `error.log` раз в 30 секунд, поэтому верхний
оверлей молча переставал обновляться — при этом программа выглядела живой.
"""
from __future__ import annotations

import os
import sys
import tempfile
import traceback
import unittest
from pathlib import Path

os.environ.setdefault("EDHUD_LANG", "ru")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from edhud import testing  # noqa: E402

testing.hide_test_windows()


def _fake_overlay(record) -> object:
    """Оверлей-заглушка: запоминает виды, не создавая окна."""

    class FakeOverlay:
        def set_view(self, view) -> None:
            record.append(view)

        def __getattr__(self, _name):
            return lambda *args, **kwargs: None

    return FakeOverlay()


class TickTests(unittest.TestCase):
    def setUp(self) -> None:
        from unittest import mock

        from edhud import stats as stats_mod
        from edhud import store as store_mod
        from edhud.app import App
        from edhud.config import Config

        self._tmp = tempfile.TemporaryDirectory()
        self._tmpdir = Path(self._tmp.name)
        cfg = Config()
        cfg.allow_network = False
        cfg.remote_enabled = False
        cfg.eddn_enabled = False
        cfg.nebulae_enabled = False
        # ВСЕ файлы состояния — во временный каталог, иначе тест может
        # дотянуться до настоящих настроек и статистики пользователя.
        self._patches = [
            mock.patch.object(Config, "save", lambda self, path=None: path or Path(self._tmpdir) / "config.json"),
            mock.patch.object(store_mod.SystemStore, "save", lambda self, system: None),
            mock.patch.object(stats_mod.StatsStore, "note", lambda self, *a, **k: None),
            mock.patch("edhud.config.app_dir", lambda: Path(self._tmpdir)),
        ]
        for patch in self._patches:
            patch.start()
        self.app = App(cfg, ui="overlay", journal_dir=self._tmpdir)
        self.views: list = []
        self.app.overlay = _fake_overlay(self.views)
        for name in (
            "sync_system",
            "collect_remote",
            "collect_eddn",
            "autosave",
            "_poll_carrier_sounds",
            "_lookup_carrier_pos",
            "_lookup_route_discoverers",
            "_lookup_route_bio",
            "_maybe_warn_exclusive_fullscreen",
        ):
            setattr(self.app, name, lambda *a, **k: None)
        self.app.stats.note = lambda *a, **k: None
        self.errors: list[str] = []
        original = self.app._note_tick_error

        def note() -> None:
            self.errors.append(traceback.format_exc())
            original()

        self.app._note_tick_error = note

    def tearDown(self) -> None:
        try:
            self.app.shutdown()
        except Exception:
            pass
        for patch in reversed(self._patches):
            patch.stop()
        self._tmp.cleanup()

    def test_shutdown_does_not_touch_user_config(self) -> None:
        """Регресс: shutdown() тестового App писал дефолты в реальный config.json."""
        from edhud import config as config_mod

        real = config_mod.config_path()
        before = real.read_bytes() if real.is_file() else None
        self.app.shutdown()
        after = real.read_bytes() if real.is_file() else None
        self.assertEqual(before, after, "config.json изменился во время теста")

    def test_tick_updates_overlay_without_errors(self) -> None:
        for _ in range(5):
            self.app.tick()
        self.assertEqual(self.errors, [], "\n".join(self.errors[:2]))
        self.assertEqual(len(self.views), 5, "оверлей не обновлялся на каждом кадре")

    def test_tick_view_matches_state(self) -> None:
        """Вид строится из текущего состояния, а не из чужого имени."""
        from edhud.hudmodel import HudView

        self.app.state.system.name = "Test System"
        self.app.state.system.address = 42
        self.app.tick()
        self.assertEqual(len(self.views), 1)
        view = self.views[0]
        self.assertIsInstance(view, HudView)
        self.assertIsNotNone(view.route_row)

    def test_shutdown_writes_graceful_exit_line(self) -> None:
        """«Выйти» должно оставлять в логе строку о корректном выходе.

        Без неё упавшее приложение и закрытое кнопкой выглядят одинаково:
        файл обрывается на середине. Тест держит именно последнюю строку.
        """
        from edhud import applog

        log_dir = Path(self._tmpdir) / "logs"
        self.app.log = applog.SessionLog(log_dir)
        self.app.log.start("старт")
        path = self.app.log.path
        self.assertIsNotNone(path)

        self.app.shutdown()

        text = path.read_text(encoding="utf-8")
        self.assertIn("старт", text)
        self.assertIn("корректный выход", text)
        # последняя непустая строка — именно про выход
        last = [line for line in text.splitlines() if line.strip()][-1]
        self.assertIn("корректный выход", last)

    def test_start_writes_log_named_by_start_time(self) -> None:
        """Имя файла лога — дата и время старта, и в нём строка о старте."""
        from edhud import applog

        log_dir = Path(self._tmpdir) / "logs2"
        self.app.log = applog.SessionLog(log_dir)
        self.app.watcher = None
        self.app.load_locked_route = lambda: None
        self.app._warm_nebulae = lambda: None
        self.app.start()

        path = self.app.log.path
        self.assertIsNotNone(path)
        import re

        self.assertRegex(path.name, r"^edhud-\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}\.log$")
        text = path.read_text(encoding="utf-8")
        self.assertIn("старт EDHUD", text)
        self.assertRegex(text, r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} старт")


if __name__ == "__main__":
    unittest.main()
