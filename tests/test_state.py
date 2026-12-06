# Edited by nc.ai 0.8.8.0 on macbook 2026-10-17 20:13:56
# Edited by nc.ai 1.2.11 on Papasha 2026-11-14 19:10:31
# Edited by nc.ai 1.2.15 on new-admin-pc 2026-11-17 16:26:45
# Edited by nc.ai 1.2.15 on Papasha 2026-11-21 11:46:28
"""Тесты конвейера: журнал -> состояние -> HUD, кэш систем, залоченный маршрут."""
from __future__ import annotations

import os

os.environ.setdefault("EDHUD_LANG", "ru")

import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from edhud import demo, hudmodel, journal  # noqa: E402
from edhud.config import Config  # noqa: E402
from edhud.model import Body, GameState, Organic, System, surface_distance  # noqa: E402
from edhud.route import Route  # noqa: E402
from edhud.store import SystemStore  # noqa: E402


class JournalPipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.tmp.name)
        demo.write_all(cls.folder)
        cls.state = journal.load_snapshot(cls.folder)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp.cleanup()

    def test_commander_and_ship(self):
        self.assertEqual(self.state.cmdr, "JAMESON")
        self.assertEqual(self.state.ship, "Anaconda")

    def test_system(self):
        self.assertEqual(self.state.system.name, "Synuefe GG-O c22-4")
        self.assertEqual(self.state.system.address, 3932277477892)
        self.assertEqual(len(self.state.system.bodies), 2)

    def test_route_from_files_and_events(self):
        route = self.state.route
        self.assertEqual(route.hops[0].system, "Synuefe EN-H d11-97")
        self.assertEqual(route.remaining(self.state.system.name), 2)

    def test_bio_signals_and_genuses(self):
        body = self.state.system.body(1)
        assert body is not None
        self.assertTrue(body.landable)
        self.assertEqual(body.bio_signals, 2)
        self.assertEqual(len(body.genuses), 2)
        self.assertTrue(body.dss_scanned)

    def test_organic_progress(self):
        body = self.state.system.body(1)
        organelles = list(body.organisms.values())
        self.assertEqual(len(organelles), 2)
        bacterium = next(o for o in organelles if "Bacterial" in (o.genus or ""))
        self.assertEqual(bacterium.samples, 2)
        self.assertFalse(bacterium.analysed)
        fungus = next(o for o in organelles if "Fungoids" in (o.genus or ""))
        self.assertTrue(fungus.analysed)
        self.assertEqual(fungus.variant_short, "Gold")
        self.assertGreater(fungus.reward, 0)

    def test_colony_distance(self):
        state = self.state
        organic = state.active_organic()
        assert organic is not None
        # при живом игре позиция пробы берётся из Status.json в момент сканирования
        last_lat, last_lon = 12.36, -45.70
        organic.sample_pos = [(last_lat, last_lon)]
        state.apply_status(
            {
                "Flags": (1 << 1) | (1 << 21),
                "Latitude": last_lat + 0.01,
                "Longitude": last_lon,
                "PlanetRadius": 6_100_000.0,
                "BodyID": 1,
                "BodyName": "Synuefe GG-O c22-4 1",
                "Fuel": {"FuelMain": 20.0},
            }
        )
        colony = state.colony_distance()
        assert colony is not None
        dist, need = colony
        expected = surface_distance(last_lat + 0.01, last_lon, last_lat, last_lon, 6_100_000.0)
        self.assertAlmostEqual(dist, expected, places=1)
        self.assertGreater(need, 0)

    def test_hud_rows(self):
        cfg = Config()
        view = hudmodel.build_view(self.state, cfg, expanded=True)
        route_row, body_row = view.route_row.text, view.body_row.text
        self.assertIn("МАРШРУТ", route_row)
        self.assertIn("HIP 36601", route_row)
        self.assertIn("осталось 2 прыжка", route_row)
        self.assertIn("ТЕЛО", body_row)
        self.assertIn("БИО", body_row)
        detail = "\n".join(row.text for row in view.detail)
        self.assertIn("Bacterium Cerbrus", detail)
        self.assertTrue(view.progress[1] > 0)
        self.assertGreaterEqual(len(view.dots), 1)

    def test_hud_star_label_instead_of_body(self):
        state = GameState()
        state.system.name = "Blu Thua UJ-K b37-0"
        state.system.body_count = 16
        empty = hudmodel.build_view(state, Config()).body_row.text
        self.assertTrue(empty.startswith("ЗВЕЗДА "))
        self.assertIn("тел 16", empty)
        self.assertNotIn("ТЕЛО", empty)

        state.system.bodies[0] = Body(
            body_id=0, name="Blu Thua UJ-K b37-0", is_star=True, star_type="M"
        )
        state.current_body_id = 0
        star = hudmodel.build_view(state, Config()).body_row.text
        self.assertTrue(star.startswith("ЗВЕЗДА "))
        self.assertIn(" · M", star)
        self.assertNotIn("БИО", star)

    def test_hud_gas_giant_hides_bio(self):
        state = GameState()
        state.system.name = "Test"
        state.system.bodies[3] = Body(
            body_id=3,
            name="Test 3",
            planet_class="Sudarsky class I gas giant",
        )
        state.current_body_id = 3
        text = hudmodel.build_view(state, Config()).body_row.text
        self.assertTrue(text.startswith("ТЕЛО "), text)
        self.assertIn("gas giant", text.lower())
        self.assertNotIn("БИО", text)

    def test_hud_body_shows_star_while_jumping(self):
        """В гиперпрыжке — звезда системы отлёта, не залипшая планета из Status.BodyID."""
        from edhud.model import FLAG_FSD_JUMP

        state = GameState()
        state.system.name = "Syraluia BV-P d5-110"
        state.system.address = 1
        state.system.bodies[0] = Body(
            body_id=0, name="Syraluia BV-P d5-110", is_star=True, star_type="K"
        )
        state.system.bodies[4] = Body(
            body_id=4,
            name="Syraluia BV-P d5-110 A 4 d",
            planet_class="Rocky body",
            landable=True,
            dss_scanned=True,
        )
        state.apply(
            {
                "event": "StartJump",
                "JumpType": "Hyperspace",
                "StarSystem": "Syraluia KC-C c13-7",
                "SystemAddress": 2,
            }
        )
        state.apply_status(
            {
                "Flags": FLAG_FSD_JUMP,
                "BodyID": 4,
                "BodyName": "Syraluia BV-P d5-110 A 4 d",
                "Destination": {"System": 2, "Body": 0, "Name": "Syraluia KC-C c13-7"},
            }
        )
        self.assertTrue(state.jumping_away)
        text = hudmodel.build_view(state, Config()).body_row.text
        self.assertTrue(text.startswith("ЗВЕЗДА "), text)
        self.assertIn("Syraluia BV-P d5-110", text)
        self.assertNotIn("A 4 d", text)
        self.assertNotIn("Rocky", text)

    def test_cache_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = SystemStore(Path(tmp))
            self.assertTrue(store.save(self.state.system))
            loaded = store.load(self.state.system.address, self.state.system.name)
            assert loaded is not None
            self.assertEqual(len(loaded.bodies), len(self.state.system.bodies))
            body = loaded.body(1)
            assert body is not None
            self.assertEqual(body.bio_signals, 2)
            self.assertEqual(body.atmosphere_type, "Neon")

    def test_cache_merge_restores_sample_pos_after_journal_replay(self):
        """После рестарта журнал поднимает пробы без координат — кэш должен их вернуть."""
        with tempfile.TemporaryDirectory() as tmp:
            store = SystemStore(Path(tmp))
            live = GameState()
            live.system.address = 42
            live.system.name = "CacheSys"
            body = Body(body_id=6, name="CacheSys 5", bio_signals=2, signals_local=True)
            organic = Organic(
                key="$Codex_Ent_Stratum_07_Name;",
                genus="$Codex_Ent_Stratum_Genus_Name;",
                species="$Codex_Ent_Stratum_07_Name;",
                genus_local="Stratum",
                samples=1,
                sample_pos=[(-9.4, 93.58)],
            )
            body.organisms[organic.key] = organic
            live.system.bodies[6] = body
            self.assertTrue(store.save(live.system))

            # как после replay: ScanOrganic без Status → samples есть, координат нет
            restarted = GameState()
            restarted.system.address = 42
            restarted.system.name = "CacheSys"
            restarted.apply(
                {
                    "event": "ScanOrganic",
                    "ScanType": "Log",
                    "Genus": "$Codex_Ent_Stratum_Genus_Name;",
                    "Genus_Localised": "Stratum",
                    "Species": "$Codex_Ent_Stratum_07_Name;",
                    "Species_Localised": "Stratum Tectonicas",
                    "SystemAddress": 42,
                    "Body": 6,
                }
            )
            replay_body = restarted.system.bodies[6]
            self.assertEqual(replay_body.organisms[organic.key].samples, 1)
            self.assertEqual(replay_body.organisms[organic.key].sample_pos, [])

            cached = store.load(42, "CacheSys")
            assert cached is not None
            restarted.system.merge_from(cached)
            restored = restarted.system.bodies[6].organisms[organic.key]
            self.assertEqual(restored.sample_pos, [(-9.4, 93.58)])
            restarted.apply_status(
                {
                    "Latitude": -9.39,
                    "Longitude": 93.59,
                    "Heading": 10.0,
                    "PlanetRadius": 6_000_000.0,
                    "BodyID": 6,
                    "Flags": 1 << 24,
                }
            )
            radar = restarted.radar_view()
            self.assertIsNotNone(radar)
            assert radar is not None
            self.assertTrue(any(blip.kind == "sample" for blip in radar.blips))

    def test_locked_route_is_not_overwritten(self):
        state = GameState()
        watcher = journal.JournalWatcher(self.folder, state)
        state.route = Route.from_names(["Sol", "Alpha"])
        state.route.locked = True
        watcher.read_navroute()
        self.assertEqual([h.system for h in state.route.hops], ["Sol", "Alpha"])

    def _sphere_vs_navroute(self, destination: str, newer: bool) -> list[str]:
        import json
        import os
        import time

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = folder / "NavRoute.json"
            path.write_text(
                json.dumps(
                    {
                        "event": "NavRoute",
                        "Route": [
                            {"StarSystem": "Sol", "SystemAddress": 1, "StarPos": [0, 0, 0], "StarClass": "G"},
                            {"StarSystem": destination, "SystemAddress": 9, "StarPos": [0, 0, 9], "StarClass": "K"},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            state = GameState()
            state.route = Route.from_names(["Sol", "Alpha", "Beta", "Sol"], source="sphere")
            stamp = state.route.loaded_at + (60 if newer else -60)
            os.utime(path, (stamp, stamp))
            watcher = journal.JournalWatcher(folder, state)
            watcher.read_navroute()
            return [h.system for h in state.route.hops]

    def test_sphere_route_yields_to_new_game_route(self):
        """Новый маршрут из игры с целью вне обхода шара заменяет обход."""
        self.assertEqual(self._sphere_vs_navroute("Far Away", newer=True), ["Sol", "Far Away"])

    def test_sphere_route_kept_for_hop_inside_tour(self):
        """Прокладка до следующей системы шара обход не заменяет."""
        self.assertEqual(
            self._sphere_vs_navroute("Beta", newer=True), ["Sol", "Alpha", "Beta", "Sol"]
        )

    def test_sphere_route_kept_for_stale_navroute(self):
        """NavRoute.json старше загрузки обхода — игнорируем."""
        self.assertEqual(
            self._sphere_vs_navroute("Far Away", newer=False), ["Sol", "Alpha", "Beta", "Sol"]
        )

    def test_session_values(self):
        # демо: скан тел + DSS по телу 1 → сессия считает и скан, и картографию
        self.assertGreater(self.state.session_scan_value, 0)
        self.assertGreater(self.state.session_map_value, 0)
        self.assertGreater(self.state.session_organic_estimate, 0)

    def test_hud_value_rows(self):
        view = hudmodel.build_view(self.state, Config(), expanded=True)
        detail = "\n".join(row.text for row in view.detail)
        self.assertIn("стоимость:", detail)
        self.assertIn("система:", detail)
        self.assertIn("сессия:", detail)
        self.assertIn("скан", detail)
        self.assertIn("×2.6", view.body_row.text + detail)

    def test_remote_bodies_are_merged(self):
        from edhud import remote
        from edhud.model import Body, System

        state = GameState()
        state.system = System(address=123, name="Test")
        state.system.bodies[1] = Body(body_id=1, name="Test 1", landable=True)
        parsed = remote._parse_spansh(  # noqa: SLF001
            "Test",
            {
                "results": [
                    {
                        "body_id": 1,
                        "name": "Test 1",
                        "type": "Planet",
                        "subtype": "Icy world",
                        "is_landable": True,
                        "signals": [{"count": 2, "name": "Biological"}],
                    },
                    {"body_id": 2, "name": "Test 2", "type": "Star", "subtype": "K Star"},
                ]
            },
        )
        added = remote.merge_into_system(state.system, parsed)
        self.assertEqual(added, 1)
        state.current_body_id = 1
        view = hudmodel.build_view(state, Config())
        # чужие сигналы в таблице есть, на HUD по умолчанию спрятаны
        self.assertNotIn("БИО 2", view.body_row.text)
        self.assertIn("БИО ?", view.body_row.text)
        self.assertEqual(state.system.body(1).bio_signals, 2)
        shown = Config()
        shown.show_remote_bio = True
        view = hudmodel.build_view(state, shown)
        self.assertIn("БИО 2", view.body_row.text)

        state.current_body_id = 2
        view = hudmodel.build_view(state, Config())
        self.assertIn("[spansh]", view.body_row.text)  # тело добавлено из Spansh
        self.assertTrue(view.body_row.text.startswith("ЗВЕЗДА "))
        self.assertIn(" · K", view.body_row.text)
        star = state.system.body(2)
        assert star is not None
        self.assertTrue(star.remote)
        self.assertTrue(star.is_star)

    def test_hud_hides_other_commanders_bio_list(self):
        """Список «био в системе» на верхнем HUD — только свои сигналы, пока настройка выкл."""
        state = GameState()
        state.system = System(address=9, name="List")
        state.system.bodies[1] = Body(
            body_id=1,
            name="List 1",
            bio_signals=1,
            signals_known=True,
            signals_local=True,
            distance_ls=10,
        )
        state.system.bodies[2] = Body(
            body_id=2,
            name="List 2",
            bio_signals=4,
            signals_known=True,
            signals_local=False,
            remote=True,
            source="EDSM",
            distance_ls=40,
        )
        state.current_body_id = 1
        hidden_view = hudmodel.build_view(state, Config(), expanded=True)
        self.assertIn("БИО 1", hidden_view.body_row.text)
        hidden = "\n".join(row.text for row in hidden_view.detail)
        self.assertNotIn("List 2", hidden)
        self.assertNotIn("био в системе", hidden)

        cfg = Config()
        cfg.show_remote_bio = True
        shown = "\n".join(row.text for row in hudmodel.build_view(state, cfg, expanded=True).detail)
        self.assertIn("био в системе", shown)
        self.assertIn("List 2", shown)
        self.assertIn("4 сигн.", shown)

    def test_first_logged_payout(self):
        body = self.state.system.body(1)
        organismes = list(body.organisms.values())
        bacter = next(o for o in organismes if o.genus and "Bacterial" in o.genus)
        self.assertFalse(bacter.was_logged)
        self.assertTrue(bacter.first_logged)
        self.assertEqual(bacter.payout, bacter.reward * 5)
        fungus = next(o for o in organismes if o.genus and "Fungoids" in o.genus)
        self.assertTrue(fungus.was_logged)
        self.assertFalse(fungus.first_logged)
        self.assertEqual(fungus.payout, fungus.reward)

    def test_sold_totals(self):
        # демо в конце продаёт данные: суммы из SellExplorationData/SellOrganicData
        self.assertGreater(self.state.session_organic_sold, 0)
        self.assertGreater(self.state.session_sold, 0)
        view = hudmodel.build_view(self.state, Config(), expanded=True)
        self.assertIn("продано", "\n".join(row.text for row in view.detail))

    def test_hud_first_logged_marker(self):
        view = hudmodel.build_view(self.state, Config(), expanded=True)
        detail = "\n".join(row.text for row in view.detail)
        self.assertIn("×5 First Logged", detail)

    def test_dump_lines(self):
        from edhud.app import dump

        lines = dump(self.folder)
        self.assertTrue(any("JAMESON" in line for line in lines))
        self.assertTrue(any("БИО" in line for line in lines))


class LegacyTests(unittest.TestCase):
    def test_legacy_version(self):
        state = GameState()
        state.apply({"event": "Fileheader", "part": 1, "gameversion": "3.8.0.400", "build": "r286858/r0 "})
        self.assertTrue(state.legacy)
        self.assertFalse(state.odyssey)
        view = hudmodel.build_view(state, Config(), expanded=True)
        self.assertIn("Legacy 3.8", view.body_row.text + "\n".join(r.text for r in view.detail))

    def test_live_version(self):
        state = GameState()
        state.apply({"event": "Fileheader", "part": 1, "gameversion": "4.9.0.100"})
        self.assertFalse(state.legacy)
        self.assertTrue(state.odyssey)

    def test_odyssey_bonus_changes_value(self):
        from edhud import values

        body = Body(
            body_id=1,
            name="Test",
            planet_class="Icy body",
            mass_em=0.9,
            was_discovered=True,
            was_mapped=True,
        )
        live = values.body_values(body, odyssey=True)
        legacy = values.body_values(body, odyssey=False)
        assert live is not None and legacy is not None
        self.assertGreater(live.mapped, legacy.mapped)
        self.assertEqual(live.scan, legacy.scan)

    def test_no_predictions_in_legacy(self):
        from edhud import hudmodel as hm

        state = GameState()
        state.legacy = True
        state.system = System(address=1, name="Test")
        state.system.bodies[0] = Body(body_id=0, name="A", star_type="K", is_star=True)
        state.system.bodies[1] = Body(
            body_id=1,
            name="Test 1",
            planet_class="Icy body",
            landable=True,
            mass_em=0.9,
            surface_gravity=5.6,
            surface_temp=118.0,
            surface_pressure=540.0,
            atmosphere="thin neon atmosphere",
            atmosphere_composition={"Neon": 100.0},
            materials={"Technetium": 0.7},
            parent_ids=[0],
        )
        state.current_body_id = 1
        cfg = Config()
        cfg.expanded = True
        view = hm.build_view(state, cfg, expanded=True)
        detail = "\n".join(row.text for row in view.detail)
        self.assertNotIn("предсказание:", detail)


class StatusTests(unittest.TestCase):
    def test_flags(self):
        state = GameState()
        state.apply_status(
            {
                "Flags": (1 << 4) | (1 << 19),
                "Fuel": {"FuelMain": 3.2, "FuelReserve": 0.5},
                "GuiFocus": 9,
            }
        )
        self.assertTrue(state.status.supercruise)
        self.assertTrue(state.status.low_fuel)
        self.assertAlmostEqual(state.status.fuel_main, 3.2)
        self.assertEqual(state.status.gui_focus, 9)
        self.assertFalse(state.status.docked)


class ScanOrganicBodyIdTests(unittest.TestCase):
    def test_scanorganic_body_int_does_not_break_hud(self):
        """ScanOrganic пишет Body как BodyID (число) без BodyName — имя не должно стать int."""
        from edhud.config import Config
        from edhud import hudmodel

        state = GameState()
        state.apply(
            {
                "event": "FSDJump",
                "StarSystem": "Test",
                "SystemAddress": 7,
                "StarPos": [0, 0, 0],
                "JumpDist": 10.0,
            }
        )
        state.apply(
            {
                "event": "Scan",
                "BodyID": 25,
                "BodyName": "Test 5",
                "PlanetClass": "Icy body",
                "Landable": True,
                "Radius": 6e6,
                "WasDiscovered": True,
                "WasMapped": False,
            }
        )
        state.apply(
            {
                "event": "ScanOrganic",
                "ScanType": "Log",
                "Genus": "$Codex_Ent_Fonticulus_Genus_Name;",
                "Genus_Localised": "Fonticulua",
                "Species": "$Codex_Ent_Fonticulus_01_Name;",
                "Species_Localised": "Fonticulua Segmentatus",
                "Body": 25,
                "SystemAddress": 7,
            }
        )
        body = state.system.bodies[25]
        self.assertIsInstance(body.name, str)
        self.assertEqual(body.name, "Test 5")
        view = hudmodel.build_view(state, Config(), expanded=True)
        self.assertTrue(any(isinstance(line, str) for line in view.plain()))
        self.assertIn("Test", view.plain()[0] + view.plain()[1])


class RouteFileTests(unittest.TestCase):
    def test_journal_navroute_without_list_reloads_file(self):
        """Игра пишет в журнал {"event":"NavRoute"} без Route, список — в NavRoute.json."""
        import json

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            payload = {
                "event": "NavRoute",
                "Route": [
                    {"StarSystem": "Sol", "SystemAddress": 1, "StarPos": [0, 0, 0], "StarClass": "G"},
                    {"StarSystem": "Alpha", "SystemAddress": 2, "StarPos": [0, 0, 10], "StarClass": "K"},
                ],
            }
            (folder / "NavRoute.json").write_text(json.dumps(payload), encoding="utf-8")
            (folder / "Journal.2026-11-01T000000.01.log").write_text("", encoding="utf-8")
            state = GameState()
            watcher = journal.JournalWatcher(folder, state, replay=True)
            watcher.read_navroute()
            self.assertEqual([h.system for h in state.route.hops], ["Sol", "Alpha"])

            with (folder / "Journal.2026-11-01T000000.01.log").open("a", encoding="utf-8") as handle:
                handle.write('{"event":"NavRoute"}\n')
            watcher.read_journal()
            self.assertTrue(state.navroute_stale)
            self.assertEqual([h.system for h in state.route.hops], ["Sol", "Alpha"])
            watcher.read_navroute()
            self.assertFalse(state.navroute_stale)
            self.assertEqual([h.system for h in state.route.hops], ["Sol", "Alpha"])

    def test_navroute_not_wiped_during_hyperspace(self):
        """Пока идёт гиперпрыжок — пустой/урезанный NavRoute не стирает hop'ы."""
        import json

        from edhud.model import FLAG_FSD_JUMP

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            payload = {
                "event": "NavRoute",
                "Route": [
                    {"StarSystem": "Sol", "SystemAddress": 1, "StarPos": [0, 0, 0], "StarClass": "G"},
                    {"StarSystem": "Alpha", "SystemAddress": 2, "StarPos": [0, 0, 10], "StarClass": "K"},
                ],
            }
            (folder / "NavRoute.json").write_text(json.dumps(payload), encoding="utf-8")
            (folder / "Journal.2026-11-01T000000.01.log").write_text("", encoding="utf-8")
            state = GameState()
            state.system.name = "Sol"
            state.system.address = 1
            watcher = journal.JournalWatcher(folder, state, replay=True)
            watcher.read_navroute()
            self.assertEqual(len(state.route.hops), 2)

            state.apply(
                {
                    "event": "StartJump",
                    "JumpType": "Hyperspace",
                    "StarSystem": "Alpha",
                    "SystemAddress": 2,
                }
            )
            state.apply_status({"Flags": FLAG_FSD_JUMP, "Destination": {"System": 2, "Name": "Alpha"}})
            self.assertTrue(state.jumping_away)

            (folder / "NavRoute.json").write_text(
                json.dumps({"event": "NavRoute", "Route": []}), encoding="utf-8"
            )
            watcher.read_navroute()
            self.assertEqual([h.system for h in state.route.hops], ["Sol", "Alpha"])

            state.apply({"event": "NavRouteClear"})
            self.assertEqual([h.system for h in state.route.hops], ["Sol", "Alpha"])

    def test_fsdjump_stamps_route_star_class(self):
        state = GameState()
        state.route = Route.from_names(["Sol", "Alpha", "Beta"])
        state.route.locked = True
        state.route.source = "sphere"
        state.apply(
            {
                "event": "FSDJump",
                "StarSystem": "Alpha",
                "SystemAddress": 2,
                "StarPos": [0, 0, 10],
                "JumpDist": 10,
                "StarClass": "K",
            }
        )
        self.assertEqual(state.route.hops[1].star_class, "K")
        self.assertIsNone(state.route.hops[0].star_class)


class FirstDiscoveryTests(unittest.TestCase):
    def _jump(self, state: GameState, name: str, address: int) -> None:
        state.apply(
            {
                "event": "FSDJump",
                "StarSystem": name,
                "SystemAddress": address,
                "StarPos": [0, 0, 0],
                "JumpDist": 20.0,
            }
        )

    def _star(self, state: GameState, name: str, address: int, discovered: bool) -> None:
        state.apply(
            {
                "event": "Scan",
                "ScanType": "AutoScan",
                "BodyName": name,
                "BodyID": 0,
                "StarSystem": name,
                "SystemAddress": address,
                "StarType": "M",
                "StellarMass": 0.3,
                "WasDiscovered": discovered,
                "WasMapped": False,
            }
        )

    def test_new_star_marks_system_and_session(self):
        state = GameState()
        self._jump(state, "New A", 1)
        self._star(state, "New A", 1, discovered=False)
        self.assertTrue(state.system.discovered_by_me)
        self.assertEqual(state.session_new_systems, 1)
        # повторный скан той же звезды не увеличивает счётчик
        self._star(state, "New A", 1, discovered=False)
        self.assertEqual(state.session_new_systems, 1)

        self._jump(state, "Known", 2)
        self._star(state, "Known", 2, discovered=True)
        self.assertFalse(state.system.discovered_by_me)
        self.assertEqual(state.session_new_systems, 1)

        self._jump(state, "New B", 3)
        # неоткрытая планета — это не «система открыта вами»
        state.apply(
            {
                "event": "Scan",
                "BodyName": "New B 1",
                "BodyID": 1,
                "SystemAddress": 3,
                "PlanetClass": "Icy body",
                "WasDiscovered": False,
            }
        )
        self.assertFalse(state.system.discovered_by_me)
        self._star(state, "New B", 3, discovered=False)
        self.assertTrue(state.system.discovered_by_me)
        self.assertEqual(state.session_new_systems, 2)

        view = hudmodel.build_view(state, Config(), expanded=True)
        detail = "\n".join(row.text for row in view.detail)
        self.assertIn("New B", detail)
        self.assertIn("открыта вами", detail)
        self.assertIn("новых систем: 2", detail)


class CarrierClickTests(unittest.TestCase):
    def test_carrier_label_includes_system(self):
        state = GameState()
        state.carrier.carrier_id = 1
        state.carrier.callsign = "GHY-7TZ"
        state.carrier.system = "Home Base"
        state.carrier.address = 1
        state.carrier.star_pos = (0, 0, 0)
        state.system.address = 2
        state.system.name = "Away"
        state.system.star_pos = (0, 0, 40)
        label = hudmodel._carrier_label(state)
        self.assertIsNotNone(label)
        self.assertTrue((label or "").startswith("Карриер"))
        self.assertIn("Home Base", label)
        self.assertIn("GHY-7TZ", label)

    def test_carrier_jump_pending_shown_in_header(self):
        import time
        import tkinter as tk

        from edhud.mainwindow import MainWindow

        state = GameState()
        state.carrier.carrier_id = 7
        state.carrier.callsign = "GHY-7TZ"
        state.carrier.system = "FromSys"
        state.apply(
            {
                "event": "CarrierJumpRequest",
                "CarrierID": 7,
                "SystemName": "ToSys",
                "SystemAddress": 99,
                "DepartureTime": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 600)),
            }
        )
        self.assertTrue(state.carrier.jump_pending)
        self.assertEqual(state.carrier.jump_from_system, "FromSys")
        label = hudmodel._carrier_label(state)
        self.assertIn("FromSys", label or "")
        self.assertIn("ToSys", label or "")
        self.assertNotIn("карриер карриер", (label or "").lower())
        copies = [part.copy for part in hudmodel._carrier_segments(state) if part.copy]
        self.assertEqual(copies, ["FromSys", "ToSys"])

        root = tk.Tk()
        root.withdraw()
        try:
            copied: list[str] = []
            window = MainWindow(root, on_copy_carrier=copied.append)
            window.update_state(state)
            text = window.carrier_header_text()
            self.assertIn("готовится прыгать", text)
            self.assertIn("FromSys", text)
            self.assertIn("ToSys", text)
            self.assertNotIn("Карриер карриер", text)
            self.assertEqual(window.lbl_carrier_hint.cget("text"), "")
            window._copy_carrier_name("FromSys")
            window._copy_carrier_name("ToSys")
            self.assertEqual(copied, ["FromSys", "ToSys"])
            window.destroy()
        finally:
            root.destroy()

    def test_carrier_header_not_duplicated(self):
        import tkinter as tk

        from edhud.mainwindow import MainWindow

        root = tk.Tk()
        root.withdraw()
        try:
            window = MainWindow(root)
            state = GameState()
            state.carrier.carrier_id = 1
            state.carrier.system = "Somewhere"
            state.carrier.star_pos = (0, 0, 0)
            state.system.star_pos = (0, 0, 40)
            state.system.address = 2
            window.update_state(state)
            text = window.lbl_carrier.cget("text")
            self.assertTrue(text.startswith("Карриер"))
            self.assertIn("Somewhere", text)
            self.assertNotIn("Карриер карриер", text)
            self.assertEqual(window.lbl_carrier_hint.cget("text"), "")
            window.destroy()
        finally:
            root.destroy()

    def test_carrier_cooldown_after_jump_shown_after_fuel(self):
        import time
        import tkinter as tk

        from edhud.carrier import CARRIER_JUMP_COOLDOWN_SEC
        from edhud.mainwindow import MainWindow

        state = GameState()
        state.carrier.carrier_id = 7
        state.carrier.callsign = "GHY-7TZ"
        state.carrier.system = "Home"
        state.carrier.fuel_level = 800.0
        state.carrier.fuel_capacity = 1000.0
        state.apply(
            {
                "event": "CarrierJump",
                "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "CarrierID": 7,
                "StationName": "GHY-7TZ",
                "StarSystem": "Away",
                "SystemAddress": 99,
                "BodyID": 0,
                "StarPos": [10, 0, 0],
            }
        )
        left = state.carrier.cooldown_remaining()
        self.assertIsNotNone(left)
        self.assertGreater(left, CARRIER_JUMP_COOLDOWN_SEC - 5)
        self.assertLessEqual(left, CARRIER_JUMP_COOLDOWN_SEC)

        root = tk.Tk()
        root.withdraw()
        try:
            window = MainWindow(root)
            window.update_state(state)
            info = window.lbl_carrier_info.cget("text")
            self.assertIn("тритий", info)
            self.assertIn("остывание", info)
            # остывание идёт сразу после трития
            self.assertLess(info.index("тритий"), info.index("остывание"))
            window.destroy()
        finally:
            root.destroy()

    def test_carrier_jump_cancel_does_not_arm_cooldown(self):
        state = GameState()
        state.carrier.carrier_id = 7
        state.carrier.system = "Home"
        state.apply(
            {
                "event": "CarrierJumpRequest",
                "CarrierID": 7,
                "SystemName": "Away",
                "SystemAddress": 2,
                "DepartureTime": time.strftime(
                    "%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 600)
                ),
            }
        )
        self.assertTrue(state.carrier.jump_pending)
        state.apply({"event": "CarrierJumpCancelled", "CarrierID": 7})
        self.assertFalse(state.carrier.jump_pending)
        self.assertIsNone(state.carrier.cooldown_remaining())

    def test_mainwindow_copies_system_on_double_click(self):
        import tkinter as tk

        from edhud.mainwindow import MainWindow

        copied: list[str] = []
        root = tk.Tk()
        root.withdraw()
        try:
            window = MainWindow(root, on_copy_system=copied.append, on_copy_carrier=copied.append)
            state = GameState()
            state.system.name = "Alpha Centauri"
            state.carrier.carrier_id = 7
            state.carrier.system = "Carrier Home"
            state.carrier.callsign = "ABC-123"
            window.update_state(state)
            window._on_system_double()
            window._on_carrier_double()
            self.assertEqual(copied, ["Alpha Centauri", "Carrier Home"])
            self.assertEqual(window.sphere_system.get(), "Alpha Centauri")
            carrier_text = window.lbl_carrier.cget("text")
            self.assertTrue(carrier_text.startswith("Карриер"))
            self.assertIn("ABC-123", carrier_text)
            self.assertIn("Carrier Home", carrier_text)
            self.assertNotIn("карриер карриер", carrier_text.lower())
            self.assertEqual(window.lbl_carrier_hint.cget("text"), "")
            # 3× Spansh из шапки убран; API plot_to_carrier остаётся
            plotted: list[int] = []
            window.on_plot_to_carrier = lambda: plotted.append(1)
            window._on_carrier_triple()
            self.assertEqual(plotted, [1])
            window.destroy()
        finally:
            root.destroy()


class RouteOpenedColumnTests(unittest.TestCase):
    def test_route_hop_shows_discoverer_or_ours(self):
        from edhud.mainwindow import ROUTE_COLUMNS, MainWindow
        from edhud.route import Route, RouteHop

        state = GameState()
        state.cmdr = "PapaTramp"
        state.route = Route(
            hops=[
                RouteHop(system="Home", star_class="K", discovered_by_me=True),
                RouteHop(system="Sol", star_class="G", discovered_by="Redfoxxx"),
                RouteHop(system="Unknown", star_class="M"),
            ]
        )
        state.note_system_discoverer("Home", None, by_me=True)
        state.sync_route_discoverers()
        self.assertEqual(state.route.hops[0].opened_label(), "Ваше открытие (PapaTramp)")
        self.assertEqual(state.route.hops[1].opened_label(), "Redfoxxx")
        self.assertEqual(state.route.hops[2].opened_label(), "—")

        import tkinter as tk

        root = tk.Tk()
        root.withdraw()
        try:
            window = MainWindow(root)
            window.update_state(state)
            window.win.update_idletasks()
            columns = {key: index for index, (key, *_rest) in enumerate(ROUTE_COLUMNS)}
            self.assertIn("opened", columns)
            self.assertIn("bodies", columns)
            box = window._route_inner.grid_slaves(row=0, column=columns["opened"])[0]
            label = box.winfo_children()[0]
            self.assertEqual(label.cget("text"), "Ваше открытие (PapaTramp)")
            # своё открытие — золотым, а не зелёным «ok»
            self.assertEqual(label.cget("fg").lower(), "#ffd700")
            box2 = window._route_inner.grid_slaves(row=1, column=columns["opened"])[0]
            self.assertEqual(box2.winfo_children()[0].cget("text"), "Redfoxxx")
            window.destroy()
        finally:
            root.destroy()

    def test_route_bodies_column_edsm_and_fss(self):
        from edhud.mainwindow import ROUTE_COLUMNS, MainWindow, _route_bodies_cell
        from edhud.route import Route, RouteHop

        hop = RouteHop(system="Sol", edsm_stars=1, edsm_planets=8, edsm_bodies=9)
        self.assertIn("★1", hop.bodies_label())
        self.assertIn("8п", hop.bodies_label())

        state = GameState()
        state.system.name = "Here"
        state.system.address = 1
        state.system.body_count = 15
        state.system.nonbody_count = 4
        state.system.fss_progress = 0.4
        state.system.bodies[1] = Body(body_id=1, name="Here A", star_type="M")
        state.system.bodies[2] = Body(body_id=2, name="Here 1", planet_class="Icy body")
        state.route = Route(
            hops=[
                RouteHop(system="Here", star_class="M"),
                RouteHop(system="Next", star_class="K", edsm_stars=2, edsm_planets=3),
            ]
        )
        here = _route_bodies_cell(state.route.hops[0], here=True, system=state.system)
        self.assertIn("2/15", here)
        self.assertIn("сигн.4", here)
        self.assertIn("FSS 40%", here)

        import tkinter as tk

        root = tk.Tk()
        root.withdraw()
        try:
            window = MainWindow(root)
            window.update_state(state)
            window.win.update_idletasks()
            columns = {key: index for index, (key, *_rest) in enumerate(ROUTE_COLUMNS)}
            box = window._route_inner.grid_slaves(row=1, column=columns["bodies"])[0]
            self.assertIn("★2", box.winfo_children()[0].cget("text"))
            window.destroy()
        finally:
            root.destroy()

    def test_scan_clears_remote_so_route_bodies_count_rises(self):
        """EDSM раньше Scan → remote=True; после своего Scan счётчик Route растёт."""
        from edhud.mainwindow import _route_bodies_cell
        from edhud.route import Route, RouteHop

        state = GameState()
        state.system.name = "Smojai CK-Y b2-0"
        state.system.address = 555
        state.system.body_count = 3
        for body_id, label in ((1, "A"), (3, "B"), (4, "C")):
            state.system.bodies[body_id] = Body(
                body_id=body_id,
                name=f"Smojai CK-Y b2-0 {label}",
                is_star=True,
                star_type="M",
                remote=True,
                source="EDSM",
            )
        state.route = Route(hops=[RouteHop(system="Smojai CK-Y b2-0", star_class="M")])
        stuck = _route_bodies_cell(state.route.hops[0], here=True, system=state.system)
        self.assertEqual(stuck, "0/3")

        for body_id, label in ((1, "A"), (3, "B"), (4, "C")):
            state.apply(
                {
                    "event": "Scan",
                    "BodyID": body_id,
                    "BodyName": f"Smojai CK-Y b2-0 {label}",
                    "StarType": "M",
                    "StellarMass": 0.3,
                    "WasDiscovered": True,
                }
            )
            self.assertFalse(state.system.bodies[body_id].remote)

        state.apply(
            {
                "event": "FSSAllBodiesFound",
                "SystemAddress": 555,
                "Count": 3,
            }
        )
        self.assertEqual(state.system.fss_progress, 1.0)
        done = _route_bodies_cell(state.route.hops[0], here=True, system=state.system)
        self.assertEqual(done, "3/3")

    def test_fss_discovery_scan_sets_counts(self):
        state = GameState()
        state.system.address = 99
        state.system.name = "Target"
        state.apply(
            {
                "event": "FSSDiscoveryScan",
                "SystemAddress": 99,
                "SystemName": "Target",
                "BodyCount": 12,
                "NonBodyCount": 5,
                "Progress": 0.25,
            }
        )
        self.assertEqual(state.system.body_count, 12)
        self.assertEqual(state.system.nonbody_count, 5)
        self.assertAlmostEqual(state.system.fss_progress or 0, 0.25)
        self.assertEqual(state.view_tab, "bodies")

    def test_fss_known_count_skips_belt_and_ring(self):
        """Шапка тел N/M не должна считать Belt Cluster и Ring как FSS-тело."""
        state = GameState()
        state.system.body_count = 12
        state.system.bodies[0] = Body(body_id=0, name="Sys A", is_star=True, star_type="L")
        state.system.bodies[1] = Body(body_id=1, name="Sys B", is_star=True, star_type="T")
        for i in range(2, 12):
            state.system.bodies[i] = Body(body_id=i, name=f"Sys A {i - 1}", planet_class="Icy body")
        state.system.bodies[20] = Body(body_id=20, name="Sys A A Belt Cluster")
        state.system.bodies[21] = Body(body_id=21, name="Sys A 1 A Ring")
        self.assertEqual(len(state.system.bodies), 14)
        self.assertEqual(state.system.fss_known_count(), 12)


class JumpTabTests(unittest.TestCase):
    def test_hyperspace_opens_route_and_arrival_opens_bodies(self):
        state = GameState()
        state.apply({"event": "StartJump", "JumpType": "Supercruise"})
        self.assertEqual(state.view_tab, "bodies")
        state.apply(
            {
                "event": "StartJump",
                "JumpType": "Hyperspace",
                "StarSystem": "Alpha",
                "SystemAddress": 2,
            }
        )
        self.assertEqual(state.view_tab, "route")
        state.apply(
            {
                "event": "FSDJump",
                "StarSystem": "Alpha",
                "SystemAddress": 2,
                "StarPos": [0, 0, 10],
                "JumpDist": 10,
            }
        )
        self.assertEqual(state.view_tab, "bodies")

    def test_fsd_charging_to_other_system_opens_route(self):
        state = GameState()
        state.system.address = 1
        state.system.name = "Here"
        # зарядка суперкруиза в той же системе — вкладку не трогаем
        state.apply_status(
            {
                "Flags": 1 << 17,
                "Destination": {"System": 1, "Body": 0, "Name": "Here"},
            }
        )
        self.assertEqual(state.view_tab, "bodies")
        # зарядка гиперпрыжка (даже без суперкруиза) → Route
        state.apply_status(
            {
                "Flags": 1 << 17,
                "Destination": {"System": 2, "Body": 0, "Name": "There"},
            }
        )
        self.assertEqual(state.view_tab, "route")
        state.apply(
            {
                "event": "FSDJump",
                "StarSystem": "There",
                "SystemAddress": 2,
                "StarPos": [0, 0, 10],
                "JumpDist": 10,
            }
        )
        self.assertEqual(state.view_tab, "bodies")
        state.apply(
            {
                "event": "Scan",
                "BodyName": "There 1",
                "BodyID": 1,
                "SystemAddress": 2,
                "PlanetClass": "Icy body",
                "Materials": [{"Name": "iron", "Percent": 20.0}],
            }
        )
        self.assertEqual(state.system.name, "There")
        self.assertIn(1, state.system.bodies)
        self.assertEqual(state.system.bodies[1].materials.get("Iron"), 20.0)
        from edhud.remote import apply_eddn

        self.assertTrue(
            apply_eddn(
                state.system,
                {
                    "event": "Scan",
                    "BodyID": 2,
                    "BodyName": "There 2",
                    "SystemAddress": 2,
                    "PlanetClass": "Rocky body",
                    "Materials": [{"Name": "iron", "Percent": 11.5}],
                },
            )
        )
        self.assertEqual(state.system.bodies[2].materials.get("Iron"), 11.5)

    def test_cancel_fsd_charging_returns_to_bodies(self):
        state = GameState()
        state.system.address = 1
        state.system.name = "Here"
        state.apply_status(
            {
                "Flags": 1 << 17,
                "Destination": {"System": 2, "Body": 0, "Name": "There"},
            }
        )
        self.assertEqual(state.view_tab, "route")
        self.assertTrue(state._jump_tab_latched)
        # отмена зарядки: бит FSDCharging снят, прыжка не было
        state.apply_status(
            {
                "Flags": 0,
                "Destination": {"System": 2, "Body": 0, "Name": "There"},
            }
        )
        self.assertEqual(state.view_tab, "bodies")
        self.assertFalse(state._jump_tab_latched)

    def test_fss_opens_bodies_even_if_route_was_open(self):
        state = GameState()
        state.system.address = 1
        state.view_tab = "route"
        state.apply_status({"Flags": 0, "GuiFocus": 9})
        self.assertEqual(state.view_tab, "bodies")

    def test_fsd_charging_opens_route_before_system_address_known(self):
        state = GameState()
        self.assertIsNone(state.system.address)
        state.apply_status(
            {
                "Flags": 1 << 17,
                "Destination": {"System": 42, "Body": 0, "Name": "Far"},
            }
        )
        self.assertEqual(state.view_tab, "route")

    def test_manual_tab_then_hyper_still_switches_ui(self):
        import tkinter as tk

        from edhud.mainwindow import MainWindow

        root = tk.Tk()
        root.withdraw()
        try:
            window = MainWindow(root)
            state = GameState()
            state.system.address = 1
            state.system.name = "Here"
            state.view_tab = "route"
            window.update_state(state)
            window.win.update()
            self.assertEqual(window.nb.select(), str(window.tab_route))
            # вручную на Bodies — как в игре при FSS без автопереключения
            window.nb.select(window.tab_bodies)
            window.win.update()
            # на некоторых Tk событие вкладки не всегда доходит в тесте — дублируем смысл клика
            if state.view_tab != "bodies":
                window._on_tab_changed()
            self.assertEqual(state.view_tab, "bodies")
            self.assertEqual(window._shown_tab, "bodies")
            # зарядка гиперпрыжка снова должна показать Route
            state.apply_status(
                {
                    "Flags": 1 << 17,
                    "Destination": {"System": 2, "Body": 0, "Name": "There"},
                }
            )
            window.update_state(state)
            window.win.update()
            self.assertEqual(state.view_tab, "route")
            self.assertEqual(window.nb.select(), str(window.tab_route))
            window.destroy()
        finally:
            root.destroy()


class AtmosphereDimTests(unittest.TestCase):
    def test_glide_dims_until_leave_or_high_altitude(self):
        state = GameState()
        # орбитальный круиз высоко — ещё не атмосфера
        state.apply_status(
            {
                "Flags": 1 << 21,
                "Flags2": 0,
                "Latitude": 10.0,
                "Longitude": 20.0,
                "Altitude": 250_000,
            }
        )
        self.assertFalse(state.in_atmosphere)
        # вход в атмосферу (Glide)
        state.apply_status(
            {
                "Flags": 1 << 21,
                "Flags2": 1 << 12,
                "Latitude": 10.0,
                "Longitude": 20.0,
                "Altitude": 40_000,
            }
        )
        self.assertTrue(state.in_atmosphere)
        # после глида всё ещё низко
        state.apply_status(
            {
                "Flags": 1 << 21,
                "Flags2": 0,
                "Latitude": 10.0,
                "Longitude": 20.0,
                "Altitude": 2_000,
            }
        )
        self.assertTrue(state.in_atmosphere)
        state.apply({"event": "Touchdown", "Body": "World 1", "BodyID": 1})
        self.assertTrue(state.in_atmosphere)
        state.apply({"event": "Liftoff"})
        self.assertTrue(state.in_atmosphere)
        # набор высоты / LeaveBody — снова обычный HUD
        state.apply_status(
            {
                "Flags": 1 << 21,
                "Flags2": 0,
                "Latitude": 10.0,
                "Longitude": 20.0,
                "Altitude": 150_000,
            }
        )
        self.assertFalse(state.in_atmosphere)
        state.apply_status(
            {
                "Flags": 1 << 21,
                "Flags2": 1 << 12,
                "Latitude": 10.0,
                "Longitude": 20.0,
                "Altitude": 30_000,
            }
        )
        self.assertTrue(state.in_atmosphere)
        state.apply({"event": "LeaveBody", "Body": "World 1", "BodyID": 1})
        self.assertFalse(state.in_atmosphere)


class CarrierDistanceTests(unittest.TestCase):
    def test_distance_from_carrier_system(self):
        state = GameState()
        state.apply(
            {
                "event": "CarrierLocation",
                "CarrierID": 7,
                "StarSystem": "Home",
                "SystemAddress": 1,
                "BodyID": 0,
            }
        )
        state.apply({"event": "CarrierStats", "CarrierID": 7, "Callsign": "GHY-7TZ", "Name": "pedrikakis"})
        state.apply(
            {
                "event": "Location",
                "StarSystem": "Home",
                "SystemAddress": 1,
                "StarPos": [0, 0, 0],
            }
        )
        self.assertEqual(state.carrier.callsign, "GHY-7TZ")
        self.assertEqual(state.carrier_distance_ly(), 0.0)
        state.apply(
            {
                "event": "FSDJump",
                "StarSystem": "Away",
                "SystemAddress": 2,
                "StarPos": [0, 0, 40],
                "JumpDist": 40,
            }
        )
        self.assertAlmostEqual(state.carrier_distance_ly(), 40.0, places=3)
        view = hudmodel.build_view(state, Config(), expanded=False)
        self.assertNotIn("GHY-7TZ", view.body_row.text)
        self.assertNotIn("GHY-7TZ", view.route_row.text)
        carrier_line = view.detail[0].text if view.detail else ""
        self.assertIn("GHY-7TZ", carrier_line)
        self.assertIn("40.0 ly", carrier_line)

    def test_carrier_relocation_drops_the_old_distance(self):
        from edhud.route import Route, RouteHop

        state = GameState()
        state.apply(
            {
                "event": "CarrierLocation",
                "CarrierID": 7,
                "StarSystem": "Home",
                "SystemAddress": 1,
            }
        )
        state.apply({"event": "CarrierStats", "CarrierID": 7, "Callsign": "GHY-7TZ", "Name": "pedrikakis"})
        state.apply(
            {
                "event": "Location",
                "StarSystem": "Home",
                "SystemAddress": 1,
                "StarPos": [0, 0, 0],
            }
        )
        state.apply(
            {
                "event": "FSDJump",
                "StarSystem": "Away",
                "SystemAddress": 2,
                "StarPos": [0, 0, 40],
                "JumpDist": 40,
            }
        )
        state.route = Route(
            hops=[
                RouteHop(system="Away", address=2, star_pos=(0, 0, 40)),
                RouteHop(system="Near", address=3, star_pos=(0, 0, 10)),
            ]
        )
        self.assertAlmostEqual(state.carrier_distance_ly(), 40.0, places=3)
        state.apply(
            {
                "event": "CarrierLocation",
                "CarrierID": 7,
                "StarSystem": "Near",
                "SystemAddress": 3,
                "BodyID": 1,
            }
        )
        self.assertEqual(state.carrier.system, "Near")
        self.assertFalse(state.carrier_pos_pending)
        self.assertAlmostEqual(state.carrier_distance_ly(), 30.0, places=3)
        view = hudmodel.build_view(state, Config(), expanded=False)
        self.assertNotIn("30.0 ly", view.body_row.text)
        carrier_line = view.detail[0].text if view.detail else ""
        self.assertIn("30.0 ly", carrier_line)

    def test_carrier_jump_request_moves_after_departure(self):
        state = GameState()
        state.apply(
            {
                "event": "CarrierLocation",
                "CarrierID": 7,
                "StarSystem": "Home",
                "SystemAddress": 1,
            }
        )
        state.apply({"event": "CarrierStats", "CarrierID": 7, "Callsign": "GHY-7TZ", "Name": "pedrikakis"})
        state.apply(
            {
                "event": "Location",
                "StarSystem": "Away",
                "SystemAddress": 2,
                "StarPos": [0, 0, 40],
            }
        )
        state._remember_star(1, "Home", (0, 0, 0))
        self.assertAlmostEqual(state.carrier_distance_ly(), 40.0, places=3)
        past = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 120))
        state.apply(
            {
                "event": "CarrierJumpRequest",
                "CarrierID": 7,
                "SystemName": "Near",
                "SystemAddress": 3,
                "BodyID": 1,
                "DepartureTime": past,
            }
        )
        self.assertEqual(state.carrier.system, "Near")
        self.assertEqual(state.carrier.address, 3)
        self.assertTrue(state.carrier_pos_pending)
        self.assertIsNone(state.carrier_distance_ly())
        state._remember_star(3, "Near", (0, 0, 10))
        self.assertAlmostEqual(state.carrier_distance_ly(), 30.0, places=3)
        view = hudmodel.build_view(state, Config(), expanded=False)
        self.assertNotIn("30.0 ly", view.body_row.text)
        carrier_line = view.detail[0].text if view.detail else ""
        self.assertIn("30.0 ly", carrier_line)

    def test_rings_mark_mineable_belt(self):
        state = GameState()
        state.apply(
            {
                "event": "FSDJump",
                "StarSystem": "Ringed",
                "SystemAddress": 3,
                "StarPos": [1, 2, 3],
                "JumpDist": 5,
            }
        )
        state.apply(
            {
                "event": "Scan",
                "BodyName": "Ringed",
                "BodyID": 0,
                "StarType": "M",
                "StellarMass": 0.4,
                "Rings": [
                    {"Name": "Ringed A Belt", "RingClass": "eRingClass_Rocky"},
                    {"Name": "Ringed B Belt", "RingClass": "eRingClass_Icy"},
                ],
                "WasDiscovered": True,
            }
        )
        state.apply(
            {
                "event": "Scan",
                "BodyName": "Ringed 1",
                "BodyID": 1,
                "PlanetClass": "Icy body",
                "WasDiscovered": True,
            }
        )
        state.apply(
            {
                "event": "Scan",
                "BodyName": "Ringed 2",
                "BodyID": 2,
                "PlanetClass": "High metal content body",
                "Rings": [{"Name": "Ringed 2 A Ring", "RingClass": "eRingClass_Icy"}],
                "WasDiscovered": True,
            }
        )
        state.apply(
            {
                "event": "Scan",
                "BodyName": "Ringed B A Belt Cluster 1",
                "BodyID": 3,
                "WasDiscovered": False,
            }
        )
        star = state.system.body(0)
        planet = state.system.body(1)
        ringed = state.system.body(2)
        cluster = state.system.body(3)
        assert star is not None and planet is not None and ringed is not None and cluster is not None
        self.assertFalse(star.has_rings)
        self.assertFalse(planet.has_rings)
        self.assertTrue(ringed.has_rings)
        self.assertTrue(cluster.has_rings)

    def test_planetary_mining_locations(self):
        state = GameState()
        state.apply(
            {
                "event": "FSSBodySignals",
                "BodyName": "Ringed 1",
                "BodyID": 1,
                "SystemAddress": 3,
                "Signals": [
                    {
                        "Type": "$PlanetaryMiningLocation_Name;",
                        "Type_Localised": "Planetary Mining Location",
                        "Count": 15,
                    },
                    {"Type": "$SAA_SignalType_Geological;", "Count": 2},
                ],
            }
        )
        body = state.system.body(1)
        assert body is not None
        self.assertEqual(body.mining_locations, 15)
        self.assertEqual(body.geo_signals, 2)
        state.apply(
            {
                "event": "SAASignalsFound",
                "BodyName": "Ringed 1",
                "BodyID": 1,
                "SystemAddress": 3,
                "Signals": [
                    {"Type": "$SAA_SignalType_Geological;", "Count": 2},
                    {
                        "Type": "$PlanetaryMiningLocation_Name;",
                        "Type_Localised": "Planetary Mining Location",
                        "Count": 15,
                    },
                ],
            }
        )
        self.assertEqual(state.system.body(1).mining_locations, 15)
        self.assertTrue(state.system.body(1).dss_scanned)

    def test_ring_hotspots_fill_minerals_column(self):
        import tkinter as tk

        from edhud.mainwindow import BODY_COLUMNS, MainWindow
        from edhud.model import format_hotspots

        state = GameState()
        state.system.address = 1488097135235
        state.system.name = "Smojai HF-A d43"
        state.apply(
            {
                "event": "Scan",
                "BodyName": "Smojai HF-A d43 6",
                "BodyID": 6,
                "PlanetClass": "Sudarsky class I gas giant",
                "Radius": 30_000_000.0,
                "Rings": [
                    {
                        "Name": "Smojai HF-A d43 6 A Ring",
                        "RingClass": "eRingClass_Icy",
                    }
                ],
                "WasDiscovered": True,
            }
        )
        state.apply(
            {
                "event": "SAASignalsFound",
                "BodyName": "Smojai HF-A d43 6 A Ring",
                "SystemAddress": 1488097135235,
                "BodyID": 40,
                "Signals": [
                    {"Type": "Alexandrite", "Count": 1},
                    {"Type": "Musgravite", "Count": 2},
                ],
                "Genuses": [],
            }
        )
        planet = state.system.body(6)
        ring = state.system.body(40)
        assert planet is not None and ring is not None
        self.assertEqual(planet.hotspots.get("Alexandrite"), 1)
        self.assertEqual(planet.hotspots.get("Musgravite"), 2)
        self.assertTrue(planet.has_rings)
        self.assertTrue(planet.rings_mapped)
        self.assertFalse(planet.dss_scanned)
        self.assertTrue(ring.dss_scanned)
        self.assertEqual(ring.hotspots, {})
        text = format_hotspots(planet.hotspots)
        # дороже (Musgravite) раньше дешевле (Alexandrite)
        self.assertLess(text.index("Musgravite"), text.index("Alexandrite"))
        self.assertIn("Musgravite ×2", text)

        from edhud.mining import format_hotspots_tip

        tip = format_hotspots_tip(planet.hotspots)
        assert tip is not None
        self.assertIn("239 000", tip)
        self.assertIn("236 000", tip)
        self.assertLess(tip.index("Musgravite"), tip.index("Alexandrite"))

        root = tk.Tk()
        root.withdraw()
        try:
            window = MainWindow(root)
            window.update_state(state)
            window.win.update_idletasks()
            titles = {key: title for key, title, *_rest in BODY_COLUMNS}
            self.assertEqual(titles["minerals"], "Минералы")
            self.assertNotIn(40, window._body_rows)
            minerals_label = window._body_rows[6]["cells"]["minerals"][1]
            minerals_text = minerals_label.cget("text")
            self.assertLess(minerals_text.index("Musgravite"), minerals_text.index("Alexandrite"))
            dss_label = window._body_rows[6]["cells"]["dss"][1]
            self.assertEqual(dss_label.cget("text"), "—")
            window.destroy()
        finally:
            root.destroy()

    def test_ring_cell_tip_shows_ring_type(self):
        """Наведение на символ кольца подсказывает тип: ледяное, металлическое…"""
        import tkinter as tk

        from edhud.mainwindow import MainWindow

        state = GameState()
        state.system.address = 7
        state.system.name = "Ring Tip"
        state.system.bodies[1] = Body(
            body_id=1,
            name="Ring Tip 1",
            planet_class="Icy body",
            has_rings=True,
            ring_types=["Icy"],
            distance_ls=10.0,
        )
        state.system.bodies[2] = Body(
            body_id=2,
            name="Ring Tip 2",
            planet_class="Rocky body",
            has_rings=True,
            ring_types=["Metallic", "Rocky"],
            distance_ls=20.0,
        )
        state.system.bodies[3] = Body(
            body_id=3,
            name="Ring Tip 3",
            planet_class="Gas giant",
            has_rings=True,
            distance_ls=30.0,
        )
        state.system.bodies[4] = Body(
            body_id=4,
            name="Ring Tip Belt Cluster 1",
            has_rings=True,
            distance_ls=40.0,
        )
        root = tk.Tk()
        root.withdraw()
        try:
            window = MainWindow(root)
            window.update_state(state)
            window.win.update_idletasks()
            icy = window._body_rows[1]["cells"]["belt"][1]
            self.assertIsNotNone(icy.cget("image"))
            self.assertEqual(icy.tip.text, "Кольца: ледяное")
            both = window._body_rows[2]["cells"]["belt"][1]
            self.assertEqual(both.tip.text, "Кольца: металлическое, каменное")
            unknown = window._body_rows[3]["cells"]["belt"][1]
            self.assertEqual(unknown.tip.text, "Кольца есть, тип пока неизвестен — нужен FSS/скан")
            belt = window._body_rows[4]["cells"]["belt"][1]
            self.assertIsNone(getattr(belt, "tip", None))
            window.destroy()
        finally:
            root.destroy()

    def test_metallic_ring_scan_marks_body(self):
        """`eRingClass_Metalic` из журнала: значок кольца и тип в тултипе."""
        from edhud.mainwindow import _rings_tip
        from edhud.model import GameState

        state = GameState()
        state.system.address = 11
        state.apply(
            {
                "event": "Scan",
                "SystemAddress": 11,
                "BodyID": 3,
                "BodyName": "Metal Check 3",
                "StarSystem": "Metal Check",
                "PlanetClass": "Rocky body",
                "Rings": [
                    {"Name": "Metal Check 3 A Ring", "RingClass": "eRingClass_Metalic", "Mass": 1e18,
                     "InnerRad": 1e6, "OuterRad": 2e6},
                ],
            }
        )
        body = state.system.body(3)
        assert body is not None
        self.assertEqual(body.ring_types, ["Metalic"])
        self.assertTrue(body.has_rings)
        self.assertEqual(_rings_tip(body), "Кольца: металлическое")

    def test_gas_giant_ring_dss_does_not_check_planet(self):
        """SAAScanComplete иногда на BodyID гиганта с EfficiencyTarget=0 — не ✔ DSS."""
        from edhud.model import format_hotspots

        state = GameState()
        state.system.address = 1
        state.apply(
            {
                "event": "Scan",
                "BodyName": "Giant 1",
                "BodyID": 5,
                "PlanetClass": "Sudarsky class I gas giant",
                "Radius": 30_000_000.0,
                "Rings": [{"Name": "Giant 1 A Ring", "RingClass": "eRingClass_Icy"}],
                "WasDiscovered": True,
            }
        )
        state.apply(
            {
                "event": "SAAScanComplete",
                "BodyName": "Giant 1",
                "BodyID": 5,
                "SystemAddress": 1,
                "ProbesUsed": 1,
                "EfficiencyTarget": 0,
            }
        )
        state.apply(
            {
                "event": "SAASignalsFound",
                "BodyName": "Giant 1",
                "BodyID": 5,
                "SystemAddress": 1,
                "Signals": [
                    {"Type": "Tritium", "Count": 4},
                    {"Type": "Alexandrite", "Count": 1},
                ],
                "Genuses": [],
            }
        )
        planet = state.system.body(5)
        assert planet is not None
        self.assertTrue(planet.rings_mapped)
        self.assertFalse(planet.dss_scanned)
        self.assertEqual(planet.hotspots.get("Alexandrite"), 1)
        self.assertEqual(planet.hotspots.get("Tritium"), 4)
        text = format_hotspots(planet.hotspots)
        self.assertLess(text.index("Alexandrite"), text.index("Tritium"))


class RouteMarkTests(unittest.TestCase):
    def test_passed_are_gray_and_current_is_larger(self):
        from edhud.mainwindow import route_jump_marks, route_tag
        from edhud.route import RouteHop

        self.assertEqual(route_tag(0, 2), "done")
        self.assertEqual(route_tag(1, 2), "done")
        self.assertEqual(route_tag(2, 2), "here")
        self.assertEqual(route_tag(3, 2), "")
        self.assertEqual(route_tag(0, None), "")
        hops = [
            RouteHop(system="Alpha"),
            RouteHop(system="Beta"),
            RouteHop(system="Gamma"),
            RouteHop(system="Delta"),
        ]
        self.assertEqual(route_jump_marks(hops, 1, "Gamma"), {1: "-< ", 2: "-> "})
        self.assertEqual(route_jump_marks(hops, 0, "Delta"), {0: "-< ", 1: "|  ", 2: "|  ", 3: "-> "})
        self.assertEqual(route_jump_marks(hops, 1, "Missing"), {})

    def test_route_table_marks_current(self):
        import tkinter as tk

        from edhud.mainwindow import BODY_COLUMNS, COLORS, MainWindow, ROUTE_COLUMNS
        from edhud.route import Route, RouteHop

        root = tk.Tk()
        root.withdraw()
        try:
            window = MainWindow(root)
            state = GameState()
            state.system.name = "Beta"
            state.route = Route(
                hops=[
                    RouteHop(system="Alpha", star_class="K"),
                    RouteHop(system="Beta", star_class="G"),
                    RouteHop(system="Gamma", star_class="M"),
                ]
            )
            window.update_state(state)
            window.win.update_idletasks()
            columns = {key: index for index, (key, *_rest) in enumerate(ROUTE_COLUMNS)}
            rows = {}
            for box in window._route_inner.winfo_children():
                info = box.grid_info()
                label = box.winfo_children()[0] if box.winfo_children() else box
                rows.setdefault(int(info["row"]), {})[int(info["column"])] = (box, label)
            self.assertEqual(rows[0][columns["system"]][1].cget("fg"), COLORS["muted"])
            self.assertTrue(str(rows[1][columns["system"]][1].cget("text")).startswith("▶ "))
            self.assertEqual(int(rows[0][columns["system"]][0].cget("highlightthickness")), 1)
            self.assertEqual(len(BODY_COLUMNS), len(window._header_labels))

            state.fsd_target = "Gamma"
            window._last_key = None
            window.update_state(state)
            window.win.update_idletasks()
            rows = {}
            for box in window._route_inner.winfo_children():
                info = box.grid_info()
                label = box.winfo_children()[0] if box.winfo_children() else box
                rows.setdefault(int(info["row"]), {})[int(info["column"])] = (box, label)
            self.assertTrue(str(rows[1][columns["system"]][1].cget("text")).startswith("-< "))
            self.assertTrue(str(rows[2][columns["system"]][1].cget("text")).startswith("-> "))
            self.assertEqual(rows[2][columns["system"]][1].cget("fg"), COLORS["accent"])
            window.destroy()
        finally:
            root.destroy()

    def test_fsd_jump_clears_target(self):
        state = GameState()
        state.apply(
            {
                "event": "FSDTarget",
                "Name": "NextSys",
                "StarClass": "K",
                "RemainingJumpsInRoute": 3,
            }
        )
        self.assertEqual(state.fsd_target, "NextSys")
        self.assertIsNone(state.jump_dest)
        state.apply(
            {
                "event": "FSDJump",
                "StarSystem": "NextSys",
                "SystemAddress": 1,
                "StarPos": [0, 0, 0],
                "JumpDist": 12.0,
            }
        )
        self.assertIsNone(state.fsd_target)
        self.assertIsNone(state.jump_dest)

    def test_jump_arrow_ignores_following_fsd_target(self):
        """В отсчёте FSDTarget называет систему после цели. Стрелка — на этот прыжок."""
        from edhud.mainwindow import route_jump_marks
        from edhud.model import FLAG_FSD_CHARGING
        from edhud.route import Route, RouteHop

        state = GameState()
        state.system.name = "Alpha"
        state.route = Route(
            hops=[
                RouteHop(system="Alpha"),
                RouteHop(system="Beta"),
                RouteHop(system="Gamma"),
            ]
        )
        state.apply({"event": "FSDTarget", "Name": "Beta", "StarClass": "K", "RemainingJumpsInRoute": 2})
        self.assertEqual(route_jump_marks(state.route.hops, 0, state.jump_dest or state.fsd_target), {0: "-< ", 1: "-> "})

        state.status.flags = FLAG_FSD_CHARGING
        state.apply({"event": "StartJump", "JumpType": "Hyperspace", "StarSystem": "Beta"})
        state.apply({"event": "FSDTarget", "Name": "Gamma", "StarClass": "M", "RemainingJumpsInRoute": 1})
        self.assertEqual(state.jump_dest, "Beta")
        self.assertEqual(state.fsd_target, "Beta")
        here = state.route.index_of(state.system.name)
        self.assertEqual(
            route_jump_marks(state.route.hops, here, state.jump_dest or state.fsd_target),
            {0: "-< ", 1: "-> "},
        )
        state.apply(
            {
                "event": "FSDJump",
                "StarSystem": "Beta",
                "SystemAddress": 2,
                "StarPos": [0, 0, 10],
                "JumpDist": 10,
            }
        )
        self.assertEqual(state.system.name, "Beta")
        self.assertIsNone(state.jump_dest)
        self.assertIsNone(state.fsd_target)

    def test_fsd_target_outside_jump_is_the_next_hop(self):
        state = GameState()
        state.jump_dest = "Beta"
        state.fsd_target = "Beta"
        state.apply({"event": "FSDTarget", "Name": "Gamma", "StarClass": "M", "RemainingJumpsInRoute": 1})
        self.assertIsNone(state.jump_dest)
        self.assertEqual(state.fsd_target, "Gamma")

    def test_charge_shows_arrow_before_journal(self):
        """Кнопка прыжка сразу даёт стрелку по адресу из Status, журнал опаздывает."""
        from edhud.mainwindow import route_jump_marks
        from edhud.route import Route, RouteHop

        state = GameState()
        state.system.name = "Alpha"
        state.system.address = 1
        state.route = Route(
            hops=[
                RouteHop(system="Alpha", address=1),
                RouteHop(system="Beta", address=2),
                RouteHop(system="Gamma", address=3),
            ]
        )
        state.apply_status(
            {
                "Flags": 1 << 17,
                "Destination": {"System": 2, "Body": 0, "Name": "Beta A"},
            }
        )
        self.assertEqual(state.jump_dest, "Beta")
        self.assertEqual(
            route_jump_marks(state.route.hops, 0, state.jump_arrow_system()),
            {0: "-< ", 1: "-> "},
        )
        state.apply({"event": "FSDTarget", "Name": "Gamma", "StarClass": "M", "RemainingJumpsInRoute": 1})
        self.assertEqual(state.jump_arrow_system(), "Beta")

        for _ in range(3):
            state.apply_status({"Flags": 0, "Destination": {"System": 1, "Body": 0, "Name": "Alpha"}})
        self.assertIsNone(state.jump_dest)

    def test_bodies_table_updates_in_place_during_fss(self):
        """Новый скан не должен destroy+rebuild всей таблицы — иначе мигание при FSS."""
        import tkinter as tk

        from edhud.mainwindow import MainWindow

        root = tk.Tk()
        root.withdraw()
        try:
            window = MainWindow(root)
            state = GameState()
            state.system.address = 1
            state.system.name = "FSS"
            state.system.bodies[0] = Body(body_id=0, name="FSS", star_type="K", is_star=True)
            state.system.bodies[1] = Body(
                body_id=1, name="FSS 1", planet_class="Icy body", distance_ls=100.0
            )
            window.update_state(state)
            window.win.update_idletasks()
            first_boxes = {bid: entry["cells"]["name"][0] for bid, entry in window._body_rows.items()}
            self.assertEqual(set(first_boxes), {0, 1})

            state.system.bodies[2] = Body(
                body_id=2, name="FSS 2", planet_class="Rocky body", distance_ls=200.0, bio_signals=1
            )
            state.system.bodies[1].bio_signals = 2
            state.system.bodies[1].signals_known = True
            window.update_state(state)
            window.win.update_idletasks()

            self.assertEqual(set(window._body_rows), {0, 1, 2})
            # старые строки — те же виджеты (не пересозданы)
            self.assertIs(window._body_rows[0]["cells"]["name"][0], first_boxes[0])
            self.assertIs(window._body_rows[1]["cells"]["name"][0], first_boxes[1])
            self.assertEqual(window._body_rows[1]["cells"]["bio"][1].cget("text"), "2")
            window.destroy()
        finally:
            root.destroy()

    def test_belt_clusters_can_be_hidden(self):
        import tkinter as tk

        from edhud.config import Config
        from edhud.mainwindow import BODY_COLUMNS, MainWindow

        root = tk.Tk()
        root.withdraw()
        try:
            cfg = Config(show_belt_clusters=False)
            window = MainWindow(root, cfg=cfg)
            state = GameState()
            state.system.address = 9
            state.system.name = "Belts"
            state.system.bodies[0] = Body(body_id=0, name="Belts", star_type="G", is_star=True)
            state.system.bodies[1] = Body(
                body_id=1, name="Belts 1", planet_class="Rocky body", distance_ls=50.0
            )
            state.system.bodies[2] = Body(
                body_id=2,
                name="Belts A Belt Cluster 1",
                distance_ls=10.0,
                has_rings=True,
            )
            window.update_state(state)
            window.win.update_idletasks()
            self.assertEqual(set(window._body_rows), {0, 1})
            titles = {key: title for key, title, *_rest in BODY_COLUMNS}
            self.assertEqual(titles["temp"], "Температура")
            window.destroy()
        finally:
            root.destroy()

    def test_column_widths_persist(self):
        import tempfile
        from pathlib import Path
        import tkinter as tk

        from edhud.config import Config
        from edhud.mainwindow import MainWindow

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            cfg = Config()
            cfg.bodies_columns = {"name": 260, "bio": 64}
            cfg.route_columns = {"system": 400}
            cfg.main_geometry = "1000x500+10+20"
            cfg.save(path)
            loaded = Config.load(path)
            self.assertEqual(loaded.bodies_columns["name"], 260)
            self.assertEqual(loaded.route_columns["system"], 400)
            self.assertEqual(loaded.main_geometry, "1000x500+10+20")

            root = tk.Tk()
            root.withdraw()
            try:
                window = MainWindow(root, cfg=loaded)
                self.assertEqual(window._body_widths["name"], 260)
                self.assertEqual(window._body_widths["bio"], 64)
                self.assertEqual(window._route_widths["system"], 400)
                window._set_col_width("bodies", 1, 300)
                self.assertEqual(window._body_widths["name"], 300)
                window.destroy()
            finally:
                root.destroy()

    def test_route_columns_do_not_autostretch_system(self):
        import tkinter as tk

        from edhud.mainwindow import MainWindow, ROUTE_COLUMNS

        root = tk.Tk()
        root.withdraw()
        try:
            window = MainWindow(root)
            window._route_widths["system"] = 200
            window._route_widths["ly"] = 160
            widths = window._effective_widths("route")
            keys = [key for key, *_rest in ROUTE_COLUMNS]
            self.assertEqual(widths[keys.index("system")], 200)
            self.assertEqual(widths[keys.index("ly")], 160)
            # сужение Sistema и расширение ly сохраняются — без отката stretch
            window._set_col_width("route", keys.index("system"), 160)
            window._set_col_width("route", keys.index("ly"), 200)
            again = window._effective_widths("route")
            self.assertEqual(again[keys.index("system")], 160)
            self.assertEqual(again[keys.index("ly")], 200)
            window.destroy()
        finally:
            root.destroy()


class RouteNumberingTests(unittest.TestCase):
    """HUD и таблица Route должны называть одну и ту же точку одинаково."""

    def _state(self):
        from edhud.route import Route

        names = [f"Sys {i}" for i in range(1, 95)]
        route = Route.from_names(names)
        route.locked = True
        state = GameState()
        state.system.name = names[10]  # 11-я точка маршрута
        state.route = route
        return state, names

    def test_hud_shows_route_point_number_not_passed_jumps(self):
        from edhud import hudmodel

        state, names = self._state()
        view = hudmodel.build_view(state, Config(), expanded=False)
        self.assertIn(f"11/{len(names)}", view.route_row.text)

    def test_total_jumps_counts_jumps_between_systems(self):
        from edhud.route import Route

        names = [f"Sys {i}" for i in range(1, 95)]
        route = Route.from_names(names)
        self.assertEqual(route.total_jumps, len(names) - 1)


class TerraformableBodiesTests(unittest.TestCase):
    """В колонке «Тип» terraformable планеты помечаются · TF."""

    def test_type_column_marks_terraformable(self) -> None:
        import tkinter as tk

        from edhud.mainwindow import MainWindow, _type_of

        body = Body(
            body_id=1,
            name="TF 1",
            planet_class="High metal content body",
            terraform_state="Terraformable",
            mass_em=0.7,
        )
        self.assertTrue(body.terraformable)
        self.assertIn("TF", _type_of(body))
        plain = Body(body_id=2, name="X", planet_class="Icy body", terraform_state="Not terraformable")
        self.assertFalse(plain.terraformable)
        self.assertNotIn("TF", _type_of(plain))

        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        window = MainWindow(root, cfg=Config())
        state = GameState()
        state.system.address = 1
        state.system.name = "TF"
        state.system.bodies[1] = body
        window._update_bodies(state)
        values, styles, tips, _sig = window._body_row_data(body, state)
        self.assertIn("TF", values["type"])
        self.assertEqual(styles["type"][0], "#ffd700")
        self.assertTrue(tips["type"])

    def test_journal_scan_sets_terraformable(self) -> None:
        state = GameState()
        state.apply(
            {
                "event": "Scan",
                "BodyID": 3,
                "BodyName": "TF 3",
                "PlanetClass": "Water world",
                "MassEM": 1.1,
                "Radius": 6e6,
                "TerraformState": "Terraformable",
                "WasDiscovered": True,
                "WasMapped": False,
            }
        )
        body = state.system.bodies[3]
        self.assertTrue(body.terraformable)


class BodyColorTests(unittest.TestCase):
    def test_signal_colors(self):
        from edhud.mainwindow import signal_colors

        self.assertIsNone(signal_colors("bio", 0))
        self.assertIsNone(signal_colors("bio", None))
        self.assertEqual(signal_colors("bio", 2)[0], "#7ddb6a")
        self.assertEqual(signal_colors("geo", 1)[0], "#ff5f56")
        fg, bg = signal_colors("pml", 15)
        self.assertEqual(fg, "#000000")
        self.assertNotEqual(bg, "#161616")

    def test_bodies_table_paints_counts(self):
        import tkinter as tk

        from edhud.mainwindow import BODY_COLUMNS, MainWindow

        root = tk.Tk()
        root.withdraw()
        try:
            window = MainWindow(root)
            state = GameState()
            state.system.bodies[1] = Body(
                body_id=1,
                name="Test 1",
                planet_class="Icy body",
                bio_signals=2,
                geo_signals=3,
                mining_locations=15,
                signals_known=True,
            )
            state.system.bodies[2] = Body(
                body_id=2,
                name="Test 2",
                planet_class="Rocky body",
                bio_signals=0,
                geo_signals=0,
                mining_locations=0,
                signals_known=True,
            )
            window.update_state(state)
            window.win.update_idletasks()
            columns = {key: index for index, (key, *_rest) in enumerate(BODY_COLUMNS)}

            def _label(row: int, col: int):
                box = window._bodies_inner.grid_slaves(row=row, column=col)[0]
                kids = box.winfo_children()
                return kids[0] if kids else box

            painted = {
                col: (_label(0, col).cget("text"), _label(0, col).cget("fg"))
                for col in (columns["bio"], columns["geo"], columns["pml"])
            }
            # цвета берём из живой палитры окна: `COLORS` перезаписывается темой
            # из настроек, и литерал ломал бы тест при смене темы
            from edhud.mainwindow import COLORS

            self.assertEqual(painted[columns["bio"]][1], COLORS["ok"])
            self.assertEqual(painted[columns["geo"]][1], COLORS["bad"])
            self.assertEqual(painted[columns["pml"]][1], COLORS["ink"])
            zeros = {
                col: _label(1, col).cget("fg")
                for col in (columns["bio"], columns["geo"], columns["pml"])
            }
            self.assertEqual(zeros[columns["bio"]], COLORS["text"])
            self.assertEqual(zeros[columns["geo"]], COLORS["text"])
            self.assertEqual(zeros[columns["pml"]], COLORS["text"])
            # хедер и строка одной ширины и на одной вертикали — колонки не разъезжаются
            self.assertEqual(window._bodies_header.place_info().get("anchor"), "nw")
            self.assertEqual(window._route_header.place_info().get("anchor"), "nw")
            window.win.deiconify()
            window.win.update()
            for col in range(len(BODY_COLUMNS)):
                head = window._bodies_header.grid_slaves(row=0, column=col)[0]
                body = window._bodies_inner.grid_slaves(row=0, column=col)[0]
                self.assertEqual(int(head.cget("width")), int(body.cget("width")))
                self.assertEqual(head.winfo_x(), body.winfo_x())
                self.assertEqual(head.winfo_rootx(), body.winfo_rootx())
            window.destroy()
        finally:
            root.destroy()

    def test_bodies_table_shows_bio_forecast(self):
        import tkinter as tk

        from edhud.mainwindow import BODY_COLUMNS, COLORS, MainWindow, _forecast_tip

        root = tk.Tk()
        root.withdraw()
        try:
            window = MainWindow(root)
            state = GameState()
            state.system.star_pos = (0.0, 0.0, 0.0)
            state.system.bodies[0] = Body(
                body_id=0, name="Test A", star_type="K", is_star=True, radius=5e8, surface_temp=4500.0
            )
            state.system.bodies[1] = Body(
                body_id=1,
                name="Test 1",
                planet_class="Icy body",
                radius=6e6,
                surface_gravity=5.6,
                surface_temp=118.0,
                surface_pressure=540.0,
                atmosphere="thin neon atmosphere",
                atmosphere_composition={"Neon": 100.0},
                volcanism="None",
                materials={"Iron": 19.1, "Sulphur": 15.6, "Carbon": 21.2, "Technetium": 0.71},
                landable=True,
                distance_ls=1180.0,
                parent_ids=[0],
                bio_signals=2,
                signals_known=True,
            )
            window.update_state(state)
            window.win.update_idletasks()
            columns = {key: index for index, (key, *_rest) in enumerate(BODY_COLUMNS)}
            guess_box = window._bodies_inner.grid_slaves(row=1, column=columns["guess"])[0]
            guess = guess_box.winfo_children()[0]
            bio_box = window._bodies_inner.grid_slaves(row=1, column=columns["bio"])[0]
            bio_cell = bio_box.winfo_children()[0]
            text, fg = guess.cget("text"), guess.cget("fg")
            self.assertTrue(text.startswith("≈ "))
            self.assertIn("Bacterium", text)
            self.assertEqual(fg, COLORS["accent"])
            tip = _forecast_tip(state.system.bodies[1], state)
            self.assertIsNotNone(tip)
            self.assertIn("Предположительно:", tip)
            self.assertIn("Bacterium", tip)
            self.assertTrue(hasattr(bio_cell, "tip"))
            self.assertEqual(bio_cell.tip.text, tip)
            window.destroy()
        finally:
            root.destroy()

    def test_forecast_tip_uses_dss_names(self):
        from edhud.mainwindow import _forecast_tip

        state = GameState()
        body = Body(
            body_id=1,
            name="Test 1",
            planet_class="Icy body",
            bio_signals=1,
            signals_known=True,
            genuses={"$Codex_Ent_Bacterial_Genus_Name;": 1},
            dss_scanned=True,
        )
        state.system.bodies[1] = body
        tip = _forecast_tip(body, state)
        self.assertIsNotNone(tip)
        assert tip is not None
        self.assertTrue(tip.startswith("DSS"))
        self.assertIn("Bacterium", tip)

    def test_forecast_tip_explains_missing_scan(self):
        from edhud.mainwindow import _forecast_tip

        state = GameState()
        body = Body(body_id=1, name="Test 1", bio_signals=2, signals_known=True)
        tip = _forecast_tip(body, state)
        self.assertIsNotNone(tip)
        self.assertIn("детальный скан", tip)


class BioBoardTests(unittest.TestCase):
    def _icy(self, state: GameState, body_id: int = 1, signals: int = 2) -> Body:
        state.system.address = 1
        state.system.name = "Test"
        state.system.star_pos = (0.0, 0.0, 0.0)
        state.system.bodies[0] = Body(
            body_id=0, name="Test A", star_type="K", is_star=True, radius=5e8, surface_temp=4500.0
        )
        body = Body(
            body_id=body_id,
            name=f"Test {body_id}",
            planet_class="Icy body",
            radius=6e6,
            surface_gravity=5.6,
            surface_temp=118.0,
            surface_pressure=540.0,
            atmosphere="thin neon atmosphere",
            atmosphere_composition={"Neon": 100.0},
            volcanism="None",
            materials={"Iron": 19.1, "Sulphur": 15.6, "Carbon": 21.2, "Technetium": 0.71},
            landable=True,
            distance_ls=1180.0,
            parent_ids=[0],
            bio_signals=signals,
            signals_known=True,
            signals_local=True,
        )
        state.system.bodies[body_id] = body
        return body

    def test_remote_bio_does_not_open_the_board(self):
        state = GameState()
        state.system.bodies[1] = Body(
            body_id=1, name="Far 1", bio_signals=3, signals_known=True, remote=True, source="edsm"
        )
        self.assertIsNone(hudmodel.build_bio_board(state))

    def test_fss_marks_local_and_lists_the_body(self):
        state = GameState()
        state.system.name = "Test"
        state.apply(
            {
                "event": "FSSBodySignals",
                "BodyID": 3,
                "BodyName": "Test 3",
                "Signals": [{"Type": "Biological", "Count": 2}],
            }
        )
        body = state.system.bodies[3]
        self.assertTrue(body.signals_local)
        self.assertEqual(state.last_fss_body_id, 3)
        board = hudmodel.build_bio_board(state)
        self.assertIsNotNone(board)
        assert board is not None
        self.assertEqual(board.title, "биосигналы ×2")
        self.assertIn("3", board.lines[0].text)
        self.assertIn("×2", board.lines[0].text)

    def test_jump_closes_bio_until_fss(self):
        """Прыжок прячет окно био. Кэш старых сигналов его не открывает — только новый FSS."""
        from edhud.model import FLAG_FSD_CHARGING

        state = GameState()
        state.system.name = "Alpha"
        state.system.address = 1
        state.system.bodies[1] = Body(
            body_id=1, name="Alpha 1", bio_signals=2, signals_known=True, signals_local=True
        )
        self.assertIsNotNone(hudmodel.build_bio_board(state))

        state.status.flags = FLAG_FSD_CHARGING
        state.status.destination_system = 2
        self.assertIsNone(hudmodel.build_bio_board(state))

        state.apply({"event": "StartJump", "JumpType": "Hyperspace", "StarSystem": "Beta"})
        state.status.flags = 0
        self.assertTrue(state.bio_hidden_until_fss)
        self.assertIsNone(hudmodel.build_bio_board(state))

        state.apply(
            {
                "event": "FSDJump",
                "StarSystem": "Beta",
                "SystemAddress": 2,
                "StarPos": [0, 0, 10],
                "JumpDist": 10,
            }
        )
        state.system.bodies[3] = Body(
            body_id=3, name="Beta 1", bio_signals=4, signals_known=True, signals_local=True
        )
        self.assertIsNone(hudmodel.build_bio_board(state))

        state.apply(
            {
                "event": "FSSBodySignals",
                "BodyID": 4,
                "BodyName": "Beta 2",
                "Signals": [{"Type": "Geological", "Count": 1}],
            }
        )
        self.assertTrue(state.bio_hidden_until_fss)
        self.assertIsNone(hudmodel.build_bio_board(state))

        state.apply(
            {
                "event": "FSSBodySignals",
                "BodyID": 3,
                "BodyName": "Beta 1",
                "Signals": [{"Type": "Biological", "Count": 4}],
            }
        )
        self.assertFalse(state.bio_hidden_until_fss)
        self.assertIsNotNone(hudmodel.build_bio_board(state))

    def test_aborted_jump_shows_bio_again(self):
        state = GameState()
        state.system.name = "Alpha"
        state.system.address = 1
        state.system.bodies[1] = Body(
            body_id=1, name="Alpha 1", bio_signals=2, signals_known=True, signals_local=True
        )
        state.status.flags = 1 << 17
        state.apply({"event": "StartJump", "JumpType": "Hyperspace", "StarSystem": "Beta"})
        state.status.flags = 0
        state.apply({"event": "FSDTarget", "Name": "Beta", "StarClass": "M"})
        self.assertFalse(state.bio_hidden_until_fss)
        self.assertIsNone(state.jump_dest)
        self.assertIsNotNone(hudmodel.build_bio_board(state))

    def test_fss_body_card_names_possible_organisms(self):
        state = GameState()
        body = self._icy(state)
        state.last_fss_body_id = body.body_id
        state.status.gui_focus = 9  # FSS
        board = hudmodel.build_bio_board(state)
        self.assertIsNotNone(board)
        assert board is not None
        self.assertTrue(board.title.startswith("1 · био ×2"), board.title)
        text = "\n".join(board.plain())
        self.assertIn("Bacterium", text)
        self.assertIn("итого", text)
        self.assertIn("футфол", text)

    def test_dss_bio_board_shows_species_and_price(self):
        state = GameState()
        body = self._icy(state)
        body.genuses = {"$Codex_Ent_Bacterial_Genus_Name;": 1}
        body.dss_scanned = True
        state.last_fss_body_id = body.body_id
        state.status.gui_focus = 9
        board = hudmodel.build_bio_board(state)
        self.assertIsNotNone(board)
        assert board is not None
        text = "\n".join(board.plain())
        self.assertIn("Bacterium Acies", text)
        self.assertRegex(text, r"1[\s]?000[\s]?000|1\.0")
        from edhud.mainwindow import _forecast, _forecast_tip

        guess, color = _forecast(body, state)
        self.assertIn("Bacterium Acies", guess)
        self.assertEqual(color, "ok")
        tip = _forecast_tip(body, state)
        self.assertIsNotNone(tip)
        assert tip is not None
        self.assertIn("Bacterium Acies", tip)
        self.assertIn("DSS:", tip)

    def test_outside_fss_the_board_lists_every_scanned_body(self):
        state = GameState()
        self._icy(state, 1, 2)
        second = self._icy(state, 2, 1)
        second.distance_ls = 400.0
        second.name = "Test 2"
        board = hudmodel.build_bio_board(state)
        self.assertIsNotNone(board)
        assert board is not None
        self.assertEqual(board.title, "биосигналы ×3")
        headers = [line for line in board.lines if "×" in line.text and "итого" not in line.text]
        self.assertEqual(len(headers), 2)
        self.assertTrue(any("Bacterium" in line.text for line in board.lines))
        # цена стоит у каждого сигнала, а под ними — итог планеты
        self.assertTrue(any("итого по планете" in line.text for line in board.lines))

    def test_system_bio_board_lists_organisms_vertically(self):
        """В сводке системы каждое био — отдельная строка, не через запятую вправо."""
        state = GameState()
        self._icy(state, 1, 2)
        board = hudmodel.build_bio_board(state)
        self.assertIsNotNone(board)
        assert board is not None
        header = board.lines[0]
        self.assertIn("×2", header.text)
        self.assertNotIn("Bacterium", header.text)
        organism_lines = [line for line in board.lines[1:] if "Bacterium" in line.text]
        self.assertGreaterEqual(len(organism_lines), 1)
        for line in organism_lines:
            self.assertNotIn(", ", line.text)
            self.assertNotIn("×2", line.text)

    def test_on_planet_shows_only_that_body(self):
        """Стоим на планете — в панели только её сигналы, а не вся система."""
        state = GameState()
        self._icy(state, 1, 4)
        self._icy(state, 2, 2)
        self._icy(state, 4, 2)
        state.status.lat = 12.5
        state.status.lon = 44.1
        state.status.flags = 1 << 1  # FLAG_LANDED
        state.status.body_id = 1
        state.status.body_name = "Test 1"
        board = hudmodel.build_bio_board(state)
        self.assertIsNotNone(board)
        assert board is not None
        self.assertTrue(board.title.startswith("1 · био ×4"), board.title)
        text = "\n".join(board.plain())
        self.assertNotIn("Test 2", text)
        self.assertNotIn("Test 4", text)
        self.assertNotIn("×2", text)

    def test_ship_flight_over_surface_without_lock_shows_system_bio(self):
        """Над поверхностью без лока — сводка всех био, не залипание на одной планете."""
        from edhud.model import FLAG_HAS_LAT_LONG

        state = GameState()
        self._icy(state, 1, 4)
        second = self._icy(state, 2, 2)
        second.name = "Test 2"
        state.apply_status(
            {
                "Flags": FLAG_HAS_LAT_LONG,
                "BodyID": 1,
                "BodyName": "Test 1",
                "Latitude": 10.0,
                "Longitude": 20.0,
                "Altitude": 2_000,
            }
        )
        self.assertTrue(state.in_atmosphere)
        board = hudmodel.build_bio_board(state)
        self.assertIsNotNone(board)
        assert board is not None
        self.assertEqual(board.title, "биосигналы ×6")
        headers = [line for line in board.lines if "×" in line.text and "итого" not in line.text]
        self.assertEqual(len(headers), 2)

    def test_target_lock_focuses_one_body_clear_restores_system_bio(self):
        """Цель на био-планете → одна карточка; сняли лок → снова все био системы."""
        from edhud.model import FLAG_HAS_LAT_LONG

        state = GameState()
        self._icy(state, 1, 4)
        second = self._icy(state, 2, 2)
        second.name = "Test 2"
        state.apply_status(
            {
                "Flags": FLAG_HAS_LAT_LONG,
                "BodyID": 1,
                "BodyName": "Test 1",
                "Latitude": 10.0,
                "Longitude": 20.0,
                "Destination": {"System": 1, "Body": 1, "Name": "Test 1"},
            }
        )
        board = hudmodel.build_bio_board(state)
        self.assertIsNotNone(board)
        assert board is not None
        self.assertTrue(board.title.startswith("1 · био ×4"), board.title)
        self.assertNotIn("Test 2", "\n".join(board.plain()))

        # сняли цель — Destination пропал; даже с BodyID/lat — сводка системы
        state.apply_status(
            {
                "Flags": FLAG_HAS_LAT_LONG,
                "BodyID": 1,
                "BodyName": "Test 1",
                "Latitude": 10.0,
                "Longitude": 20.0,
            }
        )
        board = hudmodel.build_bio_board(state)
        self.assertIsNotNone(board)
        assert board is not None
        self.assertEqual(board.title, "биосигналы ×6")
        headers = [line for line in board.lines if "×" in line.text and "итого" not in line.text]
        self.assertEqual(len(headers), 2)

    def test_clear_target_in_space_restores_system_bio(self):
        """Сняли лок в космосе (без BodyID/lat) → сводка всех био системы."""
        state = GameState()
        self._icy(state, 1, 4)
        second = self._icy(state, 2, 2)
        second.name = "Test 2"
        state.apply_status(
            {
                "Flags": 0,
                "Destination": {"System": 1, "Body": 1, "Name": "Test 1"},
            }
        )
        board = hudmodel.build_bio_board(state)
        assert board is not None
        self.assertTrue(board.title.startswith("1 · био ×4"), board.title)

        state.apply_status({"Flags": 0})
        board = hudmodel.build_bio_board(state)
        self.assertIsNotNone(board)
        assert board is not None
        self.assertEqual(board.title, "биосигналы ×6")
        headers = [line for line in board.lines if "×" in line.text and "итого" not in line.text]
        self.assertEqual(len(headers), 2)

    def test_dss_without_destination_shows_system_bio(self):
        """DSS (GuiFocus 10) без лока не должен залипать на last_fss_body_id."""
        state = GameState()
        self._icy(state, 1, 4)
        self._icy(state, 2, 2)
        state.last_fss_body_id = 1
        state.status.gui_focus = 10
        state.status.body_id = 1
        board = hudmodel.build_bio_board(state)
        self.assertIsNotNone(board)
        assert board is not None
        self.assertEqual(board.title, "биосигналы ×6")
        headers = [line for line in board.lines if "×" in line.text and "итого" not in line.text]
        self.assertEqual(len(headers), 2)

    def test_clearing_lock_in_fss_returns_system_bio(self):
        """Сняли лок при открытом FSS: карточка last_fss_body_id больше не держит панель."""
        state = GameState()
        self._icy(state, 1, 4)
        second = self._icy(state, 2, 2)
        second.name = "Test 2"
        state.apply_status(
            {
                "Flags": 0,
                "GuiFocus": 9,
                "Destination": {"System": 1, "Body": 1, "Name": "Test 1"},
            }
        )
        state.last_fss_body_id = 1
        board = hudmodel.build_bio_board(state)
        assert board is not None
        self.assertTrue(board.title.startswith("1 · био ×4"), board.title)

        # лок сняли, FSS остался открыт на том же теле — должна быть сводка
        state.apply_status({"Flags": 0, "GuiFocus": 9})
        board = hudmodel.build_bio_board(state)
        self.assertIsNotNone(board)
        assert board is not None
        self.assertEqual(board.title, "биосигналы ×6")
        headers = [line for line in board.lines if "×" in line.text and "итого" not in line.text]
        self.assertEqual(len(headers), 2)

    def test_dss_after_clearing_lock_keeps_system_bio(self):
        """DSS сняли лок → сводка; повторный Status/DSS не возвращает карточку тела."""
        state = GameState()
        self._icy(state, 1, 4)
        second = self._icy(state, 2, 2)
        second.name = "Test 2"
        state.apply_status(
            {
                "Flags": 0,
                "GuiFocus": 9,
                "Destination": {"System": 1, "Body": 1, "Name": "Test 1"},
            }
        )
        state.apply(
            {
                "event": "SAASignalsFound",
                "BodyID": 1,
                "BodyName": "Test 1",
                "Signals": [{"Type": "Biological", "Count": 4}],
                "Genuses": [{"Genus": "$Codex_Ent_Bacterial_Genus_Name;", "Count": 1}],
            }
        )
        state.status.gui_focus = 10
        board = hudmodel.build_bio_board(state)
        assert board is not None
        self.assertTrue(board.title.startswith("1 · био ×4"), board.title)

        state.apply_status({"Flags": 0, "GuiFocus": 10})
        for _ in range(3):
            state.apply_status({"Flags": 0, "GuiFocus": 10})
            board = hudmodel.build_bio_board(state)
            assert board is not None
            self.assertEqual(board.title, "биосигналы ×6")

    def test_new_lock_after_clearing_focuses_again(self):
        """После снятия лока новый лок другой планеты снова даёт её карточку."""
        state = GameState()
        self._icy(state, 1, 4)
        second = self._icy(state, 2, 2)
        second.name = "Test 2"
        state.apply_status(
            {
                "Flags": 0,
                "GuiFocus": 9,
                "Destination": {"System": 1, "Body": 1, "Name": "Test 1"},
            }
        )
        state.apply_status({"Flags": 0, "GuiFocus": 9})
        board = hudmodel.build_bio_board(state)
        assert board is not None
        self.assertEqual(board.title, "биосигналы ×6")

        state.apply_status(
            {
                "Flags": 0,
                "GuiFocus": 9,
                "Destination": {"System": 1, "Body": 2, "Name": "Test 2"},
            }
        )
        board = hudmodel.build_bio_board(state)
        assert board is not None
        self.assertTrue(board.title.startswith("2 · био ×2"), board.title)

    def test_manual_reset_shows_all_bio(self):
        """F11/трей: сброс возвращает сводку, даже если FSS держит карточку тела."""
        state = GameState()
        self._icy(state, 1, 4)
        self._icy(state, 2, 2)
        state.last_fss_body_id = 1
        state.status.gui_focus = 9
        board = hudmodel.build_bio_board(state)
        assert board is not None
        self.assertTrue(board.title.startswith("1 · био ×4"), board.title)

        state.reset_bio_overview()
        board = hudmodel.build_bio_board(state)
        assert board is not None
        self.assertEqual(board.title, "биосигналы ×6")

        # новый FSS по другому телу — карточка снова работает
        state.apply(
            {
                "event": "FSSBodySignals",
                "BodyID": 2,
                "BodyName": "Test 2",
                "Signals": [{"Type": "Biological", "Count": 2}],
            }
        )
        board = hudmodel.build_bio_board(state)
        assert board is not None
        self.assertTrue(board.title.startswith("2 · био ×2"), board.title)

    def test_star_route_destination_shows_system_bio(self):
        """Destination.Body = 0 (звезда / точка маршрута) — сводка био, не скрытие."""
        from edhud.model import FLAG_HAS_LAT_LONG

        state = GameState()
        state.system.bodies[0] = Body(body_id=0, name="Test A", star_type="K", is_star=True)
        self._icy(state, 1, 4)
        second = self._icy(state, 2, 2)
        second.name = "Test 2"
        state.in_atmosphere = True
        state.apply_status(
            {
                "Flags": FLAG_HAS_LAT_LONG,
                "BodyID": 1,
                "BodyName": "Test 1",
                "Latitude": 10.0,
                "Longitude": 20.0,
                "Altitude": 5_000,
                "Destination": {"System": 1, "Body": 0, "Name": "Test A"},
            }
        )
        self.assertTrue(state.in_atmosphere)
        self.assertFalse(hudmodel._blocks_system_bio(state))
        board = hudmodel.build_bio_board(state)
        self.assertIsNotNone(board)
        assert board is not None
        self.assertEqual(board.title, "биосигналы ×6")

    def test_fss_bio_with_route_star_destination_shows_board(self):
        """FSS нашёл био, в Destination висит следующая звезда маршрута — панель всё равно есть."""
        state = GameState()
        state.system.name = "Test"
        state.apply(
            {
                "event": "FSSBodySignals",
                "BodyID": 1,
                "BodyName": "Test 1",
                "Signals": [{"Type": "Biological", "Count": 3}],
            }
        )
        state.apply_status(
            {
                "Flags": 0,
                "GuiFocus": 9,
                "Destination": {"System": 2, "Body": 0, "Name": "Next Star"},
            }
        )
        board = hudmodel.build_bio_board(state)
        self.assertIsNotNone(board)
        assert board is not None
        self.assertIn("био", board.title.lower())

    def test_lock_bio_planet_shows_card_even_with_prior_route(self):
        """Лок био-планеты показывает её карточку."""
        state = GameState()
        self._icy(state, 1, 4)
        second = self._icy(state, 2, 2)
        second.name = "Test 2"
        state.apply_status(
            {
                "Flags": 0,
                "Destination": {"System": 1, "Body": 1, "Name": "Test 1"},
            }
        )
        board = hudmodel.build_bio_board(state)
        self.assertIsNotNone(board)
        assert board is not None
        self.assertTrue(board.title.startswith("1 · био ×4"), board.title)

    def test_carrier_lock_hides_system_bio(self):
        """Лок карриера — панель био скрыта, даже если Destination.Body указывает на био-тело."""
        state = GameState()
        self._icy(state, 1, 4)
        second = self._icy(state, 2, 2)
        second.name = "Test 2"
        state.carrier.carrier_id = 1
        state.carrier.callsign = "GHY-7TZ"
        state.carrier.system = "Test"

        board = hudmodel.build_bio_board(state)
        self.assertIsNotNone(board)
        assert board is not None
        self.assertEqual(board.title, "биосигналы ×6")

        # игра часто ставит Body = планета парковки, Name = позывной
        state.apply_status(
            {
                "Flags": 0,
                "Destination": {"System": 1, "Body": 1, "Name": "GHY-7TZ"},
            }
        )
        self.assertTrue(hudmodel._destination_is_carrier(state))
        self.assertIsNone(hudmodel.build_bio_board(state))

        # чужой карриер по шаблону позывного
        state.apply_status(
            {
                "Flags": 0,
                "Destination": {"System": 1, "Body": 2, "Name": "ABC-123"},
            }
        )
        self.assertIsNone(hudmodel.build_bio_board(state))

    def test_liftoff_keeps_planet_while_near(self):
        """После взлёта (R), пока BodyID+lat — био этой планеты, не сводка системы."""
        from edhud.model import FLAG_HAS_LAT_LONG

        state = GameState()
        self._icy(state, 1, 4)
        second = self._icy(state, 2, 2)
        second.name = "Test 2"
        state.apply_status(
            {
                "Flags": (1 << 1) | FLAG_HAS_LAT_LONG,
                "BodyID": 1,
                "BodyName": "Test 1",
                "Latitude": 10.0,
                "Longitude": 20.0,
                "Destination": {"System": 1, "Body": 1, "Name": "Test 1"},
            }
        )
        board = hudmodel.build_bio_board(state)
        assert board is not None
        self.assertTrue(board.title.startswith("1 · био ×4"), board.title)

        state.apply({"event": "Liftoff", "Body": "Test 1", "BodyID": 1})
        state.apply_status(
            {
                "Flags": FLAG_HAS_LAT_LONG,
                "BodyID": 1,
                "BodyName": "Test 1",
                "Latitude": 10.0,
                "Longitude": 20.0,
                "Altitude": 500,
                "Destination": {"System": 1, "Body": 1, "Name": "Test 1"},
            }
        )
        self.assertTrue(state.bio_force_system)
        board = hudmodel.build_bio_board(state)
        self.assertIsNotNone(board)
        assert board is not None
        self.assertTrue(board.title.startswith("1 · био ×4"), board.title)
        self.assertNotIn("Test 2", "\n".join(board.plain()))

    def test_leavebody_restores_system_bio(self):
        """LeaveBody → сводка всех био; залипший Destination больше не держит карточку."""
        from edhud.model import FLAG_HAS_LAT_LONG

        state = GameState()
        self._icy(state, 1, 4)
        second = self._icy(state, 2, 2)
        second.name = "Test 2"
        state.apply_status(
            {
                "Flags": FLAG_HAS_LAT_LONG,
                "BodyID": 1,
                "BodyName": "Test 1",
                "Latitude": 10.0,
                "Longitude": 20.0,
                "Destination": {"System": 1, "Body": 1, "Name": "Test 1"},
            }
        )
        assert hudmodel.build_bio_board(state) is not None

        state.apply({"event": "LeaveBody", "Body": "Test 1", "BodyID": 1})
        state.apply_status(
            {
                "Flags": 0,
                "Destination": {"System": 1, "Body": 1, "Name": "Test 1"},
            }
        )
        self.assertTrue(state.bio_force_system)
        board = hudmodel.build_bio_board(state)
        self.assertIsNotNone(board)
        assert board is not None
        self.assertEqual(board.title, "биосигналы ×6")

        # лок другой планеты снимает сводку
        state.apply_status(
            {
                "Flags": 0,
                "Destination": {"System": 1, "Body": 2, "Name": "Test 2"},
            }
        )
        self.assertFalse(state.bio_force_system)
        board = hudmodel.build_bio_board(state)
        assert board is not None
        self.assertTrue(board.title.startswith("2 · био ×2"), board.title)

    def test_planet_without_bio_hides_the_system_summary(self):
        """На планете без биологии сводку системы не показываем."""
        state = GameState()
        self._icy(state, 1, 2)
        bare = Body(body_id=7, name="Test 7", planet_class="Rocky body", landable=True)
        state.system.bodies[7] = bare
        state.status.flags = 1 << 1  # FLAG_LANDED
        state.status.body_id = 7
        state.status.body_name = "Test 7"
        self.assertIsNone(hudmodel.build_bio_board(state))

    def test_lock_planet_without_bio_hides_system_bio(self):
        """Залочили планету без био — левый дашборд не показывает чужие биосигналы."""
        state = GameState()
        self._icy(state, 1, 4)
        second = self._icy(state, 2, 2)
        second.name = "Test 2"
        bare = Body(
            body_id=7,
            name="Test 7",
            planet_class="Rocky body",
            landable=True,
            bio_signals=0,
            signals_known=True,
            signals_local=True,
        )
        state.system.bodies[7] = bare

        # без лока — сводка всех био
        board = hudmodel.build_bio_board(state)
        self.assertIsNotNone(board)
        assert board is not None
        self.assertEqual(board.title, "биосигналы ×6")

        # лок бесплодной планеты — панель скрыта
        state.apply_status(
            {
                "Flags": 0,
                "Destination": {"System": 1, "Body": 7, "Name": "Test 7"},
            }
        )
        self.assertIsNone(hudmodel.build_bio_board(state))

        # лок био-планеты — её карточка
        state.apply_status(
            {
                "Flags": 0,
                "Destination": {"System": 1, "Body": 1, "Name": "Test 1"},
            }
        )
        board = hudmodel.build_bio_board(state)
        self.assertIsNotNone(board)
        assert board is not None
        self.assertTrue(board.title.startswith("1 · био ×4"), board.title)
        self.assertNotIn("Test 2", "\n".join(board.plain()))

    def test_signal_price_is_per_signal_not_per_body(self):
        """В сводке цена стоит у каждого сигнала, итог планеты — под ними."""
        state = GameState()
        body = self._icy(state, 1, 2)
        body.genuses = {"$Codex_Ent_Bacterial_Genus_Name;": 1}
        body.dss_scanned = True
        board = hudmodel.build_bio_board(state)
        self.assertIsNotNone(board)
        assert board is not None
        signal_lines = [line for line in board.lines if "Bacterium" in line.text]
        self.assertTrue(signal_lines)
        for line in signal_lines:
            self.assertRegex(line.text, r"\d[\d\s]{5,}")
        total_index = next(
            index for index, line in enumerate(board.lines) if "итого по планете" in line.text
        )
        self.assertGreater(total_index, board.lines.index(signal_lines[-1]))

    def test_analysed_bios_use_exact_total_not_prediction_span(self):
        """После взятия всех био: точная сумма строк, без вилки предсказаний и без FF×5."""
        from edhud import values
        from edhud.model import Organic

        state = GameState()
        body = self._icy(state, 1, 2)
        body.was_footfalled = False
        body.genuses = {
            "$Codex_Ent_Bacterial_Genus_Name;": 1,
            "$Codex_Ent_Stratum_Genus_Name;": 1,
        }
        body.dss_scanned = True
        body.organisms["bact"] = Organic(
            key="bact",
            genus="$Codex_Ent_Bacterial_Genus_Name;",
            species="$Codex_Ent_Bacterial_05_Name;",
            genus_local="Bacterium",
            species_local="Bacterium Cerbrus",
            variant_local="Bacterium Cerbrus - Green",
            analysed=True,
            samples=3,
            was_logged=False,
        )
        body.organisms["strat"] = Organic(
            key="strat",
            genus="$Codex_Ent_Stratum_Genus_Name;",
            species="$Codex_Ent_Stratum_07_Name;",
            genus_local="Stratum",
            species_local="Stratum Cucumisis",
            variant_local="Stratum Cucumisis - Lime",
            analysed=True,
            samples=3,
            was_logged=False,
        )
        expected = sum(organic.payout for organic in body.organisms.values())
        self.assertGreater(expected, 0)

        # сводка без лока
        board = hudmodel.build_bio_board(state)
        self.assertIsNotNone(board)
        assert board is not None
        text = "\n".join(board.plain())
        self.assertIn("готово", text)
        self.assertNotIn("?", text)
        self.assertIn(values.credits(expected), text)
        self.assertNotIn("–", "\n".join(footer for footer, _ in board.footers))
        self.assertNotIn("футфол", text)
        self.assertNotIn("FF+", text)
        self.assertIn("FF", text)

        # карточка с локом — те же точные цифры
        state.apply_status(
            {
                "Flags": 0,
                "BodyID": 1,
                "BodyName": body.name,
                "Destination": {"System": 1, "Body": 1, "Name": body.name},
            }
        )
        focused = hudmodel.build_bio_board(state)
        self.assertIsNotNone(focused)
        assert focused is not None
        self.assertTrue(focused.title.startswith("1 · био ×2"), focused.title)
        focus_text = "\n".join(focused.plain())
        self.assertIn(values.credits(expected), focus_text)
        self.assertNotIn("футфол", focus_text)
        self.assertNotIn("FF+", focus_text)

    def test_partial_analysed_total_is_exact_collected_only(self):
        """Хотя бы один сданный био: итог планеты/системы только по сданным, цена зелёная."""
        from edhud import values
        from edhud.model import Organic

        state = GameState()
        body = self._icy(state, 1, 3)
        body.was_footfalled = True
        body.genuses = {
            "$Codex_Ent_Tubus_Genus_Name;": 1,
            "$Codex_Ent_Bacterial_Genus_Name;": 1,
            "$Codex_Ent_Tussocks_Genus_Name;": 1,
        }
        body.dss_scanned = True
        body.organisms["tubus"] = Organic(
            key="tubus",
            genus="$Codex_Ent_Tubus_Genus_Name;",
            species="$Codex_Ent_Tubus_01_Name;",
            genus_local="Tubus",
            species_local="Tubus Cavas",
            variant_local="Tubus Cavas - Red",
            analysed=True,
            samples=3,
            was_logged=True,
        )
        collected = body.organisms["tubus"].payout
        self.assertGreater(collected, 0)

        # карточка планеты: total = только сданное, без прогнозов
        state.apply_status(
            {
                "Flags": 0,
                "BodyID": 1,
                "BodyName": body.name,
                "Destination": {"System": 1, "Body": 1, "Name": body.name},
            }
        )
        focused = hudmodel.build_bio_board(state)
        self.assertIsNotNone(focused)
        assert focused is not None
        footer_text = "\n".join(text for text, _ in focused.footers)
        self.assertIn(values.credits(collected), footer_text)
        self.assertTrue(any(text.startswith("итого ") and "≈" not in text for text, _ in focused.footers))
        done_line = next(line for line in focused.lines if "Tubus" in line.text and "готово" in line.text)
        self.assertTrue(any(seg.style == "ok" for seg in done_line.tail), done_line.tail)

        # сводка системы: общий итог тоже только по сданным
        state.apply_status(
            {
                "Flags": 0,
                "BodyID": 0,
                "BodyName": "Test A",
                "Destination": {"System": 1, "Body": 0, "Name": "Test A"},
            }
        )
        state.bio_force_system = True
        board = hudmodel.build_bio_board(state)
        self.assertIsNotNone(board)
        assert board is not None
        self.assertEqual(board.title, "биосигналы ×3")
        planet_total = next(line for line in board.lines if "итого по планете" in line.text)
        self.assertIn(values.credits(collected), planet_total.text)
        system_footer = "\n".join(text for text, _ in board.footers)
        self.assertIn(values.credits(collected), system_footer)
        self.assertTrue(any(text.startswith("итого ") and "≈" not in text for text, _ in board.footers))

    def test_jump_hides_the_board(self):
        state = GameState()
        self._icy(state)
        state.apply({"event": "FSDJump", "StarSystem": "Next", "SystemAddress": 99})
        self.assertIsNone(state.last_fss_body_id)
        self.assertIsNone(hudmodel.build_bio_board(state))

    def test_panel_draws_the_title(self):
        import tkinter as tk

        from edhud.biooverlay import BioPanel
        from edhud.config import Config

        state = GameState()
        body = self._icy(state)
        state.last_fss_body_id = body.body_id
        state.status.gui_focus = 9
        board = hudmodel.build_bio_board(state)
        root = tk.Tk()
        root.withdraw()
        try:
            panel = BioPanel(root, Config())
            assert board is not None
            panel._draw(board)
            panel.win.update_idletasks()
            texts = [
                panel.canvas.itemcget(item, "text")
                for item in panel.canvas.find_withtag("all")
                if panel.canvas.type(item) == "text"
            ]
            self.assertIn(board.title, texts)
            self.assertTrue(any("Bacterium" in text for text in texts))
            self.assertLess(panel._x, 80)
            panel.destroy()
        finally:
            root.destroy()

    def test_docked_makes_hud_and_bio_fully_transparent(self):
        """Сели на станцию/авианосец — HUD alpha 0.0, био-панель скрыта."""
        from types import SimpleNamespace

        from edhud.config import Config
        from edhud.overlay import Overlay

        class FakeRoot:
            def __init__(self):
                self.alpha = None

            def attributes(self, _name, value=None):
                if value is not None:
                    self.alpha = value
                return self.alpha

        class FakeBio:
            def __init__(self):
                self._parent_visible = True

            def set_parent_visible(self, visible):
                self._parent_visible = visible

        cfg = Config()
        overlay = SimpleNamespace(
            root=FakeRoot(),
            bio=FakeBio(),
            cfg=cfg,
            _docked=False,
            _planet_dim=False,
            _visible=True,
        )
        overlay.apply_opacity = lambda: Overlay.apply_opacity(overlay)
        overlay.set_planet_dim = lambda dim: Overlay.set_planet_dim(overlay, dim)

        Overlay.apply_opacity(overlay)
        self.assertAlmostEqual(float(overlay.root.alpha), float(cfg.opacity))

        Overlay.set_docked(overlay, True)
        self.assertEqual(float(overlay.root.alpha), 0.0)
        self.assertFalse(overlay.bio._parent_visible)

        # посадка в атмосфере не должна вернуть панель: приоритет у доку
        Overlay.set_planet_dim(overlay, True)
        self.assertEqual(float(overlay.root.alpha), 0.0)
        self.assertFalse(overlay.bio._parent_visible)

        Overlay.set_docked(overlay, False)
        self.assertGreater(float(overlay.root.alpha), 0.0)
        self.assertTrue(overlay.bio._parent_visible)

    def test_status_flag_docked_is_recognised(self):
        state = GameState()
        state.status.update({"Flags": 1 << 0})
        self.assertTrue(state.status.docked)
        state.status.update({"Flags": 0})
        self.assertFalse(state.status.docked)

    def test_panel_width_ignores_long_radar_title(self):
        """Длинный radar_empty не должен раздувать панель вдвое (номад/SRV)."""
        import tkinter as tk

        from edhud.biooverlay import BioPanel, RADAR_SIZE
        from edhud.config import Config
        from edhud.hudmodel import BioBoard, BioLine, Segment
        from edhud.model import RadarView

        short = BioBoard(
            title="биосигналы ×2",
            lines=[BioLine(segments=[Segment("1 a  ×2", "text")])],
            footers=[("итого ≈ 1 000 000", "fg")],
        )
        long_radar = BioBoard(
            title="биосигналы ×2",
            lines=[BioLine(segments=[Segment("1 a  ×2", "text")])],
            footers=[("итого ≈ 1 000 000", "fg")],
            radar=RadarView(
                title="Bacterium, Stratum · пока не взята первая проба — отметки не видны",
                range_m=500.0,
                need_m=0,
                heading=0.0,
                ready=False,
                blips=(),
            ),
        )
        root = tk.Tk()
        root.withdraw()
        try:
            panel = BioPanel(root, Config())
            panel._draw(short)
            panel.win.update_idletasks()
            narrow = panel._width
            panel._draw(long_radar)
            panel.win.update_idletasks()
            with_radar = panel._width
            # радар даёт квадрат ~RADAR_SIZE, но не ширину всей длинной фразы
            self.assertLessEqual(with_radar, max(narrow, RADAR_SIZE + 40) + 24)
            self.assertLess(with_radar, 420)
            texts = [
                panel.canvas.itemcget(item, "text")
                for item in panel.canvas.find_withtag("all")
                if panel.canvas.type(item) == "text"
            ]
            self.assertTrue(any("первая проба" in text or "отметки" in text for text in texts))
            panel.destroy()
        finally:
            root.destroy()


class SampleGuideTests(unittest.TestCase):
    def _state(self) -> GameState:
        state = GameState()
        state.system.address = 1
        state.system.name = "Test"
        state.system.bodies[4] = Body(body_id=4, name="Test 1 a", radius=6_000_000.0, landable=True)
        state.apply(
            {
                "event": "ScanOrganic",
                "ScanType": "Log",
                "Genus": "$Codex_Ent_Fonticulus_Genus_Name;",
                "Genus_Localised": "Fonticulua",
                "Species": "$Codex_Ent_Fonticulus_01_Name;",
                "Species_Localised": "Fonticulua Segmentatus",
                "BodyID": 4,
                "BodyName": "Test 1 a",
                "SystemAddress": 1,
            }
        )
        state.system.bodies[4].organisms[
            "$Codex_Ent_Fonticulus_01_Name;"
        ].sample_pos = [(0.0, 0.0)]
        return state

    def _status(self, state: GameState, lat: float, lon: float, heading: float = 0.0) -> None:
        state.apply_status(
            {
                "Latitude": lat,
                "Longitude": lon,
                "Heading": heading,
                "PlanetRadius": 6_000_000.0,
                "BodyID": 4,
                "Flags": 1 << 24,
            }
        )

    def test_close_sample_points_away_even_from_the_ship(self):
        state = self._state()
        self._status(state, 0.0, 0.001, heading=0.0)
        self.assertEqual(state.mode, "Ship")
        plan = state.sample_plan()
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.need_m, 500)
        self.assertFalse(plan.ready)
        sample = next(guide for guide in plan.guides if guide.kind == "sample")
        away = next(guide for guide in plan.guides if guide.kind == "away")
        self.assertAlmostEqual(sample.distance_m, 104.7, delta=2)
        self.assertFalse(sample.ready)
        self.assertAlmostEqual(sample.bearing or 0, 270, delta=2)
        self.assertAlmostEqual(away.bearing or 0, 90, delta=2)
        self.assertGreater(away.distance_m, 300)
        view = hudmodel.build_view(state, Config(), expanded=False)
        text = "\n".join(view.plain())
        self.assertIn("интервал 500 м", text)
        self.assertIn("отойти ещё", text)
        self.assertIn("курс", text)
        self.assertIn("осталось", text)
        self.assertIn("от прошлой", text)

    def test_far_enough_sample_can_be_taken(self):
        state = self._state()
        self._status(state, 0.0, 0.01, heading=90.0)
        plan = state.sample_plan()
        assert plan is not None
        self.assertTrue(plan.ready)
        self.assertTrue(all(guide.kind != "away" for guide in plan.guides))
        view = hudmodel.build_view(state, Config(), expanded=False)
        text = "\n".join(view.plain())
        self.assertIn("можно брать следующую", text)

    def test_codex_spot_is_a_bearing_when_outside_the_colony(self):
        state = self._state()
        state.apply(
            {
                "event": "CodexEntry",
                "Name": "$Codex_Ent_Fonticulus_01_M_Name;",
                "Name_Localised": "Fonticulua Segmentatus - Amethyst",
                "Category": "$Codex_Category_Biology;",
                "SubCategory": "$Codex_SubCategory_Organic_Structures;",
                "SystemAddress": 1,
                "BodyID": 4,
                "Latitude": 0.02,
                "Longitude": 0.01,
            }
        )
        self._status(state, 0.0, 0.01, heading=0.0)
        plan = state.sample_plan()
        assert plan is not None
        spots = [guide for guide in plan.guides if guide.kind == "spot"]
        self.assertEqual(len(spots), 1)
        self.assertIn("Fonticulua", spots[0].title)
        self.assertAlmostEqual(spots[0].bearing or 0, 0, delta=5)
        self.assertTrue(spots[0].ready)

    def test_without_coordinates_there_is_no_plan(self):
        state = self._state()
        self.assertIsNone(state.sample_plan())

    def test_radar_shows_colony_ring_and_same_genus_spots(self):
        state = self._state()
        state.system.bodies[4].bio_signals = 2
        state.system.bodies[4].signals_local = True
        state.apply(
            {
                "event": "CodexEntry",
                "Name": "$Codex_Ent_Fonticulus_01_M_Name;",
                "Name_Localised": "Fonticulua Segmentatus - Amethyst",
                "Category": "$Codex_Category_Biology;",
                "SubCategory": "$Codex_SubCategory_Organic_Structures;",
                "SystemAddress": 1,
                "BodyID": 4,
                "Latitude": 0.02,
                "Longitude": 0.01,
            }
        )
        self._status(state, 0.0, 0.001, heading=0.0)
        radar = state.radar_view()
        self.assertIsNotNone(radar)
        assert radar is not None
        self.assertEqual(radar.need_m, 500)
        self.assertFalse(radar.ready)
        self.assertTrue(any(blip.kind == "sample" for blip in radar.blips))
        self.assertTrue(any(blip.kind == "away" for blip in radar.blips))
        board = hudmodel.build_bio_board(state)
        self.assertIsNotNone(board)
        assert board is not None
        self.assertIsNotNone(board.radar)
        self.assertTrue(any(line.startswith("radar:") for line in board.plain()))

    def test_radar_ignores_stale_samples_and_says_step_away(self):
        """Старые пробы в километрах не должны лезть на обод, а текст — говорить, куда идти."""
        state = GameState()
        state.system.address = 1
        state.system.name = "Test"
        body = Body(
            body_id=4,
            name="Test 1 a",
            radius=6_000_000.0,
            landable=True,
            bio_signals=1,
            signals_local=True,
        )
        organic = Organic(
            key="stratum",
            genus="$Codex_Ent_Stratum_Genus_Name;",
            species="$Codex_Ent_Stratum_07_Name;",
            genus_local="Stratum",
            samples=1,
            sample_pos=[(0.00191, 0.0), (0.09, 0.0), (0.18, 0.0)],  # 200 м, 10 км, 20 км
        )
        body.organisms[organic.key] = organic
        state.system.bodies[4] = body
        state.apply_status(
            {
                "Latitude": 0.0,
                "Longitude": 0.0,
                "Heading": 0.0,
                "PlanetRadius": 6_000_000.0,
                "BodyID": 4,
                "Flags": 1 << 24,
            }
        )
        radar = state.radar_view()
        assert radar is not None
        samples = [blip for blip in radar.blips if blip.kind == "sample"]
        self.assertEqual(len(samples), 1)
        self.assertAlmostEqual(samples[0].distance_m, 200, delta=20)
        self.assertIn("отойди ещё", radar.title)
        self.assertIn("300", radar.title)
        self.assertTrue(any(blip.kind == "away" for blip in radar.blips))

    def test_radar_lists_any_spots_before_first_sample(self):
        state = GameState()
        state.system.address = 1
        state.system.name = "Test"
        body = Body(
            body_id=4,
            name="Test 1 a",
            radius=6_000_000.0,
            landable=True,
            bio_signals=1,
            signals_local=True,
            bio_spots=[{"lat": 0.01, "lon": 0.0, "genus": "$Codex_Ent_Bacterial_Genus_Name;", "name": "Bacterium"}],
        )
        state.system.bodies[4] = body
        state.apply_status(
            {
                "Latitude": 0.0,
                "Longitude": 0.0,
                "Heading": 0.0,
                "PlanetRadius": 6_000_000.0,
                "BodyID": 4,
                "Flags": 1 << 24,
            }
        )
        radar = state.radar_view()
        self.assertIsNotNone(radar)
        assert radar is not None
        self.assertEqual(radar.need_m, 0)
        self.assertEqual(radar.blips[0].kind, "spot")
        self.assertIn("Bacterium", radar.blips[0].label)

    def test_radar_placeholder_without_spots_near_surface(self):
        state = GameState()
        state.system.address = 1
        body = Body(
            body_id=4,
            name="Test 1 a",
            radius=6_000_000.0,
            landable=True,
            bio_signals=2,
            signals_local=True,
            genuses={"$Codex_Ent_Stratum_Genus_Name;": 1},
        )
        state.system.bodies[4] = body
        state.apply_status(
            {
                "Latitude": 10.0,
                "Longitude": 20.0,
                "Heading": 90.0,
                "PlanetRadius": 6_000_000.0,
                "BodyID": 4,
                "Altitude": 2_000.0,
                "Flags": 1 << 24,
            }
        )
        radar = state.radar_view()
        self.assertIsNotNone(radar)
        assert radar is not None
        self.assertEqual(radar.blips, ())
        self.assertIn("пока не взята первая проба", radar.title)
        self.assertIn("Stratum", radar.title)

    def test_dss_probe_range_scales_with_radius(self):
        from edhud.model import dss_probe_altitude_m, format_dss_range

        small = dss_probe_altitude_m(500_000.0)
        large = dss_probe_altitude_m(50_000_000.0)
        self.assertGreater(large, small)
        self.assertIn("км", format_dss_range(500_000.0))
        self.assertIn("ls", format_dss_range(50_000_000.0))

    def test_dss_in_probe_range_on_orbital_cruise(self):
        state = GameState()
        state.system.address = 1
        state.system.bodies[2] = Body(
            body_id=2,
            name="Here 2",
            planet_class="Icy body",
            radius=2_000_000.0,
            dss_scanned=False,
        )
        state.apply_status(
            {
                "Flags": (1 << 4) | (1 << 21),
                "Latitude": 1.0,
                "Longitude": 2.0,
                "Altitude": 20_000_000.0,
                "PlanetRadius": 2_000_000.0,
                "BodyID": 2,
                "Destination": {"System": 1, "Body": 2, "Name": "Here 2"},
            }
        )
        # limit≈31 Mm — 20 Mm уже в зоне запуска проб
        self.assertTrue(state.dss_in_probe_range())

    def test_dss_in_probe_range_matches_too_fast_hud(self):
        """Голос на дистанции запуска проб и ниже, пока не у самой поверхности."""
        state = GameState()
        state.system.address = 1
        # R=3 Mm → limit≈46.5 Mm
        state.system.bodies[2] = Body(
            body_id=2,
            name="Here 2",
            planet_class="Rocky body",
            radius=3_000_000.0,
            dss_scanned=False,
        )
        state.apply_status(
            {
                "Flags": 1 << 4,  # supercruise, без HasLatLong
                "Altitude": 80_000_000.0,
                "PlanetRadius": 3_000_000.0,
                "Destination": {"System": 1, "Body": 2, "Name": "Here 2"},
            }
        )
        self.assertFalse(state.dss_in_probe_range())
        # внутри дистанции запуска
        state.apply_status(
            {
                "Flags": 1 << 4,
                "Altitude": 20_000_000.0,
                "PlanetRadius": 3_000_000.0,
                "Destination": {"System": 1, "Body": 2, "Name": "Here 2"},
            }
        )
        self.assertTrue(state.dss_in_probe_range())
        # ещё далеко
        state.apply_status(
            {
                "Flags": 1 << 4,
                "Altitude": 200_000_000.0,
                "PlanetRadius": 3_000_000.0,
                "Destination": {"System": 1, "Body": 2, "Name": "Here 2"},
            }
        )
        self.assertFalse(state.dss_in_probe_range())
        # уже у поверхности, не подлёт к пробам
        state.apply_status(
            {
                "Flags": 1 << 4,
                "Altitude": 1_000.0,
                "PlanetRadius": 3_000_000.0,
                "Destination": {"System": 1, "Body": 2, "Name": "Here 2"},
            }
        )
        self.assertFalse(state.dss_in_probe_range())

    def test_dss_in_probe_range_saa_without_altitude(self):
        """Открытый DSS без высоты — ещё не подлёт, «Тормози» не звучит."""
        state = GameState()
        state.system.address = 2284083844354
        state.system.bodies[3] = Body(
            body_id=3,
            name="Smojai NP-A c8 A 1",
            planet_class="Water world",
            radius=6_813_696.0,
            dss_scanned=False,
        )
        state.apply_status(
            {
                "Flags": (1 << 4) | (1 << 24) | (1 << 27),
                "GuiFocus": 10,
                "Destination": {
                    "System": 2284083844354,
                    "Body": 3,
                    "Name": "Smojai NP-A c8 A 1",
                },
            }
        )
        self.assertFalse(state.dss_in_probe_range())
        state.apply_status(
            {
                "Flags": (1 << 4) | (1 << 6) | (1 << 24) | (1 << 27),
                "GuiFocus": 0,
                "Destination": {
                    "System": 2284083844354,
                    "Body": 3,
                    "Name": "Smojai NP-A c8 A 1",
                },
            }
        )
        self.assertFalse(state.dss_in_probe_range())

    def test_dss_in_probe_range_skips_after_speed_drop(self):
        """HasLatLong без высоты = уже сбросили скорость — «Тормози» не орём."""
        state = GameState()
        state.system.address = 1
        state.system.bodies[2] = Body(
            body_id=2,
            name="Here 2",
            planet_class="Icy body",
            radius=2_000_000.0,
        )
        state.apply_status(
            {
                "Flags": (1 << 4) | (1 << 21) | (1 << 27),
                "GuiFocus": 10,
                "Latitude": 1.0,
                "Longitude": 2.0,
                "Destination": {"System": 1, "Body": 2, "Name": "Here 2"},
            }
        )
        self.assertFalse(state.dss_in_probe_range())

    def test_dss_target_resolves_ring_to_planet_before_ring_scan(self):
        """Smojai ME-A c1-1 B 4: Destination = кольцо (BodyID 53), Scan кольца ещё нет."""
        from edhud.alerts import AlertEngine

        state = GameState()
        state.system.address = 360542704906
        state.system.bodies[51] = Body(
            body_id=51,
            name="Smojai ME-A c1-1 B 4",
            planet_class="Sudarsky class I gas giant",
            radius=32_204_760.0,
            dss_scanned=False,
            has_rings=True,
        )
        state.apply_status(
            {
                "Flags": (1 << 4) | (1 << 24) | (1 << 27),
                "GuiFocus": 10,
                "Destination": {
                    "System": 360542704906,
                    "Body": 53,
                    "Name": "Smojai ME-A c1-1 B 4 B Ring",
                },
            }
        )
        target = state.dss_target_body()
        assert target is not None
        self.assertEqual(target.body_id, 51)
        self.assertFalse(state.dss_in_probe_range())

        # limit≈499 Mm — высота внутри зоны запуска
        state.apply_status(
            {
                "Flags": (1 << 4) | (1 << 24) | (1 << 27),
                "GuiFocus": 10,
                "Altitude": 200_000_000.0,
                "PlanetRadius": 32_204_760.0,
                "Destination": {
                    "System": 360542704906,
                    "Body": 53,
                    "Name": "Smojai ME-A c1-1 B 4 B Ring",
                },
            }
        )
        self.assertTrue(state.dss_in_probe_range())
        engine = AlertEngine()
        engine.arm()
        # голосовое «тормози — зона DSS» убрано из настроек, алертов больше нет
        self.assertEqual(engine.handle_status(state), [])

    def test_dss_in_probe_range_saa_does_not_override_out_of_range(self):
        """SAA открыт, но Altitude выше лимита — Out of Range, не «Тормози»."""
        state = GameState()
        state.system.address = 1
        state.system.bodies[51] = Body(
            body_id=51,
            name="Smojai ME-A c1-1 B 4",
            planet_class="Sudarsky class I gas giant",
            radius=32_204_760.0,
        )
        state.apply_status(
            {
                "Flags": 1 << 4,
                "GuiFocus": 10,
                # limit≈499 Mm, warn≈1.5 Gm — берём заведомо выше warn
                "Altitude": 3_000_000_000.0,
                "Destination": {
                    "System": 1,
                    "Body": 51,
                    "Name": "Smojai ME-A c1-1 B 4",
                },
            }
        )
        self.assertFalse(state.dss_in_probe_range())


class AppearanceTests(unittest.TestCase):
    def test_light_palette_and_settings_tab(self):
        import tkinter as tk
        from tkinter import ttk

        from edhud.config import Config, palette
        from edhud.settings import SettingsDialog, _parse_color

        self.assertEqual(_parse_color("#ABC"), "#aabbcc")
        self.assertIsNone(_parse_color("нет"))
        light = palette("light")
        self.assertNotEqual(light["bg"], palette("dark")["bg"])
        self.assertNotEqual(light["text"], palette("dark")["text"])

        root = tk.Tk()
        root.withdraw()
        try:
            dialog = SettingsDialog(root, Config())
            titles: list[str] = []

            def walk(widget) -> None:
                if isinstance(widget, ttk.Notebook):
                    titles.extend(widget.tab(tab, "text") for tab in widget.tabs())
                for child in widget.winfo_children():
                    walk(child)

            walk(dialog.win)
            self.assertIn("Оформление и локализация", titles)
            self.assertIn("Окна", titles)
            dialog.theme.set("light")
            dialog._apply_theme_to_fields()
            self.assertEqual(dialog.color_vars["bg"].get(), light["bg"])
            self.assertEqual(dialog.color_vars["text"].get(), light["text"])
            self.assertTrue(hasattr(dialog, "main_x"))
            self.assertTrue(hasattr(dialog, "bio_opacity"))
            dialog.win.update_idletasks()
            # Кнопка Save всегда внизу окна; высота не больше экрана с запасом.
            self.assertLessEqual(dialog.win.winfo_height(), dialog.win.winfo_screenheight() - 40)
            self.assertEqual(dialog._save_btn.cget("text"), "Сохранить")
            self.assertIs(dialog._save_btn.winfo_toplevel(), dialog.win)
            dialog.win.destroy()
        finally:
            root.destroy()

    def test_settings_fit_caps_height_on_short_screen(self):
        import tkinter as tk

        from edhud.config import Config
        from edhud.settings import SettingsDialog

        root = tk.Tk()
        root.withdraw()
        try:
            dialog = SettingsDialog(root, Config())
            dialog.win.winfo_screenheight = lambda: 900  # type: ignore[method-assign]
            dialog.win.winfo_screenwidth = lambda: 1280  # type: ignore[method-assign]
            dialog.win.winfo_reqheight = lambda: 1400  # type: ignore[method-assign]
            dialog.win.winfo_reqwidth = lambda: 700  # type: ignore[method-assign]
            placed: list[str] = []
            dialog.win.geometry = placed.append  # type: ignore[method-assign]
            dialog.win.minsize = lambda *_a, **_k: None  # type: ignore[method-assign]
            dialog._fit_to_screen()
            self.assertTrue(placed)
            # 900 - 96 = 804
            self.assertRegex(placed[-1], r"^700x804\+")
            dialog.win.destroy()
        finally:
            root.destroy()

    def test_settings_visible_when_overlay_withdrawn(self):
        """После F10/скрытия оверлея настройки из трея всё ещё должны открываться."""
        import tkinter as tk

        from edhud.config import Config
        from edhud.settings import SettingsDialog

        root = tk.Tk()
        root.withdraw()
        root.update_idletasks()
        try:
            self.assertFalse(bool(root.winfo_viewable()))
            dialog = SettingsDialog(root, Config())
            dialog.win.update_idletasks()
            self.assertTrue(bool(dialog.win.winfo_viewable()))
            self.assertEqual(str(dialog.win.wm_state()), "normal")
            dialog.win.destroy()
        finally:
            root.destroy()

    def test_geometry_xy_parser(self):
        from edhud.mainwindow import _geometry_xy

        self.assertEqual(_geometry_xy("980x520+12+40"), (12, 40))
        self.assertEqual(_geometry_xy("800x600-10+20"), (-10, 20))

    def test_mainwindow_starts_hidden(self):
        """Конструктор не должен всплывать поверх игры (тесты/сборка)."""
        import tkinter as tk

        from edhud.mainwindow import MainWindow

        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        window = MainWindow(root, cfg=Config())
        root.update_idletasks()
        self.assertFalse(window._visible)
        self.assertEqual(str(window.win.wm_state()), "withdrawn")
        self.assertFalse(bool(window.win.winfo_viewable()))

    def test_mainwindow_restores_saved_geometry_on_show(self):
        """icon+withdraw не должны затирать main_geometry до minsize 720x360."""
        import tkinter as tk

        from edhud.mainwindow import MainWindow, _geometry_size

        cfg = Config()
        cfg.main_geometry = "1657x820+-6+200"
        cfg.main_x = -6
        cfg.main_y = 200
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        window = MainWindow(root, cfg=cfg)
        window.apply_look(cfg)
        window.show()
        root.update_idletasks()
        root.update()
        size = _geometry_size(window.win.geometry())
        self.assertEqual(size, "1657x820", window.win.geometry())
        self.assertEqual(window.win.winfo_width(), 1657)
        self.assertEqual(window.win.winfo_height(), 820)
        self.assertEqual(_geometry_size(cfg.main_geometry), "1657x820")


class BodySortTests(unittest.TestCase):
    """Сортировка Bodies по клику на шапку: Имя / Цена картографии / ls."""

    def _window(self):
        import tkinter as tk

        from edhud.mainwindow import MainWindow

        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        window = MainWindow(root, cfg=Config())
        state = GameState()
        state.system.address = 1
        state.system.name = "Sort"
        state.system.bodies[0] = Body(body_id=0, name="Sort", star_type="K", is_star=True)
        state.system.bodies[1] = Body(
            body_id=1, name="Sort 2", planet_class="Icy body", mass_em=1.0, distance_ls=500.0
        )
        state.system.bodies[2] = Body(
            body_id=2, name="Sort 1", planet_class="Water world", mass_em=2.0, distance_ls=100.0
        )
        state.system.bodies[3] = Body(body_id=3, name="Sort 3", planet_class="Rocky body")
        return window, state

    def _names(self, window, state) -> list[str]:
        return [state.system.bodies[bid].name for bid in window._bodies_order]

    def test_sort_by_name_both_directions(self) -> None:
        window, state = self._window()
        window._body_sort, window._body_sort_desc = "name", 1
        window._update_bodies(state)
        self.assertEqual(self._names(window, state), ["Sort", "Sort 1", "Sort 2", "Sort 3"])
        window._body_sort_desc = -1
        window._update_bodies(state)
        self.assertEqual(self._names(window, state), ["Sort 3", "Sort 2", "Sort 1", "Sort"])

    def test_sort_by_distance_puts_bodies_without_ls_last(self) -> None:
        window, state = self._window()
        state.system.bodies[3].distance_ls = None  # тело без ls (нет данных)
        window._body_sort, window._body_sort_desc = "dist", -1
        window._update_bodies(state)
        self.assertEqual(self._names(window, state)[:2], ["Sort 2", "Sort 1"])
        self.assertEqual(self._names(window, state)[-1], "Sort 3")

    def test_sort_by_distance_desc_keeps_unknown_last(self) -> None:
        """Без None-защиты reverse=True поднимал бы «нет данных» наверх."""
        window, state = self._window()
        state.system.bodies[1].distance_ls = None
        window._body_sort, window._body_sort_desc = "dist", -1
        window._update_bodies(state)
        names = self._names(window, state)
        self.assertEqual(names[0], "Sort 1")  # 100 ls — самое дальнее из известных
        self.assertEqual(names[-1], "Sort 2")  # нет данных — в конце

    def test_sort_by_value_uses_mapped_price(self) -> None:
        window, state = self._window()
        window._body_sort, window._body_sort_desc = "value", -1
        window._update_bodies(state)
        # Water world дороже ледяного, звезда и тело без массы — в конце
        self.assertEqual(self._names(window, state)[0], "Sort 1")

    def test_default_order_keeps_star_on_top(self) -> None:
        window, state = self._window()
        window._body_sort = ""
        window._update_bodies(state)
        self.assertEqual(self._names(window, state)[0], "Sort")

    def test_header_shows_sort_arrow(self) -> None:
        from edhud.mainwindow import BODY_COLUMNS

        window, state = self._window()
        window._body_sort, window._body_sort_desc = "value", -1
        window._refresh_column_titles()
        texts = {key: label.cget("text") for label, (key, *_rest) in zip(window._header_labels, BODY_COLUMNS)}
        self.assertTrue(texts["value"].endswith("▼"))
        self.assertNotIn("▲", texts["name"])

    def test_arrow_is_visible_on_first_build(self) -> None:
        """Сортировка из config.json должна помечаться стрелкой уже при старте."""
        import tkinter as tk

        from edhud.mainwindow import BODY_COLUMNS, MainWindow

        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        cfg = Config()
        cfg.bodies_sort = "dist"
        cfg.bodies_sort_desc = -1
        window = MainWindow(root, cfg=cfg)
        texts = {key: label.cget("text") for label, (key, *_rest) in zip(window._header_labels, BODY_COLUMNS)}
        self.assertTrue(texts["dist"].endswith("▼"))

    def test_sort_setting_survives_layout_persist(self) -> None:
        window, state = self._window()
        window._body_sort, window._body_sort_desc = "name", -1
        window._persist_layout(write=False)
        self.assertEqual(window.cfg.bodies_sort, "name")
        self.assertEqual(window.cfg.bodies_sort_desc, -1)


if __name__ == "__main__":
    unittest.main()
