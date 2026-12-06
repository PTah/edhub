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
        from edhud.app import App
        from edhud.config import Config

        self._tmp = tempfile.TemporaryDirectory()
        cfg = Config()
        cfg.allow_network = False
        cfg.remote_enabled = False
        cfg.eddn_enabled = False
        cfg.nebulae_enabled = False
        self.app = App(cfg, ui="overlay", journal_dir=Path(self._tmp.name))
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
        self._tmp.cleanup()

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


if __name__ == "__main__":
    unittest.main()
