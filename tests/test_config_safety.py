"""Настройки не должны теряться: бэкап при сохранении и защита от тестов.

Регресс: тесты создавали `App(Config())` и вызывали `shutdown()`, который писал
дефолты в настоящий `%LOCALAPPDATA%\\EliteDangerousHUD\\config.json` — настройки
пользователя (ключи EDSM/INARA, раскладка, тема) стирались.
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

from edhud import config as config_mod  # noqa: E402
from edhud.config import Config  # noqa: E402


class ConfigBackupTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "config.json"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_save_keeps_previous_version(self) -> None:
        """При сохранении прошлый файл остаётся как .bak — есть чем восстановить."""
        first = Config()
        first.edsm_commander = "Papat"
        first.save(self.path)
        self.assertFalse(self.path.with_suffix(".json.bak").exists())

        second = Config()
        second.edsm_commander = "Другой"
        second.save(self.path)

        backup = self.path.with_suffix(".json.bak")
        self.assertTrue(backup.is_file(), "бэкап настроек не создан")
        restored = json.loads(backup.read_text(encoding="utf-8"))
        self.assertEqual(restored["edsm_commander"], "Papat")

    def test_broken_config_is_not_lost(self) -> None:
        """Даже если новый конфиг пустой, старый лежит в .bak."""
        good = Config()
        good.inara_api_key = "secret-key"
        good.inara_commander = "Papat"
        good.save(self.path)
        Config().save(self.path)  # записали дефолты
        backup = json.loads(self.path.with_suffix(".json.bak").read_text(encoding="utf-8"))
        self.assertEqual(backup["inara_api_key"], "secret-key")
        self.assertEqual(backup["inara_commander"], "Papat")


class ConfigOwnershipTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "config.json"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_fresh_config_does_not_own_disk(self) -> None:
        self.assertFalse(Config().from_disk, "новый Config не должен считаться «с диска»")

    def test_loaded_config_owns_disk(self) -> None:
        Config().save(self.path)
        loaded = Config.load(self.path)
        self.assertTrue(loaded.from_disk, "загруженный конфиг должен помечаться")

    def test_from_disk_flag_is_not_written_to_file(self) -> None:
        """Служебный флаг не попадает в JSON, иначе он «залипнет» в файле."""
        Config().save(self.path)
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertNotIn("from_disk", data)

    def test_app_from_fresh_config_does_not_save_on_shutdown(self) -> None:
        """App на Config() не должен сохранять настройки при выходе."""
        from edhud import testing

        testing.hide_test_windows()

        from edhud.app import App

        cfg = Config()
        cfg.allow_network = False
        app = App(cfg, ui="overlay", journal_dir=Path(self._tmp.name))
        self.assertFalse(app.owns_config, "App на свежем Config не владеет настройками")
        app.shutdown()

    def test_save_is_isolated_by_app_dir_patch(self) -> None:
        """Тесты могут направить сохранение в свой каталог."""
        from unittest import mock

        with mock.patch.object(config_mod, "app_dir", lambda: Path(self._tmp.name)):
            Config().save()
        self.assertTrue(self.path.is_file())


if __name__ == "__main__":
    unittest.main()
