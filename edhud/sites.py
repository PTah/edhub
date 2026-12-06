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
    прореживания. Шаг выбирается так, чтобы центров было не больше
    `COVERAGE_MAX_CENTERS`: это держит кадр дешёвым на любом треке. Нижняя
    граница шага — `scan/8`, иначе пятно начнёт распадаться на отдельные круги.
    """
    radius = site.radius_m
    if not site.center or not radius:
        return []
    scan = float(site.scan_radius_m or DEFAULT_SCAN_RADIUS_M)
    clat = float(site.center["lat"])
    clon = float(site.center["lon"])
    planet = float(site.center.get("radius") or 0.0) or 6_371_000.0
    flat: list[tuple[float, float]] = []
    for segment in site.tracks:
        for lat, lon in segment:
            flat.append(project(clat, clon, float(lat), float(lon), planet))
    if len(flat) <= COVERAGE_MAX_CENTERS:
        return flat
    # общий путь трека → шаг, при котором центров остаётся ~бюджет
    length = 0.0
    for index in range(1, len(flat)):
        dx = flat[index][0] - flat[index - 1][0]
        dy = flat[index][1] - flat[index - 1][1]
        length += math.hypot(dx, dy)
    spacing = max(scan / 8.0, length / COVERAGE_MAX_CENTERS)
    points: list[tuple[float, float]] = []
    last: tuple[float, float] | None = None
    for east, north in flat:
        if last is not None:
            dx = east - last[0]
            dy = north - last[1]
            if dx * dx + dy * dy < spacing * spacing:
                continue
        points.append((east, north))
        last = (east, north)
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
    # Граница круга строго по радиусу, без допуска: узлы сетки считаются по той
    # же формуле и в тестах, и в HUD, поэтому любой запас сдвинул бы границу.
    cell2 = radius * radius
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
        # диапазон строк, куда попадает круг
        row_lo = int(math.floor((half - (north + scan)) / step))
        row_hi = int(math.ceil((half - (north - scan)) / step))
        row_lo = max(0, row_lo)
        row_hi = min(nodes - 1, row_hi)
        for row in range(row_lo, row_hi + 1):
            dy = (half - row * step) - north
            span2 = scan2 - dy * dy
            if span2 <= 0:
                continue
            span = math.sqrt(span2)
            # узел: east = -half + col * step  →  col = (east + half) / step
            col_lo = max(0, int(math.ceil((east - span + half) / step)))
            col_hi = min(nodes - 1, int(math.floor((east + span + half) / step)))
            if col_lo > col_hi:
                continue
            base = row * nodes
            for col in range(col_lo, col_hi + 1):
                if buf[base + col] == 0:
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

    def ensure_from_status(self, state) -> MiningSite | None:
        """Участок по текущему состоянию: цель PML или уже сохранённый центр.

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
            # без цели — только уже известный участок этого тела
            known = [site for site in self.by_body(body_id, body) if site.center]
            if len(known) == 1:
                return known[0]
            return None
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
        site.boundary = {"lat": lat_f, "lon": lon_f}
        if not site.radius_m:
            site.boundary = None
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
