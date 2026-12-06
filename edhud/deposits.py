"""База точек поверхностной добычи (Rhino): что реально выкопали и где.

Игра не отдаёт ни состав планетарной точки (`Planetary Mining Location` в
`SAASignalsFound` — это только счётчик), ни её координаты. Зато в момент копки
в журнал идут `MiningRefined` (что именно добыли), а `Status.json` держит
широту/долготу SRV. Поэтому единственный честный путь — запоминать свои точки:

* `MiningRefined` + координаты → залежь (склейка соседних тонн в
  `miningstats.DEPOSIT_MERGE_M`) → запись в `deposits.json`;
* по накопленным точкам считаем, где выгоднее ставить буры: тонн/минуту ×
  цена ресурса, и подсказываем курс и расстояние до лучшей точки.

Файл: %LOCALAPPDATA%/EliteDangerousHUD/deposits.json.
"""
from __future__ import annotations

import json
import math
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from . import config, mining
from .miningstats import surface_distance_m

# Точки ближе этого по поверхности считаем одной и той же залежью.
MERGE_M = 200.0
# Наименьшая выборка, при которой тонн/минуту можно считать осмысленной.
MIN_TONS_FOR_RATE = 2
MIN_MINUTES_FOR_RATE = 0.5


def surface_bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Начальный курс от точки 1 к точке 2, градусы 0–360 (0 — север)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


@dataclass
class SurfacePoint:
    """Одна залежь на поверхности: тело, ресурс, координаты, сколько взяли."""

    system: str
    body: str
    resource: str
    lat: float
    lon: float
    body_id: int | None = None
    address: int | None = None
    radius_m: float = 0.0
    planet_class: str | None = None
    star_pos: list[float] | None = None
    tons: int = 1
    first_ts: float = 0.0
    last_ts: float = 0.0
    # устойчивый идентификатор: координаты точки уточняются при каждой тонне,
    # поэтому ключ не может считаться по текущим lat/lon
    uid: str = ""

    # ------------------------------------------------------------ величины
    def make_uid(self) -> str:
        body = int(self.body_id) if self.body_id is not None else -1
        address = int(self.address) if self.address is not None else (self.system or "").strip().lower()
        return f"{address}:{body}:{self.resource.casefold()}:{round(float(self.lat), 4)}:{round(float(self.lon), 4)}"

    def key(self) -> str:
        """Ключ строки: устойчивый id залежи (тело + ресурс + точка открытия)."""
        if not self.uid:
            self.uid = self.make_uid()
        return self.uid

    def minutes(self) -> float:
        if not self.first_ts or not self.last_ts or self.last_ts <= self.first_ts:
            return 0.0
        return (self.last_ts - self.first_ts) / 60.0

    def tons_per_min(self) -> float:
        """Тонн в минуту с этой залежи; 0 — копали слишком мало/быстро."""
        minutes = self.minutes()
        if self.tons < MIN_TONS_FOR_RATE or minutes < MIN_MINUTES_FOR_RATE:
            return 0.0
        return self.tons / minutes

    def unit_price(self, price_index=None) -> int:
        return _unit_price(self.resource, price_index)

    def cr_per_min(self, price_index=None) -> float:
        """Кредитов в минуту: цена ресурса × выработка. 0 — нет ставки."""
        per_min = self.tons_per_min()
        if per_min <= 0:
            return 0.0
        return per_min * float(_unit_price(self.resource, price_index))

    def signature(self) -> tuple:
        return (
            round(float(self.lat), 5),
            round(float(self.lon), 5),
            int(self.tons),
            round(float(self.last_ts or 0.0), 0),
        )

    def to_persist(self) -> dict:
        return asdict(self)

    @classmethod
    def from_persist(cls, data: dict) -> "SurfacePoint":
        lat = _float(data.get("lat"))
        lon = _float(data.get("lon"))
        if lat is None or lon is None:
            raise ValueError("нет координат")
        resource = mining.canonical_mineral(data.get("resource")) or ""
        if not resource:
            raise ValueError("нет ресурса")
        pos = data.get("star_pos")
        star_pos = None
        if isinstance(pos, (list, tuple)) and len(pos) == 3:
            try:
                star_pos = [float(pos[0]), float(pos[1]), float(pos[2])]
            except (TypeError, ValueError):
                star_pos = None
        return cls(
            system=str(data.get("system") or ""),
            body=str(data.get("body") or ""),
            resource=resource,
            lat=float(lat),
            lon=float(lon),
            body_id=_int_or_none(data.get("body_id")),
            address=_int_or_none(data.get("address")),
            radius_m=_float(data.get("radius_m")) or 0.0,
            planet_class=(str(data["planet_class"]) if data.get("planet_class") else None),
            star_pos=star_pos,
            tons=max(1, int(_float(data.get("tons")) or 1)),
            first_ts=_float(data.get("first_ts")) or 0.0,
            last_ts=_float(data.get("last_ts")) or 0.0,
            uid=str(data.get("uid") or ""),
        )


@dataclass
class NearPoint:
    """Залежь плюс расстояние/курс от текущей позиции игрока."""

    point: SurfacePoint
    distance_m: float | None = None
    bearing: float | None = None


def _float(value) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _int_or_none(value) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _unit_price(resource: str, price_index=None) -> int:
    """Цена тонны: живой индекс цен, иначе средняя из справочника."""
    name = mining.canonical_mineral(resource) or resource
    if price_index is not None:
        quote = price_index.best(name)
        if quote is not None and int(quote.price) > 0:
            return int(quote.price)
    return int(mining.hotspot_avg_price(name))


class DepositStore:
    """JSON-база залежей поверхности: %LOCALAPPDATA%/EliteDangerousHUD/deposits.json."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path else config.app_dir() / "deposits.json"
        self._items: dict[str, SurfacePoint] = {}
        self._dirty = False
        self.load()

    # ---------------------------------------------------------------- файл
    def load(self) -> None:
        self._items = {}
        self._dirty = False
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        rows = raw.get("deposits") if isinstance(raw, dict) else raw
        if not isinstance(rows, list):
            return
        for item in rows:
            if not isinstance(item, dict):
                continue
            try:
                point = SurfacePoint.from_persist(item)
            except (TypeError, ValueError, KeyError):
                continue
            if point.body or point.body_id is not None:
                self._items[point.key()] = point

    def save(self) -> bool:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "version": 1,
                "deposits": [point.to_persist() for point in self._items.values()],
            }
            self.path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            return False
        self._dirty = False
        return True

    def save_if_dirty(self) -> bool:
        if not self._dirty:
            return False
        return self.save()

    # --------------------------------------------------------------- данные
    def list(self) -> list[SurfacePoint]:
        return list(self._items.values())

    def __len__(self) -> int:
        return len(self._items)

    def upsert(self, point: SurfacePoint, *, save: bool = True) -> SurfacePoint:
        if not point.first_ts:
            point.first_ts = time.time()
        if not point.last_ts:
            point.last_ts = point.first_ts
        self._items[point.key()] = point
        self._dirty = True
        if save:
            self.save()
        return point

    def remove(self, key: str) -> bool:
        if key not in self._items:
            return False
        del self._items[key]
        self.save()
        return True

    # ------------------------------------------------------ из сессии игры
    def absorb(self, state) -> int:
        """Забрать из сессии (miningstats) новые тонны в постоянную базу.

        Возвращает число записанных/обновлённых точек; 0 — ничего нового.
        `miningstats.SurfaceDeposit.absorbed` не даёт записать одну и ту же
        тонну дважды, поэтому можно звать на каждом тике.
        """
        metrics = getattr(state, "mining", None)
        session = getattr(metrics, "deposits", None) or []
        if not session:
            return 0
        system = getattr(getattr(state, "system", None), "name", "") or ""
        pos = getattr(getattr(state, "system", None), "star_pos", None)
        address = _int_or_none(getattr(getattr(state, "system", None), "address", None))
        star_pos = [float(pos[0]), float(pos[1]), float(pos[2])] if _is_triple(pos) else None
        changed = 0
        for deposit in session:
            fresh = int(getattr(deposit, "tons", 0) or 0) - int(getattr(deposit, "absorbed", 0) or 0)
            if fresh <= 0:
                continue
            point = self._find_near(
                system=deposit.system or system,
                body=deposit.body,
                body_id=deposit.body_id,
                resource=deposit.resource,
                lat=deposit.lat,
                lon=deposit.lon,
                radius_m=deposit.radius_m,
            )
            if point is None:
                point = SurfacePoint(
                    system=deposit.system or system,
                    body=deposit.body,
                    resource=mining.canonical_mineral(deposit.resource) or deposit.resource,
                    lat=float(deposit.lat),
                    lon=float(deposit.lon),
                    body_id=_int_or_none(deposit.body_id),
                    address=address,
                    radius_m=float(deposit.radius_m or 0.0),
                    planet_class=self._planet_class(state, deposit.body, deposit.body_id),
                    star_pos=star_pos,
                    tons=0,
                    first_ts=float(deposit.first_ts or deposit.ts or time.time()),
                    last_ts=float(deposit.ts or time.time()),
                )
            # координаты точки не «размазываем»: залежь — это кластер в пределах
            # MERGE_M, а сдвиг центра сломал бы её идентичность при следующей тонне
            point.tons += fresh
            point.last_ts = max(float(point.last_ts or 0.0), float(deposit.ts or time.time()))
            if not point.first_ts:
                point.first_ts = float(deposit.first_ts or deposit.ts or time.time())
            if point.radius_m <= 0 and deposit.radius_m:
                point.radius_m = float(deposit.radius_m)
            if point.star_pos is None and star_pos is not None:
                point.star_pos = star_pos
            if point.address is None and address is not None:
                point.address = address
            self._items[point.key()] = point
            deposit.absorbed = int(deposit.tons)
            changed += 1
        if changed:
            self._dirty = True
        return changed

    def _find_near(
        self,
        *,
        system: str,
        body: str,
        body_id: int | None,
        resource: str,
        lat: float,
        lon: float,
        radius_m: float,
    ) -> SurfacePoint | None:
        """Уже известная залежь того же ресурса в пределах MERGE_M, если есть."""
        want = (mining.canonical_mineral(resource) or resource).casefold()
        body_id_int = _int_or_none(body_id)
        for point in self._items.values():
            if point.resource.casefold() != want:
                continue
            if body_id_int is not None and point.body_id is not None:
                if int(point.body_id) != body_id_int:
                    continue
            elif body and point.body and point.body.casefold() != body.casefold():
                continue
            elif system and point.system and point.system.casefold() != system.casefold():
                continue
            radius = radius_m or point.radius_m or 6_371_000.0
            if surface_distance_m(point.lat, point.lon, lat, lon, radius) <= MERGE_M:
                return point
        return None

    @staticmethod
    def _planet_class(state, body_name: str, body_id: int | None) -> str | None:
        bodies = getattr(getattr(state, "system", None), "bodies", None) or {}
        body_id_int = _int_or_none(body_id)
        for body in bodies.values():
            if body_id_int is not None and _int_or_none(getattr(body, "body_id", None)) == body_id_int:
                return getattr(body, "planet_class", None)
            if body_name and getattr(body, "name", "") == body_name:
                return getattr(body, "planet_class", None)
        return None

    # ---------------------------------------------------------------- поиск
    def for_body(self, body_id: int | None, body: str = "") -> list[SurfacePoint]:
        """Все известные залежи одного тела."""
        body_id_int = _int_or_none(body_id)
        found: list[SurfacePoint] = []
        for point in self._items.values():
            if body_id_int is not None and point.body_id is not None:
                if int(point.body_id) != body_id_int:
                    continue
            elif body and point.body and point.body.casefold() != body.casefold():
                continue
            found.append(point)
        return found

    def near(
        self,
        *,
        body_id: int | None = None,
        body: str = "",
        lat: float | None = None,
        lon: float | None = None,
        radius_m: float | None = None,
        resource: str | None = None,
        price_index=None,
        limit: int = 200,
    ) -> list[NearPoint]:
        """Залежи тела с расстоянием и курсом от позиции игрока; лучшие сверху.

        Сортировка: сначала по кредитам в минуту (когда данных хватает), затем
        по цене ресурса и набранным тоннам — то есть «где ставить бур выгоднее».
        """
        want = mining.canonical_mineral(resource) if resource else ""
        hits: list[NearPoint] = []
        for point in self.for_body(body_id, body):
            if want and point.resource.casefold() != want.casefold():
                continue
            distance = bearing = None
            if lat is not None and lon is not None:
                radius = radius_m or point.radius_m or 0.0
                distance = surface_distance_m(float(lat), float(lon), point.lat, point.lon, radius)
                if distance >= 20:
                    bearing = surface_bearing(float(lat), float(lon), point.lat, point.lon)
            hits.append(NearPoint(point=point, distance_m=distance, bearing=bearing))
        hits.sort(key=lambda hit: _rank(hit, price_index))
        return hits[: max(1, int(limit))]

    def best(self, **kwargs) -> NearPoint | None:
        """Самая выгодная точка тела (или None, если база по нему пуста)."""
        kwargs.setdefault("limit", 1)
        found = self.near(**kwargs)
        return found[0] if found else None

    def systems(self) -> int:
        return len({(point.system or "").casefold() for point in self._items.values() if point.system})


def _is_triple(pos) -> bool:
    if not isinstance(pos, (list, tuple)) or len(pos) != 3:
        return False
    try:
        float(pos[0]), float(pos[1]), float(pos[2])
    except (TypeError, ValueError):
        return False
    return True


def _rank(hit: NearPoint, price_index=None) -> tuple:
    """Ключ сортировки: больше денег в минуту, дороже ресурс, ближе к игроку."""
    point = hit.point
    rate = point.cr_per_min(price_index)
    price = point.unit_price(price_index)
    distance = hit.distance_m if hit.distance_m is not None else 9e9
    return (-rate, -price, -int(point.tons), distance, point.resource.lower())
