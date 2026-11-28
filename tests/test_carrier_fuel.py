# Created by nc.ai 1.2.15 on Papasha 2026-11-21 11:46:39
"""Остаток трития носителя: парсинг CarrierStats, сохранение между сессиями, HUD."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("EDHUD_LANG", "ru")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from edhud import hudmodel  # noqa: E402
from edhud.carrier import CarrierFuelStore  # noqa: E402
from edhud.config import Config  # noqa: E402
from edhud.model import CARRIER_FUEL_CAP, GameState  # noqa: E402

CARRIER_STATS = {
    "event": "CarrierStats",
    "CarrierID": 3713809664,
    "CarrierType": "FleetCarrier",
    "Callsign": "GHY-7TZ",
    "Name": "pedrikakis",
    "DockingAccess": "all",
    "FuelLevel": 882,
    "JumpRangeCurr": 500.0,
    "JumpRangeMax": 500.0,
}


def carrier_state(fuel: float = 882.0) -> GameState:
    state = GameState()
    state.apply(dict(CARRIER_STATS, FuelLevel=fuel))
    state.apply(
        {"event": "Location", "StarSystem": "Away", "SystemAddress": 2, "StarPos": [0, 0, 400]}
    )
    state._remember_star(3713809664, "Pedri", (0.0, 0.0, 0.0))
    state.carrier.system = "Pedri"
    return state


class CarrierStatsParsingTests(unittest.TestCase):
    def test_fuel_level_and_capacity(self):
        state = GameState()
        state.apply(CARRIER_STATS)
        self.assertEqual(state.carrier.fuel_level, 882.0)
        self.assertEqual(state.carrier.fuel_capacity, CARRIER_FUEL_CAP)
        self.assertTrue(state.carrier.known)

    def test_deposit_sets_total(self):
        state = GameState()
        state.apply(dict(CARRIER_STATS, FuelLevel=500))
        state.apply({"event": "CarrierDepositFuel", "CarrierID": 1, "Amount": 100, "Total": 600})
        self.assertEqual(state.carrier.fuel_level, 600.0)

    def test_hud_shows_tritium(self):
        state = carrier_state()
        view = hudmodel.build_view(state, Config())
        joined = "\n".join(row.text for row in view.detail)
        self.assertIn("882", joined)
        self.assertIn("1 000", joined)


class CarrierFuelStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.path = self.root / "carrier.json"
        self.store = CarrierFuelStore(self.path)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_remember_and_seed(self):
        state = carrier_state(755.0)
        self.assertTrue(self.store.remember(state.carrier))
        self.assertFalse(self.store.remember(state.carrier))  # без изменений — не пишем

        fresh = GameState()
        self.assertIsNone(fresh.carrier.fuel_level)
        self.assertTrue(CarrierFuelStore(self.path).seed(fresh.carrier))
        self.assertEqual(fresh.carrier.fuel_level, 755.0)
        self.assertEqual(fresh.carrier.fuel_capacity, CARRIER_FUEL_CAP)
        self.assertEqual(fresh.carrier.callsign, "GHY-7TZ")

    def test_seed_does_not_override_known_fuel(self):
        self.store.remember(carrier_state(755.0).carrier)
        state = carrier_state(400.0)
        self.assertFalse(self.store.seed(state.carrier))
        self.assertEqual(state.carrier.fuel_level, 400.0)

    def test_seed_ignores_other_carrier(self):
        self.store.remember(carrier_state(755.0).carrier)
        other = GameState()
        other.carrier.carrier_id = 999
        self.assertFalse(self.store.seed(other.carrier))
        self.assertIsNone(other.carrier.fuel_level)

    def test_find_in_journals(self):
        journals = self.root / "journals"
        journals.mkdir()
        old = journals / "Journal.2026-11-20T100000.01.log"
        old.write_text(json.dumps({"event": "Fileheader", "part": 1}) + "\n", encoding="utf-8")
        new = journals / "Journal.2026-11-21T110000.01.log"
        new.write_text(
            json.dumps({"event": "Fileheader", "part": 1})
            + "\n"
            + json.dumps(dict(CARRIER_STATS, FuelLevel=640))
            + "\n",
            encoding="utf-8",
        )
        store = CarrierFuelStore(self.path)
        self.assertTrue(store.find_in_journals(journals))
        self.assertEqual(store.data["fuel"], 640.0)
        self.assertEqual(store.data["callsign"], "GHY-7TZ")

        # повторно то же значение — не перезаписываем
        self.assertFalse(store.find_in_journals(journals))


class CarrierJumpFuelTests(unittest.TestCase):
    def test_jump_tritium_formula(self):
        from edhud.carrier import jump_tritium_cost, space_usage_used

        used = space_usage_used(
            {
                "TotalCapacity": 25000,
                "Crew": 4170,
                "Cargo": 14148,
                "CargoSpaceReserved": 0,
                "ShipPacks": 0,
                "ModulePacks": 0,
                "FreeSpace": 6682,
            }
        )
        self.assertEqual(used, 18318.0)
        # реальный прыжок PI-T → CS-B: 885 → 771 (114 т)
        self.assertEqual(jump_tritium_cost(494.8678939089452, 18318, 885), 114)

    def test_stats_parses_cargo_used(self):
        state = GameState()
        state.apply(
            dict(
                CARRIER_STATS,
                FuelLevel=885,
                SpaceUsage={
                    "TotalCapacity": 25000,
                    "Crew": 4170,
                    "Cargo": 14148,
                    "CargoSpaceReserved": 0,
                    "ShipPacks": 0,
                    "ModulePacks": 0,
                    "FreeSpace": 6682,
                },
            )
        )
        self.assertEqual(state.carrier.fuel_level, 885.0)
        self.assertEqual(state.carrier.cargo_used, 18318.0)

    def test_live_jump_consumes_tritium(self):
        state = GameState()
        state.apply(
            dict(
                CARRIER_STATS,
                FuelLevel=885,
                SpaceUsage={
                    "TotalCapacity": 25000,
                    "FreeSpace": 6682,
                    "Crew": 4170,
                    "Cargo": 14148,
                },
            )
        )
        state.carrier.system = "From"
        state.carrier.address = 1
        state.carrier.star_pos = (11687.90625, 304.93750, 13719.75000)
        state._remember_star(2, "To", (11658.62500, 194.78125, 14201.31250))
        state.apply(
            {
                "event": "CarrierJumpRequest",
                "CarrierID": 3713809664,
                "SystemName": "To",
                "SystemAddress": 2,
                "BodyID": 0,
                "DepartureTime": "2000-01-01T00:00:00Z",
            }
        )
        self.assertFalse(state.carrier.jump_pending)
        self.assertEqual(state.carrier.system, "To")
        self.assertEqual(state.carrier.fuel_level, 771.0)

    def test_reconcile_offline_jump(self):
        journals = self.root / "journals" if hasattr(self, "root") else None
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        journals = root / "journals"
        journals.mkdir()
        lines = [
            {
                "timestamp": "2026-11-28T01:20:05Z",
                "event": "CarrierLocation",
                "CarrierID": 3713809664,
                "StarSystem": "From Sys",
                "SystemAddress": 111,
                "BodyID": 0,
            },
            {
                "timestamp": "2026-11-28T01:21:00Z",
                "event": "Location",
                "StarSystem": "From Sys",
                "SystemAddress": 111,
                "StarPos": [11687.90625, 304.93750, 13719.75000],
            },
            {
                "timestamp": "2026-11-28T02:01:52Z",
                "event": "FSDJump",
                "StarSystem": "To Sys",
                "SystemAddress": 222,
                "StarPos": [11658.62500, 194.78125, 14201.31250],
            },
            {
                "timestamp": "2026-11-28T02:02:49Z",
                "event": "CarrierStats",
                "CarrierID": 3713809664,
                "Callsign": "GHY-7TZ",
                "Name": "pedrikakis",
                "FuelLevel": 885,
                "SpaceUsage": {
                    "TotalCapacity": 25000,
                    "FreeSpace": 6682,
                    "Crew": 4170,
                    "Cargo": 14148,
                },
            },
            {
                "timestamp": "2026-11-28T02:03:01Z",
                "event": "CarrierJumpRequest",
                "CarrierID": 3713809664,
                "SystemName": "To Sys",
                "SystemAddress": 222,
                "BodyID": 2,
                "DepartureTime": "2026-11-28T02:19:10Z",
            },
            {
                "timestamp": "2026-11-28T02:03:04Z",
                "event": "CarrierStats",
                "CarrierID": 3713809664,
                "Callsign": "GHY-7TZ",
                "Name": "pedrikakis",
                "FuelLevel": 885,
                "SpaceUsage": {
                    "TotalCapacity": 25000,
                    "FreeSpace": 6682,
                    "Crew": 4170,
                    "Cargo": 14148,
                },
            },
            {
                "timestamp": "2026-11-28T03:26:04Z",
                "event": "CarrierLocation",
                "CarrierID": 3713809664,
                "StarSystem": "To Sys",
                "SystemAddress": 222,
                "BodyID": 2,
            },
            {
                "timestamp": "2026-11-28T03:27:00Z",
                "event": "Location",
                "StarSystem": "To Sys",
                "SystemAddress": 222,
                "StarPos": [11658.62500, 194.78125, 14201.31250],
            },
        ]
        path = journals / "Journal.2026-11-28T120000.01.log"
        path.write_text("\n".join(json.dumps(row) for row in lines) + "\n", encoding="utf-8")

        store = CarrierFuelStore(root / "carrier.json")
        # устаревший снимок до прыжка
        store.data = {
            "id": 3713809664,
            "callsign": "GHY-7TZ",
            "name": "pedrikakis",
            "fuel": 885.0,
            "capacity": 1000.0,
            "cargo_used": 18318.0,
            "system": "From Sys",
            "address": 111,
            "updated": 1.0,
        }
        store.save()
        self.assertTrue(store.reconcile_from_journals(journals))
        self.assertEqual(store.data["fuel"], 771.0)
        self.assertEqual(store.data["system"], "To Sys")

        # повторная сверка не списывает второй раз
        self.assertFalse(store.reconcile_from_journals(journals))
        self.assertEqual(store.data["fuel"], 771.0)


if __name__ == "__main__":
    unittest.main()
