"""Ближайшие системы с биосигналами — по индексу Spansh (bodies/search).

Фильтр ``signals`` на стороне Spansh ненадёжен (как у вкладки «Добыча»):
берём тела в радиусе и оставляем те, у кого в ответе есть ``Biological``.

Поиск по ``reference_system`` часто даёт HTTP 400, если системы нет в каталоге
Spansh (типично для целины) — тогда идём по XYZ из журнала.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from . import boxels, miningsearch
from .mining import BIO_SITE_SIGNAL

DEFAULT_BIO_RADIUS_LY = 200.0
_PAGES = 2
_SIZE = 500
_TIMEOUT = 12.0
_DUMP = "https://spansh.co.uk/api/dump/"
_BIO_CACHE: dict[str, int] = {}


@dataclass(frozen=True)
class BioSystem:
    name: str
    address: int | None
    pos: tuple[float, float, float] | None
    distance_ly: float
    bio_signals: int
    bodies: int
    visited: bool

    @property
    def label(self) -> str:
        return self.name


def _bio_count(body: miningsearch.RemoteBody) -> int:
    return int(body.signals.get(BIO_SITE_SIGNAL) or 0)


def _origin_tuple(pos) -> tuple[float, float, float] | None:
    if not (isinstance(pos, (list, tuple)) and len(pos) == 3):
        return None
    try:
        return (float(pos[0]), float(pos[1]), float(pos[2]))
    except (TypeError, ValueError):
        return None


def _fetch_bodies(
    system_name: str | None,
    origin: tuple[float, float, float] | None,
    radius_ly: float,
) -> list[miningsearch.RemoteBody]:
    """Сначала XYZ (надёжно), имя — запасной вариант."""
    errors: list[str] = []
    if origin is not None:
        try:
            return _search_by_coords(origin, radius_ly)
        except Exception as exc:  # noqa: BLE001
            errors.append(str(exc))
    name = (system_name or "").strip()
    if name:
        try:
            return miningsearch.search_bodies(
                name,
                float(radius_ly),
                pages=_PAGES,
                size=_SIZE,
                timeout=_TIMEOUT,
            )
        except miningsearch.SpanshError as exc:
            errors.append(str(exc))
        except Exception as exc:  # noqa: BLE001
            errors.append(str(exc))
    if errors:
        # пустой список = «ничего не нашли»; UI покажет hunt_empty
        return []
    return []


def hunt_bio_systems(
    system_name: str | None,
    pos: tuple[float, float, float] | None,
    store,
    *,
    radius_ly: float = DEFAULT_BIO_RADIUS_LY,
    limit_systems: int = 40,
) -> list[BioSystem]:
    """Системы с Biological в шаре Spansh, ближние сверху."""
    name = (system_name or "").strip()
    origin = _origin_tuple(pos)
    if not name and origin is None:
        return []

    visited_addr = boxels.visited_addresses(store)
    visited_name = boxels.visited_names(store)
    if name:
        visited_name.add(name.lower())

    try:
        bodies = _fetch_bodies(name or None, origin, float(radius_ly))
    except Exception:
        return []

    by_system: dict[str, BioSystem] = {}
    for body in bodies:
        bio = _bio_count(body)
        if bio <= 0:
            continue
        key = body.system.strip()
        if not key:
            continue
        if name and key.lower() == name.lower():
            continue
        prev = by_system.get(key.lower())
        dist = float(body.distance_ly or 0.0)
        addr = body.address
        is_vis = (addr is not None and addr in visited_addr) or key.lower() in visited_name
        if prev is None:
            by_system[key.lower()] = BioSystem(
                name=key,
                address=addr,
                pos=None,
                distance_ly=dist,
                bio_signals=bio,
                bodies=1,
                visited=is_vis,
            )
        else:
            by_system[key.lower()] = BioSystem(
                name=prev.name,
                address=prev.address or addr,
                pos=None,
                distance_ly=min(prev.distance_ly, dist),
                bio_signals=prev.bio_signals + bio,
                bodies=prev.bodies + 1,
                visited=prev.visited or is_vis,
            )

    rows = list(by_system.values())
    rows.sort(key=lambda s: (s.visited, s.distance_ly, -s.bio_signals, s.name.lower()))
    return rows[:limit_systems]


def _search_by_coords(
    origin: tuple[float, float, float],
    radius_ly: float,
) -> list[miningsearch.RemoteBody]:
    found: list[miningsearch.RemoteBody] = []
    seen: set[str] = set()
    for page in range(_PAGES):
        payload = {
            "filters": {"distance": {"min": "0", "max": str(int(math.ceil(radius_ly)))}},
            "reference_coords": {"x": origin[0], "y": origin[1], "z": origin[2]},
            "size": _SIZE,
            "page": page,
            "sort": [{"distance": {"direction": "asc"}}],
        }
        batch = miningsearch.parse_bodies(miningsearch._post(payload, timeout=_TIMEOUT))
        fresh = 0
        for body in batch:
            key = f"{body.address}:{body.body_id}:{body.name}"
            if key in seen:
                continue
            seen.add(key)
            found.append(body)
            fresh += 1
        if fresh == 0:
            break
    return found


def next_bio(systems: list[BioSystem]) -> BioSystem | None:
    for system in systems:
        if not system.visited:
            return system
    return systems[0] if systems else None


def bio_count_from_dump_payload(data: dict | None) -> int:
    """Сумма Biological по ответу Spansh ``/api/dump/{id64}``."""
    if not isinstance(data, dict):
        return 0
    system = data.get("system") if isinstance(data.get("system"), dict) else data
    bodies = system.get("bodies") if isinstance(system, dict) else None
    if not isinstance(bodies, list):
        return 0
    total = 0
    for body in bodies:
        if not isinstance(body, dict):
            continue
        block = body.get("signals")
        if isinstance(block, dict):
            inner = block.get("signals")
            if isinstance(inner, dict):
                for key, value in inner.items():
                    if "Biological" in str(key):
                        try:
                            total += int(value or 0)
                        except (TypeError, ValueError):
                            pass
            for key, value in block.items():
                if key == "signals":
                    continue
                if "Biological" in str(key):
                    try:
                        total += int(value or 0)
                    except (TypeError, ValueError):
                        pass
        elif isinstance(block, list):
            for item in block:
                if not isinstance(item, dict):
                    continue
                label = str(item.get("name") or item.get("Type") or "")
                if "Biological" not in label:
                    continue
                try:
                    total += int(item.get("count") or item.get("Count") or 0)
                except (TypeError, ValueError):
                    pass
    return total


def system_bio_signals(address: int | None, name: str | None = None) -> int | None:
    """Biological в системе по Spansh dump. ``None`` — сеть/нет id; ``0`` — нет био."""
    from .remote import _http_json

    key = ""
    if address is not None:
        try:
            key = f"id:{int(address)}"
        except (TypeError, ValueError):
            key = ""
    if not key and name:
        key = f"name:{(name or '').strip().lower()}"
    if not key:
        return None
    if key in _BIO_CACHE:
        return _BIO_CACHE[key]
    if address is None:
        return None
    try:
        data = _http_json(f"{_DUMP}{int(address)}", timeout=_TIMEOUT)
    except Exception:
        return None
    if data is None:
        # системы нет в каталоге — кэшируем как 0, чтобы не долбить API
        _BIO_CACHE[key] = 0
        return 0
    count = bio_count_from_dump_payload(data)
    _BIO_CACHE[key] = count
    if name:
        _BIO_CACHE[f"name:{name.strip().lower()}"] = count
    return count
