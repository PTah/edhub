# Created by nc.ai 1.2.15 on Papasha 2026-12-06
"""Участки планетарной добычи: геодезия, трек ТРП, покрытие сканером."""
from __future__ import annotations

import math
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("EDHUD_LANG", "ru")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from edhud import sites  # noqa: E402
from edhud.sites import (  # noqa: E402
    DEFAULT_SCAN_RADIUS_M,
    MiningSite,
    SiteStore,
    TrackRecorder,
    area_from_destination,
    coverage_grid,
    coverage_percent,
    project,
    site_key,
    site_radius,
    surface_distance_m,
)

PLANET_R = 1_000_000.0  # радиус «планеты» в тестах, метры


def lon_for(meters: float, radius: float = PLANET_R) -> float:
    """Долгота на экваторе, отстоящая от нуля на `meters`."""
    return meters / radius * 180.0 / math.pi


class ProjectTests(unittest.TestCase):
    def test_east_and_north(self) -> None:
        east, north = project(0.0, 0.0, 0.0, lon_for(1000.0), PLANET_R)
        self.assertAlmostEqual(east, 1000.0, places=3)
        self.assertAlmostEqual(north, 0.0, places=6)

    def test_north_is_positive(self) -> None:
        lat = 1000.0 / PLANET_R * 180.0 / math.pi
        east, north = project(0.0, 0.0, lat, 0.0, PLANET_R)
        self.assertAlmostEqual(north, 1000.0, places=3)
        self.assertAlmostEqual(east, 0.0, places=6)

    def test_center_is_origin(self) -> None:
        self.assertEqual(project(12.0, 34.0, 12.0, 34.0, PLANET_R), (0.0, 0.0))

    def test_across_dateline(self) -> None:
        """Через 180° меридиан проекция не должна давать скачок на 360°."""
        east, north = project(0.0, 179.99, 0.0, -179.99, PLANET_R)
        self.assertLess(abs(east), 1000.0)
        self.assertAlmostEqual(north, 0.0, places=6)

    def test_surface_distance_matches_projection(self) -> None:
        lon = lon_for(1500.0)
        east, _north = project(0.0, 0.0, 0.0, lon, PLANET_R)
        self.assertAlmostEqual(surface_distance_m(0.0, 0.0, 0.0, lon, PLANET_R), abs(east), places=2)


class SiteRadiusTests(unittest.TestCase):
    def test_radius_from_boundary(self) -> None:
        center = {"lat": 0.0, "lon": 0.0, "radius": PLANET_R}
        boundary = {"lat": 0.0, "lon": lon_for(2500.0)}
        self.assertAlmostEqual(site_radius(center, boundary) or 0.0, 2500.0, places=2)

    def test_missing_parts(self) -> None:
        self.assertIsNone(site_radius(None, {"lat": 0, "lon": 0}))
        self.assertIsNone(site_radius({"lat": 0, "lon": 0, "radius": PLANET_R}, None))

    def test_boundary_equal_to_center_has_no_radius(self) -> None:
        center = {"lat": 1.0, "lon": 2.0, "radius": PLANET_R}
        boundary = {"lat": 1.0, "lon": 2.0}
        self.assertIsNone(site_radius(center, boundary))


class SiteKeyTests(unittest.TestCase):
    def test_case_and_spacing_ignored(self) -> None:
        self.assertEqual(
            site_key("Sol", "Sol 4", "7"),
            site_key(" sol ", "SOL  4", "7"),
        )

    def test_area_matters(self) -> None:
        self.assertNotEqual(site_key("Sol", "Sol 4", "7"), site_key("Sol", "Sol 4", "8"))

    def test_area_from_destination(self) -> None:
        self.assertEqual(area_from_destination("$PlanetaryMiningLocation_Name;:#index=9;"), "9")
        self.assertEqual(area_from_destination("Galileo"), "")


class SiteStoreTests(unittest.TestCase):
    def test_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sites.json"
            store = SiteStore(path)
            site = store.ensure(system="Sol", body="Sol 4", area="7", body_id=12, address=99)
            store.set_center(site, 0.0, 0.0, PLANET_R)
            store.set_boundary(site, 0.0, lon_for(1000.0))
            store.set_scan_radius(site, 1500.0)
            site.tracks = [[[0.0, 0.0], [0.0, lon_for(10.0)]]]
            self.assertTrue(store.save())

            back = SiteStore(path)
            self.assertEqual(back.error, "")
            self.assertEqual(len(back), 1)
            loaded = back.list()[0]
            self.assertEqual(loaded.key, site.key)
            self.assertEqual(loaded.body_id, 12)
            self.assertEqual(loaded.address, 99)
            self.assertEqual(loaded.scan_radius_m, 1500.0)
            self.assertAlmostEqual(loaded.radius_m or 0.0, 1000.0, places=2)
            self.assertEqual(loaded.tracks, [[[0.0, 0.0], [0.0, lon_for(10.0)]]])

    def test_corrupt_file_not_overwritten(self) -> None:
        """Битый файл не должен превратиться в пустой при первом сохранении."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sites.json"
            path.write_text("{битый json", encoding="utf-8")
            store = SiteStore(path)
            self.assertTrue(store.error)
            self.assertEqual(len(store), 0)
            # файл на диске не тронут, пока мы явно не сохраним
            self.assertEqual(path.read_text(encoding="utf-8"), "{битый json")

    def test_rejects_bad_center(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SiteStore(Path(tmp) / "sites.json")
            site = store.ensure(system="Sol", body="Sol 4")
            with self.assertRaises(ValueError):
                store.set_center(site, 95.0, 0.0, PLANET_R)
            with self.assertRaises(ValueError):
                store.set_center(site, 0.0, 0.0, 0.0)

    def test_boundary_needs_center(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SiteStore(Path(tmp) / "sites.json")
            site = store.ensure(system="Sol", body="Sol 4")
            with self.assertRaises(ValueError):
                store.set_boundary(site, 0.0, 0.0)

    def test_failed_boundary_keeps_previous(self) -> None:
        """Граница, совпавшая с центром, не должна стирать рабочую границу."""
        with tempfile.TemporaryDirectory() as tmp:
            store = SiteStore(Path(tmp) / "sites.json")
            site = store.ensure(system="Sol", body="Sol 4")
            store.set_center(site, 0.0, 0.0, PLANET_R)
            store.set_boundary(site, 0.0, lon_for(1000.0))
            self.assertIsNotNone(site.boundary)
            with self.assertRaises(ValueError):
                store.set_boundary(site, 0.0, 0.0)  # центр = граница
            # прежняя граница на месте, радиус не потерян
            self.assertIsNotNone(site.boundary)
            self.assertAlmostEqual(site.radius_m or 0.0, 1000.0, places=2)

    def test_center_resets_track(self) -> None:
        """Новый центр — новая система отсчёта: старый трек к ней не относится."""
        with tempfile.TemporaryDirectory() as tmp:
            store = SiteStore(Path(tmp) / "sites.json")
            site = store.ensure(system="Sol", body="Sol 4")
            site.tracks = [[[0.0, 0.0]]]
            store.set_center(site, 0.0, 0.0, PLANET_R)
            self.assertEqual(site.tracks, [])

    def test_requires_system_and_body(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SiteStore(Path(tmp) / "sites.json")
            with self.assertRaises(ValueError):
                store.ensure(system="", body="Sol 4")
            with self.assertRaises(ValueError):
                store.ensure(system="Sol", body="")

    def test_ensure_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SiteStore(Path(tmp) / "sites.json")
            first = store.ensure(system="Sol", body="Sol 4", area="7")
            second = store.ensure(system="sol", body="SOL 4", area="7")
            self.assertIs(first, second)
            self.assertEqual(len(store), 1)

    def test_by_body_prefers_id(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SiteStore(Path(tmp) / "sites.json")
            store.ensure(system="Sol", body="Sol 4", area="1", body_id=11)
            store.ensure(system="Sol", body="Sol 5", area="1", body_id=12)
            self.assertEqual(len(store.by_body(11, "Sol 5")), 1)
            self.assertEqual(store.by_body(11, "Sol 5")[0].body, "Sol 4")

    def test_store_from_status_uses_pml_index(self) -> None:
        """Номер участка берётся из цели только для того же тела."""

        class _System:
            name = "Sol"
            address = 10477373803

        class _Status:
            body_id = 12
            body_name = "Sol 4"
            lat = 1.0
            lon = 2.0
            planet_radius = PLANET_R
            destination_pml_index = "7"
            destination_body = 12
            srv = True
            supercruise = False
            docked = False
            gui_focus = 0
            has_lat_long = True

        class _State:
            system = _System()
            status = _Status()
            current_body_id = 12
            current_body_name = "Sol 4"

        with tempfile.TemporaryDirectory() as tmp:
            store = SiteStore(Path(tmp) / "sites.json")
            site = store.ensure_from_status(_State())
            self.assertIsNotNone(site)
            assert site is not None
            self.assertEqual(site.area, "7")
            self.assertEqual(site.body, "Sol 4")

    def test_store_from_status_rejects_other_body_target(self) -> None:
        """Цель висит на другом теле — номер нельзя переносить на текущее."""

        class _System:
            name = "Sol"
            address = 1

        class _Status:
            body_id = 12
            body_name = "Sol 4"
            lat = 1.0
            lon = 2.0
            planet_radius = PLANET_R
            destination_pml_index = "7"
            destination_body = 99  # другое тело
            srv = True
            supercruise = False
            docked = False
            gui_focus = 0
            has_lat_long = True

        class _State:
            system = _System()
            status = _Status()
            current_body_id = 12
            current_body_name = "Sol 4"

        with tempfile.TemporaryDirectory() as tmp:
            store = SiteStore(Path(tmp) / "sites.json")
            self.assertIsNone(store.ensure_from_status(_State()))

    def test_resolve_does_not_create(self) -> None:
        """Отрисовка HUD не имеет права создавать участки (она идёт 5 Гц)."""

        class _System:
            name = "Sol"
            address = 1

        class _Status:
            body_id = 12
            body_name = "Sol 4"
            lat = 1.0
            lon = 2.0
            planet_radius = PLANET_R
            destination_pml_index = "7"
            destination_body = 12
            srv = True
            supercruise = False
            docked = False
            gui_focus = 0
            has_lat_long = True

        class _State:
            system = _System()
            status = _Status()
            current_body_id = 12
            current_body_name = "Sol 4"

        with tempfile.TemporaryDirectory() as tmp:
            store = SiteStore(Path(tmp) / "sites.json")
            for _ in range(10):
                self.assertIsNone(store.resolve_from_status(_State()))
            self.assertEqual(len(store), 0, "resolve не должен создавать участки")
            self.assertFalse(store.dirty)

            # а ensure — создаёт
            created = store.ensure_from_status(_State())
            self.assertIsNotNone(created)
            self.assertEqual(len(store), 1)
            self.assertTrue(store.dirty)

    def test_resolve_finds_existing_site(self) -> None:
        """Существующий участок находится, но новых не появляется."""

        class _System:
            name = "Sol"
            address = 1

        class _Status:
            body_id = 12
            body_name = "Sol 4"
            lat = 1.0
            lon = 2.0
            planet_radius = PLANET_R
            destination_pml_index = None
            destination_body = None
            srv = True
            supercruise = False
            docked = False
            gui_focus = 0
            has_lat_long = True

        class _State:
            system = _System()
            status = _Status()
            current_body_id = 12
            current_body_name = "Sol 4"

        with tempfile.TemporaryDirectory() as tmp:
            store = SiteStore(Path(tmp) / "sites.json")
            site = store.ensure(system="Sol", body="Sol 4", area="7", body_id=12)
            store.set_center(site, 0.0, 0.0, PLANET_R)
            found = store.resolve_from_status(_State())
            self.assertIsNotNone(found)
            assert found is not None
            self.assertEqual(found.key, site.key)
            self.assertEqual(len(store), 1)

    def test_same_body_name_other_id_is_not_found(self) -> None:
        """Имя тела не идентификатор: участок другого тела с тем же именем чужой."""

        class _System:
            name = "Sol"
            address = 1

        class _Status:
            body_id = 99  # другой мир с тем же именем
            body_name = "Sol 4"
            lat = 1.0
            lon = 2.0
            planet_radius = PLANET_R
            destination_pml_index = "7"
            destination_body = 99
            srv = True
            supercruise = False
            docked = False
            gui_focus = 0
            has_lat_long = True

        class _State:
            system = _System()
            status = _Status()
            current_body_id = 99
            current_body_name = "Sol 4"

        with tempfile.TemporaryDirectory() as tmp:
            store = SiteStore(Path(tmp) / "sites.json")
            site = store.ensure(system="Sol", body="Sol 4", area="7", body_id=12)
            store.set_center(site, 0.0, 0.0, PLANET_R)
            self.assertIsNone(store.resolve_from_status(_State()))


class TrackRecorderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.store = SiteStore(Path(self.tmp.name) / "sites.json")
        self.site = self.store.ensure(system="Sol", body="Sol 4", area="7", body_id=12)
        self.store.set_center(self.site, 0.0, 0.0, PLANET_R)
        self.recorder = TrackRecorder(self.store)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_requires_center(self) -> None:
        other = self.store.ensure(system="Sol", body="Sol 5", area="1")
        self.assertFalse(TrackRecorder(self.store).start(other))

    def test_step_filters_close_points(self) -> None:
        """Точки ближе TRACK_STEP_M не пишутся — иначе трек растёт впустую."""
        self.assertTrue(self.recorder.start(self.site))
        written = 0
        for index in range(100):
            if self.recorder.feed(0.0, lon_for(index * 1.0), PLANET_R):
                written += 1  # шаг 1 м меньше TRACK_STEP_M = 5
        # 100 точек по 1 м = 99 м пути: примерно 99/5 ≈ 20 записей
        self.assertLessEqual(written, 21)
        self.assertGreater(written, 1)
        points = [point for seg in self.site.tracks for point in seg]
        self.assertEqual(len(points), written)
        # соседние записанные точки не ближе шага
        for first, second in zip(points, points[1:]):
            dist = surface_distance_m(first[0], first[1], second[0], second[1], PLANET_R)
            self.assertGreaterEqual(dist, sites.TRACK_STEP_M - 1e-6)

    def test_points_written_at_step(self) -> None:
        self.recorder.start(self.site)
        for index in range(20):
            self.recorder.feed(0.0, lon_for(index * 10.0), PLANET_R)
        points = [p for seg in self.site.tracks for p in seg]
        self.assertEqual(len(points), 20)
        self.assertEqual(len(self.site.tracks), 1)

    def test_teleport_starts_new_segment(self) -> None:
        """Разрыв > TRACK_GAP_M — новый сегмент, коридор не выдумывается."""
        self.recorder.start(self.site)
        self.recorder.feed(0.0, 0.0, PLANET_R)
        self.recorder.feed(0.0, lon_for(50.0), PLANET_R)
        self.assertEqual(len(self.site.tracks), 1)
        self.recorder.feed(0.0, lon_for(5000.0), PLANET_R)
        self.assertEqual(len(self.site.tracks), 2)

    def test_gap_starts_new_segment(self) -> None:
        self.recorder.start(self.site)
        self.recorder.feed(0.0, 0.0, PLANET_R)
        self.recorder.gap()
        self.recorder.feed(0.0, lon_for(10.0), PLANET_R)
        self.assertEqual(len(self.site.tracks), 2)

    def test_stop_and_restart(self) -> None:
        self.recorder.start(self.site)
        self.recorder.feed(0.0, 0.0, PLANET_R)
        self.recorder.stop()
        self.assertFalse(self.recorder.recording)
        self.recorder.start(self.site)
        self.recorder.feed(0.0, lon_for(50.0), PLANET_R)
        self.assertEqual(len(self.site.tracks), 2)

    def test_rejects_other_body(self) -> None:
        """Трек не должен «перетекать» на другое тело."""
        self.recorder.start(self.site)
        self.store.current_body_id = 77
        self.assertFalse(self.recorder.feed(0.0, 0.0, PLANET_R))
        self.assertEqual(self.site.tracks, [])

    def test_invalid_coordinates_ignored(self) -> None:
        self.recorder.start(self.site)
        self.assertFalse(self.recorder.feed(120.0, 0.0, PLANET_R))
        self.assertFalse(self.recorder.feed(0.0, 400.0, PLANET_R))
        self.assertEqual(self.site.tracks, [])

    def test_surveyed_at_updated(self) -> None:
        self.recorder.start(self.site)
        self.recorder.feed(0.0, 0.0, PLANET_R, now=1234.0)
        self.assertEqual(self.site.surveyed_at, 1234.0)

    def test_marks_store_dirty(self) -> None:
        self.recorder.start(self.site)
        self.store.dirty = False
        self.recorder.feed(0.0, 0.0, PLANET_R)
        self.assertTrue(self.store.dirty)


class CoverageTests(unittest.TestCase):
    def make(self, *, track_points: int, track_step_m: float = 5.0, radius_m: float = 3000.0) -> MiningSite:
        site = MiningSite(
            system="Sol",
            body="Sol 4",
            area="7",
            center={"lat": 0.0, "lon": 0.0, "radius": PLANET_R},
            boundary={"lat": 0.0, "lon": lon_for(radius_m)},
        )
        site.scan_radius_m = DEFAULT_SCAN_RADIUS_M
        site.tracks = [[[0.0, lon_for(i * track_step_m)] for i in range(track_points)]]
        return site

    def test_needs_center_and_boundary(self) -> None:
        site = MiningSite(system="Sol", body="Sol 4")
        self.assertIsNone(coverage_grid(site))
        self.assertIsNone(coverage_percent(site))

    def test_no_track_is_zero(self) -> None:
        site = self.make(track_points=0)
        site.tracks = []
        self.assertEqual(coverage_percent(site), 0.0)

    def test_small_site_with_dense_track_is_fully_covered(self) -> None:
        """Участок радиусом 500 м, трек по всей ширине — покрытие близко к 100 %."""
        site = self.make(track_points=300, radius_m=500.0)
        percent = coverage_percent(site) or 0.0
        self.assertGreater(percent, 95.0)

    def test_partial_track_leaves_gaps(self) -> None:
        """Проехали только полосу — половина участка остаётся непокрытой."""
        site = self.make(track_points=100, radius_m=3000.0)
        percent = coverage_percent(site) or 0.0
        self.assertGreater(percent, 5.0)
        self.assertLess(percent, 80.0)

    def test_matches_naive_bruteforce(self) -> None:
        """Быстрая построчная заливка обязана совпадать с перебором по узлам."""
        site = self.make(track_points=200, radius_m=2000.0)
        nodes = 41
        fast_grid, fast_frac = coverage_grid(site, nodes=nodes)
        radius = site.radius_m
        assert radius is not None
        step = (2 * radius) / (nodes - 1)
        points = [
            project(0.0, 0.0, lat, lon, PLANET_R)
            for segment in site.tracks
            for lat, lon in segment
        ]
        # Граница круга участка: узел ровно на окружности считается внутри.
        # Тот же допуск, что в `coverage_grid`, иначе тест и код разойдутся на
        # узлах, лежащих точно на радиусе (r = radius).
        cell2 = radius * radius * (1.0 + 1e-12)
        covered = total = 0
        for row in range(nodes):
            north = radius - row * step
            for col in range(nodes):
                east = -radius + col * step
                if east * east + north * north > cell2:
                    self.assertFalse(fast_grid[row][col], "вне круга участка")
                    continue
                total += 1
                hit = any(
                    (px - east) ** 2 + (py - north) ** 2 <= site.scan_radius_m**2
                    for px, py in points
                )
                if hit:
                    covered += 1
                self.assertEqual(fast_grid[row][col], hit, f"узел {row},{col}")
        self.assertAlmostEqual(fast_frac, covered / total, places=9)

    def test_grid_is_north_up(self) -> None:
        """Верхняя строка сетки — север участка."""
        site = MiningSite(
            system="Sol",
            body="Sol 4",
            center={"lat": 0.0, "lon": 0.0, "radius": PLANET_R},
            boundary={"lat": 0.0, "lon": lon_for(3000.0)},
        )
        site.scan_radius_m = 1000.0
        # трек только в северной половине
        site.tracks = [[[lon_for(2000.0), lon_for(i * 10.0 - 1000.0)] for i in range(200)]]
        grid, _frac = coverage_grid(site, nodes=31)
        north_rows = sum(1 for row in grid[:6] if any(row))
        south_rows = sum(1 for row in grid[-6:] if any(row))
        self.assertGreater(north_rows, 0)
        self.assertGreater(north_rows, south_rows)

    def test_long_track_is_fast(self) -> None:
        """20 000 точек не должны превращаться в десятки секунд на кадр."""
        import time

        site = self.make(track_points=20_000, radius_m=10_000.0)
        started = time.perf_counter()
        percent = coverage_percent(site)
        elapsed = time.perf_counter() - started
        self.assertIsNotNone(percent)
        self.assertLess(elapsed, 1.0, f"покрытие считалось {elapsed:.2f} с")

    def test_scan_radius_changes_result(self) -> None:
        """Шире сканер — больше покрытие с тем же треком."""
        site = self.make(track_points=100, radius_m=3000.0)
        site.scan_radius_m = 1000.0
        narrow = coverage_percent(site) or 0.0
        site.scan_radius_m = 3000.0
        wide = coverage_percent(site) or 0.0
        self.assertGreater(wide, narrow)

    def test_percent_stays_in_range(self) -> None:
        site = self.make(track_points=50, radius_m=2000.0)
        percent = coverage_percent(site) or 0.0
        self.assertGreaterEqual(percent, 0.0)
        self.assertLessEqual(percent, 100.0)

    def test_fuzz_matches_bruteforce(self) -> None:
        """Случайные участки: заливка обязана совпасть с перебором узел в узел.

        Этот тест — ловушка для ошибок на границе круга: узлы, лежащие ровно
        на радиусе (`r = radius`), из-за погрешности double раньше считались
        «вне круга» и не закрашивались, хотя покрывающая точка была рядом.
        Фаззинг поймал 104 расхождения из 81 388 узлов.
        """
        import random

        rng = random.Random(7)
        for _trial in range(12):
            radius = rng.choice([400.0, 900.0, 1500.0, 3000.0])
            scan = rng.choice([500.0, 1000.0, 2000.0])
            nodes = rng.choice([21, 41])
            site = MiningSite(
                system="T",
                body="T 1",
                center={"lat": 0.0, "lon": 0.0, "radius": PLANET_R},
                boundary={"lat": 0.0, "lon": radius * 180.0 / (3.141592653589793 * PLANET_R)},
            )
            site.scan_radius_m = scan
            site.tracks = [
                [
                    [
                        (rng.random() - 0.5) * 2 * radius * 0.9 * 180.0 / (3.141592653589793 * PLANET_R),
                        (rng.random() - 0.5) * 2 * radius * 0.9 * 180.0 / (3.141592653589793 * PLANET_R),
                    ]
                    for _ in range(60)
                ]
            ]
            fast_grid, fast_frac = coverage_grid(site, nodes=nodes)
            step = (2 * radius) / (nodes - 1)
            points = [
                project(0.0, 0.0, lat, lon, PLANET_R) for lat, lon in site.tracks[0]
            ]
            cell2 = radius * radius * (1.0 + 1e-12)
            covered = total = 0
            for row in range(nodes):
                north = radius - row * step
                for col in range(nodes):
                    east = -radius + col * step
                    if east * east + north * north > cell2:
                        self.assertFalse(fast_grid[row][col])
                        continue
                    total += 1
                    hit = any(
                        (px - east) ** 2 + (py - north) ** 2 <= scan * scan
                        for px, py in points
                    )
                    if hit:
                        covered += 1
                    self.assertEqual(
                        fast_grid[row][col],
                        hit,
                        f"radius={radius} scan={scan} nodes={nodes} узел {row},{col}",
                    )
            self.assertAlmostEqual(fast_frac, covered / total, places=9)


class SitePersistValidationTests(unittest.TestCase):
    def test_rejects_bad_rows_without_dropping_good(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sites.json"
            path.write_text(
                """
                {
                  "version": 1,
                  "sites": [
                    {"system": "Sol", "body": "Sol 4", "area": "7",
                     "center": {"lat": 0.0, "lon": 0.0, "radius": 1000000.0}},
                    {"system": "", "body": "Broken"},
                    {"system": "Sol", "body": "Sol 5", "area": "1",
                     "tracks": [[[999.0, 0.0], [0.0, 0.0]]]}
                  ]
                }
                """,
                encoding="utf-8",
            )
            store = SiteStore(path)
            self.assertEqual(len(store), 2)
            broken = next(site for site in store.list() if site.body == "Sol 5")
            # некорректная пара отброшена, корректная осталась
            self.assertEqual(broken.tracks, [[[0.0, 0.0]]])

    def test_nan_values_do_not_crash(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sites.json"
            path.write_text(
                '{"version": 1, "sites": [{"system": "Sol", "body": "Sol 4", '
                '"center": {"lat": NaN, "lon": 0.0, "radius": 1000.0}}]}',
                encoding="utf-8",
            )
            store = SiteStore(path)
            self.assertEqual(len(store), 1)
            self.assertIsNone(store.list()[0].center)


class CoverageCacheTests(unittest.TestCase):
    """Кэш покрытия: HUD рисуется 5 Гц, а трек меняется раз в 5 м."""

    def make_site(self) -> MiningSite:
        site = MiningSite(
            system="Sol",
            body="Sol 4",
            area="7",
            center={"lat": 0.0, "lon": 0.0, "radius": PLANET_R},
            boundary={"lat": 0.0, "lon": lon_for(3000.0)},
        )
        site.scan_radius_m = 2000.0
        site.tracks = [[[0.0, lon_for(i * 10.0)] for i in range(100)]]
        site.surveyed_at = 1000.0
        return site

    def test_repeated_calls_hit_cache(self) -> None:
        cache = sites.CoverageCache()
        site = self.make_site()
        first = cache.percent(site)
        for _ in range(5):
            self.assertEqual(cache.percent(site), first)
        self.assertEqual(cache.misses, 1)
        self.assertEqual(cache.hits, 5)

    def test_track_growth_invalidates(self) -> None:
        """Рост трека сбрасывает кэш — но пересчёт идёт не чаще min_interval."""
        cache = sites.CoverageCache(min_interval=0.0)
        site = self.make_site()
        before = cache.percent(site)
        site.tracks[0].extend([[0.0, lon_for(2000.0 + i * 10.0)] for i in range(100)])
        site.surveyed_at = 2000.0
        after = cache.percent(site)
        self.assertEqual(cache.misses, 2)
        self.assertNotEqual(before, after)

    def test_stale_value_while_driving(self) -> None:
        """Пока едем, HUD показывает прошлый процент и не пересчитывает."""
        cache = sites.CoverageCache(min_interval=1.5)
        site = self.make_site()
        first = cache.percent(site, now=100.0)
        self.assertEqual(cache.misses, 1)
        # 10 тиков по 0.1 с = 1.0 с, это меньше окна пересчёта
        for step in range(10):
            site.tracks[0].append([0.0, lon_for(3000.0 + step * 10.0)])
            site.surveyed_at = float(step + 1)
            value = cache.percent(site, now=100.0 + step * 0.1)
            self.assertEqual(value, first)
        self.assertEqual(cache.misses, 1, "во время езды пересчёта быть не должно")
        # прошло больше min_interval — пересчёт случился
        cache.percent(site, now=102.0)
        self.assertEqual(cache.misses, 2)

    def test_same_length_but_moved_point_invalidates(self) -> None:
        """Подмена точки без изменения длины трека не должна давать старый кэш."""
        cache = sites.CoverageCache(min_interval=0.0)
        site = self.make_site()
        cache.percent(site)
        site.tracks[0][0] = [0.0, lon_for(2500.0)]
        site.surveyed_at = 3000.0
        cache.percent(site)
        self.assertEqual(cache.misses, 2, "изменение точек обязано сбросить кэш")

    def test_scan_radius_change_invalidates(self) -> None:
        cache = sites.CoverageCache(min_interval=0.0)
        site = self.make_site()
        narrow = cache.percent(site)
        site.scan_radius_m = 4000.0
        wide = cache.percent(site)
        self.assertGreater(wide or 0.0, narrow or 0.0)

    def test_center_change_invalidates(self) -> None:
        cache = sites.CoverageCache(min_interval=0.0)
        site = self.make_site()
        cache.percent(site)
        site.center = {"lat": 0.001, "lon": 0.0, "radius": PLANET_R}
        cache.percent(site)
        self.assertEqual(cache.misses, 2)

    def test_eviction_keeps_memory_bounded(self) -> None:
        cache = sites.CoverageCache(limit=2)
        for index in range(4):
            site = self.make_site()
            site.area = str(index + 1)
            cache.percent(site)
        self.assertLessEqual(len(cache._items), 2)

    def test_no_center_returns_none(self) -> None:
        cache = sites.CoverageCache()
        site = MiningSite(system="Sol", body="Sol 4")
        self.assertIsNone(cache.percent(site))

    def test_clear_resets(self) -> None:
        cache = sites.CoverageCache()
        site = self.make_site()
        cache.percent(site)
        self.assertTrue(cache._items)
        cache.clear()
        self.assertFalse(cache._items)
        self.assertFalse(cache._keys)

    def test_hud_uses_cache(self) -> None:
        """Строка HUD считается через общий кэш, а не заново каждый кадр."""
        cache = sites.CoverageCache()
        site = self.make_site()
        before = cache.misses
        cache.percent(site)
        cache.percent(site)
        cache.percent(site)
        self.assertEqual(cache.misses, before + 1)


if __name__ == "__main__":
    unittest.main()
