"""Carrier route: локальный plotter + Spansh разбор + вкладка Summary."""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("EDHUD_LANG", "ru")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from edhud import carrierplot, carrierroute  # noqa: E402
from edhud.model import GameState  # noqa: E402

from fakecatalog import offline_catalog  # noqa: E402


SAMPLE_RESULT = {
    "jumps": [
        {
            "name": "Sol",
            "distance": 0,
            "distance_to_destination": 100.0,
            "fuel_in_tank": 1000,
            "fuel_used": 0,
            "has_icy_ring": False,
            "id64": "10477373803",
            "is_desired_destination": 0,
            "must_restock": 0,
            "restock_amount": 0,
            "x": 0,
            "y": 0,
            "z": 0,
        },
        {
            "name": "Way Point",
            "distance": 480.5,
            "distance_to_destination": 40.0,
            "fuel_in_tank": 120,
            "fuel_used": 880,
            "has_icy_ring": True,
            "id64": "11",
            "is_desired_destination": 0,
            "must_restock": 1,
            "restock_amount": 700,
            "x": 100,
            "y": 0,
            "z": 0,
        },
        {
            "name": "Alpha Centauri",
            "distance": 40.0,
            "distance_to_destination": 0,
            "fuel_in_tank": 800,
            "fuel_used": 20,
            "has_icy_ring": False,
            "id64": "1178708478315",
            "is_desired_destination": 1,
            "must_restock": 0,
            "restock_amount": 0,
            "x": 3.0,
            "y": 0,
            "z": 3.0,
        },
    ]
}


class CarrierRouteParseTests(unittest.TestCase):
    def test_parse_jumps_and_route(self) -> None:
        parsed = carrierroute.parse_carrier_result(SAMPLE_RESULT)
        self.assertEqual(len(parsed.jumps), 3)
        self.assertEqual(parsed.jumps[0].name, "Sol")
        self.assertTrue(parsed.jumps[1].must_restock)
        self.assertEqual(parsed.restock_stops, 1)
        self.assertAlmostEqual(parsed.total_fuel, 900.0)

        route = carrierroute.route_from_carrier_result(parsed)
        self.assertEqual(route.source, "carrier")
        self.assertTrue(route.locked)
        self.assertEqual([hop.system for hop in route.hops], ["Sol", "Way Point", "Alpha Centauri"])
        self.assertEqual(route.hops[0].jumps, 0)
        self.assertEqual(route.hops[1].jumps, 1)
        self.assertEqual(route.hops[1].address, 11)

    def test_destinations_text_splits(self) -> None:
        self.assertEqual(
            carrierroute._destinations_text("A, B\nC;D"),
            "A,B,C,D",
        )

    def test_spansh_http_error_exposes_reason(self) -> None:
        err = carrierroute.SpanshHTTPError(
            500,
            {
                "error": "Unable to find route",
                "reason": "Could not resolve source Kyloalz ML-B c2-64",
            },
        )
        self.assertIn("Could not resolve source", str(err))
        self.assertEqual(err.code, 500)

    def test_fuel_over_tank_rejected(self) -> None:
        with self.assertRaises(RuntimeError) as raised:
            carrierroute.plot_carrier_route(
                "Sol",
                "Alpha Centauri",
                fuel_loaded=5000,
                calculate_starting_fuel=False,
            )
        self.assertIn("1000", str(raised.exception))


class CarrierRoutePersistTests(unittest.TestCase):
    def test_jump_roundtrip_and_reached(self) -> None:
        jump = carrierroute.CarrierJump(
            name="Alpha",
            distance=10.0,
            fuel_used=5.0,
            fuel_in_tank=900.0,
            address=11,
            star_pos=(1.0, 2.0, 3.0),
            is_destination=False,
        )
        raw = jump.to_dict()
        back = carrierroute.CarrierJump.from_raw(raw)
        assert back is not None
        self.assertEqual(back.name, "Alpha")
        self.assertEqual(back.address, 11)
        self.assertEqual(back.star_pos, (1.0, 2.0, 3.0))

        result = carrierroute.CarrierRouteResult(
            jumps=[
                carrierroute.CarrierJump(name="Start", address=1),
                carrierroute.CarrierJump(name="End", address=2, is_destination=True),
            ],
            raw={"engine": "local"},
        )
        payload = result.to_persist()
        restored = carrierroute.CarrierRouteResult.from_persist(payload)
        assert restored is not None
        self.assertEqual([j.name for j in restored.jumps], ["Start", "End"])
        self.assertFalse(
            carrierroute.carrier_reached_destination(restored.jumps, system="Start", address=1)
        )
        self.assertTrue(
            carrierroute.carrier_reached_destination(restored.jumps, system="End", address=2)
        )
        self.assertTrue(
            carrierroute.carrier_reached_destination(restored.jumps, system="end", address=None)
        )

    def test_store_file_roundtrip(self) -> None:
        import tempfile
        from pathlib import Path
        from unittest import mock

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "carrier_route.json"
            with mock.patch.object(carrierroute, "carrier_route_path", return_value=path):
                payload = {
                    "version": 1,
                    "source": "A",
                    "destinations": "B",
                    "jumps": [
                        {"name": "A", "distance": 0, "id64": 1},
                        {"name": "B", "distance": 100, "id64": 2, "is_desired_destination": 1},
                    ],
                }
                self.assertTrue(carrierroute.save_carrier_route_persist(payload))
                loaded = carrierroute.load_carrier_route_persist()
                self.assertEqual(loaded["source"], "A")
                carrierroute.clear_carrier_route_persist()
                self.assertFalse(path.exists())


class CarrierLocalPlotTests(unittest.TestCase):
    def test_kyloalz_local_route(self) -> None:
        with offline_catalog():
            result = carrierroute.plot_carrier_route(
                "Kyloalz ML-B c2-64",
                "Kyloalz BH-U b49-7",
                engine="local",
                calculate_starting_fuel=True,
            )
        self.assertGreaterEqual(len(result.jumps), 2)
        self.assertEqual(result.jumps[0].name, "Kyloalz ML-B c2-64")
        self.assertEqual(result.jumps[-1].name, "Kyloalz BH-U b49-7")
        self.assertTrue(result.jumps[-1].is_destination)
        for jump in result.jumps[1:]:
            self.assertLessEqual(jump.distance, carrierplot.MAX_JUMP_LY + 1e-3)
        self.assertGreater(result.total_fuel, 0.0)
        self.assertEqual(result.raw.get("engine"), "local")

    def test_sol_known_position(self) -> None:
        node = carrierplot.resolve_system("Sol")
        self.assertAlmostEqual(node.pos[0], 0.0)
        self.assertAlmostEqual(node.pos[1], 0.0)
        self.assertAlmostEqual(node.pos[2], 0.0)


class CarrierRouteTabTests(unittest.TestCase):
    def setUp(self) -> None:
        import tkinter as tk

        from edhud.mainwindow import MainWindow

        self.root = tk.Tk()
        self.root.withdraw()
        self.window = MainWindow(self.root)
        self.state = GameState()
        self.state.system.address = 1
        self.state.system.name = "Here"
        self.state.carrier.system = "Carrier Home"
        self.state.carrier.fuel_level = 850.0
        self.state.carrier.cargo_used = 1200.0
        self.state.view_tab = "bodies"

    def tearDown(self) -> None:
        self.window.destroy()
        self.root.destroy()

    def test_tab_exists_after_mining_and_prefills(self) -> None:
        w = self.window
        tabs = list(w.nb.tabs())
        mining = str(w.tab_mining)
        carrier = str(w.tab_carrier)
        self.assertIn(mining, tabs)
        self.assertIn(carrier, tabs)
        self.assertEqual(tabs.index(carrier), tabs.index(mining) + 1)

        w.update_state(self.state)
        w.nb.select(w.tab_carrier)
        w.win.update()
        w._on_tab_changed()
        self.assertEqual(w._shown_tab, "carrier")
        self.assertEqual(w.carrier_tab.source.get(), "Carrier Home")
        self.assertEqual(w.carrier_tab.fuel.get(), "850")
        self.assertEqual(w.carrier_tab.used.get(), "1200")
        self.assertFalse(w.carrier_tab.spansh_var.get())
        from edhud.i18n import t

        self.assertTrue(hasattr(w.carrier_tab, "_copy_tip"))
        self.assertEqual(t("carrier.copy_tip"), "Двойной клик — копирование системы в буфер")

    def test_fuel_field_follows_jump_and_deposit(self) -> None:
        """Бак трития в Carrier route сам обновляется после списания/доната."""
        w = self.window
        w.update_state(self.state)
        w.nb.select(w.tab_carrier)
        w.win.update()
        w._on_tab_changed()
        self.assertEqual(w.carrier_tab.fuel.get(), "850")

        # ручной ввод не должен мешать последующему обновлению из журнала
        w.carrier_tab.fuel.delete(0, "end")
        w.carrier_tab.fuel.insert(0, "999")
        w.carrier_tab._mark_fuel()
        self.assertTrue(w.carrier_tab._fuel_touched)

        self.state.carrier.fuel_level = 777.0  # прыжок списал / донат
        w.update_state(self.state)
        self.assertEqual(w.carrier_tab.fuel.get(), "777")
        self.assertFalse(w.carrier_tab._fuel_touched)

        self.state.carrier.fuel_level = 900.0  # CarrierDepositFuel
        w.update_state(self.state)
        self.assertEqual(w.carrier_tab.fuel.get(), "900")

    def test_column_widths_from_config(self) -> None:
        import tkinter as tk

        from edhud.carrierrouteui import CarrierRouteTab
        from edhud.config import Config

        root = tk.Tk()
        root.withdraw()
        try:
            cfg = Config(carrier_columns={"system": 260, "note": 200, "bogus": 99})
            tab = CarrierRouteTab(
                root,
                colors={
                    "bg": "#000",
                    "panel": "#111",
                    "text": "#eee",
                    "muted": "#888",
                    "fg": "#fff",
                    "sel": "#222",
                    "row": "#111",
                    "warn": "#ff0",
                    "accent": "#0ff",
                    "ok": "#0f0",
                },
                ui_family="Segoe UI",
                ui_size=10,
                cfg=cfg,
            )
            self.assertEqual(tab._column_widths["system"], 260)
            self.assertEqual(tab._column_widths["note"], 200)
            self.assertNotIn("bogus", tab._column_widths)
            self.assertEqual(int(tab.tree.column("system", "width")), 260)
        finally:
            root.destroy()

    def test_restore_and_complete_clears(self) -> None:
        w = self.window
        cleared: list = []
        w.carrier_tab.on_persist = cleared.append
        ok = w.carrier_tab.restore(
            {
                "source": "Carrier Home",
                "destinations": "Far Away",
                "jumps": [
                    {"name": "Carrier Home", "distance": 0, "id64": 1},
                    {
                        "name": "Far Away",
                        "distance": 400,
                        "id64": 2,
                        "is_desired_destination": 1,
                        "fuel_used": 50,
                    },
                ],
            }
        )
        self.assertTrue(ok)
        self.assertEqual(len(w.carrier_tab._jumps), 2)
        self.assertEqual(w.carrier_tab.source.get(), "Carrier Home")
        self.assertEqual(w.carrier_tab.dest.get(), "Far Away")

        self.state.carrier.system = "Far Away"
        self.state.carrier.address = 2
        w.carrier_tab.set_state(self.state)
        self.assertEqual(w.carrier_tab._jumps, [])
        self.assertEqual(cleared[-1], None)

    def test_manual_carrier_tab_survives_ticks(self) -> None:
        w = self.window
        w.update_state(self.state)
        w.nb.select(w.tab_carrier)
        w.win.update()
        w._on_tab_changed()
        w.update_state(self.state)
        w.win.update()
        self.assertEqual(w.nb.select(), str(w.tab_carrier))


if __name__ == "__main__":
    unittest.main()
