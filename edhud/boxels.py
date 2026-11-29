"""Охота рядом: только системы, которые реально отдаёт Spansh.

Как SectorScanner 0.7.x: шар вокруг текущих XYZ через
``/api/systems/search/save`` + постраничный ``recall/{uuid}``.
Имена/id64 — из ответа Spansh; выдуманных serial’ов нет.

«Целина» = система есть в Spansh, но нет в локальном кэше EDHUD.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass

from . import procgen

DEFAULT_HUNT_RADIUS_LY = 50.0
PAGE_SIZE = 50
MAX_SYSTEMS = 500
_SPANSH_SAVE = "https://spansh.co.uk/api/systems/search/save"
_SPANSH_RECALL = "https://spansh.co.uk/api/systems/search/recall/"
_NAME_RE = re.compile(
    r"^(?P<sector>.+?)\s+(?P<letters>[A-Za-z]{2}-[A-Za-z])\s+"
    r"(?P<mass>[a-h])(?:(?P<n1>\d+)-)?(?P<n2>\d+)$",
    re.I,
)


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
    def prefix(self) -> str:
        try:
            name0 = procgen.procedural_name(procgen.pack_id64(self.mc, self.xb, self.yb, self.zb, 0))
        except (ValueError, OSError):
            return self.label
        parsed = parse_system_name(name0)
        if parsed is None:
            return self.label
        sector, letters, mass, n1, _n2 = parsed
        if n1:
            return f"{sector} {letters} {mass}{n1}-"
        return f"{sector} {letters} {mass}"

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
    known_to_spansh: bool = True


def parse_system_name(name: str) -> tuple[str, str, str, int, int] | None:
    match = _NAME_RE.fullmatch(" ".join((name or "").split()))
    if not match:
        return None
    return (
        match.group("sector"),
        match.group("letters").upper(),
        match.group("mass").lower(),
        int(match.group("n1") or 0),
        int(match.group("n2")),
    )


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


def neighboring_boxels(boxel: BoxelRef, *, ring: int = 1) -> list[BoxelRef]:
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
    find = getattr(store, "find_address", None)
    if callable(find):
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


def _row_pos(row: dict) -> tuple[float, float, float] | None:
    coords = row.get("coords") or row.get("coordinates")
    if isinstance(coords, dict):
        try:
            return (float(coords["x"]), float(coords["y"]), float(coords["z"]))
        except (KeyError, TypeError, ValueError):
            pass
    try:
        return (float(row["x"]), float(row["y"]), float(row["z"]))
    except (KeyError, TypeError, ValueError):
        return None


def _spansh_sphere(
    origin: tuple[float, float, float],
    radius_ly: float,
    *,
    timeout: float = 12.0,
) -> list[dict]:
    """Системы Spansh в шаре — как SectorScanner ``spansh_sphere`` (save+recall)."""
    from .remote import _http_json

    payload = {
        "filters": {"distance": {"min": "0", "max": str(int(math.ceil(radius_ly)))}},
        "sort": [{"distance": {"direction": "asc"}}],
        "size": PAGE_SIZE,
        "page": 0,
        "reference_coords": {"x": origin[0], "y": origin[1], "z": origin[2]},
    }
    saved = _http_json(_SPANSH_SAVE, timeout=timeout, payload=payload)
    if not isinstance(saved, dict):
        return []
    token = saved.get("search_reference")
    if not isinstance(token, str) or not re.fullmatch(r"[0-9a-fA-F-]{36}", token):
        return []

    out: list[dict] = []
    seen: set[str] = set()
    total: int | None = None
    page = 0
    while page * PAGE_SIZE < MAX_SYSTEMS:
        url = f"{_SPANSH_RECALL}{token}?page={page}&size={PAGE_SIZE}"
        data = _http_json(url, timeout=timeout)
        if not isinstance(data, dict):
            break
        if data.get("search_reference") not in (None, token):
            break
        rows = data.get("results")
        if not isinstance(rows, list):
            break
        count = data.get("count")
        try:
            count_i = int(count) if count is not None else None
        except (TypeError, ValueError):
            count_i = None
        if total is None:
            total = count_i
        elif count_i is not None and count_i != total:
            break
        if not rows:
            break
        for row in rows:
            if not isinstance(row, dict):
                continue
            key = str(row.get("id64") or row.get("id") or row.get("name") or "")
            if not key or key in seen:
                continue
            seen.add(key)
            out.append(row)
            if len(out) >= MAX_SYSTEMS:
                return out
        if total is not None and len(out) >= total:
            break
        if len(rows) < PAGE_SIZE:
            break
        page += 1
    return out


def _system_from_row(
    row: dict,
    *,
    origin: tuple[float, float, float],
    visited_addr: set[int],
    visited_name: set[str],
) -> BoxelSystem | None:
    name = str(row.get("name") or row.get("systemName") or "").strip()
    if not name:
        return None
    address: int | None = None
    serial: int | None = None
    boxel: BoxelRef | None = None
    raw_id = row.get("id64") or row.get("id")
    if raw_id is not None:
        try:
            address = int(raw_id)
            addr = procgen.decode_id64(address)
            serial = addr.n2
            boxel = BoxelRef(addr.mc, addr.xb, addr.yb, addr.zb)
        except (TypeError, ValueError):
            address = None
    pos = _row_pos(row)
    if pos is None and address is not None:
        pos = procgen.position_from_id64(address, assume_empty_parent=True)
    if pos is None:
        return None
    if boxel is None:
        parsed = parse_system_name(name)
        if parsed is not None and address is None:
            # без id64 боксель не надёжен — оставляем None
            pass
    dist = math.dist(origin, pos)
    is_vis = (address is not None and address in visited_addr) or name.lower() in visited_name
    return BoxelSystem(
        address=address,
        name=name,
        pos=(float(pos[0]), float(pos[1]), float(pos[2])),
        boxel=boxel,
        distance_ly=dist,
        visited=is_vis,
        serial=serial,
        known_to_spansh=True,
    )


def hunt_boxels(
    address: int | None,
    pos: tuple[float, float, float] | None,
    store,
    *,
    system_name: str | None = None,
    radius_ly: float = DEFAULT_HUNT_RADIUS_LY,
    limit_systems: int = 40,
    ring: int = 1,
) -> tuple[list[BoxelHunt], list[BoxelSystem]]:
    """Соседние системы из Spansh-шара (как SectorScanner), минус локальный кэш."""
    del ring  # совместимость сигнатуры; группировка по бокселю из ответа
    if pos is None:
        boxel = boxel_from_address(address)
        if boxel is None:
            return [], []
        origin = boxel.center
    else:
        origin = pos

    visited_addr = visited_addresses(store)
    visited_name = visited_names(store)
    try:
        if address is not None:
            visited_addr.add(int(address))
    except (TypeError, ValueError):
        pass
    if system_name:
        visited_name.add(system_name.strip().lower())

    try:
        rows = _spansh_sphere(origin, float(radius_ly))
    except Exception:
        return [], []

    systems: list[BoxelSystem] = []
    for row in rows:
        system = _system_from_row(
            row,
            origin=origin,
            visited_addr=visited_addr,
            visited_name=visited_name,
        )
        if system is not None:
            systems.append(system)

    by_boxel: dict[tuple[int, int, int, int] | None, list[BoxelSystem]] = {}
    for system in systems:
        key = None
        if system.boxel is not None:
            key = (system.boxel.mc, system.boxel.xb, system.boxel.yb, system.boxel.zb)
        by_boxel.setdefault(key, []).append(system)

    hunts: list[BoxelHunt] = []
    for key, group in by_boxel.items():
        if key is None:
            continue
        ref = BoxelRef(*key)
        n_vis = sum(1 for s in group if s.visited)
        n_new = len(group) - n_vis
        hunts.append(
            BoxelHunt(
                boxel=ref,
                distance_ly=math.dist(origin, ref.center),
                systems=tuple(sorted(group, key=lambda s: s.distance_ly)),
                unvisited=n_new,
                visited=n_vis,
            )
        )
    hunts.sort(key=lambda h: h.virgin_score, reverse=True)

    unvisited = [s for s in systems if not s.visited]
    unvisited.sort(key=lambda s: s.distance_ly)
    return hunts, unvisited[:limit_systems]


def next_unvisited(systems: list[BoxelSystem]) -> BoxelSystem | None:
    for system in systems:
        if not system.visited:
            return system
    return None


# совместимость тестов: низкоуровневый перебор (не для UI)
def systems_in_boxel(
    boxel: BoxelRef,
    *,
    origin: tuple[float, float, float] | None = None,
    visited: set[int] | None = None,
    max_serial: int | None = None,
) -> list[BoxelSystem]:
    limit = max_serial if max_serial is not None else 3
    out: list[BoxelSystem] = []
    for serial in range(limit):
        try:
            id64 = procgen.pack_id64(boxel.mc, boxel.xb, boxel.yb, boxel.zb, serial)
        except ValueError:
            break
        pos = procgen.position_from_id64(id64, assume_empty_parent=True) or boxel.center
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
                visited=id64 in (visited or set()),
                serial=serial,
                known_to_spansh=False,
            )
        )
    return out
