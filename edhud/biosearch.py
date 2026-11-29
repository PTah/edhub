"""Ближайшие системы с биосигналами — по индексу Spansh (bodies/search).

Фильтр ``signals`` на стороне Spansh ненадёжен (как у вкладки «Добыча»):
берём тела в радиусе и оставляем те, у кого в ответе есть ``Biological``.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from . import boxels, miningsearch
from .mining import BIO_SITE_SIGNAL

DEFAULT_BIO_RADIUS_LY = 100.0
_PAGES = 2
_SIZE = 500
_TIMEOUT = 12.0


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
    if not name and pos is None:
        return []

    visited_addr = boxels.visited_addresses(store)
    visited_name = boxels.visited_names(store)
    if name:
        visited_name.add(name.lower())

    bodies: list[miningsearch.RemoteBody] = []
    try:
        if name:
            bodies = miningsearch.search_bodies(
                name,
                float(radius_ly),
                pages=_PAGES,
                size=_SIZE,
                timeout=_TIMEOUT,
            )
        elif pos is not None:
            bodies = _search_by_coords(pos, float(radius_ly))
    except miningsearch.SpanshError:
        return []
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
        if key.lower() == name.lower():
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
