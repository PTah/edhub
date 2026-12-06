"""Маршрут флотоносца: локальный procgen (по умолчанию) + опция Spansh.

Локальный движок — ``carrierplot`` (прыжок ≤500 ly, тритий как в игре).
Spansh: POST https://spansh.co.uk/api/fleetcarrier/route → job → GET /api/results/<job>.
Бак трития не больше 1000 т; типы носителя fleet/squadron задают mass/capacity.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import config as config_mod
from .route import Route, RouteHop

API = "https://spansh.co.uk/api/fleetcarrier/route"
RESULTS = "https://spansh.co.uk/api/results/"
SYSTEMS = "https://spansh.co.uk/api/systems"
USER_AGENT = "EDHUD/1.0 (+local overlay, python-urllib)"

# как carrierStats на spansh.co.uk/fleet-carrier
CARRIER_STATS = {
    "fleet": {"mass": 25000, "capacity": 25000},
    "squadron": {"mass": 15000, "capacity": 60000},
}
DEFAULT_CAPACITY = CARRIER_STATS["fleet"]["capacity"]
MAX_FUEL_TANK = 1000.0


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
    # True — координаты хотя бы одного конца плеча приблизительные (procgen)
    approx: bool = False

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
            approx=bool(raw.get("approx")),
        )

    def to_dict(self) -> dict:
        data = {
            "name": self.name,
            "distance": self.distance,
            "distance_to_destination": self.distance_to_destination,
            "fuel_used": self.fuel_used,
            "fuel_in_tank": self.fuel_in_tank,
            "must_restock": 1 if self.must_restock else 0,
            "restock_amount": self.restock_amount,
            "has_icy_ring": bool(self.has_icy_ring),
            "is_desired_destination": 1 if self.is_destination else 0,
            "approx": bool(self.approx),
        }
        if self.address is not None:
            data["id64"] = self.address
        if self.star_pos is not None:
            data["x"], data["y"], data["z"] = self.star_pos
        return data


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

    def to_persist(self) -> dict:
        return {
            "version": 1,
            "jumps": [jump.to_dict() for jump in self.jumps],
            "raw": dict(self.raw or {}),
        }

    @classmethod
    def from_persist(cls, data: dict | None) -> "CarrierRouteResult | None":
        if not isinstance(data, dict):
            return None
        jumps_raw = data.get("jumps")
        if not isinstance(jumps_raw, list):
            return None
        jumps: list[CarrierJump] = []
        for raw in jumps_raw:
            if not isinstance(raw, dict):
                continue
            jump = CarrierJump.from_raw(raw)
            if jump is not None:
                jumps.append(jump)
        if len(jumps) < 2:
            return None
        raw = data.get("raw") if isinstance(data.get("raw"), dict) else {}
        return cls(jumps=jumps, raw=raw)


def carrier_route_path() -> Path:
    return config_mod.app_dir() / "carrier_route.json"


def save_carrier_route_persist(payload: dict) -> bool:
    """Сохранить активный маршрут вкладки Carrier route на диск."""
    path = carrier_route_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        return True
    except OSError:
        return False


def load_carrier_route_persist() -> dict | None:
    path = carrier_route_path()
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeError):
        return None
    return data if isinstance(data, dict) else None


def clear_carrier_route_persist() -> None:
    path = carrier_route_path()
    try:
        if path.exists():
            path.unlink()
    except OSError:
        pass


def carrier_reached_destination(
    jumps: list[CarrierJump],
    *,
    system: str | None,
    address: int | None = None,
) -> bool:
    """Носитель на конечной точке сохранённого маршрута."""
    if len(jumps) < 2:
        return False
    dest = jumps[-1]
    start = jumps[0]
    if dest.name.casefold() == start.name.casefold() and (
        dest.address is None or start.address is None or dest.address == start.address
    ):
        return False
    if address is not None and dest.address is not None and int(address) == int(dest.address):
        return True
    name = (system or "").strip()
    if not name:
        return False
    return name.casefold() == dest.name.casefold()


def _json_body(raw: bytes | str) -> dict | list:
    text = raw.decode() if isinstance(raw, (bytes, bytearray)) else str(raw)
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return {}
    if isinstance(data, (dict, list)):
        return data
    return {}


def _error_message(data: dict | list, fallback: str) -> str:
    if not isinstance(data, dict):
        return fallback
    reason = (data.get("reason") or data.get("error") or "").strip()
    return reason or fallback


class SpanshHTTPError(RuntimeError):
    """Ответ Spansh с кодом ошибки и уже разобранным JSON."""

    def __init__(self, code: int, payload: dict | list) -> None:
        self.code = int(code)
        self.payload = payload if isinstance(payload, dict) else {}
        super().__init__(_error_message(self.payload, f"HTTP {code}"))


def _request(url: str, *, data: bytes | None = None, timeout: float) -> tuple[int, dict | list]:
    request = urllib.request.Request(url, data=data, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return int(response.status), _json_body(response.read())
    except urllib.error.HTTPError as exc:
        body = _json_body(exc.read())
        # 202 у Spansh = job ещё считается
        if int(exc.code) == 202:
            return 202, body if isinstance(body, dict) else {}
        raise SpanshHTTPError(int(exc.code), body) from exc


def _post(url: str, payload: dict, timeout: float) -> tuple[int, dict]:
    data = urllib.parse.urlencode(payload).encode()
    status, body = _request(url, data=data, timeout=timeout)
    return status, body if isinstance(body, dict) else {}


def _get(url: str, timeout: float) -> tuple[int, dict | list]:
    return _request(url, timeout=timeout)


def _destinations_list(destinations: str | list[str]) -> list[str]:
    if isinstance(destinations, str):
        parts = [part.strip() for part in destinations.replace(";", ",").replace("\n", ",").split(",")]
    else:
        parts = [str(part).strip() for part in destinations]
    return [part for part in parts if part]


def _destinations_text(destinations: str | list[str]) -> str:
    return ",".join(_destinations_list(destinations))


def lookup_system_id(name_or_id: str, timeout: float = 15.0) -> str:
    """Как Spansh systemParameter: предпочитаем id64, иначе исходную строку."""
    text = (name_or_id or "").strip()
    if not text:
        return text
    if text.isdigit():
        return text
    url = SYSTEMS + "?" + urllib.parse.urlencode({"q": text})
    try:
        _status, data = _get(url, timeout=timeout)
    except (urllib.error.URLError, TimeoutError, SpanshHTTPError):
        return text
    # /api/systems часто отдаёт голый JSON-массив имён
    rows = data if isinstance(data, list) else []
    if not rows and isinstance(data, dict):
        rows = data.get("systems") or data.get("results") or []
    if not isinstance(rows, list):
        return text
    needle = text.casefold()
    for row in rows:
        if isinstance(row, str):
            if row.casefold() == needle:
                # только имя — дополнительного id в этом ответе нет
                return row
            continue
        if not isinstance(row, dict):
            continue
        name = str(row.get("name") or "")
        if name.casefold() != needle:
            continue
        id64 = row.get("id64")
        if id64 is not None:
            return str(id64)
        return name or text
    # точного совпадения нет — если единственный кандидат, берём его id64
    if len(rows) == 1 and isinstance(rows[0], dict) and rows[0].get("id64") is not None:
        return str(rows[0]["id64"])
    if len(rows) == 1 and isinstance(rows[0], str):
        return rows[0]
    return text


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


def plot_carrier_route_spansh(
    source: str,
    destinations: str | list[str],
    *,
    carrier_type: str = "fleet",
    capacity: float | None = None,
    mass: float | None = None,
    capacity_used: float = 0.0,
    fuel_loaded: float = 1000.0,
    tritium_stored: float = 0.0,
    calculate_starting_fuel: bool = True,
    timeout: float = 300.0,
    poll: float = 1.5,
    progress: Callable[[str], None] | None = None,
) -> CarrierRouteResult:
    """Маршрут через Spansh Fleet Carrier Router."""
    start = (source or "").strip()
    dests = _destinations_list(destinations)
    if not start:
        raise RuntimeError("не указана система старта")
    if not dests:
        raise RuntimeError("не указана система назначения")
    kind = (carrier_type or "fleet").strip().lower()
    if kind not in CARRIER_STATS:
        kind = "fleet"
    stats = CARRIER_STATS[kind]
    cap = float(stats["capacity"] if capacity is None else capacity)
    m = float(stats["mass"] if mass is None else mass)
    fuel = float(fuel_loaded)
    if fuel > MAX_FUEL_TANK + 1e-6:
        raise RuntimeError(f"бак трития максимум {MAX_FUEL_TANK:g} т (сейчас {fuel:g})")
    if fuel < 0:
        fuel = 0.0

    if progress:
        progress("resolve")
    start_id = lookup_system_id(start)
    dest_ids = [lookup_system_id(name) for name in dests]

    payload = {
        "source": start_id,
        "destinations": ",".join(dest_ids),
        "capacity": f"{cap:g}",
        "mass": f"{m:g}",
        "capacity_used": f"{float(capacity_used):g}",
        "calculate_starting_fuel": "1" if calculate_starting_fuel else "0",
        "fuel_loaded": f"{fuel:g}",
        "tritium_stored": f"{float(tritium_stored):g}",
    }
    try:
        _status, reply = _post(API, payload, timeout=30)
    except SpanshHTTPError as exc:
        raise RuntimeError(f"spansh: {exc}") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise RuntimeError(f"spansh недоступен: {exc}") from exc
    if reply.get("status") == "error" or reply.get("error"):
        raise RuntimeError(f"spansh: {_error_message(reply, 'маршрут не построен')}")
    job = reply.get("job")
    if not job:
        raise RuntimeError(f"spansh: неожиданный ответ {reply}")
    if progress:
        progress(str(reply.get("status") or "queued"))

    deadline = time.time() + timeout
    last_state = ""
    while time.time() < deadline:
        time.sleep(poll)
        try:
            status, data = _get(RESULTS + str(job), timeout=30)
        except SpanshHTTPError as exc:
            raise RuntimeError(f"spansh: {exc}") from exc
        except (urllib.error.URLError, TimeoutError):
            continue
        if not isinstance(data, dict):
            continue
        state = str(data.get("state") or data.get("status") or "")
        if state and state != last_state and progress:
            progress(state)
            last_state = state
        if status == 202 or state in ("queued", "started", "working", "pending"):
            continue
        result = data.get("result")
        if isinstance(result, dict) and result.get("jumps"):
            parsed = parse_carrier_result(result)
            if parsed.jumps:
                return parsed
        if state in ("failed", "error") or (
            state == "ok" and not (isinstance(result, dict) and result.get("jumps"))
        ):
            raise RuntimeError(f"spansh: {_error_message(data, 'маршрут не построен')}")
        if status >= 400:
            raise RuntimeError(f"spansh: {_error_message(data, f'HTTP {status}')}")
    raise RuntimeError("spansh: время ожидания маршрута носителя истекло")


def plot_carrier_route(
    source: str,
    destinations: str | list[str],
    *,
    engine: str = "local",
    carrier_type: str = "fleet",
    capacity: float | None = None,
    mass: float | None = None,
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
    timeout: float = 300.0,
    poll: float = 1.5,
    progress: Callable[[str], None] | None = None,
) -> CarrierRouteResult:
    """Маршрут носителя: свой расчёт по умолчанию; Spansh — только явно.

    Свои формулы и свои координаты (журнал + кэш) — база. Промежуточные точки
    берутся из каталога реально открытых систем (`syscatalog`), поэтому в
    маршруте нет имён, которых нет в игре. ``allow_network=False`` разрешает
    только локальный кэш таких систем. ``use_edsm=True`` (галочка в UI) —
    уточнять координаты по EDSM. Spansh-роутер — только при ``engine="spansh"``.
    """
    mode = (engine or "local").strip().lower()
    if mode != "spansh":
        from . import carrierplot

        return carrierplot.plot_carrier_route_local(
            source,
            destinations,
            capacity_used=capacity_used,
            fuel_loaded=fuel_loaded,
            tritium_stored=tritium_stored,
            calculate_starting_fuel=calculate_starting_fuel,
            source_pos=source_pos,
            source_id64=source_id64,
            dest_pos=dest_pos,
            dest_id64=dest_id64,
            use_edsm=use_edsm,
            allow_network=allow_network,
            progress=progress,
        )
    return plot_carrier_route_spansh(
        source,
        destinations,
        carrier_type=carrier_type,
        capacity=capacity,
        mass=mass,
        capacity_used=capacity_used,
        fuel_loaded=fuel_loaded,
        tritium_stored=tritium_stored,
        calculate_starting_fuel=calculate_starting_fuel,
        timeout=timeout,
        poll=poll,
        progress=progress,
    )
