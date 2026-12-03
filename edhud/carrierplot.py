"""Локальный маршрут флотоносца: procgen / боксели, без Spansh.

Прыжок носителя ≤ 500 ly. Промежуточные точки — реальные процедурные
системы (ED-Procgen_ID64-XYZ): имя можно вставить в карту галактики.
Тритий — ``carrier.jump_tritium_cost``.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable

from . import galaxy, procgen
from .carrier import jump_tritium_cost

MAX_FUEL_TANK = 1000.0
MAX_JUMP_LY = 500.0
SAFE_JUMP_LY = 495.0
_GALAXY_ORIGIN = (49985.0, 40985.0, 24105.0)

# рукописные/permit-системы: имя → (x,y,z[, id64])
KNOWN_POS: dict[str, tuple[float, float, float, int | None]] = {
    "sol": (0.0, 0.0, 0.0, 10477373803),
    "shinrarta dezhra": (55.71875, 17.59375, 27.15625, None),
    "colonia": (-9530.5, -910.28125, 19808.125, None),
}


@dataclass
class _Node:
    name: str
    pos: tuple[float, float, float]
    address: int | None = None


def _normalize(name: str) -> str:
    return " ".join((name or "").split())


def boxel_indices(pos: tuple[float, float, float], mc: int) -> tuple[int, int, int]:
    size = float(10 << mc)
    return tuple(int(math.floor((pos[i] + _GALAXY_ORIGIN[i]) / size)) for i in range(3))  # type: ignore[return-value]


def resolve_system(
    name: str,
    *,
    hint_pos: tuple[float, float, float] | None = None,
    hint_id64: int | None = None,
) -> _Node:
    """Имя → узел с координатами (procgen / подсказка / известные системы)."""
    text = _normalize(name)
    if not text:
        raise RuntimeError("пустое имя системы")
    key = text.casefold()

    if hint_id64:
        pos = galaxy.id64_position(hint_id64) or hint_pos
        if pos is not None:
            try:
                text = procgen.procedural_name(int(hint_id64))
            except (ValueError, OSError):
                pass
            return _Node(text, (float(pos[0]), float(pos[1]), float(pos[2])), int(hint_id64))

    if key in KNOWN_POS:
        x, y, z, addr = KNOWN_POS[key]
        return _Node(text, (x, y, z), addr)

    try:
        id64 = procgen.name_to_id64(text)
    except ValueError as exc:
        if hint_pos is not None:
            return _Node(text, (float(hint_pos[0]), float(hint_pos[1]), float(hint_pos[2])), None)
        raise RuntimeError(
            f"нет координат для «{text}» — укажите процедурное имя или систему с известной позицией"
        ) from exc
    pos = galaxy.id64_position(id64)
    if pos is None:
        raise RuntimeError(f"не удалось получить XYZ для «{text}»")
    return _Node(text, (float(pos[0]), float(pos[1]), float(pos[2])), int(id64))


def _candidate_systems(
    target: tuple[float, float, float],
    *,
    mass_codes: tuple[int, ...] = (2, 3, 1, 4),
    ring: int = 1,
    max_serial: int = 12,
) -> list[_Node]:
    """Процедурные системы вокруг точки (несколько mass-code и соседних бокселей)."""
    found: list[_Node] = []
    seen: set[int] = set()
    for mc in mass_codes:
        xb0, yb0, zb0 = boxel_indices(target, mc)
        for dx in range(-ring, ring + 1):
            for dy in range(-ring, ring + 1):
                for dz in range(-ring, ring + 1):
                    xb, yb, zb = xb0 + dx, yb0 + dy, zb0 + dz
                    if xb < 0 or yb < 0 or zb < 0:
                        continue
                    for serial in range(max_serial):
                        try:
                            id64 = procgen.pack_id64(mc, xb, yb, zb, serial)
                        except ValueError:
                            break
                        if id64 in seen:
                            continue
                        seen.add(id64)
                        pos = galaxy.id64_position(id64)
                        if pos is None:
                            continue
                        try:
                            name = procgen.procedural_name(id64)
                        except (ValueError, OSError):
                            continue
                        found.append(
                            _Node(name, (float(pos[0]), float(pos[1]), float(pos[2])), id64)
                        )
    return found


def _find_hop(prev: _Node, end: _Node, used: set[str]) -> _Node:
    """Следующая точка: ≤500 ly от prev, ближе к финишу."""
    remaining = math.dist(prev.pos, end.pos)
    if remaining <= MAX_JUMP_LY + 1e-6:
        return end

    step = min(SAFE_JUMP_LY, remaining)
    ux = (end.pos[0] - prev.pos[0]) / remaining
    uy = (end.pos[1] - prev.pos[1]) / remaining
    uz = (end.pos[2] - prev.pos[2]) / remaining
    ideal = (prev.pos[0] + ux * step, prev.pos[1] + uy * step, prev.pos[2] + uz * step)

    best: _Node | None = None
    best_key: tuple[float, float, float] | None = None
    for cand in _candidate_systems(ideal):
        key = cand.name.casefold()
        if key in used or key == prev.name.casefold():
            continue
        hop = math.dist(prev.pos, cand.pos)
        if hop < 5.0 or hop > MAX_JUMP_LY:
            continue
        left = math.dist(cand.pos, end.pos)
        if left >= remaining - 0.5:
            continue
        # меньше остаток до цели, ближе к идеальной точке, длиннее прыжок (меньше точек)
        score = (left, math.dist(cand.pos, ideal), -hop)
        if best is None or best_key is None or score < best_key:
            best = cand
            best_key = score
    if best is None:
        raise RuntimeError(
            f"не нашли промежуточную систему от «{prev.name}» к «{end.name}» "
            f"(осталось {remaining:.0f} ly)"
        )
    return best


def _build_path(start: _Node, end: _Node) -> list[_Node]:
    if start.name.casefold() == end.name.casefold():
        return [start]
    path = [start]
    used = {start.name.casefold()}
    guard = 0
    while math.dist(path[-1].pos, end.pos) > MAX_JUMP_LY + 1e-6:
        nxt = _find_hop(path[-1], end, used)
        if nxt.name.casefold() == end.name.casefold():
            break
        path.append(nxt)
        used.add(nxt.name.casefold())
        guard += 1
        if guard > 400:
            raise RuntimeError("маршрут слишком длинный или зациклился")
    path.append(end)
    return path


def _destinations_list(destinations: str | list[str]) -> list[str]:
    if isinstance(destinations, str):
        parts = [part.strip() for part in destinations.replace(";", ",").replace("\n", ",").split(",")]
    else:
        parts = [str(part).strip() for part in destinations]
    return [part for part in parts if part]


def _apply_fuel(
    nodes: list[_Node],
    *,
    cargo_used: float,
    fuel_loaded: float,
    tritium_stored: float,
    calculate_starting_fuel: bool,
) -> list:
    from .carrierroute import CarrierJump

    tank = float(fuel_loaded)
    cargo = max(0.0, float(tritium_stored))
    used = max(0.0, float(cargo_used))
    if calculate_starting_fuel:
        # сначала считаем «сухой» расход, потом подставляем стартовый бак
        dry_costs: list[float] = []
        sim_tank = 0.0
        for index, node in enumerate(nodes):
            if index == 0:
                dry_costs.append(0.0)
                continue
            leg = math.dist(nodes[index - 1].pos, node.pos)
            cost = float(jump_tritium_cost(leg, used, sim_tank))
            dry_costs.append(cost)
            sim_tank = max(0.0, sim_tank - cost)
        total = sum(dry_costs)
        tank = min(MAX_FUEL_TANK, max(float(fuel_loaded), total))

    jumps: list[CarrierJump] = []
    dist_left = [0.0] * len(nodes)
    for index in range(len(nodes) - 2, -1, -1):
        dist_left[index] = dist_left[index + 1] + math.dist(nodes[index].pos, nodes[index + 1].pos)

    for index, node in enumerate(nodes):
        if index == 0:
            jumps.append(
                CarrierJump(
                    name=node.name,
                    distance=0.0,
                    distance_to_destination=dist_left[0],
                    fuel_used=0.0,
                    fuel_in_tank=tank,
                    address=node.address,
                    star_pos=node.pos,
                    is_destination=False,
                )
            )
            continue
        leg = math.dist(nodes[index - 1].pos, node.pos)
        cost = float(jump_tritium_cost(leg, used, tank))
        must = False
        restock = 0.0
        available = tank + cargo
        if available + 1e-6 < cost:
            must = True
            restock = cost - available
            cargo = 0.0
            tank = cost
        elif tank + 1e-6 < cost:
            need = cost - tank
            cargo = max(0.0, cargo - need)
            tank = cost
        tank = max(0.0, tank - cost)
        jumps.append(
            CarrierJump(
                name=node.name,
                distance=leg,
                distance_to_destination=dist_left[index],
                fuel_used=cost,
                fuel_in_tank=tank,
                must_restock=must,
                restock_amount=restock,
                address=node.address,
                star_pos=node.pos,
                is_destination=index == len(nodes) - 1,
            )
        )
    if jumps:
        jumps[0].is_destination = len(jumps) == 1
        jumps[-1].is_destination = True
    return jumps


def plot_carrier_route_local(
    source: str,
    destinations: str | list[str],
    *,
    capacity_used: float = 0.0,
    fuel_loaded: float = 1000.0,
    tritium_stored: float = 0.0,
    calculate_starting_fuel: bool = True,
    source_pos: tuple[float, float, float] | None = None,
    source_id64: int | None = None,
    dest_pos: tuple[float, float, float] | None = None,
    dest_id64: int | None = None,
    progress: Callable[[str], None] | None = None,
):
    """Локальный FC-маршрут. ``destinations`` — одна цель или список через запятую."""
    from .carrierroute import CarrierRouteResult

    start_name = _normalize(source)
    dests = _destinations_list(destinations)
    if not start_name:
        raise RuntimeError("не указана система старта")
    if not dests:
        raise RuntimeError("не указана система назначения")
    fuel = float(fuel_loaded)
    if fuel > MAX_FUEL_TANK + 1e-6:
        raise RuntimeError(f"бак трития максимум {MAX_FUEL_TANK:g} т (сейчас {fuel:g})")

    if progress:
        progress("resolve")
    start = resolve_system(start_name, hint_pos=source_pos, hint_id64=source_id64)
    goals = [resolve_system(dests[0], hint_pos=dest_pos, hint_id64=dest_id64)]
    for extra in dests[1:]:
        goals.append(resolve_system(extra))

    if progress:
        progress("local")
    nodes = [start]
    for goal in goals:
        chunk = _build_path(nodes[-1], goal)
        nodes.extend(chunk[1:])

    jumps = _apply_fuel(
        nodes,
        cargo_used=capacity_used,
        fuel_loaded=fuel,
        tritium_stored=tritium_stored,
        calculate_starting_fuel=calculate_starting_fuel,
    )
    return CarrierRouteResult(jumps=jumps, raw={"engine": "local", "max_jump": MAX_JUMP_LY})
