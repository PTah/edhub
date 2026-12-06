"""Таблицы Bodies/Route и автопереключение вкладок: реальная проверка.

Проверяем три вещи:
1. данные тел попадают в таблицу Bodies;
2. при прыжке вкладка переключается на Route, при прибытии — на Bodies;
3. ошибка отрисовки HUD не мешает окну обновиться (и наоборот).
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("EDHUD_LANG", "ru")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from edhud import testing  # noqa: E402

testing.hide_test_windows()

import tkinter as tk  # noqa: E402

from edhud.mainwindow import MainWindow  # noqa: E402
from edhud.model import Body, GameState  # noqa: E402


def _state_with_bodies() -> GameState:
    state = GameState()
    state.system.name = "Eord Prau LD-L b14-30"
    state.system.address = 66715203224697
    state.system.body_count = 3
    for body_id, name, bio in ((1, "Star", 0), (2, "Planet A 1", 5), (3, "Planet A 2", 0)):
        state.system.bodies[body_id] = Body(
            body_id=body_id,
            name=name,
            planet_class=None if body_id == 1 else "Rocky body",
            is_star=body_id == 1,
            bio_signals=bio,
            signals_known=True,
            landable=body_id != 1,
            distance_ls=100.0 * body_id,
        )
    return state


class BodiesTableTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = tk.Tk()
        self.root.withdraw()
        self.window = MainWindow(self.root)

    def tearDown(self) -> None:
        self.window.destroy()
        self.root.destroy()

    def test_bodies_rows_are_filled(self) -> None:
        """Таблица Bodies — это строки `_body_rows` на canvas, а не Treeview."""
        state = _state_with_bodies()
        self.window.update_state(state)
        self.assertGreaterEqual(len(self.window._body_rows), 2, "таблица Bodies пуста")
        self.assertIn(2, self.window._body_rows)
        self.assertIn(3, self.window._body_rows)

    def test_body_rows_update_after_new_scan(self) -> None:
        """Данные в таблице обновляются, когда приходит новый скан."""
        state = _state_with_bodies()
        self.window.update_state(state)
        before = set(self.window._body_rows)
        # добавили тело — таблица обязана это показать
        state.system.bodies[4] = Body(
            body_id=4, name="Planet A 3", planet_class="Icy body", landable=True, distance_ls=400.0
        )
        self.window.update_state(state)
        after = set(self.window._body_rows)
        self.assertTrue(after - before, "новое тело не появилось в таблице")

    def test_failed_paint_does_not_freeze_table(self) -> None:
        """Ошибка отрисовки не должна «запоминать» состояние как нарисованное."""
        from unittest import mock

        state = _state_with_bodies()
        self.window.update_state(state)
        before = set(self.window._body_rows)
        # новое тело + сбой отрисовки на этом кадре
        state.system.bodies[5] = Body(
            body_id=5, name="Planet A 4", planet_class="Rocky body", landable=True, distance_ls=500.0
        )
        with mock.patch.object(self.window, "_update_bodies", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                self.window.update_state(state)
        # следующий кадр без сбоя обязан дорисовать тело
        self.window.update_state(state)
        self.assertTrue(
            set(self.window._body_rows) - before,
            "после сбоя таблица замерла — ключ снимка зафиксировался зря",
        )


class TabAutoSwitchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = tk.Tk()
        self.root.withdraw()
        self.window = MainWindow(self.root)
        self.state = _state_with_bodies()

    def tearDown(self) -> None:
        self.window.destroy()
        self.root.destroy()

    def test_jump_switches_to_route(self) -> None:
        """При прыжке (смена системы + view_tab=route) открывается Route."""
        self.window.update_state(self.state)
        self.state.view_tab = "route"
        # смена адреса = прыжок/прибытие в другую систему
        self.state.system.address = 111
        self.window.update_state(self.state)
        self.assertEqual(self.window.nb.select(), str(self.window.tab_route))

    def test_arrival_switches_to_bodies(self) -> None:
        """После прибытия (view_tab=bodies) открывается Bodies."""
        self.state.view_tab = "route"
        self.window.update_state(self.state)
        self.state.view_tab = "bodies"
        self.state.system.address = 999
        self.state.system.name = "New System"
        self.window.update_state(self.state)
        self.assertEqual(self.window.nb.select(), str(self.window.tab_bodies))


class IndependentPaintingTests(unittest.TestCase):
    """Ошибка HUD не должна лишать окно обновления — и наоборот."""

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
        # никаких записей в настоящие настройки/статистику пользователя
        self._patches = [
            mock.patch.object(Config, "save", lambda self, path=None: path or Path(self._tmpdir) / "config.json"),
            mock.patch.object(store_mod.SystemStore, "save", lambda self, system: None),
            mock.patch.object(stats_mod.StatsStore, "note", lambda self, *a, **k: None),
            mock.patch("edhud.config.app_dir", lambda: Path(self._tmpdir)),
        ]
        for patch in self._patches:
            patch.start()
        self.app = App(cfg, ui="overlay", journal_dir=self._tmpdir)

    def tearDown(self) -> None:
        try:
            self.app.shutdown()
        except Exception:
            pass
        for patch in reversed(self._patches):
            patch.stop()
        self._tmp.cleanup()

    def test_overlay_failure_does_not_stop_window(self) -> None:
        from unittest import mock

        from edhud import hudmodel

        painted: list = []

        class FakeWindow:
            def update_state(self, state) -> None:
                painted.append("window")

        class FakeOverlay:
            def __getattr__(self, _name):
                return lambda *a, **k: None

        self.app.mainwindow = FakeWindow()
        self.app.overlay = FakeOverlay()
        with mock.patch.object(hudmodel, "build_view", side_effect=RuntimeError("HUD сломан")):
            self.app._paint_overlay()
            self.app._paint_window()
        self.assertEqual(painted, ["window"], "падение HUD заблокировало окно")

    def test_window_failure_does_not_stop_overlay(self) -> None:
        painted: list = []

        class FakeWindow:
            def update_state(self, state) -> None:
                raise RuntimeError("окно сломано")

        class FakeOverlay:
            def set_view(self, view) -> None:
                painted.append("overlay")

            def __getattr__(self, _name):
                return lambda *a, **k: None

        self.app.overlay = FakeOverlay()
        self.app.mainwindow = FakeWindow()
        self.app._paint_overlay()
        self.app._paint_window()
        self.assertEqual(painted, ["overlay"], "падение окна заблокировало HUD")


if __name__ == "__main__":
    unittest.main()
