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


class CarrierJumpSafetyTests(unittest.TestCase):
    """Непроверенные координаты не должны давать прыжок ровно «в 500 ly»."""

    def test_unverified_end_gets_margin(self) -> None:
        start = carrierplot._Node("A", (0.0, 0.0, 0.0), exact=True)
        guess = carrierplot._Node("B", (499.7, 0.0, 0.0), exact=False)
        self.assertLessEqual(
            carrierplot._leg_limit(start, guess), carrierplot.MAX_JUMP_LY - 1.0
        )

    def test_both_exact_allow_full_range(self) -> None:
        a = carrierplot._Node("A", (0.0, 0.0, 0.0), exact=True)
        b = carrierplot._Node("B", (500.0, 0.0, 0.0), exact=True)
        self.assertAlmostEqual(carrierplot._leg_limit(a, b), carrierplot.MAX_JUMP_LY)

    def test_route_from_report_is_safe_without_network(self) -> None:
        """Отчёт: 507.04 ly в игре против «499.7» в расчёте — прыжок не должен ставиться."""
        result = carrierplot.plot_carrier_route_local(
            "Dryaa Prao CK-Z c16-6",
            "Mynoaw HH-S d5-290",
            capacity_used=16731,
            fuel_loaded=777,
            tritium_stored=0,
            calculate_starting_fuel=False,
            online=False,
        )
        self.assertGreaterEqual(len(result.jumps), 2)
        for jump in result.jumps[1:]:
            self.assertLessEqual(
                jump.distance,
                carrierplot.MAX_JUMP_LY - carrierplot.UNVERIFIED_MARGIN_LY + 1e-6,
                f"{jump.name}: {jump.distance:.1f} ly",
            )


if __name__ == "__main__":
    unittest.main()
