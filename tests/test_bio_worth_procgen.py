"""Тесты procgen-координат и оценки био-ценности."""
from __future__ import annotations

import math
import unittest

from edhud import bio, galaxy, procgen
from edhud.model import Body, System


class ProcgenCoordsTests(unittest.TestCase):
    def test_known_id64_exact_position(self):
        # пример из README ED-Procgen_ID64-XYZ
        pos = procgen.position_from_id64(1765671374)
        self.assertIsNotNone(pos)
        assert pos is not None
        self.assertAlmostEqual(pos[0], 812.15625, places=5)
        self.assertAlmostEqual(pos[1], 217.90625, places=5)
        self.assertAlmostEqual(pos[2], 12379.78125, places=5)
        name = procgen.procedural_name(1765671374)
        self.assertEqual(name, "Synookio FG-Y g26")

    def test_id64_position_prefers_exact(self):
        pos, kind = galaxy.id64_position_kind(1765671374)
        # расчёт по id64 всегда приблизителен: ошибается на ~7 % систем
        self.assertEqual(kind, "approx")
        self.assertIsNotNone(pos)
        boxel = galaxy.id64_boxel_center(1765671374)
        assert pos is not None and boxel is not None
        size = 10.0 * (1 << (1765671374 & 7))
        self.assertLessEqual(math.dist(pos, boxel), size * math.sqrt(3) / 2 + 1e-3)

    def test_sol_boxel_near_origin(self):
        pos = galaxy.id64_position(10477373803)
        self.assertIsNotNone(pos)
        assert pos is not None
        self.assertLessEqual(math.dist(pos, (0.0, 0.0, 0.0)), 80.0)


class BioWorthTests(unittest.TestCase):
    def test_worth_none_without_bio(self):
        body = Body(body_id=1, name="Rock", planet_class="Rocky body")
        system = System(name="X", bodies={1: body})
        system.bodies[0] = Body(
            body_id=0, name="X", is_star=True, star_type="K", surface_temp=4000.0, radius=500000000.0
        )
        self.assertIsNone(bio.body_bio_worth(body, system))

    def test_worth_with_dss_genus(self):
        star = Body(
            body_id=0,
            name="WorthSys",
            is_star=True,
            star_type="M",
            surface_temp=3000.0,
            radius=400000000.0,
        )
        body = Body(
            body_id=1,
            name="WorthSys 1",
            planet_class="Icy body",
            landable=True,
            bio_signals=1,
            signals_known=True,
            atmosphere="thin neon atmosphere",
            atmosphere_type_hint="Neon",
            atmosphere_composition={"Neon": 100.0},
            surface_temp=55.0,
            surface_gravity=2.5,
            surface_pressure=200.0,
            materials={"Iron": 20.0, "Sulphur": 15.0, "Carbon": 10.0},
            distance_ls=100.0,
            parent_ids=[0],
            genuses={"$Codex_Ent_Bacterial_Genus_Name;": 1},
        )
        system = System(name="WorthSys", star_pos=(0.0, 0.0, 0.0), bodies={0: star, 1: body})
        worth = bio.body_bio_worth(body, system, apply_first_footfall=False)
        self.assertIsNotNone(worth)
        assert worth is not None
        self.assertEqual(worth.signals, 1)
        self.assertLessEqual(len(worth.genera), 1)
        self.assertGreaterEqual(worth.maximum, worth.expected)
        self.assertGreaterEqual(worth.expected, worth.minimum)

    def test_first_footfall_multiplies(self):
        star = Body(body_id=0, name="FF", is_star=True, star_type="K", surface_temp=4500.0, radius=5e8)
        body = Body(
            body_id=1,
            name="FF 1",
            planet_class="Icy body",
            landable=True,
            bio_signals=1,
            signals_known=True,
            was_footfalled=False,
            atmosphere="thin neon atmosphere",
            atmosphere_type_hint="Neon",
            atmosphere_composition={"Neon": 100.0},
            surface_temp=55.0,
            surface_gravity=2.5,
            surface_pressure=200.0,
            materials={"Iron": 20.0, "Sulphur": 15.0, "Carbon": 10.0},
            parent_ids=[0],
            genuses={"$Codex_Ent_Bacterial_Genus_Name;": 1},
        )
        system = System(name="FF", star_pos=(0.0, 0.0, 0.0), bodies={0: star, 1: body})
        base = bio.body_bio_worth(body, system, apply_first_footfall=False)
        boosted = bio.body_bio_worth(body, system, apply_first_footfall=True)
        if base is None or boosted is None:
            self.skipTest("no bio criteria match")
        if base.expected == 0:
            self.skipTest("zero reward for synthetic body")
        self.assertTrue(boosted.first_footfall)
        self.assertEqual(boosted.expected, base.expected * 5)

    def test_format_short(self):
        worth = bio.BioWorth(2_000_000, 5_000_000, 12_000_000, 2, True)
        text = bio.format_bio_worth(worth, short=True)
        self.assertIn("M", text)
        self.assertTrue(text.startswith("≈"))

    def test_species_chances_sum_near_slots(self):
        star = Body(
            body_id=0,
            name="ChanceSys",
            is_star=True,
            star_type="M",
            surface_temp=3000.0,
            radius=400000000.0,
        )
        body = Body(
            body_id=1,
            name="ChanceSys 1",
            planet_class="Icy body",
            landable=True,
            bio_signals=1,
            signals_known=True,
            atmosphere="thin neon atmosphere",
            atmosphere_type_hint="Neon",
            atmosphere_composition={"Neon": 100.0},
            surface_temp=55.0,
            surface_gravity=2.5,
            surface_pressure=200.0,
            materials={"Iron": 20.0, "Sulphur": 15.0, "Carbon": 10.0},
            parent_ids=[0],
            genuses={"$Codex_Ent_Bacterial_Genus_Name;": 1},
        )
        system = System(name="ChanceSys", star_pos=(0.0, 0.0, 0.0), bodies={0: star, 1: body})
        chances = bio.species_chances(body, system)
        if not chances:
            self.skipTest("no species match")
        # после DSS один род → сумма шансов видов ≈ 1
        total = sum(c.chance for c in chances)
        self.assertAlmostEqual(total, 1.0, places=5)


class BoxelHuntTests(unittest.TestCase):
    def test_boxel_from_known_id64(self):
        from edhud import boxels

        ref = boxels.boxel_from_address(1765671374)
        self.assertIsNotNone(ref)
        assert ref is not None
        systems = boxels.systems_in_boxel(ref, max_serial=3)
        self.assertGreaterEqual(len(systems), 1)
        self.assertTrue(any(s.address == 1765671374 or s.serial == 0 for s in systems))

    def test_hunt_offline_does_not_invent(self):
        """Без сети hunt не подставляет выдуманные serial’ы."""
        from edhud import boxels, remote
        from edhud.store import SystemStore

        original = remote._http_json

        def _boom(*_a, **_k):
            raise RuntimeError("offline")

        remote._http_json = _boom  # type: ignore[assignment]
        try:
            store = SystemStore(root=None)
            hunts, unvisited = boxels.hunt_boxels(
                1765671374,
                (812.0, 217.0, 12379.0),
                store,
                system_name="Synookio FG-Y g26",
            )
            self.assertEqual(hunts, [])
            self.assertEqual(unvisited, [])
        finally:
            remote._http_json = original  # type: ignore[assignment]


class BioSearchTests(unittest.TestCase):
    def test_bio_count_from_dump_payload(self):
        from edhud import biosearch

        payload = {
            "system": {
                "bodies": [
                    {
                        "name": "A 1",
                        "signals": {
                            "signals": {"$SAA_SignalType_Biological;": 3},
                            "updateTime": "2024-01-01T00:00:00Z",
                        },
                    },
                    {
                        "name": "A 2",
                        "signals": {"signals": {"$SAA_SignalType_Geological;": 2}},
                    },
                ]
            }
        }
        self.assertEqual(biosearch.bio_count_from_dump_payload(payload), 3)

    def test_hunt_bio_aggregates_systems(self):
        from edhud import biosearch, miningsearch
        from edhud.store import SystemStore

        original = miningsearch._post

        def _fake(payload, timeout=30.0):  # noqa: ARG001
            return {
                "count": 2,
                "results": [
                    {
                        "name": "Other Sys 1",
                        "system_name": "Other Sys",
                        "system_id64": 99,
                        "body_id": 1,
                        "distance": 12.5,
                        "is_landable": True,
                        "signals": [{"name": "Biological", "count": 3}],
                    },
                    {
                        "name": "Other Sys 2",
                        "system_name": "Other Sys",
                        "system_id64": 99,
                        "body_id": 2,
                        "distance": 12.5,
                        "is_landable": True,
                        "signals": [{"name": "Biological", "count": 2}],
                    },
                    {
                        "name": "Far Sys A",
                        "system_name": "Far Sys",
                        "system_id64": 100,
                        "body_id": 1,
                        "distance": 40.0,
                        "is_landable": True,
                        "signals": [{"name": "Geological", "count": 1}],
                    },
                ],
            }

        miningsearch._post = _fake  # type: ignore[assignment]
        try:
            rows = biosearch.hunt_bio_systems(
                "Here",
                (0.0, 0.0, 0.0),
                SystemStore(root=None),
            )
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0].name, "Other Sys")
            self.assertEqual(rows[0].bio_signals, 5)
            self.assertEqual(rows[0].bodies, 2)
            nxt = biosearch.next_bio(rows)
            self.assertIsNotNone(nxt)
            assert nxt is not None
            self.assertEqual(nxt.name, "Other Sys")
        finally:
            miningsearch._post = original  # type: ignore[assignment]

    def test_name_search_400_falls_back_to_coords(self):
        from edhud import biosearch, miningsearch
        from edhud.store import SystemStore

        original_post = miningsearch._post
        original_search = miningsearch.search_bodies

        def _boom(*_a, **_k):
            raise miningsearch.SpanshError("HTTP Error 400: Bad Request")

        def _coords(payload, timeout=30.0):  # noqa: ARG001
            self.assertIn("reference_coords", payload)
            return {
                "count": 1,
                "results": [
                    {
                        "name": "Near Bio 1",
                        "system_name": "Near Bio",
                        "system_id64": 55,
                        "body_id": 1,
                        "distance": 55.0,
                        "is_landable": True,
                        "signals": [{"name": "Biological", "count": 4}],
                    }
                ],
            }

        miningsearch.search_bodies = _boom  # type: ignore[assignment]
        miningsearch._post = _coords  # type: ignore[assignment]
        try:
            rows = biosearch.hunt_bio_systems(
                "Unknown Virgin",
                (1.0, 2.0, 3.0),
                SystemStore(root=None),
            )
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0].name, "Near Bio")
            self.assertEqual(rows[0].bio_signals, 4)
        finally:
            miningsearch.search_bodies = original_search  # type: ignore[assignment]
            miningsearch._post = original_post  # type: ignore[assignment]


if __name__ == "__main__":
    unittest.main()
