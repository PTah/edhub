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

        # повторно журналы не читаем — значение уже есть
        self.assertFalse(store.find_in_journals(journals))


if __name__ == "__main__":
    unittest.main()
