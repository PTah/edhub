# Created by nc.ai 1.2.15 on Papasha 2026-12-06
"""Надёжность записи и чтения: Status.json, атомарный JSON, строка участка.

`Status.json` игра переписывает каждую секунду, поэтому чтение может поймать
файл посреди записи. Раньше mtime запоминался ДО разбора: битый кадр считался
прочитанным, и координаты замирали до следующего изменения файла.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("EDHUD_LANG", "ru")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from edhud import config, hudmodel  # noqa: E402
from edhud.config import Config  # noqa: E402
from edhud.journal import JournalWatcher  # noqa: E402
from edhud.model import FLAG_IN_SRV, GameState  # noqa: E402
from edhud.sites import SiteStore  # noqa: E402

PLANET_R = 1_000_000.0


class AtomicJsonTests(unittest.TestCase):
    def test_writes_and_reads(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sub" / "data.json"
            payload = {"version": 1, "rows": [{"name": "Тритий"}]}
            self.assertTrue(config.write_json_atomic(path, payload))
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), payload)

    def test_no_temp_file_left(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "data.json"
            self.assertTrue(config.write_json_atomic(path, {"a": 1}))
            leftovers = [item.name for item in Path(tmp).iterdir() if item.name.endswith(".tmp")]
            self.assertEqual(leftovers, [])

    def test_unserializable_payload_keeps_old_file(self) -> None:
        """Неудачная запись не должна уничтожить уже сохранённое."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "data.json"
            self.assertTrue(config.write_json_atomic(path, {"keep": True}))
            self.assertFalse(config.write_json_atomic(path, {"bad": object()}))
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"keep": True})

    def test_nan_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "data.json"
            self.assertFalse(config.write_json_atomic(path, {"x": float("nan")}))


class ConfigAtomicTests(unittest.TestCase):
    def test_config_saves_atomically(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            cfg = Config()
            cfg.language = "en"
            cfg.save(path)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["language"], "en")
            again = Config.load(path)
            self.assertEqual(again.language, "en")


class StatusReadTests(unittest.TestCase):
    def make_folder(self) -> tuple[tempfile.TemporaryDirectory, Path]:
        tmp = tempfile.TemporaryDirectory()
        return tmp, Path(tmp.name)

    def test_reads_status(self) -> None:
        tmp, folder = self.make_folder()
        try:
            status = {
                "event": "Status",
                "Flags": FLAG_IN_SRV,
                "GuiFocus": 0,
                "Latitude": 1.5,
                "Longitude": 2.5,
                "PlanetRadius": PLANET_R,
                "BodyName": "Sol 4",
                "BodyID": 12,
            }
            (folder / "Status.json").write_text(json.dumps(status), encoding="utf-8")
            state = GameState()
            watcher = JournalWatcher(folder, state)
            watcher.read_status()
            self.assertAlmostEqual(state.status.lat or 0.0, 1.5)
        finally:
            tmp.cleanup()

    def test_broken_status_is_retried(self) -> None:
        """Битый кадр не должен «съедаться»: mtime запоминаем только после успеха."""
        tmp, folder = self.make_folder()
        try:
            path = folder / "Status.json"
            path.write_text('{"event": "Status", "Flags": 0, "Gui', encoding="utf-8")
            state = GameState()
            watcher = JournalWatcher(folder, state)
            watcher.read_status()
            self.assertIsNone(state.status.lat)
            self.assertEqual(watcher._status_mtime, 0.0)  # mtime не запомнен

            # игра дописала файл — тот же mtime, но содержимое уже валидное
            path.write_text(
                json.dumps(
                    {
                        "event": "Status",
                        "Flags": FLAG_IN_SRV,
                        "GuiFocus": 0,
                        "Latitude": 7.0,
                        "Longitude": 8.0,
                        "PlanetRadius": PLANET_R,
                        "BodyName": "Sol 4",
                        "BodyID": 12,
                    }
                ),
                encoding="utf-8",
            )
            watcher.read_status()
            self.assertAlmostEqual(state.status.lat or 0.0, 7.0)
        finally:
            tmp.cleanup()

    def test_unchanged_file_is_not_reread(self) -> None:
        tmp, folder = self.make_folder()
        try:
            path = folder / "Status.json"
            path.write_text(
                json.dumps({"event": "Status", "Flags": 0, "Latitude": 3.0}),
                encoding="utf-8",
            )
            state = GameState()
            watcher = JournalWatcher(folder, state)
            calls = {"n": 0}

            def _on_status() -> None:
                calls["n"] += 1

            watcher.on_status = _on_status
            watcher.read_status()
            watcher.read_status()
            self.assertEqual(calls["n"], 1)
        finally:
            tmp.cleanup()

    def test_empty_file_ignored(self) -> None:
        tmp, folder = self.make_folder()
        try:
            (folder / "Status.json").write_text("", encoding="utf-8")
            state = GameState()
            watcher = JournalWatcher(folder, state)
            watcher.read_status()
            self.assertIsNone(state.status.lat)
        finally:
            tmp.cleanup()

    def test_non_dict_json_ignored(self) -> None:
        tmp, folder = self.make_folder()
        try:
            (folder / "Status.json").write_text("[1, 2, 3]", encoding="utf-8")
            state = GameState()
            watcher = JournalWatcher(folder, state)
            watcher.read_status()
            self.assertIsNone(state.status.lat)
        finally:
            tmp.cleanup()


class SiteHudRowTests(unittest.TestCase):
    """Строка участка в HUD: номер PML и процент покрытия."""

    def build_state(self, *, pml: str | None, srv: bool = True) -> GameState:
        state = GameState()
        state.apply(
            {
                "event": "Location",
                "StarSystem": "Sol",
                "SystemAddress": 10477373803,
                "StarPos": [0.0, 0.0, 0.0],
            }
        )
        destination = {"Body": 12, "System": 10477373803}
        if pml is not None:
            destination["Name"] = f"$PlanetaryMiningLocation_Name;:#index={pml};"
        state.apply_status(
            {
                "event": "Status",
                "Flags": FLAG_IN_SRV if srv else 0,
                "GuiFocus": 0,
                "Latitude": 0.0,
                "Longitude": 0.0,
                "PlanetRadius": PLANET_R,
                "BodyName": "Sol 4",
                "BodyID": 12,
                "Destination": destination,
            }
        )
        return state

    def make_store(self, tmp: Path) -> SiteStore:
        store = SiteStore(tmp / "sites.json")
        site = store.ensure(system="Sol", body="Sol 4", area="7", body_id=12)
        store.set_center(site, 0.0, 0.0, PLANET_R)
        store.set_boundary(site, 0.0, 1000.0 / PLANET_R * 180.0 / 3.141592653589793)
        site.tracks = [[[0.0, 0.0]]]
        return store

    def test_row_shows_pml_number_and_coverage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = self.make_store(Path(tmp))
            state = self.build_state(pml="7")
            row = hudmodel._site_row(state, store)
            self.assertIsNotNone(row)
            assert row is not None
            text = "".join(segment.text for segment in row.segments)
            self.assertIn("№7", text)
            self.assertIn("%", text)

    def test_row_hidden_in_space(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = self.make_store(Path(tmp))
            state = self.build_state(pml="7", srv=False)
            state.status.lat = None
            state.status.lon = None
            state.status.flags = 0
            self.assertIsNone(hudmodel._site_row(state, store))

    def test_row_hidden_without_sites(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SiteStore(Path(tmp) / "sites.json")
            state = self.build_state(pml="7")
            self.assertIsNone(hudmodel._site_row(state, store))

    def test_unknown_site_reports_missing_center(self) -> None:
        """Участок есть, но центр не записан — HUD честно об этом говорит."""
        with tempfile.TemporaryDirectory() as tmp:
            store = SiteStore(Path(tmp) / "sites.json")
            store.ensure(system="Sol", body="Sol 4", area="7", body_id=12)
            state = self.build_state(pml="7")
            row = hudmodel._site_row(state, store)
            self.assertIsNotNone(row)
            assert row is not None
            text = "".join(segment.text for segment in row.segments)
            self.assertIn(hudmodel.t("hud.site_nocenter"), text)


class SiteWindowTests(unittest.TestCase):
    """Окно участков: список, карта и тексты. Окна тестов невидимы."""

    def build_store(self, tmp: Path) -> SiteStore:
        store = SiteStore(tmp / "sites.json")
        site = store.ensure(system="Sol", body="Sol 4", area="7", body_id=12)
        store.set_center(site, 0.0, 0.0, PLANET_R)
        store.set_boundary(site, 0.0, 1000.0 / PLANET_R * 180.0 / 3.141592653589793)
        site.tracks = [[[0.0, 0.0], [0.0, 0.005]]]
        return store

    def test_window_lists_sites_and_draws_coverage(self) -> None:
        import tkinter as tk

        from edhud import testing
        from edhud.sitesui import SitesWindow

        testing.hide_test_windows()
        root = tk.Tk()
        root.withdraw()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                store = self.build_store(Path(tmp))
                window = SitesWindow(root, store, {"bg": "#000000", "panel": "#111111"}, "Segoe UI", 9)
                window.update_idletasks()
                self.assertEqual(window.listbox.size(), 1)
                self.assertGreater(len(window.map.find_withtag("cover")), 0)
                # элементов Canvas немного: серии узлов склеены в отрезки
                self.assertLess(len(window.map.find_all()), 2000)
                window.destroy()
        finally:
            root.destroy()

    def test_empty_store_shows_hint(self) -> None:
        import tkinter as tk

        from edhud import testing
        from edhud.sitesui import SitesWindow

        testing.hide_test_windows()
        root = tk.Tk()
        root.withdraw()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                store = SiteStore(Path(tmp) / "sites.json")
                window = SitesWindow(root, store, {"bg": "#000000"}, "Segoe UI", 9)
                window.update_idletasks()
                self.assertEqual(window.listbox.size(), 0)
                self.assertTrue(window.details.cget("text"))
                window.destroy()
        finally:
            root.destroy()

    def test_coverage_grid_without_center_is_not_drawn(self) -> None:
        """Участок без центра — карта пустая, подсказка на месте."""
        import tkinter as tk

        from edhud import testing
        from edhud.sitesui import SiteMapCanvas

        testing.hide_test_windows()
        root = tk.Tk()
        root.withdraw()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                store = SiteStore(Path(tmp) / "sites.json")
                site = store.ensure(system="Sol", body="Sol 4", area="1")
                canvas = SiteMapCanvas(root, store, {"panel": "#111111"})
                canvas.show(site.key)
                self.assertEqual(len(canvas.find_withtag("cover")), 0)
                self.assertEqual(len(canvas.find_all()), 1)  # только текст-подсказка
                canvas.destroy()
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
