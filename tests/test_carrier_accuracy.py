"""Точные координаты систем и безопасный запас длины прыжка носителя.

Причина бага: позиция внутри бокселя считается по RNG и у части систем врёт
на десятки ly. Из-за этого маршрут показывал «499.7 ly», а в игре прыжок
(лимит 500 ly) не проходил — реально было 507 ly.
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("EDHUD_LANG", "ru")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from edhud import carrierplot, syspos  # noqa: E402

from fakecatalog import offline_catalog  # noqa: E402


class SysposCacheTests(unittest.TestCase):
    def setUp(self) -> None:
        import tempfile
        from unittest import mock

        self._tmp = tempfile.TemporaryDirectory()
        path = Path(self._tmp.name) / "system_xyz.json"
        self._patch = mock.patch.object(syspos, "cache_path", return_value=path)
        self._patch.start()

    def tearDown(self) -> None:
        self._patch.stop()
        self._tmp.cleanup()

    def test_remember_and_lookup_without_network(self) -> None:
        syspos.remember("Dryaa Prao CK-Z c16-6", (8054.03125, -193.6875, 21415.875))
        found = syspos.lookup_many(["dryaa prao ck-z c16-6"], timeout=0.1)
        self.assertEqual(found["dryaa prao ck-z c16-6"][0], 8054.03125)

    def test_accurate_position_prefers_cache(self) -> None:
        syspos.remember("Test 1", (1.0, 2.0, 3.0))
        pos, source = syspos.accurate_position("Test 1", timeout=0.1)
        self.assertEqual(pos, (1.0, 2.0, 3.0))
        self.assertEqual(source, "cache")


class ProcgenConfidenceTests(unittest.TestCase):
    """Расчёт по id64 приблизителен: запас берётся по mass code."""

    def test_known_system_position(self) -> None:
        from edhud import galaxy

        # координаты из журнала игры
        pos, kind = galaxy.id64_position_kind(1746608694162)
        self.assertIsNotNone(pos)
        self.assertEqual(kind, "approx")
        self.assertAlmostEqual(pos[0], 8054.03125, places=4)

    def test_margin_grows_with_mass_code(self) -> None:
        """Крупные боксели врут сильнее — запас для них больше."""
        from edhud import carrierplot as cp

        small = cp._Node("a", (0.0, 0.0, 0.0), exact=False, mass_code=1)
        big = cp._Node("b", (0.0, 0.0, 0.0), exact=False, mass_code=3)
        self.assertGreater(cp._error_radius(big), cp._error_radius(small))
        self.assertLess(cp._leg_limit(small), cp.MAX_JUMP_LY)

    def test_exact_nodes_have_no_margin(self) -> None:
        from edhud import carrierplot as cp

        exact = cp._Node("x", (0.0, 0.0, 0.0), exact=True, mass_code=3)
        self.assertEqual(cp._error_radius(exact), 0.0)
        self.assertAlmostEqual(cp._leg_limit(exact), cp.SAFE_JUMP_LY)


class CarrierJumpSafetyTests(unittest.TestCase):
    """Прыжок никогда не планируется «ровно в 500 ly» и не режется зря."""

    def test_unverified_end_gets_margin(self) -> None:
        start = carrierplot._Node("A", (0.0, 0.0, 0.0), exact=True)
        guess = carrierplot._Node("B", (499.7, 0.0, 0.0), exact=False, mass_code=1)
        self.assertLess(carrierplot._leg_limit(start, guess), carrierplot.MAX_JUMP_LY)
        self.assertFalse(carrierplot._can_jump(start, guess))

    def test_confirmed_leg_keeps_full_range_with_small_slack(self) -> None:
        a = carrierplot._Node("A", (0.0, 0.0, 0.0), exact=True)
        b = carrierplot._Node("B", (498.5, 0.0, 0.0), exact=True)
        self.assertAlmostEqual(carrierplot._leg_limit(a, b), carrierplot.SAFE_JUMP_LY)
        # запас на подтверждённом плече — символический, не 40 ly
        self.assertGreater(carrierplot._leg_limit(a, b), carrierplot.MAX_JUMP_LY - 2.0)
        self.assertTrue(carrierplot._can_jump(a, b))
        # 499.5 уже за SAFE_JUMP_LY — даже с точными координатами не планируем
        over = carrierplot._Node("C", (499.5, 0.0, 0.0), exact=True)
        self.assertFalse(carrierplot._can_jump(a, over))

    def test_boxel_allows_longer_than_fixed_mc_margin(self) -> None:
        """Боксель mc=1 (20 ly) даёт запас меньше старых фиксированных 25 ly."""
        from edhud import procgen

        # реальная пара: старт точный, финиш — approx с id64 (Eord Prau VU-B b19-13)
        start = carrierplot._Node(
            "Moihia JH-B b33-3",
            (6569.0, -144.09375, 20122.5),
            address=7356070642969,
            exact=True,
            mass_code=1,
        )
        dest_id = 29341471360161
        dest = carrierplot._Node(
            "Eord Prau VU-B b19-13",
            (6205.75, -127.375, 19819.03125),
            address=dest_id,
            exact=False,
            mass_code=procgen.decode_id64(dest_id).mc,
        )
        # номинал ~473.6, игра показывает 478.78 — оба безопасны по бокселю
        self.assertTrue(carrierplot._can_jump(start, dest))
        self.assertGreater(carrierplot._leg_limit(start, dest), 474.0)
        # худший угол бокселя всё ещё ≤ 499
        self.assertLessEqual(carrierplot._max_distance(start, dest), carrierplot.SAFE_JUMP_LY)

    def test_route_hops_are_not_all_identical(self) -> None:
        """Регресс: раньше все плечи были ~473.6 из‑за фиксированного запаса mc=1."""
        with offline_catalog():
            result = carrierplot.plot_carrier_route_local(
                "Moihia JH-B b33-3",
                "Colonia",
                capacity_used=0,
                fuel_loaded=1000,
                tritium_stored=0,
                calculate_starting_fuel=False,
                source_pos=(6569.0, -144.09375, 20122.5),
                use_edsm=False,
            )
        legs = [round(jump.distance, 1) for jump in result.jumps[1:] if jump.distance > 50]
        self.assertGreaterEqual(len(legs), 5)
        self.assertGreater(len(set(legs)), 3, f"слишком одинаковые плечи: {legs[:12]}")
        # тянем к лимиту носителя: плечи близки к 499, а не к старым 467
        self.assertTrue(any(leg >= 480 for leg in legs), legs[:12])
        long_legs = [leg for leg in legs if leg > 200]
        median = sorted(long_legs)[len(long_legs) // 2]
        self.assertGreaterEqual(median, 460.0, f"слишком короткие плечи: {legs[:15]}")

    def test_pick_hop_prefers_progress_then_length(self) -> None:
        """Сначала — ближе к цели; при равном прогрессе — длиннее прыжок."""
        prev = carrierplot._Node("Start", (0.0, 0.0, 0.0), exact=True)
        end = carrierplot._Node("End", (2000.0, 0.0, 0.0), exact=True)
        short = carrierplot._Node("Short", (467.0, 0.0, 0.0), exact=True)
        long = carrierplot._Node("Long", (498.0, 0.0, 0.0), exact=True)
        picked = carrierplot._pick_longest_safe_hop(
            prev, end, [((0.0, 0.0), short), ((0.0, 0.0), long)], remaining=2000.0
        )
        self.assertIs(picked, long)

        # меньше осталось до цели — лучше, даже если прыжок короче
        nearer = carrierplot._Node("Nearer", (495.0, 0.0, 0.0), exact=True)
        picked = carrierplot._pick_longest_safe_hop(
            prev, end, [((0.0, 0.0), short), ((0.0, 0.0), nearer)], remaining=2000.0
        )
        self.assertIs(picked, nearer)

    def test_never_plans_exactly_500(self) -> None:
        """«Ровно 500.0» в игре отказывает — планируем чуть короче."""
        self.assertLess(carrierplot.SAFE_JUMP_LY, carrierplot.MAX_JUMP_LY)

    def test_route_from_report_is_safe_without_network(self) -> None:
        """Отчёт: 507.04 ly в игре против «499.7» в расчёте — прыжок не должен ставиться."""
        with offline_catalog():
            result = carrierplot.plot_carrier_route_local(
                "Dryaa Prao CK-Z c16-6",
                "Mynoaw HH-S d5-290",
                capacity_used=16731,
                fuel_loaded=777,
                tritium_stored=0,
                calculate_starting_fuel=False,
                use_edsm=False,
            )
        self.assertGreaterEqual(len(result.jumps), 2)
        for jump in result.jumps[1:]:
            # ни одно плечо не планируется «впритык» к лимиту игры
            self.assertLess(jump.distance, carrierplot.MAX_JUMP_LY, f"{jump.name}")
            self.assertLessEqual(
                jump.distance, carrierplot.SAFE_JUMP_LY + 1e-6, f"{jump.name}: {jump.distance:.1f}"
            )

    def test_local_engine_never_calls_spansh_router(self) -> None:
        """Локальный движок зовёт каталог систем, но не маршрутизатор Spansh."""
        from unittest import mock

        from edhud import carrierroute

        calls: list = []

        def boom(*args, **kwargs):
            calls.append(args)
            raise AssertionError("Spansh-роутер не должен вызываться для локального расчёта")

        with mock.patch.object(carrierroute, "plot_carrier_route_spansh", boom), offline_catalog():
            result = carrierroute.plot_carrier_route(
                "Sol",
                "Colonia",
                engine="local",
                calculate_starting_fuel=True,
                use_edsm=False,
            )
        self.assertEqual(calls, [])
        self.assertGreaterEqual(len(result.jumps), 2)

    def test_no_network_by_default(self) -> None:
        """По умолчанию ни EDSM, ни Spansh-роутер, ни сеть для каталога."""
        from unittest import mock

        from edhud import carrierroute, syscatalog, syspos

        def no_network(*args, **kwargs):
            raise AssertionError("сеть не должна использоваться без разрешения")

        with mock.patch.object(
            syspos, "_edsm", side_effect=AssertionError("EDSM не должен зваться")
        ), mock.patch.object(
            carrierroute,
            "plot_carrier_route_spansh",
            side_effect=AssertionError("Spansh-роутер не должен зваться"),
        ), mock.patch.object(
            syscatalog, "_fetch_near", side_effect=no_network
        ), mock.patch.object(
            syscatalog, "_post", side_effect=no_network
        ), offline_catalog():
            result = carrierroute.plot_carrier_route(
                "Dryaa Prao CK-Z c16-6",
                "Mynoaw HH-S d5-290",
                engine="local",
                calculate_starting_fuel=False,
                allow_network=False,
            )
        self.assertGreaterEqual(len(result.jumps), 2)
        for jump in result.jumps[1:]:
            self.assertLess(jump.distance, carrierplot.MAX_JUMP_LY)

    def test_edsm_only_when_requested(self) -> None:
        """С галочкой EDSM сеть разрешена, но только для координат."""
        from unittest import mock

        from edhud import carrierroute, syspos

        calls: list[list[str]] = []

        def fake_edsm(names, *, timeout=12.0):
            calls.append(list(names))
            return {}

        with mock.patch.object(syspos, "_edsm", side_effect=fake_edsm), mock.patch.object(
            syspos, "_load", return_value={}
        ), mock.patch.object(syspos, "_save", return_value=None), offline_catalog():
            carrierroute.plot_carrier_route(
                "Dryaa Prao CK-Z c16-6",
                "Mynoaw HH-S d5-290",
                engine="local",
                calculate_starting_fuel=False,
                use_edsm=True,
            )
        self.assertTrue(calls, "с галочкой EDSM координаты должны запрашиваться")


if __name__ == "__main__":
    unittest.main()

