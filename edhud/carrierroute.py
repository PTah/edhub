"""Маршрут флотоносца через Spansh Fleet Carrier Router.

POST https://spansh.co.uk/api/fleetcarrier/route → job → GET /api/results/<job>.
Ответ: result.jumps[] с name/distance/fuel_used/must_restock и т.п.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Callable

from .route import Route, RouteHop

API = "https://spansh.co.uk/api/fleetcarrier/route"
RESULTS = "https://spansh.co.uk/api/results/"
USER_AGENT = "EDHUD/1.0 (+local overlay, python-urllib)"
DEFAULT_CAPACITY = 25000


@dataclass
class CarrierJump:
    """Одна точка маршрута носителя из ответа Spansh."""

    name: str
    distance: float = 0.0
    distance_to_destination: float = 0.0
    fuel_used: float = 0.0
    fuel_in_tank: float = 0.0
    must_restock: bool = False
    restock_amount: float = 0.0
    has_icy_ring: bool = False
    is_destination: bool = False
    address: int | None = None
    star_pos: tuple[float, float, float] | None = None

    @classmethod
    def from_raw(cls, raw: dict) -> "CarrierJump | None":
        name = (raw.get("name") or raw.get("system") or "").strip()
        if not name:
            return None
        pos = None
        if all(raw.get(key) is not None for key in ("x", "y", "z")):
            pos = (float(raw["x"]), float(raw["y"]), float(raw["z"]))
        address = raw.get("id64")
        try:
            address = int(address) if address is not None else None
        except (TypeError, ValueError):
            address = None
        return cls(
            name=name,
            distance=float(raw.get("distance") or 0.0),
            distance_to_destination=float(raw.get("distance_to_destination") or 0.0),
            fuel_used=float(raw.get("fuel_used") or 0.0),
            fuel_in_tank=float(raw.get("fuel_in_tank") or 0.0),
            must_restock=bool(int(raw.get("must_restock") or 0)),
            restock_amount=float(raw.get("restock_amount") or 0.0),
            has_icy_ring=bool(raw.get("has_icy_ring")),
            is_destination=bool(int(raw.get("is_desired_destination") or 0)),
            address=address,
            star_pos=pos,
        )


@dataclass
class CarrierRouteResult:
    jumps: list[CarrierJump]
    raw: dict

    @property
    def total_fuel(self) -> float:
        return sum(jump.fuel_used for jump in self.jumps)

    @property
    def restock_stops(self) -> int:
        return sum(1 for jump in self.jumps if jump.must_restock or jump.restock_amount > 0)


def _post(url: str, payload: dict, timeout: float) -> tuple[int, dict]:
    data = urllib.parse.urlencode(payload).encode()
    request = urllib.request.Request(url, data=data, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        body = json.loads(response.read().decode())
        return int(response.status), body


def _get(url: str, timeout: float) -> tuple[int, dict]:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        body = json.loads(response.read().decode())
        return int(response.status), body


def _destinations_text(destinations: str | list[str]) -> str:
    if isinstance(destinations, str):
        parts = [part.strip() for part in destinations.replace(";", ",").replace("\n", ",").split(",")]
    else:
        parts = [str(part).strip() for part in destinations]
    return ",".join(part for part in parts if part)


def parse_carrier_result(result: dict) -> CarrierRouteResult:
    """Разбор готового result из /api/results (без сети)."""
    jumps: list[CarrierJump] = []
    for raw in result.get("jumps") or []:
        if not isinstance(raw, dict):
            continue
        jump = CarrierJump.from_raw(raw)
        if jump is not None:
            jumps.append(jump)
    return CarrierRouteResult(jumps=jumps, raw=result)


def route_from_carrier_result(result: dict | CarrierRouteResult, source: str = "carrier") -> Route:
    """Spansh FC jumps → залоченный Route EDHUD."""
    parsed = result if isinstance(result, CarrierRouteResult) else parse_carrier_result(result)
    hops: list[RouteHop] = []
    for index, jump in enumerate(parsed.jumps):
        hops.append(
            RouteHop(
                system=jump.name,
                address=jump.address,
                star_pos=jump.star_pos,
                distance=float(jump.distance or 0.0),
                jumps=0 if index == 0 else 1,
            )
        )
    route = Route(hops=hops, source=source, locked=True)
    route._recalc()
    return route


def plot_carrier_route(
    source: str,
    destinations: str | list[str],
    *,
    capacity: float = DEFAULT_CAPACITY,
    mass: float | None = None,
    capacity_used: float = 0.0,
    fuel_loaded: float = 1000.0,
    tritium_stored: float = 0.0,
    calculate_starting_fuel: bool = False,
    timeout: float = 300.0,
    poll: float = 2.0,
    progress: Callable[[str], None] | None = None,
) -> CarrierRouteResult:
    """Строит маршрут носителя source → destinations. RuntimeError при неудаче."""
    start = (source or "").strip()
    dest = _destinations_text(destinations)
    if not start:
        raise RuntimeError("не указана система старта")
    if not dest:
        raise RuntimeError("не указана система назначения")
    payload = {
        "source": start,
        "destinations": dest,
        "capacity": f"{float(capacity):g}",
        "mass": f"{float(mass if mass is not None else capacity):g}",
        "capacity_used": f"{float(capacity_used):g}",
        "calculate_starting_fuel": "1" if calculate_starting_fuel else "0",
        "fuel_loaded": f"{float(fuel_loaded):g}",
        "tritium_stored": f"{float(tritium_stored):g}",
    }
    try:
        status, reply = _post(API, payload, timeout=30)
    except (urllib.error.URLError, TimeoutError) as exc:
        raise RuntimeError(f"spansh недоступен: {exc}") from exc
    job = reply.get("job")
    if not job:
        raise RuntimeError(f"spansh: неожиданный ответ {reply}")
    if progress:
        progress("queued")

    deadline = time.time() + timeout
    last_state = ""
    while time.time() < deadline:
        time.sleep(poll)
        try:
            status, data = _get(RESULTS + str(job), timeout=30)
        except (urllib.error.URLError, TimeoutError):
            continue
        state = str(data.get("state") or data.get("status") or "")
        if state and state != last_state and progress:
            progress(state)
            last_state = state
        result = data.get("result")
        if isinstance(result, dict) and result.get("jumps"):
            parsed = parse_carrier_result(result)
            if parsed.jumps:
                return parsed
        if state in ("failed", "error") or status >= 400 and status != 202:
            raise RuntimeError(f"spansh: маршрут не построен ({data.get('error') or state or status})")
    raise RuntimeError("spansh: время ожидания маршрута носителя истекло")
