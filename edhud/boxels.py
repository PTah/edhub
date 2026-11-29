"""Охота по бокселям: только системы, которые реально существуют в Stellar Forge.

Правило (как у SrvSurvey / EDAstro): serial’ы в бокселе идут 0…N непрерывно.
Если известен хотя бы один serial (мы в системе, локальный кэш, Spansh), то
``max(known)`` задаёт верхнюю границу — все ``0…max`` существуют в игре.
Имена/XYZ — через procgen; «целина» = нет в локальном кэше.

Нельзя перечислять serial’ы выше известного max — таких систем может не быть.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass

from . import procgen

DEFAULT_HUNT_RADIUS_LY = 80.0
_SPANSH_SYSTEMS = "https://spansh.co.uk/api/systems/search"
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
        """Префикс имени без serial: ``Sector AA-A b`` или ``Sector AA-A b12-``."""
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
    known_to_spansh: bool = False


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


def _known_serials_from_store(store, boxel: BoxelRef) -> set[int]:
    """Serial’ы этого бокселя из локального кэша (файлы id64)."""
    found: set[int] = set()
    root = getattr(store, "root", None)
    if root is None:
        return found
    try:
        paths = list(root.glob("*.json"))
    except OSError:
        return found
    for path in paths:
        try:
            address = int(path.stem)
            addr = procgen.decode_id64(address)
        except (ValueError, OSError):
            continue
        if addr.mc == boxel.mc and addr.xb == boxel.xb and addr.yb == boxel.yb and addr.zb == boxel.zb:
            found.add(addr.n2)
    return found


def _spansh_boxel_systems(prefix: str, *, timeout: float = 12.0) -> list[dict]:
    """Системы Spansh с именем ``prefix*`` (как SrvSurvey getBoxelSystems)."""
    from .remote import _http_json

    query = prefix if prefix.endswith("*") else f"{prefix}*"
    out: list[dict] = []
    page = 0
    size = 200
    # боксель редко >200 систем; 2 страницы + короткий timeout — UI не висит
    while page < 2:
        payload = {
            "filters": {"name": {"value": query}},
            "sort": [{"name": {"direction": "asc"}}],
            "size": size,
            "page": page,
        }
        data = _http_json(_SPANSH_SYSTEMS, timeout=timeout, payload=payload)
        if not isinstance(data, dict):
            break
        rows = data.get("results")
        if not isinstance(rows, list) or not rows:
            break
        out.extend(row for row in rows if isinstance(row, dict))
        count = int(data.get("count") or 0)
        if len(out) >= count or len(rows) < size:
            break
        page += 1
    return out


def _serials_from_spansh_rows(rows: list[dict], boxel: BoxelRef) -> set[int]:
    """Serial’ы, принадлежащие этому бокселю (по id64 или разбору имени)."""
    found: set[int] = set()
    prefix = boxel.prefix.rstrip("-").lower()
    for row in rows:
        serial = None
        raw_id = row.get("id64") or row.get("id")
        if raw_id is not None:
            try:
                addr = procgen.decode_id64(int(raw_id))
                if (
                    addr.mc == boxel.mc
                    and addr.xb == boxel.xb
                    and addr.yb == boxel.yb
                    and addr.zb == boxel.zb
                ):
                    serial = addr.n2
            except (TypeError, ValueError):
                serial = None
        if serial is None:
            name = str(row.get("name") or "").strip()
            parsed = parse_system_name(name)
            if parsed is None:
                continue
            sector, letters, mass, n1, n2 = parsed
            name_prefix = f"{sector} {letters} {mass}" + (f"{n1}-" if n1 else "")
            if name_prefix.rstrip("-").lower() != prefix and not name.lower().startswith(prefix):
                # мягкая проверка: начинается с префикса бокселя
                if not name.lower().startswith(boxel.prefix.lower()):
                    continue
            serial = n2
        if serial is not None:
            found.add(int(serial))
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
        total = self.unvisited + self.visited
        if total <= 0:
            return 0.0
        share = self.unvisited / total
        near = 1.0 / (1.0 + self.distance_ly / 200.0)
        return share * near * (1.0 + 0.05 * self.unvisited)


def _systems_for_boxel(
    boxel: BoxelRef,
    known_serials: set[int],
    spansh_serials: set[int],
    *,
    origin: tuple[float, float, float] | None,
    visited_addr: set[int],
    visited_name: set[str],
) -> list[BoxelSystem]:
    """Все serial 0…max(known) — они существуют; coords/имя из procgen."""
    if not known_serials:
        return []
    max_n = max(known_serials)
    out: list[BoxelSystem] = []
    for serial in range(max_n + 1):
        try:
            id64 = procgen.pack_id64(boxel.mc, boxel.xb, boxel.yb, boxel.zb, serial)
        except ValueError:
            break
        pos = procgen.position_from_id64(id64, assume_empty_parent=True)
        if pos is None:
            # без XYZ всё равно имя валидно для карты
            pos = boxel.center
        try:
            name = procgen.procedural_name(id64)
        except (ValueError, OSError):
            continue
        dist = math.dist(origin, pos) if origin is not None else 0.0
        is_vis = id64 in visited_addr or name.lower() in visited_name
        out.append(
            BoxelSystem(
                address=id64,
                name=name,
                pos=(float(pos[0]), float(pos[1]), float(pos[2])),
                boxel=boxel,
                distance_ly=dist,
                visited=is_vis,
                serial=serial,
                known_to_spansh=serial in spansh_serials,
            )
        )
    return out


def _spansh_near(
    origin: tuple[float, float, float],
    radius_ly: float,
    *,
    timeout: float = 12.0,
) -> list[dict]:
    """Системы Spansh в шаре (для соседних бокселей)."""
    from .remote import _http_json

    out: list[dict] = []
    page = 0
    size = 200
    while page < 2:
        payload = {
            "filters": {"distance": {"min": "0", "max": str(int(math.ceil(radius_ly)))}},
            "sort": [{"distance": {"direction": "asc"}}],
            "size": size,
            "page": page,
            "reference_coords": {"x": origin[0], "y": origin[1], "z": origin[2]},
        }
        data = _http_json(_SPANSH_SYSTEMS, timeout=timeout, payload=payload)
        if not isinstance(data, dict):
            break
        rows = data.get("results")
        if not isinstance(rows, list) or not rows:
            break
        out.extend(row for row in rows if isinstance(row, dict))
        count = int(data.get("count") or 0)
        if len(out) >= count or len(rows) < size:
            break
        page += 1
    return out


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
    """Боксели: 0…max(известных serial) — точное правило Forge + Spansh/кэш."""
    boxel = boxel_from_address(address)
    if boxel is None:
        return [], []
    origin = pos or boxel.center
    visited_addr = visited_addresses(store)
    visited_name = visited_names(store)
    try:
        if address is not None:
            visited_addr.add(int(address))
    except (TypeError, ValueError):
        pass
    if system_name:
        visited_name.add(system_name.strip().lower())

    # serial’ы по бокселям: локальный кэш + текущая система
    known_map: dict[tuple[int, int, int, int], set[int]] = {}
    spansh_map: dict[tuple[int, int, int, int], set[int]] = {}

    def _key(ref: BoxelRef) -> tuple[int, int, int, int]:
        return (ref.mc, ref.xb, ref.yb, ref.zb)

    for ref in neighboring_boxels(boxel, ring=ring):
        known_map[_key(ref)] = _known_serials_from_store(store, ref)

    if address is not None:
        try:
            cur = procgen.decode_id64(int(address))
            known_map.setdefault((cur.mc, cur.xb, cur.yb, cur.zb), set()).add(cur.n2)
        except (TypeError, ValueError):
            pass

    # 1) полный список текущего бокселя с Spansh prefix*
    try:
        rows = _spansh_boxel_systems(boxel.prefix)
        serials = _serials_from_spansh_rows(rows, boxel)
        spansh_map[_key(boxel)] = set(serials)
        known_map.setdefault(_key(boxel), set()).update(serials)
    except Exception:
        pass

    # 2) соседние боксели — один шар Spansh, группируем по id64
    try:
        near_rows = _spansh_near(origin, float(radius_ly))
        for row in near_rows:
            raw_id = row.get("id64") or row.get("id")
            if raw_id is None:
                continue
            try:
                addr = procgen.decode_id64(int(raw_id))
            except (TypeError, ValueError):
                continue
            key = (addr.mc, addr.xb, addr.yb, addr.zb)
            spansh_map.setdefault(key, set()).add(addr.n2)
            known_map.setdefault(key, set()).add(addr.n2)
    except Exception:
        pass

    hunts: list[BoxelHunt] = []
    unvisited_flat: list[BoxelSystem] = []
    for key, known in known_map.items():
        if not known:
            continue
        ref = BoxelRef(*key)
        center_dist = math.dist(origin, ref.center)
        if center_dist > float(radius_ly) + ref.size_ly and ref != boxel:
            continue
        spansh_serials = spansh_map.get(key, set())
        systems = _systems_for_boxel(
            ref,
            known,
            spansh_serials,
            origin=origin,
            visited_addr=visited_addr,
            visited_name=visited_name,
        )
        if not systems:
            continue
        n_vis = sum(1 for s in systems if s.visited)
        n_new = len(systems) - n_vis
        hunts.append(
            BoxelHunt(
                boxel=ref,
                distance_ly=center_dist,
                systems=tuple(systems),
                unvisited=n_new,
                visited=n_vis,
            )
        )
        unvisited_flat.extend(s for s in systems if not s.visited)

    hunts.sort(key=lambda h: h.virgin_score, reverse=True)
    # дыры в каталоге Spansh раньше — их нет у других командиров, но они есть в игре
    unvisited_flat.sort(key=lambda s: (s.known_to_spansh, s.distance_ly))
    return hunts, unvisited_flat[:limit_systems]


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
    return _systems_for_boxel(
        boxel,
        set(range(limit)),
        set(),
        origin=origin,
        visited_addr=visited or set(),
        visited_name=set(),
    )
