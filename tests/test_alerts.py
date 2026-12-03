# Edited by nc.ai 1.2.11 on Papasha 2026-11-14 14:35:30
"""Тесты детектора голосовых алертов (без реального TTS)."""
from __future__ import annotations

import os

os.environ.setdefault("EDHUD_LANG", "ru")

import unittest

from edhud.alerts import AlertEngine
from edhud.model import GameState


class AlertEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.fired: list = []
        self.engine = AlertEngine(on_alert=lambda a: self.fired.append(a))
        self.engine.configure(
            type(
                "Cfg",
                (),
                {
                    "voice_enabled": True,
                    "voice_bio": True,
                    "voice_first_discovery": True,
                    "voice_dss_range": True,
                },
            )()
        )
        self.state = GameState()
        self.state.system.address = 12345
        self.state.system.name = "Test System"

    def test_bio_ignored_during_replay(self) -> None:
        event = {
            "event": "FSSBodySignals",
            "BodyID": 2,
            "BodyName": "Test System 2",
            "Signals": [{"Type": "$SAA_SignalType_Biological;", "Count": 3}],
        }
        self.state.apply(event)
        alerts = self.engine.handle(event, self.state)
        self.assertEqual(alerts, [])
        self.assertEqual(self.fired, [])
        # повтор после arm тоже не должен дублировать (уже в seen)
        self.engine.arm()
        alerts = self.engine.handle(event, self.state)
        self.assertEqual(alerts, [])

    def test_bio_after_arm(self) -> None:
        self.engine.arm()
        event = {
            "event": "FSSBodySignals",
            "BodyID": 3,
            "BodyName": "Test System 3",
            "Signals": [{"Type": "Biological", "Count": 2}],
        }
        self.state.apply(event)
        alerts = self.engine.handle(event, self.state)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].kind, "bio")
        self.assertIn("Биологический", alerts[0].text)
        self.assertIn("на System 3", alerts[0].text)
        self.assertNotIn("Сигналов", alerts[0].text)
        self.assertIn("Test System 3", alerts[0].overlay or "")

    def test_bio_voice_without_species_and_counts(self) -> None:
        from edhud.model import Body

        self.engine.arm()
        self.state.system.star_pos = (0.0, 0.0, 0.0)
        self.state.system.bodies[0] = Body(body_id=0, name="Test System", star_type="K", is_star=True)
        self.state.system.bodies[3] = Body(
            body_id=3,
            name="Test System 3",
            planet_class="Icy body",
            landable=True,
            surface_temp=118.0,
            surface_gravity=5.6,
            surface_pressure=540.0,
            atmosphere="thin neon atmosphere",
            atmosphere_composition={"Neon": 100.0},
            volcanism="None",
            materials={"Iron": 19.1, "Sulphur": 15.6, "Carbon": 21.2, "Technetium": 0.71},
            parent_ids=[0],
            bio_signals=2,
            signals_known=True,
        )
        event = {
            "event": "FSSBodySignals",
            "BodyID": 3,
            "BodyName": "Test System 3",
            "Signals": [{"Type": "Biological", "Count": 2}],
        }
        alerts = self.engine.handle(event, self.state)
        self.assertEqual(len(alerts), 1)
        # только факт находки: ни видов, ни счётчика сигналов
        self.assertNotIn("Возможно:", alerts[0].text)
        self.assertNotIn("Bacterium", alerts[0].text)
        self.assertNotIn("Сигналов", alerts[0].text)
        self.assertIn("Test System 3", alerts[0].overlay or "")
        self.assertNotIn("Bacterium", alerts[0].overlay or "")
        # дубль
        self.assertEqual(self.engine.handle(event, self.state), [])

    def test_first_discovery(self) -> None:
        self.engine.arm()
        event = {
            "event": "Scan",
            "BodyID": 0,
            "BodyName": "Test System",
            "StarType": "K",
            "StellarMass": 0.8,
            "WasDiscovered": False,
            "WasMapped": False,
            "SystemAddress": 12345,
            "StarSystem": "Test System",
        }
        self.state.apply(event)
        alerts = self.engine.handle(event, self.state)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].kind, "first_discovery")
        # второй скан в той же системе — тишина
        event2 = dict(event)
        event2["BodyID"] = 1
        event2["BodyName"] = "Test System 1"
        event2["PlanetClass"] = "Icy body"
        event2.pop("StarType", None)
        self.state.apply(event2)
        self.assertEqual(self.engine.handle(event2, self.state), [])

    def test_already_discovered_silent(self) -> None:
        self.engine.arm()
        event = {
            "event": "Scan",
            "BodyID": 0,
            "BodyName": "Known",
            "StarType": "G",
            "StellarMass": 1.0,
            "WasDiscovered": True,
            "SystemAddress": 99,
        }
        self.state.system.address = 99
        self.state.apply(event)
        self.assertEqual(self.engine.handle(event, self.state), [])
        # известная звезда, первая неоткрытая планета на FSS — не «система открыта вами»
        planet = {
            "event": "Scan",
            "BodyID": 1,
            "BodyName": "Known 1",
            "PlanetClass": "Icy body",
            "WasDiscovered": False,
            "SystemAddress": 99,
        }
        self.state.apply(planet)
        self.assertEqual(self.engine.handle(planet, self.state), [])

    def test_voice_flags(self) -> None:
        self.engine.arm()
        self.engine.voice_bio = False
        event = {
            "event": "SAASignalsFound",
            "BodyID": 7,
            "BodyName": "X 7",
            "Signals": [{"Type": "Biological", "Count": 1}],
        }
        self.state.apply(event)
        self.assertEqual(self.engine.handle(event, self.state), [])
        # seen уже записан — даже после включения флага не повторяем
        self.engine.voice_bio = True
        self.assertEqual(self.engine.handle(event, self.state), [])

    def test_dss_range_voice_is_disabled(self) -> None:
        """Функция «тормози — зона DSS» убрана (галка из настроек удалена)."""
        from edhud.model import Body

        self.engine.arm()
        self.state.system.bodies[2] = Body(
            body_id=2,
            name="Test System 2",
            planet_class="Rocky body",
            radius=3_000_000.0,
        )
        # limit = 3e6 * 15.5 = 46.5e6 → высота внутри дистанции запуска
        self.state.apply_status(
            {
                "Flags": (1 << 4) | (1 << 21),
                "Latitude": 0.0,
                "Longitude": 0.0,
                "Altitude": 30_000_000.0,
                "PlanetRadius": 3_000_000.0,
                "BodyID": 2,
                "Destination": {"System": 12345, "Body": 2, "Name": "Test System 2"},
            }
        )
        self.assertEqual(self.engine.handle_status(self.state), [])
        self.assertFalse(self.engine.voice_dss_range)

    def test_dss_range_voice_on_saa_without_altitude(self) -> None:
        from edhud.model import Body

        self.engine.arm()
        self.state.system.bodies[3] = Body(
            body_id=3,
            name="Smojai NP-A c8 A 1",
            planet_class="Water world",
            radius=6_813_696.0,
        )
        self.state.apply_status(
            {
                "Flags": (1 << 4) | (1 << 24) | (1 << 27),
                "GuiFocus": 10,
                "Destination": {
                    "System": 12345,
                    "Body": 3,
                    "Name": "Smojai NP-A c8 A 1",
                },
            }
        )
        self.assertEqual(self.engine.handle_status(self.state), [])

    def test_expensive_planet_default_without_value(self) -> None:
        """По умолчанию — только факт находки, без озвучки суммы."""
        from edhud.model import Body

        self.engine.arm()
        self.engine.voice_expensive_planets = True
        self.engine.voice_expensive_planet_value = False
        self.engine.expensive_planet_credits = 1_000_000
        self.state.system.bodies[4] = Body(
            body_id=4,
            name="Test System 4",
            planet_class="Earthlike body",
            was_discovered=False,
            was_mapped=False,
            mass_em=1.0,
            radius=6_371_000.0,
            terraform_state="Terraformable",
        )
        event = {
            "event": "Scan",
            "BodyID": 4,
            "BodyName": "Test System 4",
            "PlanetClass": "Earthlike body",
            "WasDiscovered": False,
            "WasMapped": False,
            "SystemAddress": 12345,
            "StarSystem": "Test System",
            "MassEM": 1.0,
            "Radius": 6_371_000.0,
            "TerraformState": "Terraformable",
        }
        self.state.apply(event)
        alerts = self.engine.handle(event, self.state)
        expensive = [a for a in alerts if a.kind == "expensive_planet"]
        self.assertEqual(len(expensive), 1)
        self.assertEqual(expensive[0].text, "Найдена дорогая планета")
        self.assertNotIn("кредит", expensive[0].text.lower())

    def test_expensive_planet_with_value_when_enabled(self) -> None:
        from edhud.model import Body

        self.engine.arm()
        self.engine.voice_expensive_planets = True
        self.engine.voice_expensive_planet_value = True
        self.engine.expensive_planet_credits = 1_000_000
        self.state.system.bodies[5] = Body(
            body_id=5,
            name="Test System 5",
            planet_class="Earthlike body",
            was_discovered=False,
            was_mapped=False,
            mass_em=1.0,
            radius=6_371_000.0,
            terraform_state="Terraformable",
        )
        event = {
            "event": "Scan",
            "BodyID": 5,
            "BodyName": "Test System 5",
            "PlanetClass": "Earthlike body",
            "WasDiscovered": False,
            "WasMapped": False,
            "SystemAddress": 12345,
            "StarSystem": "Test System",
            "MassEM": 1.0,
            "Radius": 6_371_000.0,
            "TerraformState": "Terraformable",
        }
        self.state.apply(event)
        alerts = self.engine.handle(event, self.state)
        expensive = [a for a in alerts if a.kind == "expensive_planet"]
        self.assertEqual(len(expensive), 1)
        self.assertIn("Найдена дорогая планета", expensive[0].text)
        self.assertIn("кредит", expensive[0].text.lower())

    def test_dss_range_uses_body_under_ship_not_distant_target(self) -> None:
        from edhud.model import Body

        self.engine.arm()
        self.state.system.bodies[2] = Body(
            body_id=2,
            name="Near 2",
            planet_class="Rocky body",
            radius=3_000_000.0,
            dss_scanned=True,
        )
        self.state.system.bodies[9] = Body(
            body_id=9,
            name="Far 9",
            planet_class="Rocky body",
            radius=3_000_000.0,
        )
        self.state.apply_status(
            {
                "Flags": 1 << 4,
                "Altitude": 20_000_000.0,
                "PlanetRadius": 3_000_000.0,
                "BodyID": 2,
                "Destination": {"System": 12345, "Body": 9, "Name": "Far 9"},
            }
        )
        self.assertEqual(self.engine.handle_status(self.state), [])

    def test_poi_megaship_and_codex(self) -> None:
        self.engine.arm()
        self.engine.voice_poi_signals = True
        mega = {
            "event": "FSSSignalDiscovered",
            "SignalType": "Megaship",
            "SignalName": "Generation Ship Thetis",
            "SystemAddress": 12345,
        }
        alerts = self.engine.handle(mega, self.state)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].kind, "poi")
        self.assertIn("Мегашип", alerts[0].text)
        self.assertEqual(self.engine.handle(mega, self.state), [])

        codex = {
            "event": "FSSSignalDiscovered",
            "SignalType": "Codex",
            "SignalName_Localised": "Lagrange Cloud",
            "SystemAddress": 12345,
        }
        alerts = self.engine.handle(codex, self.state)
        self.assertEqual(len(alerts), 1)
        self.assertIn("Кодексный", alerts[0].text)

    def test_poi_flag_off(self) -> None:
        self.engine.arm()
        self.engine.voice_poi_signals = False
        event = {
            "event": "FSSSignalDiscovered",
            "SignalType": "Megaship",
            "SignalName": "Some Megaship",
            "SystemAddress": 12345,
        }
        self.assertEqual(self.engine.handle(event, self.state), [])

    def test_tourist_default_off(self) -> None:
        self.engine.arm()
        self.assertFalse(self.engine.voice_tourist_beacon)
        event = {
            "event": "FSSSignalDiscovered",
            "SignalType": "TouristBeacon",
            "SignalName": "The Elite",
            "SystemAddress": 12345,
        }
        self.assertEqual(self.engine.handle(event, self.state), [])
        self.engine.voice_tourist_beacon = True
        # seen уже записан при выключенной галке
        self.assertEqual(self.engine.handle(event, self.state), [])
        other = dict(event)
        other["SignalName"] = "Another Beacon"
        alerts = self.engine.handle(other, self.state)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].kind, "tourist")

    def test_thargoid_uss(self) -> None:
        self.engine.arm()
        event = {
            "event": "FSSSignalDiscovered",
            "SignalType": "USS",
            "USSType": "$USS_Type_NonHuman;",
            "SignalName": "Non-Human Signal Source",
            "SystemAddress": 12345,
        }
        alerts = self.engine.handle(event, self.state)
        self.assertEqual(len(alerts), 1)
        self.assertIn("Нечеловеческий", alerts[0].text)

    def test_nsp_codex_entry(self) -> None:
        self.engine.arm()
        event = {
            "event": "CodexEntry",
            "Name": "$Codex_OrganicStructure_MetallicCrystal;",
            "Name_Localised": "Prasinum Metallic Crystals",
            "Category_Localised": "Biological and Geological",
            "SubCategory_Localised": "Organic structures",
            "SystemAddress": 12345,
        }
        alerts = self.engine.handle(event, self.state)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].kind, "poi")
        self.assertIn("Metallic Crystals", alerts[0].text)

    def test_rare_star_neutron(self) -> None:
        self.engine.arm()
        event = {
            "event": "Scan",
            "BodyID": 0,
            "BodyName": "Test System",
            "StarType": "N",
            "WasDiscovered": True,
            "SystemAddress": 12345,
            "StarSystem": "Test System",
        }
        self.state.apply(event)
        alerts = self.engine.handle(event, self.state)
        rare = [a for a in alerts if a.kind == "rare_star"]
        self.assertEqual(len(rare), 1)
        self.assertEqual(rare[0].text, "Нейтронная звезда")
        self.assertEqual(
            [a for a in self.engine.handle(event, self.state) if a.kind == "rare_star"],
            [],
        )

    def test_rare_star_flag_off(self) -> None:
        self.engine.arm()
        self.engine.voice_rare_stars = False
        event = {
            "event": "Scan",
            "BodyID": 1,
            "BodyName": "Test System A",
            "StarType": "BH",
            "WasDiscovered": True,
            "SystemAddress": 12345,
        }
        self.state.apply(event)
        self.assertEqual(
            [a for a in self.engine.handle(event, self.state) if a.kind == "rare_star"],
            [],
        )

    def test_fleet_carrier_silent(self) -> None:
        self.engine.arm()
        event = {
            "event": "FSSSignalDiscovered",
            "SignalType": "FleetCarrier",
            "SignalName": "Some Carrier ABC-123",
            "IsStation": True,
            "SystemAddress": 12345,
        }
        self.assertEqual(self.engine.handle(event, self.state), [])


if __name__ == "__main__":
    unittest.main()
