# Created by nc.ai 1.2.15 on Papasha 2026-12-06
"""Свои точки поверхностной добычи (Rhino): база, ранжирование, HUD и вкладка."""
from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("EDHUD_LANG", "ru")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from edhud import hudmodel, mining  # noqa: E402
from edhud.config import Config  # noqa: E402
from edhud.deposits import MERGE_M, DepositStore, SurfacePoint  # noqa: E402
from edhud.i18n import t  # noqa: E402
from edhud.miningstats import MiningMetrics, SurfaceDeposit  # noqa: E402
from edhud.miningui import _deposit_cells, deposits_label, filter_rows_by_kind, KIND_PML, rows_from_state  # noqa: E402
from edhud.model import FLAG_HAS_LAT_LONG, FLAG_SUPERCRUISE, GameState  # noqa: E402

SYSTEM = "Eord Prau EB-I b2-51"
ADDRESS = 112892812542993
BODY_ID = 15
BODY = "Eord Prau EB-I b2-51 2 b"
RADIUS = 1_054_731.75  # как в журнале у этого ледяного тела


def mining_state(*, lat: float = 10.0, lon: float = 20.0) -> GameState:
    """Игрок в SRV на поверхности: известны координаты и радиус тела."""
    state = GameState()
    state.apply(
        {
            "event": "Location",
            "StarSystem": SYSTEM,
            "SystemAddress": ADDRESS,
            "StarPos": [1.0, 2.0, 3.0],
        }
    )
    state.apply(
        {
            "event": "Scan",
            "ScanType": "Detailed",
            "BodyName": BODY,
            "BodyID": BODY_ID,
            "SystemAddress": ADDRESS,
            "PlanetClass": "Icy body",
            "Radius": RADIUS,
            "Landable": True,
        }
    )
    state.status.body_id = BODY_ID
    state.status.body_name = BODY
    state.status.planet_radius = RADIUS
    state.status.lat = lat
    state.status.lon = lon
    return state


def point(resource: str = "Tritium", *, tons: int = 10, lat: float = 10.0, lon: float = 20.0, minutes: float = 10.0) -> SurfacePoint:
    now = time.time()
    return SurfacePoint(
        system=SYSTEM,
        body=BODY,
        resource=resource,
        lat=lat,
        lon=lon,
        body_id=BODY_ID,
        address=ADDRESS,
        radius_m=RADIUS,
        planet_class="Icy body",
        tons=tons,
        first_ts=now - minutes * 60.0,
        last_ts=now,
    )


class DepositRateTests(unittest.TestCase):
    def test_tons_per_minute_and_money(self):
        found = point(tons=10, minutes=5.0)
        self.assertAlmostEqual(found.tons_per_min(), 2.0, places=3)
        # 2 т/мин × 54 000 cr/t (средняя цена трития)
        self.assertAlmostEqual(found.cr_per_min(), 108_000.0, places=1)

    def test_small_sample_gives_no_rate(self):
        one_ton = point(tons=1, minutes=30.0)
        self.assertEqual(one_ton.tons_per_min(), 0.0)
        self.assertEqual(one_ton.cr_per_min(), 0.0)
        # копали 20 секунд — времени мало даже на 10 тонн
        quick = point(tons=10, minutes=20.0 / 60.0)
        self.assertEqual(quick.tons_per_min(), 0.0)

    def test_surface_deposit_session_rate(self):
        deposit = SurfaceDeposit(system=SYSTEM, body=BODY, resource="Tritium", lat=1.0, lon=2.0)
        self.assertEqual(deposit.tons_per_min(), 0.0)  # одна тонна, времени нет
        deposit.tons = 6
        deposit.first_ts = 1000.0
        deposit.ts = 1000.0 + 180.0
        self.assertAlmostEqual(deposit.tons_per_min(), 2.0, places=3)

    def test_helium3_has_a_price(self):
        """Тритий и гелий-3 — то, что видно в панели SAA; без ставки ранга нет."""
        self.assertGreater(mining.hotspot_avg_price("Tritium"), 0)
        self.assertGreater(mining.hotspot_avg_price("Helium-3"), 0)
        self.assertEqual(mining.canonical_mineral("helium3"), "Helium-3")


class DepositStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.store = DepositStore(Path(self.tmp.name) / "deposits.json")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_survives_reload(self):
        self.store.upsert(point(tons=7))
        again = DepositStore(self.store.path)
        self.assertEqual(len(again), 1)
        found = again.list()[0]
        self.assertEqual(found.tons, 7)
        self.assertEqual(found.resource, "Tritium")
        self.assertEqual(found.body_id, BODY_ID)
        # точка открытия не «уезжает» при перезагрузке
        self.assertEqual(found.key(), self.store.list()[0].key())

    def test_breakdown_of_broken_rows(self):
        self.store.path.write_text(
            '{"version": 1, "deposits": [{"resource": "Tritium"}, '
            '{"lat": 1, "lon": 2, "resource": "Tritium", "body": "X"}, "мусор"]}',
            encoding="utf-8",
        )
        self.store.load()
        self.assertEqual(len(self.store), 1)

    def test_ranks_by_rate_then_price(self):
        slow = point("Tritium", tons=10, minutes=60.0, lat=10.0, lon=20.0)  # 0.17 т/мин → 9 000 cr/мин
        fast = point("Tritium", tons=30, minutes=30.0, lat=10.5, lon=20.5)  # 1 т/мин → 54 000 cr/мин
        cheap = point("Bauxite", tons=30, minutes=30.0, lat=10.6, lon=20.6)  # 1 т/мин → 2 900 cr/мин
        for item in (slow, fast, cheap):
            self.store.upsert(item)
        found = self.store.near(body_id=BODY_ID, body=BODY)
        self.assertEqual(len(found), 3)
        # деньги в минуту: быстрый тритий, медленный тритий, быстрый дешёвый
        self.assertIs(found[0].point, fast)
        self.assertIs(found[1].point, slow)
        self.assertIs(found[2].point, cheap)

    def test_near_gives_bearing_and_distance(self):
        self.store.upsert(point(lat=10.0, lon=20.0))
        found = self.store.near(body_id=BODY_ID, lat=10.0, lon=21.0, radius_m=RADIUS)[0]
        self.assertIsNotNone(found.distance_m)
        self.assertGreater(found.distance_m, 10_000)  # 1° по долготе ~18 км
        self.assertLess(found.distance_m, 25_000)
        self.assertIsNotNone(found.bearing)
        self.assertGreater(found.bearing, 260)
        self.assertLess(found.bearing, 280)  # точка западнее — курс на запад

    def test_resource_filter_and_for_body(self):
        self.store.upsert(point("Tritium"))
        self.store.upsert(point("Bromellite", lat=10.0, lon=20.0, tons=3))
        only = self.store.near(body_id=BODY_ID, resource="bromellite")
        self.assertEqual([hit.point.resource for hit in only], ["Bromellite"])
        self.assertEqual(len(self.store.for_body(BODY_ID)), 2)
        self.assertEqual(self.store.for_body(999), [])

    def test_absorb_takes_session_tons_once(self):
        state = mining_state(lat=10.0, lon=20.0)
        metrics: MiningMetrics = state.mining
        deposit = SurfaceDeposit(
            system=SYSTEM,
            body=BODY,
            resource="Tritium",
            lat=10.0,
            lon=20.0,
            body_id=BODY_ID,
            radius_m=RADIUS,
            tons=4,
            ts=time.time(),
            first_ts=time.time() - 120.0,
        )
        metrics.deposits.append(deposit)

        self.assertEqual(self.store.absorb(state), 1)
        self.assertEqual(len(self.store), 1)
        self.assertEqual(self.store.list()[0].tons, 4)
        # второй тик те же тонны уже не забирает
        self.assertEqual(self.store.absorb(state), 0)
        self.assertEqual(self.store.list()[0].tons, 4)
        self.assertEqual(deposit.absorbed, 4)

        # докопали ещё две тонны — доезжает разница
        deposit.tons = 6
        self.assertEqual(self.store.absorb(state), 1)
        self.assertEqual(self.store.list()[0].tons, 6)

    def test_absorb_merges_nearby_points(self):
        """Три тонны с соседних пикселей — одна залежь: склейка по MERGE_M."""
        state = mining_state()
        metrics: MiningMetrics = state.mining
        for lon in (20.0, 20.0002, 20.0004):  # ~20 м между точками, меньше MERGE_M
            metrics.deposits.append(
                SurfaceDeposit(
                    system=SYSTEM,
                    body=BODY,
                    resource="Tritium",
                    lat=10.0,
                    lon=lon,
                    body_id=BODY_ID,
                    radius_m=RADIUS,
                    tons=1,
                    ts=time.time(),
                )
            )
        self.assertEqual(self.store.absorb(state), 3)
        self.assertEqual(len(self.store), 1)
        self.assertEqual(self.store.list()[0].tons, 3)

    def test_distant_points_stay_separate(self):
        state = mining_state()
        state.mining.deposits.append(
            SurfaceDeposit(system=SYSTEM, body=BODY, resource="Tritium", lat=10.0, lon=20.0,
                           body_id=BODY_ID, radius_m=RADIUS, tons=2, ts=time.time())
        )
        state.mining.deposits.append(
            SurfaceDeposit(system=SYSTEM, body=BODY, resource="Tritium", lat=10.0, lon=20.5,
                           body_id=BODY_ID, radius_m=RADIUS, tons=2, ts=time.time())
        )
        self.assertEqual(self.store.absorb(state), 2)
        self.assertEqual(len(self.store), 2)
        self.assertGreater(MERGE_M, 0)

    def test_save_if_dirty(self):
        self.store.upsert(point(), save=False)
        self.assertTrue(self.store.save_if_dirty())
        self.assertFalse(self.store.save_if_dirty())


class DepositRowsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.store = DepositStore(Path(self.tmp.name) / "deposits.json")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_pml_row_shows_own_deposits(self):
        state = mining_state()
        state.system.bodies[BODY_ID].mining_locations = 24
        self.store.upsert(point(tons=12, minutes=10.0))

        rows = rows_from_state(state, deposit_store=self.store)
        pml_row = next(row for row in rows if row.pml_count)
        self.assertEqual(pml_row.deposit_points, 1)
        self.assertIn("Tritium", pml_row.deposits)
        self.assertGreater(pml_row.deposit_rate, 0)
        self.assertEqual(len(filter_rows_by_kind(rows, KIND_PML)), 1)

    def test_own_point_on_body_without_pml(self):
        """Сигналов PML нет, но копали — точка одна, и она должна быть видна."""
        state = mining_state()
        self.store.upsert(point(tons=5, minutes=5.0))
        rows = rows_from_state(state, deposit_store=self.store)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].body, BODY)
        self.assertEqual(rows[0].sites, t("mining.deposits_total", n=1))
        self.assertEqual(rows[0].material, "Tritium")
        self.assertEqual(rows[0].kind, KIND_PML)

    def test_no_store_means_no_column(self):
        state = mining_state()
        state.system.bodies[BODY_ID].mining_locations = 5
        row = next(row for row in rows_from_state(state) if row.pml_count)
        self.assertEqual(row.deposits, "")
        self.assertEqual(row.deposit_points, 0)

    def test_material_filter_applies_to_own_points(self):
        state = mining_state()
        self.store.upsert(point("Tritium"))
        self.store.upsert(point("Bromellite", lat=10.0, lon=20.0))
        rows = rows_from_state(state, material="Bromellite", deposit_store=self.store)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].material, "Bromellite")

    def test_label_of_points(self):
        label, count = deposits_label([point(tons=12, minutes=6.0)])
        self.assertEqual(count, 1)
        self.assertIn("Tritium ×12", label)
        self.assertIn("2.0", label)  # т/мин
        self.assertEqual(deposits_label([]), ("", 0))

    def test_label_picks_the_most_valuable_point(self):
        """Дорогая точка идёт первой, дешёвая — за ней (а не наоборот)."""
        rich = point("Tritium", tons=40, minutes=20.0, lat=10.3, lon=20.0)
        cheap = point("Bromellite", tons=8, minutes=12.0, lat=9.8, lon=20.0)
        label, count = deposits_label([cheap, rich])
        self.assertEqual(count, 2)
        self.assertTrue(label.startswith("Tritium"), label)
        self.assertIn("Bromellite", label)

    def test_rate_column_matches_the_best_point(self):
        """Колонка «Залежи» показывает выработку лучшей точки, а не любой."""
        rich = point("Tritium", tons=40, minutes=20.0, lat=10.3, lon=20.0)  # 2 т/мин
        cheap = point("Bromellite", tons=8, minutes=12.0, lat=9.8, lon=20.0)  # 0.67 т/мин
        text, count, rate = _deposit_cells([cheap, rich])
        self.assertEqual(count, 2)
        self.assertAlmostEqual(rate, 2.0, places=3)
        self.assertIn("Tritium", text)


class DepositHudTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.store = DepositStore(Path(self.tmp.name) / "deposits.json")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_hud_guides_to_best_deposit(self):
        state = mining_state(lat=10.0, lon=20.0)
        self.store.upsert(point(tons=12, minutes=6.0, lat=10.2, lon=20.2))
        text = "\n".join(
            row.text for row in hudmodel.build_view(state, Config(), expanded=True, deposit_store=self.store).detail
        )
        self.assertIn("Tritium", text)
        self.assertIn(t("hud.deposits"), text)
        self.assertIn("45°", text)  # на северо-восток от текущей позиции
        self.assertRegex(text, r"\d [а-яА-Яa-zA-Z]")  # расстояние с единицей

    def test_no_row_in_space(self):
        state = mining_state()
        self.store.upsert(point())
        state.status.flags = FLAG_HAS_LAT_LONG  # только широта/долгота, но в суперкруизе
        state.status.flags |= FLAG_SUPERCRUISE
        text = "\n".join(
            row.text for row in hudmodel.build_view(state, Config(), expanded=True, deposit_store=self.store).detail
        )
        self.assertNotIn(t("hud.deposits"), text)

    def test_no_row_on_empty_store(self):
        state = mining_state()
        view = hudmodel.build_view(state, Config(), expanded=True, deposit_store=self.store)
        self.assertFalse(any(t("hud.deposits") in row.text for row in view.detail))


if __name__ == "__main__":
    unittest.main()
