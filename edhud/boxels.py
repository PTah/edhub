"""Охота по бокселям: соседние кубы и нехоженые системы.

Важно: Stellar Forge создаёт в бокселе только часть serial’ов. Нельзя
перечислять 0…N и подставлять имена в карту — многих систем не существует.
Список для Worth строится из **реальных** систем EDSM (шар вокруг текущей),
минус локальный ``SystemStore``. Procgen даёт только ярлык бокселя и XYZ.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from . import procgen

# радиус шара EDSM для «Next» (ly); EDSM sphere API max 100
DEFAULT_HUNT_RADIUS_LY = 50.0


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
        try:
            name = procgen.procedural_name(procgen.pack_id64(self.mc, self.xb, self.yb, self.zb, 0))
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
    address: int | None
    name: str
    pos: tuple[float, float, float]
    boxel: BoxelRef | None
    distance_ly: float
    visited: bool
    serial: int | None = None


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


def visited_names(store) -> set[str]:
    root = getattr(store, "root", None)
    if root is None:
        return set()
    # индекс имён SystemStore, если уже построен
    names = getattr(store, "_names", None)
    if isinstance(names, dict) and names:
        return set(names.keys())
    find = getattr(store, "find_address", None)
    if callable(find):
        # форсируем построение индекса
        try:
            find("")
        except Exception:
            pass
        names = getattr(store, "_names", None)
        if isinstance(names, dict):
            return set(names.keys())
    return set()


@dataclass(frozen=True)
class BoxelHunt:
    boxel: BoxelRef
    distance_ly: float
    systems: tuple[BoxelSystem, ...]
    unvisited: int
    visited: int

    @property
    def virgin_score(self) -> float:
        total = self.unvisited + self.visited
        if total <= 0:
            return 0.0
        share = self.unvisited / total
        near = 1.0 / (1.0 + self.distance_ly / 200.0)
        return share * near * (1.0 + 0.05 * self.unvisited)


def hunt_boxels(
    address: int | None,
    pos: tuple[float, float, float] | None,
    store,
    *,
    system_name: str | None = None,
    radius_ly: float = DEFAULT_HUNT_RADIUS_LY,
    limit_systems: int = 40,
    ring: int = 1,  # noqa: ARG001 — совместимость со старым API
) -> tuple[list[BoxelHunt], list[BoxelSystem]]:
    """Реальные системы из EDSM-шара, не из выдуманных serial’ов бокселя."""
    name = (system_name or "").strip()
    if not name and not pos:
        return [], []
    visited_addr = visited_addresses(store)
    visited_name = visited_names(store)
    try:
        if address is not None:
            visited_addr.add(int(address))
    except (TypeError, ValueError):
        pass
    if name:
        visited_name.add(name.lower())

    try:
        from .sphere import fetch_sphere

        hops = fetch_sphere(name or "Sol", float(radius_ly), center=pos, timeout=25.0)
    except Exception:
        return [], []

    by_boxel: dict[tuple[int, int, int, int], list[BoxelSystem]] = {}
    unvisited_flat: list[BoxelSystem] = []
    origin = pos
    if origin is None and hops:
        origin = hops[0].pos

    for hop in hops:
        if getattr(hop, "returning", False):
            continue
        hop_name = (hop.name or "").strip()
        if not hop_name:
            continue
        addr = hop.address
        is_vis = False
        if addr is not None and int(addr) in visited_addr:
            is_vis = True
        elif hop_name.lower() in visited_name:
            is_vis = True
        ref = boxel_from_address(addr)
        dist = float(hop.from_center)
        if origin is not None and hop.pos:
            dist = math.dist(origin, hop.pos)
        serial = None
        if addr is not None:
            try:
                serial = procgen.decode_id64(int(addr)).n2
            except ValueError:
                serial = None
        item = BoxelSystem(
            address=int(addr) if addr is not None else None,
            name=hop_name,
            pos=hop.pos,
            boxel=ref,
            distance_ly=dist,
            visited=is_vis,
            serial=serial,
        )
        if ref is not None:
            key = (ref.mc, ref.xb, ref.yb, ref.zb)
            by_boxel.setdefault(key, []).append(item)
        if not is_vis:
            unvisited_flat.append(item)

    hunts: list[BoxelHunt] = []
    for (_mc, _xb, _yb, _zb), systems in by_boxel.items():
        ref = systems[0].boxel
        assert ref is not None
        n_vis = sum(1 for s in systems if s.visited)
        n_new = len(systems) - n_vis
        center_dist = math.dist(origin, ref.center) if origin is not None else 0.0
        hunts.append(
            BoxelHunt(
                boxel=ref,
                distance_ly=center_dist,
                systems=tuple(systems),
                unvisited=n_new,
                visited=n_vis,
            )
        )

    hunts.sort(key=lambda h: h.virgin_score, reverse=True)
    unvisited_flat.sort(key=lambda s: s.distance_ly)
    return hunts, unvisited_flat[:limit_systems]


def next_unvisited(systems: list[BoxelSystem]) -> BoxelSystem | None:
    for system in systems:
        if not system.visited:
            return system
    return None


# --- низкоуровневое (тесты / отладка): адреса в бокселе ≠ существование в игре ---

def systems_in_boxel(
    boxel: BoxelRef,
    *,
    origin: tuple[float, float, float] | None = None,
    visited: set[int] | None = None,
    max_serial: int | None = None,
) -> list[BoxelSystem]:
    """Кандидаты serial=0…N. Не использовать для подсказок карты без проверки EDSM."""
    limit = max_serial if max_serial is not None else min(8, 1 << min(3 * boxel.mc + 3, 6))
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
