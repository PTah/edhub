# Created by nc.ai on Papasha 2026-12-08
"""LaunchSRV / Status SRV-биты / Cargo.json / Loadout.Modules."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("EDHUD_LANG", "ru")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from edhud.config import Config  # noqa: E402
from edhud.hudmodel import _body_row  # noqa: E402
from edhud.journal import JournalWatcher  # noqa: E402
from edhud.model import (  # noqa: E402
    FLAG_IN_SRV,
    FLAG_SRV_DRIVE_ASSIST,
    FLAG_SRV_HANDBRAKE,
    Body,
    GameState,
    loadout_has_mining_laser,
    loadout_has_mining_tools,
    loadout_has_vehicle_hangar,
    srv_type_label,
)


class SrvTypeTests(unittest.TestCase):
    def test_labels(self) -> None:
        self.assertEqual(srv_type_label("mev_rhino", "SRV Rhino"), "Rhino")
        self.assertEqual(srv_type_label("testbuggy", "SRV Scarab"), "Scarab")
        self.assertEqual(srv_type_label("combat_multicrew_srv_01"), "Scorpion")
        self.assertEqual(srv_type_label("custom_x", "SRV Custom"), "Custom")

    def test_launch_and_dock(self) -> None:
        state = GameState()
        state.apply(
            {
                "event": "LaunchSRV",
                "SRVType": "mev_rhino",
                "SRVType_Localised": "SRV Rhino",
                "PlayerControlled": True,
            }
        )
        self.assertEqual(state.mode, "SRV")
        self.assertEqual(state.srv_type, "mev_rhino")
        self.assertEqual(state.srv_label, "Rhino")
        state.apply({"event": "DockSRV", "SRVType": "mev_rhino", "SRVType_Localised": "SRV Rhino"})
        self.assertEqual(state.mode, "Ship")
        self.assertEqual(state.srv_label, "Rhino")

    def test_hud_shows_rhino_tag(self) -> None:
        state = GameState()
        state.system.bodies[1] = Body(body_id=1, name="Sol 3", planet_class="Rocky body")
        state.current_body_id = 1
        state.apply({"event": "LaunchSRV", "SRVType": "mev_rhino", "SRVType_Localised": "SRV Rhino"})
        state.apply_status(
            {
                "Flags": FLAG_IN_SRV | (1 << 21),
                "GuiFocus": 0,
                "BodyName": "Sol 3",
                "BodyID": 1,
                "Latitude": 1.0,
                "Longitude": 2.0,
            }
        )
        text = "".join(str(seg.text) for seg in _body_row(state, Config()).segments)
        self.assertIn("[Rhino]", text)


class StatusSrvBitsTests(unittest.TestCase):
    def test_pips_firegroup_and_srv_bits(self) -> None:
        state = GameState()
        state.apply_status(
            {
                "Flags": FLAG_IN_SRV | FLAG_SRV_HANDBRAKE | FLAG_SRV_DRIVE_ASSIST,
                "Pips": [2, 8, 2],
                "FireGroup": 1,
                "Fuel": {"FuelMain": 0.0, "FuelReservoir": 0.42},
                "GuiFocus": 0,
            }
        )
        st = state.status
        self.assertEqual(st.pips, (2, 8, 2))
        self.assertEqual(st.fire_group, 1)
        self.assertTrue(st.srv)
        self.assertTrue(st.srv_handbrake)
        self.assertTrue(st.srv_drive_assist)
        self.assertFalse(st.srv_turret)
        self.assertAlmostEqual(st.fuel_reserve, 0.42)
        self.assertEqual(state.mode, "SRV")


class LoadoutModulesTests(unittest.TestCase):
    def test_helpers(self) -> None:
        modules = [
            {"Slot": "Size4Int", "Item": "Int_BuggyBay_Size4_Class1", "On": True, "Priority": 1},
            {"Slot": "TinyHardpoint1", "Item": "Hpt_MiningLaser_Fixed_Small", "On": True, "Priority": 1},
            {"Slot": "TinyHardpoint2", "Item": "Hpt_Mining_AbrBlstr_Fixed_Small", "On": True, "Priority": 2},
        ]
        self.assertTrue(loadout_has_vehicle_hangar(modules))
        self.assertTrue(loadout_has_mining_laser(modules))
        self.assertTrue(loadout_has_mining_tools(modules))
        self.assertFalse(loadout_has_vehicle_hangar([]))
        self.assertFalse(loadout_has_mining_laser([{"Item": "Hpt_PulseLaser_Fixed_Small"}]))

    def test_loadout_event(self) -> None:
        state = GameState()
        state.apply(
            {
                "event": "Loadout",
                "Ship": "type9",
                "ShipName": "Hauler",
                "MaxJumpRange": 32.5,
                "CargoCapacity": 500,
                "Modules": [
                    {"Item": "Int_BuggyBay_Size6_Class1"},
                    {"Item": "Hpt_MiningLaser_Turret_Medium"},
                ],
            }
        )
        self.assertEqual(state.jump_range, 32.5)
        self.assertEqual(state.cargo_capacity, 500)
        self.assertTrue(state.has_vehicle_hangar)
        self.assertTrue(state.has_mining_laser)
        self.assertTrue(state.has_mining_tools)


class CargoJsonTests(unittest.TestCase):
    def test_reads_cargo_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            payload = {
                "timestamp": "2026-12-08T10:00:00Z",
                "event": "Cargo",
                "Vessel": "Ship",
                "Count": 12,
                "Inventory": [
                    {"Name": "tritium", "Name_Localised": "Tritium", "Count": 8},
                    {"Name": "water", "Name_Localised": "Water", "Count": 4},
                ],
            }
            (folder / "Cargo.json").write_text(json.dumps(payload), encoding="utf-8")
            state = GameState()
            watcher = JournalWatcher(folder, state, replay=False)
            watcher.read_cargo()
            self.assertEqual(state.mining.cargo, 12)
            self.assertEqual(state.mining.cargo_items.get("Tritium"), 8)
            self.assertEqual(state.mining.cargo_items.get("Water"), 4)

    def test_empty_cargo_json_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "Cargo.json").write_bytes(b"")
            state = GameState()
            watcher = JournalWatcher(folder, state, replay=False)
            watcher.read_cargo()
            self.assertEqual(state.mining.cargo, 0)


if __name__ == "__main__":
    unittest.main()
