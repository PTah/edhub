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
        self.backups = Path(self._tmp.name) / "cfg_backup"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_save_keeps_previous_version(self) -> None:
        """При сохранении прошлый файл попадает в cfg_backup/ — есть чем восстановить."""
        first = Config()
        first.edsm_commander = "Papat"
        first.save(self.path)
        self.assertFalse(self.backups.exists())

        second = Config()
        second.edsm_commander = "Другой"
        second.save(self.path)

        files = sorted(self.backups.glob("config-*.json"))
        self.assertEqual(len(files), 1, "бэкап настроек не создан")
        restored = json.loads(files[0].read_text(encoding="utf-8"))
        self.assertEqual(restored["edsm_commander"], "Papat")

    def test_broken_config_is_not_lost(self) -> None:
        """Даже если новый конфиг пустой, старый лежит в cfg_backup/."""
        good = Config()
        good.inara_api_key = "secret-key"
        good.inara_commander = "Papat"
        good.save(self.path)
        Config().save(self.path)  # записали дефолты
        backups = list(self.backups.glob("config-*.json"))
        self.assertEqual(len(backups), 1)
        data = json.loads(backups[0].read_text(encoding="utf-8"))
        self.assertEqual(data["inara_api_key"], "secret-key")
        self.assertEqual(data["inara_commander"], "Papat")

    def test_only_seven_backups_are_kept(self) -> None:
        """Держим ровно CFG_BACKUPS версий, старые вытесняются."""
        cfg = Config()
        for index in range(15):
            cfg.mining_target = f"Tritium-{index}"
            cfg.save(self.path)
        files = list(self.backups.glob("config-*.json"))
        self.assertEqual(len(files), config_mod.CFG_BACKUPS)
        self.assertEqual(config_mod.CFG_BACKUPS, 7)

    def test_resize_does_not_flush_all_backups(self) -> None:
        """Перетаскивание окна меняет только геометрию — слоты не занимаются.

        Конфиг сохраняется при каждом изменении раскладки (каждые 400 мс);
        без этой защиты семь слотов вытеснились бы за пару секунд.
        """
        cfg = Config()
        cfg.edsm_api_key = "my-key"
        cfg.mining_target = "Painite"
        for step in range(20):
            cfg.main_geometry = f"1200x800+{step}+{step}"
            cfg.save(self.path)
        files = list(self.backups.glob("config-*.json"))
        self.assertLessEqual(len(files), 2, f"геометрия заняла {len(files)} слотов")

    def test_important_change_always_backed_up(self) -> None:
        """Смена ключа API — важное изменение, копия делается сразу.

        Бэкап хранит состояние *до* сохранения, поэтому после трёх сохранений
        в cfg_backup/ лежат два предыдущих состояния, а текущее — в config.json.
        """
        cfg = Config()
        cfg.mining_target = "Painite"
        cfg.save(self.path)
        cfg.edsm_api_key = "brand-new-key"
        cfg.save(self.path)
        cfg.edsm_api_key = "another-key"
        cfg.save(self.path)

        contents = [
            json.loads(path.read_text(encoding="utf-8"))["edsm_api_key"]
            for path in sorted(self.backups.glob("config-*.json"))
        ]
        self.assertIn("brand-new-key", contents)
        current = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(current["edsm_api_key"], "another-key")

    def test_identical_state_is_not_duplicated(self) -> None:
        """Повторное сохранение без изменений не занимает слот."""
        cfg = Config()
        cfg.mining_target = "Painite"
        cfg.save(self.path)  # на диске появился конфиг
        cfg.save(self.path)  # появился бэкап
        before = len(list(self.backups.glob("config-*.json")))
        for _ in range(5):
            cfg.save(self.path)
        after = len(list(self.backups.glob("config-*.json")))
        self.assertEqual(before, after, "одинаковое состояние продублировалось")

    def test_backup_dir_lives_next_to_config(self) -> None:
        self.assertEqual(config_mod.backup_dir(self.path), self.backups)

    def test_corrupt_config_is_not_backed_up(self) -> None:
        """Битый файл не должен занимать слот бэкапа."""
        self.path.write_text("{не json", encoding="utf-8")
        Config().save(self.path)
        self.assertEqual(list(self.backups.glob("config-*.json")), [])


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


class CommandLineOverrideTests(unittest.TestCase):
    """CLI-флаги не должны сохраняться в config.json.

    Регресс: `--offline` записывался в cfg, и при выходе выключал сеть в файле —
    один запуск с флагом навсегда менял настройки пользователя.
    """

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "config.json"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_offline_flag_is_not_persisted(self) -> None:
        cfg = Config()
        cfg.allow_network = True
        cfg.eddn_enabled = True
        cfg.language = "en"
        cfg.save(self.path)

        # как run.py: применили флаги и пометили их разовыми
        run_cfg = Config.load(self.path)
        run_cfg.allow_network = False
        run_cfg.eddn_enabled = False
        run_cfg.ephemeral = {"allow_network": False, "eddn_enabled": False}
        run_cfg.save(self.path)

        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertTrue(data["allow_network"], "--offline не должен сохраняться в файл")
        self.assertTrue(data["eddn_enabled"])
        self.assertEqual(data["language"], "en")

    def test_service_fields_never_reach_the_file(self) -> None:
        cfg = Config()
        cfg.save(self.path)
        data = json.loads(self.path.read_text(encoding="utf-8"))
        for name in ("from_disk", "ephemeral", "_disk_values"):
            self.assertNotIn(name, data, f"служебное поле {name} попало в config.json")

    def test_user_changes_still_save(self) -> None:
        """Настоящие правки (не CLI) сохраняются как раньше."""
        cfg = Config()
        cfg.save(self.path)
        cfg = Config.load(self.path)
        cfg.language = "en"
        cfg.inara_commander = "PapaTramp"
        cfg.save(self.path)
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(data["language"], "en")
        self.assertEqual(data["inara_commander"], "PapaTramp")

    def test_override_of_missing_key_does_not_create_it(self) -> None:
        cfg = Config()
        cfg.save(self.path)
        run_cfg = Config.load(self.path)
        run_cfg.ephemeral = {"journal_dir": "/tmp/x"}
        run_cfg.journal_dir = "/tmp/x"
        run_cfg.save(self.path)
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertIsNone(data.get("journal_dir"), "разовый --journal-dir не должен записаться")


if __name__ == "__main__":
    unittest.main()
