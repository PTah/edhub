# Created by nc.ai 1.2.15 on Papasha 2026-12-06
"""Участок планетарной добычи, трек ТРП и покрытие сканером.

Идея (и формулы проекции) — из PlanetarySurvey/StratumScan, но без Qt и без
Pillow: EDHUD живёт на стандартной библиотеке, поэтому растр заменён
аддитивным буфером по сетке узлов. Раньше здесь не было ничего: `deposits.py`
помнил **точки** залежей, но не помнил, где командир уже проехал, — то есть
не отвечал на вопрос «сколько от участка я уже обшарил».

Что считается «участком»:

* система, тело и номер точки (`$PlanetaryMiningLocation_Name;:#index=N;` из
  `Destination.Name`) — либо, если номер не пришёл, сохранённый центр;
* центр участка (широта/долгота и радиус планеты) записывается вручную;
* граница участка задаётся второй точкой — по ней считается радиус и площадь.

Трек пишется только в ТРП на поверхности и только точками, отстоящими от
предыдущей на `TRACK_STEP_M`: иначе за полчаса езды в памяти окажутся десятки
тысяч бесполезных пар координат. При разрыве позиции (телепорт, вход в игру,
взлёт) коридор не дорисовывается — он не сканировался, и придумывать его
нельзя.

Файл: `%LOCALAPPDATA%/EliteDangerousHUD/sites.json`.
"""
from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import config
from .model import pml_index

# Шаг записи трека, метры. Меньше — точнее картинка, но больше данных.
TRACK_STEP_M = 5.0
# Разрыв больше этого не соединяем линией: это не проезд, а телепорт.
TRACK_GAP_M = 500.0
# Радиус сканера участка по умолчанию (м): у ТРП «Сканер состава».
DEFAULT_SCAN_RADIUS_M = 2000.0
# Сетка покрытия: столько узлов по стороне квадрата вокруг участка.
GRID_NODES = 161
# Сколько центров кругов сканера максимум используем для заливки за один кадр.
COVERAGE_MAX_CENTERS = 400
# Потолок числа точек на трек одного участка: 5 м × 60 000 ≈ 300 км езды.
MAX_TRACK_POINTS = 60_000


def _float(value) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _valid_lat_lon(lat: float | None, lon: float | None) -> bool:
    return (
        lat is not None
        and lon is not None
        and -90.0 <= lat <= 90.0
        and -180.0 <= lon <= 180.0
    )


def project(
    center_lat: float,
    center_lon: float,
    lat: float,
    lon: float,
    radius_m: float,
) -> tuple[float, float]:
    """Плоские координаты точки относительно центра участка: east, north (м).

    Локальная равнопромежуточная проекция вокруг центра: на радиусе планеты
    и дистанциях участка (километры) ошибка меньше метра, а формула дешевле
    обратной геодезической из StratumScan.
    """
    if radius_m <= 0:
        radius_m = 6_371_000.0
    p1 = math.radians(center_lat)
    p2 = math.radians(lat)
    dlon = math.radians((lon - center_lon + 180.0) % 360.0 - 180.0)
    east = dlon * math.cos((p1 + p2) / 2.0) * radius_m
    north = (p2 - p1) * radius_m
    return east, north


def site_radius(center: dict | None, boundary: dict | None) -> float | None:
    """Радиус участка по центру и точке границы, метры; None — не задан."""
    if not center or not boundary:
        return None
    lat = _float(center.get("lat"))
    lon = _float(center.get("lon"))
    blat = _float(boundary.get("lat"))
    blon = _float(boundary.get("lon"))
    radius = _float(center.get("radius")) or 0.0
    if not _valid_lat_lon(lat, lon) or not _valid_lat_lon(blat, blon):
        return None
    east, north = project(lat, lon, blat, blon, radius)
    dist = math.hypot(east, north)
    return dist if dist > 0 else None


def site_key(system: str | None, body: str | None, area: str | None) -> str:
    """Стабильный ключ участка: система/тело/номер, регистр не важен."""
    def norm(text) -> str:
        return " ".join(str(text or "").split()).casefold()

    return f"{norm(system)}|{norm(body)}|{str(area or '').strip()}"


@dataclass
class MiningSite:
    """Один участок: где центр, какой радиус и что уже проехали."""

    system: str
    body: str
    area: str = ""  # номер точки PML; пусто — участок без номера
    body_id: int | None = None
    address: int | None = None
    center: dict | None = None  # {"lat", "lon", "radius"}
    boundary: dict | None = None  # {"lat", "lon"}
    scan_radius_m: float = DEFAULT_SCAN_RADIUS_M
    created_at: float = 0.0
    surveyed_at: float = 0.0
    # сегменты трека: разрыв — новый список; формат пар [lat, lon]
    tracks: list[list[list[float]]] = field(default_factory=list)

    @property
    def key(self) -> str:
        return site_key(self.system, self.body, self.area)

    @property
    def radius_m(self) -> float | None:
        return site_radius(self.center, self.boundary)

    @property
    def area_m2(self) -> float:
        radius = self.radius_m
        return math.pi * radius * radius if radius else 0.0

    @property
    def title(self) -> str:
        return f"№{self.area}" if self.area else self.body

    def to_persist(self) -> dict:
        return {
            "system": self.system,
            "body": self.body,
            "area": self.area,
            "body_id": self.body_id,
            "address": self.address,
            "center": self.center,
            "boundary": self.boundary,
            "scan_radius_m": self.scan_radius_m,
            "created_at": self.created_at,
            "surveyed_at": self.surveyed_at,
            "tracks": self.tracks,
        }

    @classmethod
    def from_persist(cls, data: dict) -> "MiningSite":
        if not isinstance(data, dict):
            raise ValueError("участок не объект")
        system = str(data.get("system") or "").strip()
        body = str(data.get("body") or "").strip()
        if not system or not body:
            raise ValueError("участок без системы или тела")
        site = cls(system=system, body=body, area=str(data.get("area") or "").strip())
        site.body_id = data.get("body_id") if isinstance(data.get("body_id"), int) else None
        site.address = data.get("address") if isinstance(data.get("address"), int) else None
        center = data.get("center")
        if isinstance(center, dict):
            lat, lon = _float(center.get("lat")), _float(center.get("lon"))
            radius = _float(center.get("radius")) or 0.0
            if _valid_lat_lon(lat, lon) and radius > 0:
                site.center = {"lat": lat, "lon": lon, "radius": radius}
        boundary = data.get("boundary")
        if isinstance(boundary, dict):
            lat, lon = _float(boundary.get("lat")), _float(boundary.get("lon"))
            if _valid_lat_lon(lat, lon):
                site.boundary = {"lat": lat, "lon": lon}
        scan = _float(data.get("scan_radius_m"))
        if scan is not None and 1.0 <= scan <= 100_000.0:
            site.scan_radius_m = scan
        site.created_at = _float(data.get("created_at")) or 0.0
        site.surveyed_at = _float(data.get("surveyed_at")) or 0.0
        tracks: list[list[list[float]]] = []
        for segment in data.get("tracks") or []:
            if not isinstance(segment, list):
                continue
            clean: list[list[float]] = []
            for pair in segment:
                if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                    continue
                lat, lon = _float(pair[0]), _float(pair[1])
                if _valid_lat_lon(lat, lon):
                    clean.append([lat, lon])
            if clean:
                tracks.append(clean)
        site.tracks = tracks
        return site


class TrackRecorder:
    """Пишет пройденный путь по поверхности тела в участок.

    Отдельный объект от `SiteStore`, потому что трек живёт миллисекундами:
    `feed()` зовётся на каждом тике, а сохранять на диск нужно редко.
    """

    def __init__(self, store: "SiteStore", step_m: float = TRACK_STEP_M) -> None:
        self.store = store
        self.step_m = float(step_m)
        self.key: str | None = None
        self._last: tuple[float, float] | None = None

    @property
    def recording(self) -> bool:
        return self.key is not None

    def start(self, site: MiningSite) -> bool:
        """Начать (или продолжить) запись трека участка. Без центра — отказ."""
        if not site.center:
            return False
        if self.key == site.key:
            return True
        self.key = site.key
        self._last = None
        return True

    def stop(self) -> None:
        self.key = None
        self._last = None

    def gap(self) -> None:
        """Разрыв: следующая точка начнёт новый сегмент, коридор не рисуется."""
        self._last = None

    def feed(self, lat: float, lon: float, radius_m: float, *, now: float | None = None) -> bool:
        """Добавить точку, если от предыдущей набрался шаг. True — записали."""
        site = self.store.get(self.key) if self.key else None
        if site is None or not site.center:
            self._last = None
            return False
        lat_f, lon_f = _float(lat), _float(lon)
        if not _valid_lat_lon(lat_f, lon_f):
            return False
        if site.body_id is not None and self.store.current_body_id is not None:
            if int(site.body_id) != int(self.store.current_body_id):
                self.gap()
                return False
        if self._last is not None:
            dist = surface_distance_m(self._last[0], self._last[1], lat_f, lon_f, radius_m)
            if dist < self.step_m:
                return False
            if dist > TRACK_GAP_M:
                self.gap()
        total = sum(len(segment) for segment in site.tracks)
        if total >= MAX_TRACK_POINTS:
            self.gap()
            return False
        if not site.tracks or self._last is None:
            site.tracks.append([])
        site.tracks[-1].append([lat_f, lon_f])
        site.surveyed_at = float(now if now is not None else time.time())
        self._last = (lat_f, lon_f)
        self.store.dirty = True
        return True


def surface_distance_m(lat1: float, lon1: float, lat2: float, lon2: float, radius_m: float) -> float:
    """Длина дуги по сфере, метры (гаверсинус)."""
    if radius_m <= 0:
        radius_m = 6_371_000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians((lon2 - lon1 + 180.0) % 360.0 - 180.0)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return 2.0 * radius_m * math.asin(min(1.0, math.sqrt(max(0.0, a))))


def coverage_points(site: MiningSite) -> list[tuple[float, float]]:
    """Центры кругов сканера в плоских координатах участка, прореженные.

    Круги радиусом `scan_radius_m` вокруг соседних точек трека перекрываются
    с огромным запасом (точки пишутся через 5 м), поэтому для картинки хватает
    прореживания. Шаг выбирается так, чтобы центров оставалось ~`COVERAGE_MAX_CENTERS`:
    это держит кадр дешёвым на любом треке. Нижняя граница шага — `scan/8`,
    иначе пятно начнёт распадаться на отдельные круги.

    Один проход без промежуточного списка: раньше строился полный список из
    60 000 пар (6.4 МиБ пик, 383 мс), хотя на выходе нужно 300 точек.
    """
    radius = site.radius_m
    if not site.center or not radius:
        return []
    scan = float(site.scan_radius_m or DEFAULT_SCAN_RADIUS_M)
    clat = float(site.center["lat"])
    clon = float(site.center["lon"])
    planet = float(site.center.get("radius") or 0.0) or 6_371_000.0
    total = sum(len(segment) for segment in site.tracks)
    if total == 0:
        return []
    if total <= COVERAGE_MAX_CENTERS:
        return [
            project(clat, clon, float(lat), float(lon), planet)
            for segment in site.tracks
            for lat, lon in segment
        ]
    # Длину пути считаем по сегментам, не сохраняя точки: 60 000 итераций всё
    # равно нужны, но память остаётся O(1), а не O(точек трека).
    length = 0.0
    previous: tuple[float, float] | None = None
    for segment in site.tracks:
        previous = None
        for lat, lon in segment:
            point = project(clat, clon, float(lat), float(lon), planet)
            if previous is not None:
                length += math.hypot(point[0] - previous[0], point[1] - previous[1])
            previous = point
    spacing = max(scan / 8.0, length / COVERAGE_MAX_CENTERS)
    points: list[tuple[float, float]] = []
    last: tuple[float, float] | None = None
    for segment in site.tracks:
        for lat, lon in segment:
            point = project(clat, clon, float(lat), float(lon), planet)
            if last is not None:
                dx = point[0] - last[0]
                dy = point[1] - last[1]
                if dx * dx + dy * dy < spacing * spacing:
                    continue
            points.append(point)
            last = point
    return points


def coverage_grid(
    site: MiningSite,
    *,
    nodes: int = GRID_NODES,
) -> tuple[list[list[bool]], float] | None:
    """Сетка покрытия квадрата участка: `(строки сверху вниз, доля 0..1)`.

    Строка сетки — север-вверх, как на карте: индекс 0 это +radius (север).
    Узел закрашен, если до ближайшего центра круга сканера не дальше радиуса
    сканера. Считаем именно узлы, а не площадь круга: так результат совпадает
    с картинкой в HUD и не зависит от размера круга.

    Заливка идёт построчно в `bytearray` (срез = одна операция в C), поэтому
    даже длинный трек считается за доли секунды.
    """
    radius = site.radius_m
    if not site.center or not radius:
        return None
    scan = float(site.scan_radius_m or DEFAULT_SCAN_RADIUS_M)
    if scan <= 0 or nodes < 3:
        return None
    step = (2.0 * radius) / (nodes - 1)
    # буфер: 1 — покрыто, 2 — вне круга участка (не считаем)
    buf = bytearray(nodes * nodes)
    half = radius
    # Узлы ровно на окружности (row=0/col=0 и т.п.) при точном `> radius²`
    # считались «вне круга» из-за погрешности double и не закрашивались, хотя
    # перебор их покрывал. Поэтому граница включительная с относительным
    # допуском: он масштабируется с радиусом и не искажает форму пятна.
    cell2 = radius * radius * (1.0 + 1e-12)
    for row in range(nodes):
        north = half - row * step
        base = row * nodes
        for col in range(nodes):
            east = -half + col * step
            if east * east + north * north > cell2:
                buf[base + col] = 2
    centers = coverage_points(site)
    if not centers:
        return [[buf[r * nodes + c] == 1 for c in range(nodes)] for r in range(nodes)], 0.0
    scan2 = scan * scan
    for east, north in centers:
        # Заливаем круг построчно, но диапазон берём с запасом в один узел и
        # проверяем каждый узел точным расстоянием. Гадать о `floor`/`ceil`
        # нельзя: фаззинг против перебора находил незакрашенные узлы на самом
        # краю круга (4 узла из 1257 на участке 1.5 км со сканером 1 км).
        row_lo = max(0, int(math.floor((half - (north + scan)) / step)) - 1)
        row_hi = min(nodes - 1, int(math.ceil((half - (north - scan)) / step)) + 1)
        for row in range(row_lo, row_hi + 1):
            dy = (half - row * step) - north
            if abs(dy) > scan:
                continue
            span = math.sqrt(max(0.0, scan2 - dy * dy))
            col_lo = max(0, int(math.floor((east - span + half) / step)) - 1)
            col_hi = min(nodes - 1, int(math.ceil((east + span + half) / step)) + 1)
            if col_lo > col_hi:
                continue
            base = row * nodes
            for col in range(col_lo, col_hi + 1):
                if buf[base + col] == 0:
                    dx = (-half + col * step) - east
                    if dx * dx + dy * dy <= scan2:
                        buf[base + col] = 1
    covered = 0
    total = 0
    grid: list[list[bool]] = []
    for row in range(nodes):
        base = row * nodes
        line: list[bool] = []
        for col in range(nodes):
            value = buf[base + col]
            if value == 2:
                line.append(False)
            else:
                total += 1
                hit = value == 1
                if hit:
                    covered += 1
                line.append(hit)
        grid.append(line)
    fraction = (covered / total) if total else 0.0
    return grid, fraction


def coverage_percent(site: MiningSite, *, nodes: int = GRID_NODES) -> float | None:
    """Процент обследованной площади участка; None — нет центра/границы."""
    result = coverage_grid(site, nodes=nodes)
    if result is None:
        return None
    _grid, fraction = result
    return fraction * 100.0


class CoverageCache:
    """Кэш результата покрытия: трек меняется раз в 5 м, а HUD рисуется 5 Гц.

    Без кэша покрытие на треке в 60 000 точек считается 36 мс на каждый кадр
    (при 5 Гц это 18 % ядра впустую), хотя входные данные не изменились ни на
    байт. Ключ — всё, от чего зависит результат: центр, граница, радиус
    сканера, число и длина сегментов трека и время последнего съёмочного
    события. Сам трек в ключ не входит: хэшировать 60 000 пар на каждый тик
    дороже, чем считать покрытие.

    Пока игрок едет, трек растёт каждые 5 м (4–8 раз в секунду), и строгий
    кэш не помогал бы: пересчёт обходился в 4.9 мс на каждую точку. Поэтому
    при изменении входа отдаётся **прошлый** результат, а пересчёт идёт не
    чаще `min_interval` секунд: проценту покрытия на HUD не нужно меняться
    восемь раз в секунду.
    """

    def __init__(self, limit: int = 8, min_interval: float = 1.5) -> None:
        self._items: dict[str, tuple[tuple, list[list[bool]], float]] = {}
        self._limit = max(1, int(limit))
        self.min_interval = max(0.0, float(min_interval))
        # Ключ считается по всем точкам трека, а это 60 000 итераций на кадр.
        # Поэтому полный ключ кэшируем отдельно по дешёвой сигнатуре: число
        # точек и время последней съёмки меняются ровно тогда, когда трек рос.
        self._keys: dict[str, tuple[tuple, tuple]] = {}
        # последний расчёт по участку: (время, сетка, доля)
        self._last: dict[str, tuple[float, list[list[bool]], float]] = {}
        self.hits = 0
        self.misses = 0

    @staticmethod
    def signature_for(site: MiningSite) -> tuple:
        """Дешёвая сигнатура: меняется при любой правке, влияющей на покрытие.

        Число точек и время съёмки ловят рост трека, но не правку центра,
        границы или радиуса сканера — без них кэш отдавал бы старое покрытие
        после изменения участка. Все поля здесь скалярные и дешёвые.
        """
        center = site.center or {}
        boundary = site.boundary or {}
        return (
            round(float(center.get("lat") or 0.0), 7),
            round(float(center.get("lon") or 0.0), 7),
            round(float(center.get("radius") or 0.0), 3),
            round(float(boundary.get("lat") or 0.0), 7),
            round(float(boundary.get("lon") or 0.0), 7),
            float(site.scan_radius_m or 0.0),
            len(site.tracks),
            sum(len(segment) for segment in site.tracks),
            round(float(site.surveyed_at or 0.0), 1),
            id(site),
        )

    def key_of(self, site: MiningSite) -> tuple:
        """Полный ключ покрытия; свёртка точек — только при смене сигнатуры."""
        signature = self.signature_for(site)
        cached = self._keys.get(site.key)
        if cached is not None and cached[1] == signature:
            return cached[0]
        key = self.key_for(site)
        if len(self._keys) >= self._limit:
            self._keys.pop(next(iter(self._keys)))
        self._keys[site.key] = (key, signature)
        return key

    @staticmethod
    def key_for(site: MiningSite) -> tuple:
        """Ключ, от которого зависит покрытие.

        Одной длины трека мало: точка может быть подменена (импорт, правка,
        загрузка) без изменения числа точек. Поэтому берём дешёвую свёртку
        координат — сумма и первый/последний узел. Сумма 60 000 пар считается
        за микросекунды, полное сравнение списков стоило бы дороже расчёта.
        """
        center = site.center or {}
        boundary = site.boundary or {}
        total = 0.0
        first: tuple[float, float] | None = None
        last: tuple[float, float] | None = None
        for segment in site.tracks:
            for lat, lon in segment:
                point = (float(lat), float(lon))
                total += point[0] + point[1]
                if first is None:
                    first = point
                last = point
        return (
            round(float(center.get("lat") or 0.0), 7),
            round(float(center.get("lon") or 0.0), 7),
            round(float(center.get("radius") or 0.0), 3),
            round(float(boundary.get("lat") or 0.0), 7),
            round(float(boundary.get("lon") or 0.0), 7),
            float(site.scan_radius_m or 0.0),
            len(site.tracks),
            sum(len(segment) for segment in site.tracks),
            round(total, 9),
            first,
            last,
            round(float(site.surveyed_at or 0.0), 1),
        )

    def get(
        self,
        site: MiningSite,
        *,
        nodes: int = GRID_NODES,
        now: float | None = None,
    ) -> tuple[list[list[bool]], float] | None:
        """Сетка и доля покрытия.

        Точный ключ → отдаём кэш. Ключ изменился (трек вырос) → пока не истёк
        `min_interval`, отдаём прошлый результат и НЕ считаем: иначе на каждую
        новую точку уходило бы ~5 мс, а точек за поездку десятки тысяч.
        """
        key = (site.key, nodes, self.key_of(site))
        found = self._items.get(key)
        if found is not None:
            self.hits += 1
            self._last[site.key] = (self._stamp(now), found[1], found[2])
            return found[1], found[2]

        stamp = self._stamp(now)
        previous = self._last.get(site.key)
        if previous is not None and stamp - previous[0] < self.min_interval:
            # устаревший, но валидный результат: HUD не должен замирать
            self.hits += 1
            return previous[1], previous[2]

        result = coverage_grid(site, nodes=nodes)
        if result is None:
            return None
        self.misses += 1
        if len(self._items) >= self._limit:
            # вытесняем самую старую запись: ключей на участок немного
            self._items.pop(next(iter(self._items)))
        self._items[key] = (key[2], result[0], result[1])
        self._last[site.key] = (stamp, result[0], result[1])
        return result

    @staticmethod
    def _stamp(now: float | None) -> float:
        return time.monotonic() if now is None else float(now)

    def percent(
        self,
        site: MiningSite,
        *,
        nodes: int = GRID_NODES,
        now: float | None = None,
    ) -> float | None:
        found = self.get(site, nodes=nodes, now=now)
        return None if found is None else found[1] * 100.0

    def clear(self) -> None:
        self._items.clear()
        self._keys.clear()
        self._last.clear()


# Общий кэш для HUD и окна участков: один и тот же участок не считается дважды.
COVERAGE = CoverageCache()


class SiteStore:
    """`sites.json`: участки и их треки. Один файл, атомарная запись."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path else config.app_dir() / "sites.json"
        self._items: dict[str, MiningSite] = {}
        self.dirty = False
        self.error = ""
        # тело, на котором сейчас командир: трек не должен «перетекать» на другое
        self.current_body_id: int | None = None
        self.load()

    # ---------------------------------------------------------------- файл
    def load(self) -> None:
        self._items = {}
        self.dirty = False
        self.error = ""
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, json.JSONDecodeError) as exc:
            self.error = f"участки не прочитаны: {exc}"
            return
        rows = raw.get("sites") if isinstance(raw, dict) else None
        if not isinstance(rows, list):
            self.error = "файл участков не в ожидаемом формате"
            return
        for item in rows:
            try:
                site = MiningSite.from_persist(item)
            except (TypeError, ValueError):
                continue
            self._items[site.key] = site

    def save(self) -> bool:
        payload = {
            "version": 1,
            "sites": [site.to_persist() for site in self._items.values()],
        }
        if not config.write_json_atomic(self.path, payload):
            self.error = "участки не сохранены"
            return False
        self.dirty = False
        self.error = ""
        return True

    def save_if_dirty(self) -> bool:
        return self.save() if self.dirty else True

    # --------------------------------------------------------------- данные
    def get(self, key: str | None) -> MiningSite | None:
        return self._items.get(key) if key else None

    def list(self) -> list[MiningSite]:
        return list(self._items.values())

    def __len__(self) -> int:
        return len(self._items)

    def by_body(self, body_id: int | None, body: str = "") -> list[MiningSite]:
        """Участки одного тела: сначала по ID, иначе по имени."""
        found: list[MiningSite] = []
        for site in self._items.values():
            if body_id is not None and site.body_id is not None:
                if int(site.body_id) != int(body_id):
                    continue
            elif body and site.body.strip().casefold() != body.strip().casefold():
                continue
            found.append(site)
        return found

    def ensure(
        self,
        *,
        system: str,
        body: str,
        area: str = "",
        body_id: int | None = None,
        address: int | None = None,
    ) -> MiningSite:
        """Найти участок или создать: не бросает, если данных хватает."""
        system = str(system or "").strip()
        body = str(body or "").strip()
        if not system or not body:
            raise ValueError("участок без системы или тела")
        key = site_key(system, body, area)
        site = self._items.get(key)
        if site is None:
            site = MiningSite(system=system, body=body, area=str(area or "").strip(), created_at=time.time())
            self._items[key] = site
            self.dirty = True
        if body_id is not None and site.body_id is None:
            site.body_id = int(body_id)
            self.dirty = True
        if address is not None and site.address is None:
            site.address = int(address)
            self.dirty = True
        return site

    def resolve_from_status(self, state) -> MiningSite | None:
        """Найти участок по состоянию, ничего не создавая — для отрисовки.

        Функция отрисовки не имеет права менять базу: `_site_row` вызывается
        5 раз в секунду, и создание участка на каждом кадре плодило бы мусор
        только от того, что игрок посмотрел на HUD.
        """
        status = getattr(state, "status", None)
        if status is None:
            return None
        body_id = status.body_id or getattr(state, "current_body_id", None)
        body = status.body_name or getattr(state, "current_body_name", None) or ""
        system = getattr(getattr(state, "system", None), "name", "") or ""
        if not system or not body:
            return None
        area = ""
        if status.destination_pml_index:
            same_body = (
                status.destination_body is not None
                and body_id is not None
                and int(status.destination_body) == int(body_id)
            )
            if same_body:
                area = str(status.destination_pml_index)
        if area:
            found = self._items.get(site_key(system, body, area))
            if found is None:
                return None
            # Ключ участка — по имени тела, а имя может совпасть у разных тел
            # (дубликаты в разных системах, ручной ввод). ID решает: если оба
            # известны и не совпали, это другой участок.
            if (
                body_id is not None
                and found.body_id is not None
                and int(found.body_id) != int(body_id)
            ):
                return None
            return found
        known = [site for site in self.by_body(body_id, body) if site.center]
        return known[0] if len(known) == 1 else None

    def ensure_from_status(self, state) -> MiningSite | None:
        """Участок по текущему состоянию, с созданием — для записи трека.

        Номер точки берётся только из `Destination.Name` и только если цель
        относится к тому телу, на котором командир: иначе в `Status.json`
        висит старая цель, и участок получил бы чужой номер.
        """
        status = getattr(state, "status", None)
        if status is None:
            return None
        body_id = status.body_id or getattr(state, "current_body_id", None)
        body = status.body_name or getattr(state, "current_body_name", None) or ""
        system = getattr(getattr(state, "system", None), "name", "") or ""
        if not system or not body:
            return None
        address = getattr(getattr(state, "system", None), "address", None)
        area = ""
        if status.destination_pml_index:
            same_body = (
                status.destination_body is not None
                and body_id is not None
                and int(status.destination_body) == int(body_id)
            )
            if same_body:
                area = str(status.destination_pml_index)
        if not area:
            return self.resolve_from_status(state)
        return self.ensure(system=system, body=body, area=area, body_id=body_id, address=address)

    def set_center(self, site: MiningSite, lat: float, lon: float, radius: float) -> bool:
        lat_f, lon_f, radius_f = _float(lat), _float(lon), _float(radius)
        if not _valid_lat_lon(lat_f, lon_f):
            raise ValueError("координаты центра вне диапазона ±90°/±180°")
        if not radius_f or radius_f <= 0:
            raise ValueError("радиус планеты должен быть больше нуля")
        site.center = {"lat": lat_f, "lon": lon_f, "radius": radius_f}
        site.tracks = []  # новая система отсчёта — старый трек к ней не относится
        self.dirty = True
        return True

    def set_boundary(self, site: MiningSite, lat: float, lon: float) -> bool:
        lat_f, lon_f = _float(lat), _float(lon)
        if not _valid_lat_lon(lat_f, lon_f):
            raise ValueError("координаты границы вне диапазона ±90°/±180°")
        if not site.center:
            raise ValueError("сначала запишите центр участка")
        old = site.boundary
        site.boundary = {"lat": lat_f, "lon": lon_f}
        radius = site.radius_m
        if not radius:
            # Совпало с центром — радиус вырожденный. Возвращаем прежнюю
            # границу, иначе неудачная попытка записи молча стёрла бы рабочую.
            site.boundary = old
            raise ValueError("граница совпала с центром — участок без радиуса")
        self.dirty = True
        return True

    def set_scan_radius(self, site: MiningSite, radius_m: float) -> bool:
        value = _float(radius_m)
        if value is None or not 1.0 <= value <= 100_000.0:
            raise ValueError("радиус сканера: от 1 до 100 000 м")
        if site.scan_radius_m != value:
            site.scan_radius_m = value
            self.dirty = True
        return True

    def remove(self, key: str) -> bool:
        if key not in self._items:
            return False
        del self._items[key]
        self.dirty = True
        return True


def area_from_destination(name: str | None) -> str:
    """Номер участка из `Destination.Name` (`…:#index=7;`) или пустая строка."""
    return pml_index(name) or ""
