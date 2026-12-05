"""Локальный маршрут флотоносца: procgen / боксели, без Spansh.

Прыжок носителя ≤ 500 ly; промежуточные точки тянем к ≈499 ly (как Spansh),
но только если худший угол бокселя всё ещё ≤ 499. Предпочитаем мелкие
mass-code (0–1): меньше неопределённость → длиннее безопасное плечо.

Координаты — точные из кэша/EDSM при наличии; иначе расчёт по id64.
Тритий — ``carrier.jump_tritium_cost``.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable

from . import galaxy, procgen, syspos
from .carrier import jump_tritium_cost

MAX_FUEL_TANK = 1000.0
MAX_JUMP_LY = 500.0
# Минимальный запас на любом плече: «ровно 500.0» в игре отказывает.
SAFE_JUMP_LY = MAX_JUMP_LY - 1.0
# Насколько может врать РАСЧЁТ координаты по id64 — измерено по 4267 системам
# из журналов (7 % систем считаются неверно, ошибки до 145 ly). Запас берётся
# по mass code обоих концов плеча: позиция может съехать, и прыжок не пройдёт.
PROCGEN_ERROR_BY_MC = {0: 12.0, 1: 25.0, 2: 50.0, 3: 100.0, 4: 150.0}
PROCGEN_ERROR_MAX = 200.0
# сколько лучших кандидатов уточняем по кэшу/EDSM за один шаг
CANDIDATE_CHECKS = 24
# только мелкие боксели на промежуточных: иначе `_can_jump` режет плечо до ~450 ly
PREFERRED_MASS_CODES = (0, 1)
FALLBACK_MASS_CODES = (0, 1, 2)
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
    # координаты известны точно: журнал игры / кэш / EDSM
    exact: bool = False
    # mass code системы — задаёт, насколько может врать расчёт по id64
    mass_code: int | None = None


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
) -> _Node:
    """Имя → узел с координатами (точные EDSM/кэш → подсказка → procgen)."""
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
        # координаты пришли из журнала игры / Spansh — они точные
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

    if address is None:
        raise RuntimeError(
            f"нет координат для «{text}» — укажите процедурное имя или систему с известной позицией"
        )
    pos, kind = galaxy.id64_position_kind(address)
    if pos is None:
        raise RuntimeError(f"не удалось получить XYZ для «{text}»")
    # «exact» здесь означает лишь, что позиция посчитана одним и тем же путём:
    # алгоритм всё равно ошибается на 7 % систем, поэтому запас считаем по mc
    return _Node(
        text,
        (float(pos[0]), float(pos[1]), float(pos[2])),
        address,
        exact=False,
        mass_code=_mass_code(address),
    )


def _candidate_systems(
    target: tuple[float, float, float],
    *,
    mass_codes: tuple[int, ...] = PREFERRED_MASS_CODES,
    ring: int = 2,
    max_serial: int = 20,
) -> list[_Node]:
    """Процедурные системы вокруг точки (сначала мелкие боксели — точнее прыжок)."""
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
                        pos, _kind = galaxy.id64_position_kind(id64)
                        if pos is None:
                            continue
                        try:
                            name = procgen.procedural_name(id64)
                        except (ValueError, OSError):
                            continue
                        found.append(
                            _Node(
                                name,
                                (float(pos[0]), float(pos[1]), float(pos[2])),
                                id64,
                                # расчёт по id64 — не точное знание, запас по mc
                                exact=False,
                                mass_code=mc,
                            )
                        )
    return found


def _error_radius(*nodes: _Node) -> float:
    """Насколько может врать расчёт позиций этих узлов (ly).

    Точные координаты (журнал/кэш/EDSM) не врут вовсе. Для расчётных без id64
    берём измеренный максимум ошибки по mass code. Если id64 есть — лучше
    считать по бокселю (`_max_distance`): система обязана лежать внутри него.
    """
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
    """Безопасная номинальная длина прыжка для пары узлов.

    Раньше из 499 всегда вычитали запас по mc (для mc=1 → 474), и все плечи
    в таблице становились «473.6». Теперь: если известны боксели, запас =
    насколько худший угол дальше номинала — часто это 5–20 ly, а не фиксированные 25.
    """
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


def _verified(nodes: list[_Node], *, use_edsm: bool, timeout: float = 12.0) -> None:
    """Подтянуть точные координаты для узлов, где их ещё нет (один запрос на всех)."""
    if not use_edsm:
        return
    targets = [node for node in nodes if not node.exact]
    if not targets:
        return
    try:
        found = syspos.lookup_many([node.name for node in targets], timeout=timeout)
    except Exception:
        return
    for node in targets:
        pos = found.get(" ".join(node.name.split()).casefold())
        if pos is None:
            continue
        node.pos = (float(pos[0]), float(pos[1]), float(pos[2]))
        node.exact = True


def _hop_step_targets(remaining: float) -> list[float]:
    """Целевые длины плеча: сначала почти 499 ly, потом чуть короче."""
    cap = min(SAFE_JUMP_LY - 0.25, max(0.0, remaining - 0.5))
    if cap < 5.0:
        return []
    steps: list[float] = []
    for cut in (0.0, 10.0, 25.0, 45.0):
        value = cap - cut
        if value < 120.0:
            break
        steps.append(value)
    return steps or [cap]


def _collect_hop_candidates(
    prev: _Node,
    end: _Node,
    used: set[str],
    *,
    remaining: float,
) -> list[tuple[tuple, _Node]]:
    """Кандидаты вокруг нескольких идеальных точек на луче к финишу."""
    ux = (end.pos[0] - prev.pos[0]) / remaining
    uy = (end.pos[1] - prev.pos[1]) / remaining
    uz = (end.pos[2] - prev.pos[2]) / remaining
    scored: list[tuple[tuple, _Node]] = []
    seen: set[str] = set()

    def _absorb(step: float, *, mass_codes: tuple[int, ...], ring: int, serial: int) -> None:
        ideal = (prev.pos[0] + ux * step, prev.pos[1] + uy * step, prev.pos[2] + uz * step)
        for cand in _candidate_systems(ideal, mass_codes=mass_codes, ring=ring, max_serial=serial):
            key = cand.name.casefold()
            if key in used or key == prev.name.casefold() or key in seen:
                continue
            hop = math.dist(prev.pos, cand.pos)
            if hop < 5.0 or hop > SAFE_JUMP_LY + 1e-6:
                continue
            left = math.dist(cand.pos, end.pos)
            if left >= remaining - 0.5:
                continue
            seen.add(key)
            # mc в tie-break: мелкий боксель → следующий прыжок тоже сможет быть длинным
            mc = 9 if cand.mass_code is None else int(cand.mass_code)
            scored.append(((-hop, mc, left, abs(hop - step), math.dist(cand.pos, ideal)), cand))

    steps = _hop_step_targets(remaining)
    for index, step in enumerate(steps):
        ring = 2 if index < 2 else 1
        _absorb(step, mass_codes=PREFERRED_MASS_CODES, ring=ring, serial=18)
    # мало длинных кандидатов — подмешиваем mc=2
    longish = sum(1 for _score, cand in scored if math.dist(prev.pos, cand.pos) >= 480.0)
    if longish < 6 and steps:
        _absorb(steps[0], mass_codes=FALLBACK_MASS_CODES, ring=2, serial=12)
    scored.sort(key=lambda item: item[0])
    return scored


def _pick_longest_safe_hop(
    prev: _Node,
    end: _Node,
    scored: list[tuple[tuple, _Node]],
    *,
    remaining: float,
) -> _Node | None:
    """Среди кандидатов с безопасным бокселем — самый длинный прыжок."""
    safe: list[tuple[tuple, _Node]] = []
    fallback: list[tuple[tuple, _Node]] = []
    for _score, cand in scored:
        hop = math.dist(prev.pos, cand.pos)
        left = math.dist(cand.pos, end.pos)
        if left >= remaining - 0.5:
            continue
        if hop < 5.0 or hop > SAFE_JUMP_LY + 1e-6:
            continue
        mc = 9 if cand.mass_code is None else int(cand.mass_code)
        key = (-hop, 0.0 if cand.exact else 1.0, mc, left, abs(hop - SAFE_JUMP_LY))
        if _can_jump(prev, cand):
            safe.append((key, cand))
        else:
            fallback.append((key, cand))
    if safe:
        safe.sort(key=lambda item: item[0])
        return safe[0][1]
    if fallback:
        fallback.sort(key=lambda item: item[0])
        return fallback[0][1]
    return None


def _find_hop(
    prev: _Node,
    end: _Node,
    used: set[str],
    *,
    use_edsm: bool = False,
) -> _Node:
    """Следующая точка: максимально длинный безопасный прыжок (цель ≈ 499 ly).

    Как Spansh: тянем плечо к лимиту носителя. Кандидаты — procgen; отсев по
    бокселю (`_can_jump`). Точные координаты (кэш/EDSM) снимают запас и позволяют
    брать прыжки ближе к SAFE_JUMP_LY.
    """
    remaining = math.dist(prev.pos, end.pos)
    if _can_jump(prev, end):
        return end

    scored = _collect_hop_candidates(prev, end, used, remaining=remaining)
    if not scored:
        raise RuntimeError(
            f"не нашли промежуточную систему от «{prev.name}» к «{end.name}» "
            f"(осталось {remaining:.0f} ly)"
        )

    # уточняем лучших: после этого пересобираем рейтинг по фактической длине
    best = [cand for _score, cand in scored[:CANDIDATE_CHECKS]]
    _verified(best, use_edsm=use_edsm)

    picked = _pick_longest_safe_hop(prev, end, scored, remaining=remaining)
    if picked is not None:
        return picked
    for _score, cand in scored:
        if math.dist(cand.pos, end.pos) < remaining - 0.5:
            return cand
    return scored[0][1]


def _build_path(
    start: _Node,
    end: _Node,
    *,
    use_edsm: bool = False,
) -> list[_Node]:
    if start.name.casefold() == end.name.casefold():
        return [start]
    path = [start]
    used = {start.name.casefold()}
    guard = 0
    while not _can_jump(path[-1], end):
        nxt = _find_hop(path[-1], end, used, use_edsm=use_edsm)
        if nxt.name.casefold() == end.name.casefold():
            break
        path.append(nxt)
        used.add(nxt.name.casefold())
        guard += 1
        if guard > 400:
            raise RuntimeError("маршрут слишком длинный или зациклился")
    path.append(end)
    return path


def _refine_positions(
    nodes: list[_Node], *, use_edsm: bool = False, timeout: float = 12.0
) -> bool:
    """Уточняет координаты точек; True — если что-то изменилось."""
    before = [(node.pos, node.exact) for node in nodes]
    _verified(nodes, use_edsm=use_edsm, timeout=timeout)
    return any((node.pos, node.exact) != old for node, old in zip(nodes, before))


def _split_leg(prev: _Node, node: _Node, *, use_edsm: bool = False) -> list[_Node]:
    """Промежуточные точки для плеча длиннее лимита."""
    return _build_path(prev, node, use_edsm=use_edsm)[1:-1]


def _repair_legs(nodes: list[_Node], *, use_edsm: bool = False) -> list[_Node]:
    """Дробит плечи длиннее лимита после уточнения координат.

    Точные позиции иногда ставят точку дальше 500 ly от соседа. Такое плечо
    режется заново, остальные не трогаем.
    """
    for _ in range(6):
        out: list[_Node] = [nodes[0]]
        broken = False
        for node in nodes[1:]:
            prev = out[-1]
            if _can_jump(prev, node):
                out.append(node)
                continue
            broken = True
            for extra in _split_leg(prev, node, use_edsm=use_edsm):
                out.append(extra)
            out.append(node)
        nodes = out
        if not broken:
            break
        if not _refine_positions(nodes):
            break
    return nodes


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
                is_destination=index == len(nodes) - 1,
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
    start = resolve_system(start_name, hint_pos=source_pos, hint_id64=source_id64, use_edsm=use_edsm)
    goals = [resolve_system(dests[0], hint_pos=dest_pos, hint_id64=dest_id64, use_edsm=use_edsm)]
    for extra in dests[1:]:
        goals.append(resolve_system(extra, use_edsm=use_edsm))

    if progress:
        progress("local")
    nodes = [start]
    for goal in goals:
        chunk = _build_path(nodes[-1], goal, use_edsm=use_edsm)
        nodes.extend(chunk[1:])
    if use_edsm:
        # первый проход режется осторожно (координаты по id64), затем уточняем
        # позиции из EDSM и дробим только те плечи, что вылезли за 500 ly
        _refine_positions(nodes, use_edsm=True)
        nodes = _repair_legs(nodes, use_edsm=True)

    jumps = _apply_fuel(
        nodes,
        cargo_used=capacity_used,
        fuel_loaded=fuel,
        tritium_stored=tritium_stored,
        calculate_starting_fuel=calculate_starting_fuel,
    )
    return CarrierRouteResult(jumps=jumps, raw={"engine": "local", "max_jump": MAX_JUMP_LY})

