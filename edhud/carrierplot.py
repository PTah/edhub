"""Маршрут флотоносца: только реальные системы каталога + свои расчёты трития.

Прыжок носителя возможен лишь в существующую систему. Раньше промежуточные
точки генерировались по боксельной сетке id64 и получались имена вида
`Eord Prau CU-O a46-15`, которых в игре нет вовсе — маршрут был бесполезен.
Теперь промежуточные точки берутся из каталога реально открытых систем
(``syscatalog`` → Spansh), поэтому все имена в таблице существуют.

procgen остаётся только для оценки координат старта/финиша, если их нет в
каталоге: такие точки получают запас по mass code и не попадают в середину
маршрута.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable

from . import galaxy, procgen, syscatalog, syspos
from .carrier import jump_tritium_cost
from .i18n import t

MAX_FUEL_TANK = 1000.0
MAX_JUMP_LY = 500.0
# Минимальный запас на любом плече: «ровно 500.0» в игре отказывает.
SAFE_JUMP_LY = MAX_JUMP_LY - 1.0
# Насколько может врать РАСЧЁТ координаты по id64 — измерено по 4267 системам
# из журналов (7 % систем считаются неверно, ошибки до 145 ly). Запас берётся
# по mass code обоих концов плеча.
PROCGEN_ERROR_BY_MC = {0: 12.0, 1: 25.0, 2: 50.0, 3: 100.0, 4: 150.0}
PROCGEN_ERROR_MAX = 200.0
# сколько систем просить у каталога на один прыжок
CATALOG_LIMIT = 200
# точки на луче к цели и радиусы поиска вокруг них: сначала почти 499 ly,
# потом всё ближе к текущей системе (радиус растёт — короче прыжок, но есть
# куда прыгнуть, если в идеальной точке пусто)
_HOP_PROBES = (
    (0.985, 25.0),
    (0.95, 45.0),
    (0.90, 70.0),
    (0.80, 100.0),
    (0.65, 135.0),
    (0.50, 175.0),
)
# минимальный «осмысленный» прогресс: ближе этого прыжок не приближает
MIN_PROGRESS_LY = 5.0
_GALAXY_ORIGIN = (49985.0, 40985.0, 24105.0)

# рукописные/permit-системы: имя → (x,y,z[, id64])
KNOWN_POS: dict[str, tuple[float, float, float, int | None]] = {
    "sol": (0.0, 0.0, 0.0, 10477373803),
    "shinrarta dezhra": (55.71875, 17.59375, 27.15625, None),
    "colonia": (-9530.5, -910.28125, 19808.125, None),
}


class CatalogUnavailable(RuntimeError):
    """Каталог реальных систем недоступен (нет сети и пустой локальный кэш)."""


@dataclass
class _Node:
    name: str
    pos: tuple[float, float, float]
    address: int | None = None
    # координаты известны точно: журнал игры / кэш / EDSM / каталог систем
    exact: bool = False
    # mass code системы — задаёт, насколько может врать расчёт по id64
    mass_code: int | None = None
    # система требует пропуск — носитель туда не прыгнет
    permit: bool = False


def _normalize(name: str) -> str:
    return " ".join((name or "").split())


def _mass_code(address: int | None) -> int | None:
    """mass code системы (0..7) — по нему оценивается ошибка расчёта."""
    if not address:
        return None
    try:
        return procgen.decode_id64(int(address)).mc
    except (ValueError, TypeError):
        return None


def boxel_indices(pos: tuple[float, float, float], mc: int) -> tuple[int, int, int]:
    size = float(10 << mc)
    return tuple(int(math.floor((pos[i] + _GALAXY_ORIGIN[i]) / size)) for i in range(3))  # type: ignore[return-value]


def resolve_system(
    name: str,
    *,
    hint_pos: tuple[float, float, float] | None = None,
    hint_id64: int | None = None,
    use_edsm: bool = False,
    allow_network: bool = True,
) -> _Node:
    """Имя → узел с координатами (журнал/кэш/каталог/EDSM → procgen)."""
    text = _normalize(name)
    if not text:
        raise RuntimeError("пустое имя системы")
    key = text.casefold()

    if key in KNOWN_POS:
        x, y, z, addr = KNOWN_POS[key]
        return _Node(text, (x, y, z), addr, exact=True)

    if hint_id64:
        try:
            text = procgen.procedural_name(int(hint_id64))
        except (ValueError, OSError):
            pass

    if hint_pos is not None:
        # координаты пришли из журнала игры — они точные
        return _Node(
            text,
            (float(hint_pos[0]), float(hint_pos[1]), float(hint_pos[2])),
            int(hint_id64) if hint_id64 else None,
            exact=True,
        )

    address: int | None = None
    try:
        address = int(procgen.name_to_id64(text))
    except ValueError:
        address = int(hint_id64) if hint_id64 else None

    # кэш координат (журнал игры и прошлые ответы) — всегда; EDSM — по галочке
    pos, source = syspos.accurate_position(text, address, use_edsm=use_edsm)
    if pos is not None:
        return _Node(
            text,
            pos,
            address,
            exact=source in ("edsm", "cache"),
            mass_code=_mass_code(address),
        )

    # каталог реальных систем: имя и координаты оттуда — из игры
    if allow_network:
        try:
            found = syscatalog.lookup(text)
        except syscatalog.CatalogUnavailable:
            found = None
        if found is not None:
            syspos.remember(found.name, found.pos)
            return _Node(
                found.name,
                found.pos,
                found.address or address,
                exact=True,
                mass_code=_mass_code(found.address),
                permit=found.needs_permit,
            )

    if address is None:
        raise RuntimeError(
            t("carrier.unknown_system", name=text)
        )
    pos, kind = galaxy.id64_position_kind(address)
    if pos is None:
        raise RuntimeError(t("carrier.unknown_system", name=text))
    # «exact» здесь означает лишь, что позиция посчитана одним и тем же путём:
    # алгоритм ошибается на 7 % систем, поэтому запас считаем по mc
    return _Node(
        text,
        (float(pos[0]), float(pos[1]), float(pos[2])),
        address,
        exact=False,
        mass_code=_mass_code(address),
    )


def _error_radius(*nodes: _Node) -> float:
    """Насколько может врать расчёт позиций этих узлов (ly)."""
    worst = 0.0
    for node in nodes:
        if node.exact:
            continue
        worst = max(worst, PROCGEN_ERROR_BY_MC.get(node.mass_code, PROCGEN_ERROR_MAX))
    return worst


def _boxel_aabb(
    node: _Node,
) -> tuple[tuple[float, float, float], tuple[float, float, float]] | None:
    """AABB бокселя системы по id64. None — точка (точные координаты) или неизвестно."""
    if node.exact:
        return None
    address = node.address
    if not address:
        return None
    try:
        addr = procgen.decode_id64(int(address))
    except (ValueError, TypeError):
        return None
    size = float(10 << addr.mc)
    mins = (
        addr.xb * size - _GALAXY_ORIGIN[0],
        addr.yb * size - _GALAXY_ORIGIN[1],
        addr.zb * size - _GALAXY_ORIGIN[2],
    )
    maxs = (mins[0] + size, mins[1] + size, mins[2] + size)
    return mins, maxs


def _region_points(node: _Node) -> list[tuple[float, float, float]]:
    """Точки неопределённости: точная позиция или 8 углов бокселя / запасной куб."""
    if node.exact:
        return [node.pos]
    box = _boxel_aabb(node)
    if box is not None:
        mins, maxs = box
        return [
            (mins[0] if ix == 0 else maxs[0], mins[1] if iy == 0 else maxs[1], mins[2] if iz == 0 else maxs[2])
            for ix in (0, 1)
            for iy in (0, 1)
            for iz in (0, 1)
        ]
    radius = PROCGEN_ERROR_BY_MC.get(node.mass_code, PROCGEN_ERROR_MAX)
    x, y, z = node.pos
    return [
        (x + dx * radius, y + dy * radius, z + dz * radius)
        for dx in (-1.0, 1.0)
        for dy in (-1.0, 1.0)
        for dz in (-1.0, 1.0)
    ]


def _max_distance(a: _Node, b: _Node) -> float:
    """Худшая (наибольшая) возможная истинная длина плеча с учётом бокселей."""
    return max(math.dist(p, q) for p in _region_points(a) for q in _region_points(b))


def _leg_limit(*nodes: _Node) -> float:
    """Безопасная номинальная длина прыжка для пары узлов."""
    if len(nodes) >= 2:
        left, right = nodes[0], nodes[-1]
        nominal = math.dist(left.pos, right.pos)
        if nominal > 1e-9:
            slack = max(0.0, _max_distance(left, right) - nominal)
            return max(1.0, SAFE_JUMP_LY - slack)
    return SAFE_JUMP_LY - _error_radius(*nodes)


def _can_jump(a: _Node, b: _Node) -> bool:
    """Прыжок безопасен, даже если координаты врали в пределах бокселя."""
    return _max_distance(a, b) <= SAFE_JUMP_LY + 1e-6


def _catalog_shell(
    center: tuple[float, float, float],
    low: float,
    high: float,
    *,
    allow_network: bool,
    timeout: float = 25.0,
) -> list[syscatalog.CatalogSystem]:
    """Реальные системы в кольце ``low…high`` вокруг точки (см. `syscatalog`)."""
    return syscatalog.near(
        center,
        min_ly=low,
        max_ly=high,
        limit=CATALOG_LIMIT,
        allow_network=allow_network,
        timeout=timeout,
    )


def _hop_probes(remaining: float) -> list[tuple[float, float]]:
    """Пары (длина шага, радиус поиска) вдоль луча к цели — от длинных плеч."""
    top = min(SAFE_JUMP_LY - 0.25, remaining)
    if top < MIN_PROGRESS_LY:
        return []
    probes: list[tuple[float, float]] = []
    for share, radius in _HOP_PROBES:
        step = top * share
        if step < MIN_PROGRESS_LY:
            continue
        probes.append((step, radius))
    return probes


def _node_from_catalog(system: syscatalog.CatalogSystem) -> _Node:
    return _Node(
        system.name,
        (float(system.pos[0]), float(system.pos[1]), float(system.pos[2])),
        system.address,
        # координаты и само существование системы — из каталога, а не из RNG
        exact=True,
        mass_code=_mass_code(system.address),
        permit=bool(system.needs_permit),
    )


def _progress_required(remaining: float) -> float:
    """Минимальный прогресс за прыжок: на коротком остатке не требуем 5 ly.

    Иначе последнее плечо (например, 8 ly из‑за боксельной неопределённости
    финиша) нельзя разбить и маршрут встаёт в тупик.
    """
    return min(MIN_PROGRESS_LY, max(0.5, remaining * 0.25))


def _pick_longest_safe_hop(
    prev: _Node,
    end: _Node,
    scored: list[tuple[tuple, _Node]],
    *,
    remaining: float,
) -> _Node | None:
    """Лучший кандидат: ближе всех к финишу, при равных — самый длинный прыжок."""
    need = _progress_required(remaining)
    safe: list[tuple[tuple, _Node]] = []
    for _score, cand in scored:
        hop = math.dist(prev.pos, cand.pos)
        left = math.dist(cand.pos, end.pos)
        if left >= remaining - need:
            continue
        if hop < need or hop > SAFE_JUMP_LY + 1e-6:
            continue
        key = (left, -hop, 0.0 if cand.exact else 1.0, cand.name)
        if _can_jump(prev, cand):
            safe.append((key, cand))
    if not safe:
        return None
    safe.sort(key=lambda item: item[0])
    return safe[0][1]


def _find_hop(
    prev: _Node,
    end: _Node,
    used: set[str],
    *,
    allow_network: bool = True,
) -> _Node:
    """Следующая точка маршрута — существующая система из каталога Spansh.

    Идём по лучу к цели: пробуем идеальную точку на почти максимальном прыжке
    и ищем реальные системы вокруг неё; если там пусто — берём точку ближе к
    текущей системе (радиус при этом больше). Все имена — из каталога, поэтому
    таких «систем», как CU-O a46-15, в маршруте быть не может.
    """
    remaining = math.dist(prev.pos, end.pos)
    if _can_jump(prev, end):
        return end
    if remaining <= 1e-9:
        return end
    unit = tuple((end.pos[i] - prev.pos[i]) / remaining for i in range(3))

    for step, radius in _hop_probes(remaining):
        ideal = tuple(prev.pos[i] + unit[i] * step for i in range(3))
        try:
            systems = _catalog_shell(ideal, 0.0, radius, allow_network=allow_network)
        except syscatalog.CatalogUnavailable as exc:
            raise CatalogUnavailable(t("carrier.need_catalog")) from exc
        scored: list[tuple[tuple, _Node]] = []
        for system in systems:
            if system.needs_permit:
                continue
            key = system.name.casefold()
            if key in used or key == prev.name.casefold() or key == end.name.casefold():
                continue
            node = _node_from_catalog(system)
            offset = math.dist(node.pos, ideal)
            if offset > radius + 1e-6:
                continue
            scored.append(((offset, 0.0), node))
        picked = _pick_longest_safe_hop(prev, end, scored, remaining=remaining)
        if picked is not None:
            return picked
    # ни в одном слое нет системы, приближающей к цели: берём лучшую ближнюю,
    # чтобы не вставать намертво (например, у плотного скопления систем)
    fallback = _fallback_hop(prev, end, used, allow_network=allow_network)
    if fallback is not None:
        return fallback
    raise RuntimeError(
        t("carrier.no_hop", prev=prev.name, end=end.name, remaining=f"{remaining:.0f}")
    )


def _fallback_hop(
    prev: _Node,
    end: _Node,
    used: set[str],
    *,
    allow_network: bool,
) -> _Node | None:
    """Запасной вариант: реальная система, которая всё-таки приближает к цели.

    Слои вдоль луча — это точки на прямой; настоящая система может лежать
    сбоку и при этом быть ближе к финишу. Здесь ищем в пределах одного
    безопасного прыжка вокруг ``prev`` и берём ту, что сильнее сокращает путь.
    Обязательное условие — прогресс: иначе маршрут зациклится.
    """
    remaining = math.dist(prev.pos, end.pos)
    try:
        systems = _catalog_shell(prev.pos, MIN_PROGRESS_LY, SAFE_JUMP_LY, allow_network=allow_network)
    except syscatalog.CatalogUnavailable:
        return None
    best: tuple[tuple, _Node] | None = None
    for system in systems:
        if system.needs_permit:
            continue
        key = system.name.casefold()
        if key in used or key == prev.name.casefold() or key == end.name.casefold():
            continue
        node = _node_from_catalog(system)
        if not _can_jump(prev, node):
            continue
        left = math.dist(node.pos, end.pos)
        if left >= remaining - _progress_required(remaining):
            continue
        hop = math.dist(prev.pos, node.pos)
        score = (left, -hop, node.name)
        if best is None or score < best[0]:
            best = (score, node)
    return best[1] if best is not None else None


def _build_path(
    start: _Node,
    end: _Node,
    *,
    allow_network: bool = True,
    progress: Callable[[str], None] | None = None,
) -> list[_Node]:
    if start.name.casefold() == end.name.casefold():
        return [start]
    path = [start]
    used = {start.name.casefold()}
    guard = 0
    while not _can_jump(path[-1], end):
        if progress is not None:
            progress("catalog")
        nxt = _find_hop(path[-1], end, used, allow_network=allow_network)
        if nxt.name.casefold() == end.name.casefold():
            break
        path.append(nxt)
        used.add(nxt.name.casefold())
        guard += 1
        if guard > 500:
            raise RuntimeError(t("carrier.too_long"))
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
    destination_names: set[str] | None = None,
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
    goals = {name.casefold() for name in (destination_names or ())}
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
                    approx=False,
                )
            )
            continue
        prev = nodes[index - 1]
        leg = math.dist(prev.pos, node.pos)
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
                is_destination=(index == len(nodes) - 1)
                or (node.name.casefold() in goals and index > 0),
                approx=not (prev.exact and node.exact),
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
    use_edsm: bool = False,
    allow_network: bool = True,
    progress: Callable[[str], None] | None = None,
):
    """Локальный FC-маршрут по реальным системам. ``destinations`` — через запятую."""
    from .carrierroute import CarrierRouteResult

    start_name = _normalize(source)
    dests = _destinations_list(destinations)
    if not start_name:
        raise RuntimeError(t("carrier.need_source"))
    if not dests:
        raise RuntimeError(t("carrier.need_dest"))
    fuel = float(fuel_loaded)
    if fuel > MAX_FUEL_TANK + 1e-6:
        raise RuntimeError(t("carrier.fuel_cap", max=f"{MAX_FUEL_TANK:g}"))

    if progress:
        progress("resolve")
    start = resolve_system(
        start_name,
        hint_pos=source_pos,
        hint_id64=source_id64,
        use_edsm=use_edsm,
        allow_network=allow_network,
    )
    goals = [
        resolve_system(
            dests[0],
            hint_pos=dest_pos,
            hint_id64=dest_id64,
            use_edsm=use_edsm,
            allow_network=allow_network,
        )
    ]
    for extra in dests[1:]:
        goals.append(resolve_system(extra, use_edsm=use_edsm, allow_network=allow_network))

    nodes = [start]
    for goal in goals:
        chunk = _build_path(nodes[-1], goal, allow_network=allow_network, progress=progress)
        nodes.extend(chunk[1:])

    if progress:
        progress("ok")
    jumps = _apply_fuel(
        nodes,
        cargo_used=capacity_used,
        fuel_loaded=fuel,
        tritium_stored=tritium_stored,
        calculate_starting_fuel=calculate_starting_fuel,
        destination_names={goal.name for goal in goals},
    )
    return CarrierRouteResult(
        jumps=jumps,
        raw={
            "engine": "local",
            "max_jump": MAX_JUMP_LY,
            "catalog": "spansh",
        },
    )
