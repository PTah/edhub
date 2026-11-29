"""Охота по бокселям: соседние кубы и нехоженые процедурные системы.

Порт идей EDEXO «Next boxel» на базе ``edhud.procgen`` и локального
``SystemStore`` (что уже летали). Полного индекса био галактики нет —
ранжируем по «целина»: меньше визитов в бокселе / ближе к текущей позиции.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from . import procgen


@dataclass(frozen=True)
class BoxelRef:
    mc: int
    xb: int
    yb: int
    zb: int

    @property
    def size_ly(self) -> float:
        return float(10 << self.mc)

    @property
    def center(self) -> tuple[float, float, float]:
        addr = procgen.Address(0, self.mc, self.xb, self.yb, self.zb, 0)
        origin = addr.boxel_origin
        half = self.size_ly / 2.0
        return (origin[0] + half, origin[1] + half, origin[2] + half)

    @property
    def label(self) -> str:
        # буквенный код бокселя как в имени системы
        try:
            name = procgen.procedural_name(procgen.pack_id64(self.mc, self.xb, self.yb, self.zb, 0))
            # "Sector AA-A a0-0" → сектор + box + mass
            parts = name.rsplit(" ", 2)
            if len(parts) == 3:
                return f"{parts[0]} {parts[1]} {parts[2][0]}"
            return name
        except (ValueError, OSError):
            codes = "abcdefgh"
            code = codes[self.mc] if 0 <= self.mc < len(codes) else "?"
            return f"{code}@{self.xb},{self.yb},{self.zb}"


@dataclass(frozen=True)
class BoxelSystem:
    address: int
    name: str
    pos: tuple[float, float, float]
    boxel: BoxelRef
    distance_ly: float
    visited: bool
    serial: int


def boxel_from_address(address: int | None) -> BoxelRef | None:
    try:
        value = int(address)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if value <= 0:
        return None
    try:
        addr = procgen.decode_id64(value)
    except ValueError:
        return None
    return BoxelRef(addr.mc, addr.xb, addr.yb, addr.zb)


def _serial_limit(mc: int) -> int:
    # разумный потолок перебора: у мелких бокселей систем мало
    return min(48, 1 << min(3 * mc + 5, 10))


def systems_in_boxel(
    boxel: BoxelRef,
    *,
    origin: tuple[float, float, float] | None = None,
    visited: set[int] | None = None,
    max_serial: int | None = None,
) -> list[BoxelSystem]:
    """Системы бокселя serial=0..N с XYZ (assume empty parent)."""
    limit = max_serial if max_serial is not None else _serial_limit(boxel.mc)
    seen = visited or set()
    out: list[BoxelSystem] = []
    for serial in range(limit):
        try:
            id64 = procgen.pack_id64(boxel.mc, boxel.xb, boxel.yb, boxel.zb, serial)
        except ValueError:
            break
        pos = procgen.position_from_id64(id64, assume_empty_parent=True)
        if pos is None:
            continue
        try:
            name = procgen.procedural_name(id64)
        except (ValueError, OSError):
            continue
        dist = math.dist(origin, pos) if origin is not None else 0.0
        out.append(
            BoxelSystem(
                address=id64,
                name=name,
                pos=(float(pos[0]), float(pos[1]), float(pos[2])),
                boxel=boxel,
                distance_ly=dist,
                visited=id64 in seen,
                serial=serial,
            )
        )
    return out


def neighboring_boxels(boxel: BoxelRef, *, ring: int = 1) -> list[BoxelRef]:
    """Соседние боксели того же mass-code (куб 3³ при ring=1), включая себя."""
    found: list[BoxelRef] = []
    for dx in range(-ring, ring + 1):
        for dy in range(-ring, ring + 1):
            for dz in range(-ring, ring + 1):
                xb, yb, zb = boxel.xb + dx, boxel.yb + dy, boxel.zb + dz
                if xb < 0 or yb < 0 or zb < 0:
                    continue
                try:
                    procgen.pack_id64(boxel.mc, xb, yb, zb, 0)
                except ValueError:
                    continue
                found.append(BoxelRef(boxel.mc, xb, yb, zb))
    return found


def visited_addresses(store) -> set[int]:
    """Адреса систем из локального кэша (уже летали / сканировали)."""
    root = getattr(store, "root", None)
    if root is None:
        return set()
    found: set[int] = set()
    try:
        for path in root.glob("*.json"):
            try:
                found.add(int(path.stem))
            except ValueError:
                continue
    except OSError:
        return set()
    return found


@dataclass(frozen=True)
class BoxelHunt:
    boxel: BoxelRef
    distance_ly: float
    systems: tuple[BoxelSystem, ...]
    unvisited: int
    visited: int

    @property
    def virgin_score(self) -> float:
        """Выше = интереснее для first footfall (много нехоженых, близко)."""
        total = self.unvisited + self.visited
        if total <= 0:
            return 0.0
        share = self.unvisited / total
        # штраф за дальность: 0 ly → 1.0, 500 ly → ~0.3
        near = 1.0 / (1.0 + self.distance_ly / 200.0)
        return share * near * (1.0 + 0.05 * self.unvisited)


def hunt_boxels(
    address: int | None,
    pos: tuple[float, float, float] | None,
    store,
    *,
    ring: int = 1,
    limit_systems: int = 40,
) -> tuple[list[BoxelHunt], list[BoxelSystem]]:
    """Соседние боксели + плоский список ближайших нехоженых систем."""
    boxel = boxel_from_address(address)
    if boxel is None:
        return [], []
    origin = pos or boxel.center
    visited = visited_addresses(store)
    # текущий address тоже «посещён»
    try:
        visited.add(int(address))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        pass

    hunts: list[BoxelHunt] = []
    unvisited_flat: list[BoxelSystem] = []
    for ref in neighboring_boxels(boxel, ring=ring):
        systems = systems_in_boxel(ref, origin=origin, visited=visited)
        if not systems:
            continue
        n_vis = sum(1 for s in systems if s.visited)
        n_new = len(systems) - n_vis
        dist = math.dist(origin, ref.center)
        hunt = BoxelHunt(
            boxel=ref,
            distance_ly=dist,
            systems=tuple(systems),
            unvisited=n_new,
            visited=n_vis,
        )
        hunts.append(hunt)
        unvisited_flat.extend(s for s in systems if not s.visited)

    hunts.sort(key=lambda h: h.virgin_score, reverse=True)
    unvisited_flat.sort(key=lambda s: s.distance_ly)
    return hunts, unvisited_flat[:limit_systems]


def next_unvisited(systems: list[BoxelSystem]) -> BoxelSystem | None:
    for system in systems:
        if not system.visited:
            return system
    return None
