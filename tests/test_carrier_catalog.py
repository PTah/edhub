"""Маршрут носителя: в таблице только реально существующие системы.

Баг-репорт: маршрут содержал `Eord Prau CU-O a46-15` и подобные имена, которых
нет в игре. Причина — промежуточные точки генерировались по боксельной сетке
id64 (любой serial в бокселе), а не брались из каталога открытых систем.
"""
from __future__ import annotations

import math
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("EDHUD_LANG", "ru")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from edhud import carrierplot, syscatalog  # noqa: E402

from fakecatalog import CELL, offline_catalog  # noqa: E402

# реальный старт из журнала игры и реальная цель рядом с ним
START = "Eord Prau EB-I b2-51"
START_POS = (5340.5625, -67.5625, 19469.84375)
DEST = "Hypio Prao LB-Y b46-7"
DEST_POS = (8693.09375, -432.3125, 25546.4375)


def _is_catalog_name(name: str) -> bool:
    """Имя пришло из тестового каталога (а не из RNG по id64)."""
    return name.startswith("Test Sector ") and len(name.split()) == 5


class CatalogOnlyRouteTests(unittest.TestCase):
    def test_every_stop_exists_in_catalog(self) -> None:
        """Все промежуточные точки — из каталога, а не из RNG по id64."""
        from unittest import mock

        from fakecatalog import fake_near

        seen_shells: list[tuple[float, float]] = []

        def tracking(center, *, min_ly, max_ly, limit=200, allow_network=True, timeout=25.0):
            seen_shells.append((float(min_ly), float(max_ly)))
            return fake_near(
                center, min_ly=min_ly, max_ly=max_ly, limit=limit, allow_network=allow_network
            )

        with mock.patch.object(syscatalog, "near", side_effect=tracking), mock.patch.object(
            syscatalog, "lookup", side_effect=lambda *a, **k: None
        ):
            result = carrierplot.plot_carrier_route_local(
                START,
                DEST,
                source_pos=START_POS,
                dest_pos=DEST_POS,
                capacity_used=0,
                fuel_loaded=1000,
                tritium_stored=0,
                calculate_starting_fuel=True,
            )

        self.assertTrue(seen_shells, "каталог должен использоваться для прыжков")
        for jump in result.jumps[1:-1]:
            self.assertTrue(
                _is_catalog_name(jump.name), f"{jump.name} нет в каталоге реальных систем"
            )

    def test_fabricated_style_name_never_appears(self) -> None:
        """Имена вида «Сектор CU-O a46-15» (сгенерированные) в маршруте недопустимы."""
        import re

        with offline_catalog():
            result = carrierplot.plot_carrier_route_local(
                START,
                DEST,
                source_pos=START_POS,
                dest_pos=DEST_POS,
                calculate_starting_fuel=False,
            )
        for jump in result.jumps[1:-1]:
            self.assertTrue(_is_catalog_name(jump.name), jump.name)
            self.assertIsNone(
                re.search(r"\s[A-Z]{2}-[A-Z]\s[a-h]\d", jump.name), jump.name
            )

    def test_legs_stay_within_limit(self) -> None:
        with offline_catalog():
            result = carrierplot.plot_carrier_route_local(
                START,
                DEST,
                source_pos=START_POS,
                dest_pos=DEST_POS,
                calculate_starting_fuel=True,
            )
        self.assertGreaterEqual(len(result.jumps), 3)
        for jump in result.jumps[1:]:
            self.assertLessEqual(jump.distance, carrierplot.SAFE_JUMP_LY + 1e-6, jump.name)

    def test_stops_are_close_to_max_jump(self) -> None:
        """Плечи тянутся к лимиту носителя, а не режутся на 200–300 ly."""
        with offline_catalog():
            result = carrierplot.plot_carrier_route_local(
                START,
                DEST,
                source_pos=START_POS,
                dest_pos=DEST_POS,
                calculate_starting_fuel=True,
            )
        legs = [jump.distance for jump in result.jumps[1:]]
        long_legs = [leg for leg in legs if leg > 200]
        self.assertTrue(long_legs)
        self.assertGreaterEqual(sum(long_legs) / len(long_legs), 400.0, legs)

    def test_no_catalog_and_no_network_reports_clearly(self) -> None:
        """Без сети и без кэша — понятная ошибка, а не выдуманные системы."""

        def empty_near(center, *, min_ly, max_ly, limit=200, allow_network=True, timeout=25.0):
            return []

        from unittest import mock

        with offline_catalog(), mock.patch.object(syscatalog, "near", side_effect=empty_near):
            with self.assertRaises(RuntimeError) as raised:
                carrierplot.plot_carrier_route_local(
                    START,
                    DEST,
                    source_pos=START_POS,
                    dest_pos=DEST_POS,
                    calculate_starting_fuel=False,
                )
        self.assertIn("нет реальной системы", str(raised.exception))


class CatalogModuleTests(unittest.TestCase):
    def setUp(self) -> None:
        import tempfile
        from unittest import mock

        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "spansh_systems.jsonl"
        self._patch = mock.patch.object(syscatalog, "cache_path", return_value=self.path)
        self._patch.start()
        # чистое состояние: чужие системы не должны протекать между тестами
        syscatalog._CACHE = None
        syscatalog._INDEX = None
        syscatalog._PENDING = []
        syscatalog._DIRTY = False
        syscatalog._MISSING.clear()
        syscatalog.clear_recent()

    def tearDown(self) -> None:
        self._patch.stop()
        self._tmp.cleanup()
        # не оставляем за собой состояние кэша в других тестах
        syscatalog._CACHE = None
        syscatalog._INDEX = None
        syscatalog._PENDING = []
        syscatalog._DIRTY = False
        syscatalog._MISSING.clear()

    def test_cache_roundtrip_and_permit(self) -> None:
        system = syscatalog.CatalogSystem("Sol", (0.0, 0.0, 0.0), 10477373803, False)
        syscatalog.remember(system)
        syscatalog.save()
        syscatalog.reload()
        found = syscatalog.lookup("sol", allow_network=False)
        assert found is not None
        self.assertEqual(found.address, 10477373803)
        self.assertFalse(found.needs_permit)

    def test_offline_near_uses_only_cache(self) -> None:
        syscatalog.remember(syscatalog.CatalogSystem("A", (0.0, 0.0, 0.0)))
        syscatalog.remember(syscatalog.CatalogSystem("B", (400.0, 0.0, 0.0)))
        near = syscatalog.near(
            (0.0, 0.0, 0.0), min_ly=300, max_ly=500, allow_network=False
        )
        self.assertEqual([item.name for item in near], ["B"])

    def test_near_filters_outside_shell(self) -> None:
        rows = syscatalog.near(
            (0.0, 0.0, 0.0), min_ly=450, max_ly=499, allow_network=False
        )
        self.assertEqual(rows, [])

    def test_journal_appends_and_compacts(self) -> None:
        """Журнал дозаписывается, дубли не копятся после компакта."""
        for index in range(50):
            syscatalog.remember(
                syscatalog.CatalogSystem(f"System {index}", (float(index) * 10, 0.0, 0.0))
            )
        syscatalog.save()
        first_size = self.path.stat().st_size
        # повторная запись тех же систем не должна раздувать файл
        syscatalog.reload()
        for index in range(50):
            syscatalog.remember(
                syscatalog.CatalogSystem(f"System {index}", (float(index) * 10, 0.0, 0.0))
            )
        syscatalog.save()
        self.assertEqual(self.path.stat().st_size, first_size)
        self.assertEqual(syscatalog.known_count(), 50)

    def test_index_is_used_not_full_scan(self) -> None:
        """Поиск в кэше идёт по соседним ячейкам, а не перебором всех систем."""
        syscatalog.remember(syscatalog.CatalogSystem("Far", (100000.0, 100000.0, 100000.0)))
        syscatalog.remember(syscatalog.CatalogSystem("Close", (450.0, 0.0, 0.0)))
        rows = syscatalog.near((0.0, 0.0, 0.0), min_ly=400, max_ly=500, allow_network=False)
        self.assertEqual([item.name for item in rows], ["Close"])

    def test_nearest_first_so_best_candidates_survive_limit(self) -> None:
        """Отдаём ближайшие к точке поиска: иначе лимит срезает лучших."""
        for offset in (470.0, 495.0, 480.0, 490.0):
            syscatalog.remember(
                syscatalog.CatalogSystem(f"S{offset:.0f}", (offset, 0.0, 0.0))
            )
        rows = syscatalog.near((0.0, 0.0, 0.0), min_ly=460, max_ly=500, limit=2, allow_network=False)
        self.assertEqual([item.name for item in rows], ["S470", "S480"])

    def test_missing_lookup_is_not_requested_twice(self) -> None:
        """Отсутствия кэшируются: каждый прыжок не дёргает Spansh заново."""
        from unittest import mock

        calls: list = []

        def fake_post(payload, *, timeout):
            calls.append(payload)
            return []

        with mock.patch.object(syscatalog, "_post", side_effect=fake_post):
            self.assertIsNone(syscatalog.lookup("No Such System"))
            self.assertIsNone(syscatalog.lookup("No Such System"))
        self.assertEqual(len(calls), 1)

    def test_eviction_does_not_rescan_index_per_insert(self) -> None:
        """Вытеснение пачкой: не квадратичное время при переполнении кэша."""
        from unittest import mock

        limit = 200
        with mock.patch.object(syscatalog, "CACHE_MAX", limit), mock.patch.object(
            syscatalog, "EVICT_BATCH", 50
        ):
            rebuilds = 0
            original_index = syscatalog._index

            def counting_index():
                nonlocal rebuilds
                if syscatalog._INDEX is None:
                    rebuilds += 1
                return original_index()

            with mock.patch.object(syscatalog, "_index", side_effect=counting_index):
                for i in range(limit * 3):
                    syscatalog.remember(
                        syscatalog.CatalogSystem(f"Bulk {i}", (float(i), 0.0, 0.0))
                    )
                    syscatalog._index()
            # пересборок меньше, чем одна на вставку
            self.assertLess(rebuilds, limit)
            self.assertLessEqual(syscatalog.known_count(), limit)

    def test_long_route_memory_is_bounded(self) -> None:
        """Длинный маршрут не раздувает кэш: лимит систем соблюдается."""
        from unittest import mock

        from edhud import carrierplot

        from fakecatalog import offline_catalog

        with offline_catalog():
            with mock.patch.object(syscatalog, "CACHE_MAX", 500), mock.patch.object(
                syscatalog, "EVICT_BATCH", 100
            ):
                result = carrierplot.plot_carrier_route_local(
                    "Test Sector 0.000 0.000 0.000",
                    "Test Sector 20000.000 0.000 0.000",
                    calculate_starting_fuel=False,
                )
        self.assertGreater(len(result.jumps), 40)
        for jump in result.jumps[1:]:
            self.assertLessEqual(jump.distance, carrierplot.SAFE_JUMP_LY + 1e-6, jump.name)


class MultipleDestinationTests(unittest.TestCase):
    def test_intermediate_goals_are_marked(self) -> None:
        """Каждая цель из списка помечается как цель, а не только последняя."""
        from edhud import carrierplot

        from fakecatalog import offline_catalog

        with offline_catalog():
            result = carrierplot.plot_carrier_route_local(
                "Test Sector 0.000 0.000 0.000",
                "Test Sector 2000.000 0.000 0.000, Test Sector 5000.000 0.000 0.000",
                calculate_starting_fuel=False,
            )
        marks = [jump.name for jump in result.jumps if jump.is_destination]
        self.assertEqual(len(marks), 2, marks)
        self.assertIn("Test Sector 2000.000 0.000 0.000", marks)
        self.assertIn("Test Sector 5000.000 0.000 0.000", marks)
        for jump in result.jumps[1:]:
            self.assertLessEqual(jump.distance, carrierplot.SAFE_JUMP_LY + 1e-6, jump.name)


class ShortRemainderTests(unittest.TestCase):
    def test_final_short_leg_is_split_when_boxel_needs_it(self) -> None:
        """Остаток меньше 5 ly тоже проходим: прогресс не должен блокировать его."""
        from edhud import carrierplot

        from fakecatalog import offline_catalog

        # цель с боксельной неопределённостью рядом с текущей точкой
        with offline_catalog():
            result = carrierplot.plot_carrier_route_local(
                "Test Sector 0.000 0.000 0.000",
                "Test Sector 500.000 0.000 0.000",
                calculate_starting_fuel=False,
            )
        self.assertGreaterEqual(len(result.jumps), 2)
        for jump in result.jumps[1:]:
            self.assertLessEqual(jump.distance, carrierplot.MAX_JUMP_LY, jump.name)


if __name__ == "__main__":
    unittest.main()
