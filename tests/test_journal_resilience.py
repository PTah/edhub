# Created by nc.ai 1.2.11 on Papasha 2026-11-14 19:51:23
"""Тесты устойчивости чтения журнала: одно плохое событие не теряет остаток файла."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from edhud.config import Config, journal_dir_for_rebuild  # noqa: E402
from edhud.journal import JournalWatcher  # noqa: E402
from edhud.model import GameState  # noqa: E402


def _journal(tmp: str, systems: list[str]) -> Path:
    path = Path(tmp) / "Journal.2026-11-14T120000.01.log"
    lines = []
    for index, system in enumerate(systems):
        lines.append(
            json.dumps(
                {
                    "timestamp": f"2026-11-14T12:0{index}:00Z",
                    "event": "Location" if index == 0 else "FSDJump",
                    "StarSystem": system,
                    "SystemAddress": index + 1,
                }
            )
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


class JournalResilienceTests(unittest.TestCase):
    def test_failing_callback_does_not_skip_rest_of_file(self) -> None:
        """Именно этот баг показывал «застрявшую» систему: смещение уходило вперёд."""
        with tempfile.TemporaryDirectory() as tmp:
            _journal(tmp, ["Alpha", "Beta", "Gamma"])

            def on_event(event: dict) -> None:
                if event.get("StarSystem") == "Beta":
                    raise RuntimeError("boom")

            state = GameState()
            watcher = JournalWatcher(Path(tmp), state, on_event=on_event)
            watcher.read_journal()
            self.assertEqual(state.system.name, "Gamma")
            self.assertTrue(watcher.errors, "сбой колбэка должен попадать в errors")

    def test_apply_failure_does_not_skip_rest_of_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _journal(tmp, ["Alpha", "Beta", "Gamma"])
            state = GameState()
            original = state.apply
            calls = {"n": 0}

            def apply(event: dict) -> None:
                calls["n"] += 1
                if calls["n"] == 2:
                    raise ValueError("bad event")
                original(event)

            state.apply = apply  # type: ignore[method-assign]
            watcher = JournalWatcher(Path(tmp), state)
            watcher.read_journal()
            self.assertEqual(state.system.name, "Gamma")
            self.assertTrue(watcher.errors)


def _navroute(folder: Path, systems: list[str]) -> None:
    route = [
        {"StarSystem": name, "SystemAddress": index + 1, "StarPos": [index * 10.0, 0.0, 0.0], "StarClass": "K"}
        for index, name in enumerate(systems)
    ]
    (folder / "NavRoute.json").write_text(
        json.dumps({"timestamp": "2026-12-02T10:00:00Z", "event": "NavRoute", "Route": route}),
        encoding="utf-8",
    )


class NavRouteAtStartupTests(unittest.TestCase):
    """Маршрут, проложенный в игре, должен подхватываться и на старте программы."""

    def test_navroute_read_during_jump_is_applied_after_it(self) -> None:
        """Старт в момент гиперпрыжка: файл нельзя помечать прочитанным.

        Игра NavRoute.json не переписывает, поэтому запомненный mtime оставлял
        маршрут пустым до повторной прокладки на карте.
        """
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            _navroute(folder, ["A", "B"])
            state = GameState()
            state.apply_status({"Flags": 1 << 30, "SystemAddress": 99})
            watcher = JournalWatcher(folder, state)
            watcher.poll()
            self.assertEqual(state.route.hops, [])
            self.assertTrue(watcher._navroute_deferred)

            state.apply_status({"Flags": 0, "SystemAddress": 2})
            watcher.poll()
            self.assertEqual([hop.system for hop in state.route.hops], ["A", "B"])
            self.assertEqual(state.route.source, "game")
            self.assertFalse(watcher._navroute_deferred)

    def test_navroute_survives_repeated_polls(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            _navroute(folder, ["A", "B", "C"])
            state = GameState()
            watcher = JournalWatcher(folder, state)
            for _ in range(3):
                watcher.poll()
            self.assertEqual(len(state.route.hops), 3)


class JournalDirForRebuildTests(unittest.TestCase):
    def test_empty_setting_uses_autodetect(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "Journal.2026-11-20T120000.01.log").write_text("{}\n", encoding="utf-8")
            cfg = Config()
            cfg.journal_dir = None
            original = journal_dir_for_rebuild.__globals__["find_journal_dir"]
            journal_dir_for_rebuild.__globals__["find_journal_dir"] = lambda: folder
            try:
                self.assertEqual(journal_dir_for_rebuild("", cfg), folder)
                self.assertEqual(journal_dir_for_rebuild("   ", cfg), folder)
            finally:
                journal_dir_for_rebuild.__globals__["find_journal_dir"] = original

    def test_explicit_missing_path_is_not_guessed(self):
        cfg = Config()
        cfg.journal_dir = None
        missing = Path("E:/no/such/journals")
        self.assertIsNone(journal_dir_for_rebuild(str(missing), cfg))

    def test_explicit_existing_path_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(journal_dir_for_rebuild(tmp, Config()), Path(tmp))


if __name__ == "__main__":
    unittest.main()
