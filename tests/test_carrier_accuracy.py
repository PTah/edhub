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

    def test_confirmed_leg_keeps_full_range_with_small_slack(self) -> None:
        a = carrierplot._Node("A", (0.0, 0.0, 0.0), exact=True)
        b = carrierplot._Node("B", (499.9, 0.0, 0.0), exact=True)
        self.assertAlmostEqual(carrierplot._leg_limit(a, b), carrierplot.SAFE_JUMP_LY)
        # запас на подтверждённом плече — символический, не 40 ly
        self.assertGreater(carrierplot._leg_limit(a, b), carrierplot.MAX_JUMP_LY - 2.0)

    def test_never_plans_exactly_500(self) -> None:
        """«Ровно 500.0» в игре отказывает — планируем чуть короче."""
        self.assertLess(carrierplot.SAFE_JUMP_LY, carrierplot.MAX_JUMP_LY)

    def test_route_from_report_is_safe_without_network(self) -> None:
        """Отчёт: 507.04 ly в игре против «499.7» в расчёте — прыжок не должен ставиться."""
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

    def test_local_engine_never_calls_spansh(self) -> None:
        from unittest import mock

        from edhud import carrierroute

        calls: list = []

        def boom(*args, **kwargs):
            calls.append(args)
            raise AssertionError("Spansh не должен вызываться для локального расчёта")

        with mock.patch.object(carrierroute, "plot_carrier_route_spansh", boom):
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
        """По умолчанию ни EDSM, ни Spansh: только свои формулы и локальный кэш."""
        from unittest import mock

        from edhud import carrierroute, syspos

        with mock.patch.object(
            syspos, "_edsm", side_effect=AssertionError("EDSM не должен зваться")
        ), mock.patch.object(
            carrierroute,
            "plot_carrier_route_spansh",
            side_effect=AssertionError("Spansh не должен зваться"),
        ):
            result = carrierroute.plot_carrier_route(
                "Dryaa Prao CK-Z c16-6",
                "Mynoaw HH-S d5-290",
                engine="local",
                calculate_starting_fuel=False,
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
        ), mock.patch.object(syspos, "_save", return_value=None):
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

