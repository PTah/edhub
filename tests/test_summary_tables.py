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


class FontSizeTableTests(unittest.TestCase):
    """Смена кегля не должна разваливать таблицы Bodies/Route.

    Раньше высота строки считалась как «кегль + 14» — при крупном шрифте
    междустрочный интервал оказывался больше строки, текст обрезался
    линиями сетки, а колонки с коротким заголовком не вмещали шапку.
    """

    def setUp(self) -> None:
        from unittest import mock

        from edhud import mainwindow as mw
        from edhud.config import Config

        # apply_look перезаписывает модульную палитру — вернём её после теста,
        # иначе цвета «протекают» в соседние тесты
        self._colors_backup = dict(mw.COLORS)
        # окно по таймеру сохраняет раскладку в НАСТОЯЩИЙ config.json игрока:
        # подменяем запись на заглушку, тесты не должны трогать настройки
        self._save_patch = mock.patch.object(Config, "save", lambda self, path=None: path)
        self._save_patch.start()
        self.root = tk.Tk()
        self.root.withdraw()
        self.cfg = Config()
        self.cfg.ui_font_size = 9
        self.window = MainWindow(self.root, cfg=self.cfg)
        self.window._layout_ready = True
        state = _state_with_bodies()
        state.route = self._route()
        state.view_tab = "route"
        self.window.update_state(state)
        self.window.win.geometry("900x420")
        self.window.win.deiconify()
        self.window.win.update_idletasks()
        self.window.win.update()

    def tearDown(self) -> None:
        from edhud import mainwindow as mw

        self.window.destroy()
        self.root.destroy()
        self._save_patch.stop()
        mw.COLORS.clear()
        mw.COLORS.update(self._colors_backup)

    @staticmethod
    def _route():
        from edhud.route import Route, RouteHop

        return Route(
            hops=[
                RouteHop(system=f"Eord Prau CK-G c27-{index}", star_class="M", distance=75.9 + index)
                for index in range(40)
            ]
        )

    def _apply(self, size: int) -> None:
        from edhud import mainwindow as mw

        self.cfg.ui_font_size = size
        self.window.apply_look(self.cfg)
        self.window.update_state(self.window._state)
        self.window.win.update_idletasks()
        self.window.win.update()
        self.assertTrue(mw)

    def _row_height(self) -> int:
        from edhud.mainwindow import _row_height

        return _row_height(self.window._ui_size, self.window._ui_family)

    def test_row_height_fits_font(self) -> None:
        """Строка выше междустрочного интервала шрифта — иначе текст обрезан."""
        from edhud.mainwindow import _text_line_height

        for size in (9, 12, 16, 20):
            self._apply(size)
            line = _text_line_height(self.window._ui_family, self.window._ui_size)
            self.assertGreater(
                self._row_height(),
                line,
                f"при кегле {size} строка {self._row_height()} px не вмещает текст {line} px",
            )

    def test_headers_fit_in_columns(self) -> None:
        """Шапка не шире своей колонки — иначе текст наезжает на соседей."""
        from tkinter import font as tkfont

        from edhud.mainwindow import BODY_COLUMNS, ROUTE_COLUMNS

        for size in (9, 12, 16):
            self._apply(size)
            for labels_attr, columns in (
                ("_header_labels", BODY_COLUMNS),
                ("_route_header_labels", ROUTE_COLUMNS),
            ):
                for label, (_key, title, _w, _a) in zip(getattr(self.window, labels_attr), columns):
                    font = tkfont.Font(font=label.cget("font"))
                    need = font.measure(label.cget("text"))
                    have = label.master.winfo_width()
                    self.assertGreater(
                        have,
                        need,
                        f"кегль {size}: шапка {title!r} просит {need} px, а колонка {have} px",
                    )

    def test_route_rows_scale_with_font(self) -> None:
        """Строки Route перерисовываются под новый кегль, а не остаются мелкими."""
        self._apply(9)
        before = self._row_height()
        self._apply(16)
        after = self._row_height()
        self.assertGreater(after, before)
        for row, data in self.window._route_rows.items():
            height = data["labels"][0].master.winfo_height()
            if height > 1:  # демонстрационные окна могут быть ещё не разложены
                self.assertEqual(height, after, f"строка {row} осталась высотой {height} px")
        self.assertEqual(self.window._route_inner.winfo_height(), self.window._route_hops_total * after)

    def test_column_widths_grow_with_font(self) -> None:
        """Колонки расширяются вместе с кеглем — иначе текст не влезает по ширине."""
        self._apply(9)
        small = dict(self.window._body_widths)
        self._apply(16)
        large = dict(self.window._body_widths)
        self.assertGreater(large["name"], small["name"])
        self.assertGreater(large["type"], small["type"])

    def test_saved_widths_rescale_for_new_font(self) -> None:
        """Ширины, сохранённые при 9 pt, пересчитываются под крупный кегль."""
        from edhud.config import Config
        from edhud.mainwindow import MainWindow

        cfg = Config()
        cfg.bodies_columns = {"name": 200, "type": 140}
        cfg.layout_font_family = cfg.ui_font_family
        cfg.layout_font_size = 9
        cfg.ui_font_size = 18
        window = MainWindow(self.root, cfg=cfg)
        try:
            self.assertGreater(window._body_widths["name"], 200)
            self.assertGreater(window._body_widths["type"], 140)
        finally:
            window.destroy()
    def test_repeated_apply_look_keeps_widths(self) -> None:
        """Повторный apply_look не раздувает колонки до бесконечности."""
        self._apply(14)
        before = dict(self.window._body_widths)
        self.window.apply_look(self.cfg)
        self.window.apply_look(self.cfg)
        self.assertEqual(dict(self.window._body_widths), before)


if __name__ == "__main__":
    unittest.main()
