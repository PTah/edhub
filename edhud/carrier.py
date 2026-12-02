# Created by nc.ai 1.2.15 on Papasha 2026-11-21 11:43:56
"""Последний известный тритий в отсеке носителя — переживает перезапуск.

Журнал отдаёт остаток топлива только в событии `CarrierStats` (и в
`CarrierDepositFuel`), а оно появляется лишь когда игрок откроет управление
авианосцем. В новом журнале такого события нет — поэтому раньше остаток трития
пропадал и в шапке «Сводки», и в верхнем дашборде. Теперь последнее известное
значение лежит в `carrier.json`, а при первом запуске ищется в свежих журналах.

После прыжка (в т.ч. пока командир был офлайн) тритий списываем по формуле
сообщества / Spansh, иначе до открытия Carrier Management показывается старое
значение.
"""
from __future__ import annotations

import json
import math
import time
from datetime import datetime
from pathlib import Path

from . import config, galaxy

# После прибытия носителя ~5 минут нельзя заложить следующий прыжок.
CARRIER_JUMP_COOLDOWN_SEC = 5 * 60


def space_usage_used(space: dict | None) -> float | None:
    """Занятая ёмкость трюма из CarrierStats.SpaceUsage (как «Used Capacity» у Spansh)."""
    if not isinstance(space, dict):
        return None
    total = _as_float(space.get("TotalCapacity"))
    free = _as_float(space.get("FreeSpace"))
    if total is not None and free is not None:
        return max(0.0, total - free)
    parts = [
        _as_float(space.get("Crew")) or 0.0,
        _as_float(space.get("Cargo")) or 0.0,
        _as_float(space.get("CargoSpaceReserved")) or 0.0,
        _as_float(space.get("ShipPacks")) or 0.0,
        _as_float(space.get("ModulePacks")) or 0.0,
    ]
    if any(space.get(key) is not None for key in ("Crew", "Cargo", "ShipPacks", "ModulePacks")):
        return float(sum(parts))
    return None


def jump_tritium_cost(distance_ly: float, cargo_used: float, fuel_in_tank: float) -> int:
    """Тритий на прыжок: round(5 + d × (used + tank + 25000) / 200000), минимум 5 т."""
    distance = max(0.0, float(distance_ly))
    used = max(0.0, float(cargo_used))
    tank = max(0.0, float(fuel_in_tank))
    return max(5, int(round(5.0 + distance * (used + tank + 25000.0) / 200000.0)))


class CarrierFuelStore:
    """`carrier.json`: id/позывной/остаток трития/ёмкость/занятость трюма."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path else config.app_dir() / "carrier.json"
        self.data: dict = {}
        self.load()

    # ---------------------------------------------------------------- файл
    def load(self) -> None:
        self.data = {}
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if not isinstance(raw, dict):
            return
        fuel = _as_float(raw.get("fuel"))
        if fuel is None:
            return
        self.data = {
            "id": _as_int(raw.get("id")),
            "callsign": str(raw.get("callsign") or ""),
            "name": str(raw.get("name") or ""),
            "fuel": fuel,
            "capacity": _as_float(raw.get("capacity")),
            "cargo_used": _as_float(raw.get("cargo_used")),
            "system": str(raw.get("system") or ""),
            "address": _as_int(raw.get("address")),
            "cooldown_until": _as_float(raw.get("cooldown_until")),
            "updated": _as_float(raw.get("updated")) or 0.0,
        }

    def save(self) -> bool:
        if self.data.get("fuel") is None:
            return False
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(
                json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8"
            )
            return True
        except OSError:
            return False

    # -------------------------------------------------------------- данные
    def remember(self, carrier) -> bool:
        """Запомнить остаток топлива из состояния игры (только при изменении)."""
        fuel = getattr(carrier, "fuel_level", None)
        if fuel is None:
            return False
        cool = _as_float(getattr(carrier, "jump_cooldown_until", None))
        if cool is not None and cool <= time.time():
            cool = None
        payload = {
            "id": _as_int(getattr(carrier, "carrier_id", None)),
            "callsign": str(getattr(carrier, "callsign", "") or ""),
            "name": str(getattr(carrier, "name", "") or ""),
            "fuel": float(fuel),
            "capacity": _as_float(getattr(carrier, "fuel_capacity", None)),
            "cargo_used": _as_float(getattr(carrier, "cargo_used", None)),
            "system": str(getattr(carrier, "system", "") or ""),
            "address": _as_int(getattr(carrier, "address", None)),
            "cooldown_until": cool,
            "updated": time.time(),
        }
        same = (
            _as_float(self.data.get("fuel")) == payload["fuel"]
            and _as_float(self.data.get("capacity")) == payload["capacity"]
            and _as_float(self.data.get("cargo_used")) == payload["cargo_used"]
            and self.data.get("callsign") == payload["callsign"]
            and self.data.get("system") == payload["system"]
            and self.data.get("address") == payload["address"]
            and _as_float(self.data.get("cooldown_until")) == payload["cooldown_until"]
        )
        if same:
            return False
        self.data = payload
        self.save()
        return True

    def seed(self, carrier) -> bool:
        """Подставить сохранённый остаток/остывание, если игра ещё не рассказала."""
        saved_id = _as_int(self.data.get("id"))
        carrier_id = _as_int(getattr(carrier, "carrier_id", None))
        if saved_id is not None and carrier_id is not None and saved_id != carrier_id:
            return False  # это чужой/старый носитель
        changed = False
        fuel = self.data.get("fuel")
        if fuel is not None and getattr(carrier, "fuel_level", None) is None:
            carrier.fuel_level = float(fuel)
            if self.data.get("capacity"):
                carrier.fuel_capacity = float(self.data["capacity"])
            if self.data.get("cargo_used") is not None:
                carrier.cargo_used = float(self.data["cargo_used"])
            if not getattr(carrier, "carrier_id", None) and saved_id is not None:
                carrier.carrier_id = saved_id
            if not getattr(carrier, "callsign", None) and self.data.get("callsign"):
                carrier.callsign = self.data["callsign"]
            if not getattr(carrier, "name", None) and self.data.get("name"):
                carrier.name = self.data["name"]
            if not getattr(carrier, "system", None) and self.data.get("system"):
                carrier.system = self.data["system"]
            if getattr(carrier, "address", None) is None and self.data.get("address") is not None:
                carrier.address = int(self.data["address"])
            changed = True
        cool = _as_float(self.data.get("cooldown_until"))
        if cool is not None and cool > time.time() and getattr(carrier, "jump_cooldown_until", None) is None:
            carrier.jump_cooldown_until = cool
            changed = True
        return changed

    def find_in_journals(self, folder, limit: int = 6) -> bool:
        """Найти последний `CarrierStats`/`DepositFuel` в свежих журналах."""
        snapshot = self._latest_fuel_event(folder, limit=limit)
        if not snapshot:
            return False
        # не затираем более свежее значение из carrier.json более старым из журнала
        saved_ts = _as_float(self.data.get("updated")) or 0.0
        event_ts = snapshot.get("event_ts") or 0.0
        if self.data.get("fuel") is not None and event_ts and saved_ts and event_ts + 1.0 < saved_ts:
            return False
        payload = {
            "id": snapshot.get("id"),
            "callsign": snapshot.get("callsign") or "",
            "name": snapshot.get("name") or "",
            "fuel": snapshot["fuel"],
            "capacity": snapshot.get("capacity"),
            "cargo_used": snapshot.get("cargo_used"),
            "system": snapshot.get("system") or self.data.get("system") or "",
            "address": snapshot.get("address") if snapshot.get("address") is not None else self.data.get("address"),
            "cooldown_until": _as_float(self.data.get("cooldown_until")),
            "updated": time.time(),
        }
        if (
            _as_float(self.data.get("fuel")) == payload["fuel"]
            and _as_float(self.data.get("cargo_used")) == payload["cargo_used"]
            and self.data.get("callsign") == payload["callsign"]
        ):
            return False
        self.data = payload
        self.save()
        return True

    def reconcile_from_journals(self, folder, limit: int = 8) -> bool:
        """Пересчитать тритий по журналу: CarrierStats + прыжки после него.

        Не берём fuel из carrier.json как базу — иначе старые прыжки спишутся
        повторно. Если в журналах нет ни одного Stats/Deposit — False.
        """
        events = self._carrier_timeline(folder, limit=limit)
        if not events:
            return False

        fuel: float | None = None
        cargo_used: float | None = None
        carrier_id = _as_int(self.data.get("id"))
        callsign = str(self.data.get("callsign") or "")
        name = str(self.data.get("name") or "")
        capacity = _as_float(self.data.get("capacity"))
        system = str(self.data.get("system") or "")
        address = _as_int(self.data.get("address"))
        from_pos = None
        positions: dict[int, tuple[float, float, float]] = {}
        pending: dict | None = None
        last_jump_at: float | None = None

        for event in events:
            etype = event.get("event")
            pos = _star_pos(event)
            addr = _as_int(event.get("SystemAddress"))
            if pos and addr is not None:
                positions[addr] = pos

            if etype in ("CarrierStats", "CarrierDepositFuel"):
                cid = _as_int(event.get("CarrierID"))
                if carrier_id is not None and cid is not None and cid != carrier_id:
                    continue
                if etype == "CarrierStats":
                    level = _as_float(event.get("FuelLevel"))
                    used = space_usage_used(event.get("SpaceUsage"))
                    if level is not None:
                        fuel = level
                    if used is not None:
                        cargo_used = used
                    if event.get("Callsign"):
                        callsign = str(event.get("Callsign"))
                    if event.get("Name"):
                        name = str(event.get("Name"))
                    if cid is not None:
                        carrier_id = cid
                    capacity = _as_float(event.get("FuelCapacity")) or capacity
                else:
                    total = _as_float(event.get("Total"))
                    if total is not None:
                        fuel = total
                continue

            if etype == "CarrierJumpRequest":
                cid = _as_int(event.get("CarrierID"))
                if carrier_id is not None and cid is not None and cid != carrier_id:
                    continue
                dest = event.get("SystemName") or event.get("StarSystem")
                pending = {
                    "dest": str(dest) if dest else None,
                    "address": _as_int(event.get("SystemAddress")),
                    "departure": _event_ts(event.get("DepartureTime")) or _event_ts(event.get("timestamp")),
                    "from_system": system,
                    "from_address": address,
                    "from_pos": from_pos or (positions.get(address) if address is not None else None),
                    "fuel": fuel,
                    "cargo_used": cargo_used,
                }
                continue

            if etype == "CarrierJumpCancelled":
                cid = _as_int(event.get("CarrierID"))
                if carrier_id is not None and cid is not None and cid != carrier_id:
                    continue
                pending = None
                continue

            if etype in ("CarrierLocation", "CarrierJump"):
                cid = _as_int(event.get("CarrierID") or event.get("MarketID"))
                if carrier_id is not None and cid is not None and cid != carrier_id:
                    station = str(event.get("StationName") or "").lower()
                    if callsign and station != callsign.lower():
                        continue
                new_system = str(event.get("StarSystem") or "") or system
                new_address = _as_int(event.get("SystemAddress"))
                new_pos = pos or (positions.get(new_address) if new_address is not None else None)
                if pending:
                    dest_ok = False
                    if pending.get("address") is not None and new_address is not None:
                        dest_ok = int(pending["address"]) == int(new_address)
                    elif pending.get("dest") and new_system:
                        dest_ok = pending["dest"].lower() == new_system.lower()
                    moved = False
                    if pending.get("from_address") is not None and new_address is not None:
                        moved = int(pending["from_address"]) != int(new_address)
                    elif pending.get("from_system") and new_system:
                        moved = pending["from_system"].lower() != new_system.lower()
                    if dest_ok or moved:
                        fuel = _apply_pending_jump_fuel(fuel, pending, new_pos, new_address)
                        last_jump_at = _event_ts(event.get("timestamp")) or time.time()
                        pending = None
                system = new_system or system
                if new_address is not None:
                    address = new_address
                if new_pos is not None:
                    from_pos = new_pos
                continue

            # обычные Location/FSDJump — копим координаты и «откуда» для носителя
            if etype in ("Location", "FSDJump") and pos and addr is not None:
                if system and str(event.get("StarSystem") or "").lower() == system.lower():
                    from_pos = pos
                elif address is not None and addr == address:
                    from_pos = pos

        # прыжок уже ушёл по времени, а CarrierLocation ещё не было в журнале
        if pending:
            dep = pending.get("departure")
            if dep is not None and time.time() >= float(dep) + 30.0:
                fuel = _apply_pending_jump_fuel(
                    fuel,
                    pending,
                    positions.get(pending["address"]) if pending.get("address") is not None else None,
                    pending.get("address"),
                )
                last_jump_at = float(dep)
                if pending.get("dest"):
                    system = pending["dest"]
                if pending.get("address") is not None:
                    address = pending["address"]

        if fuel is None:
            return False
        cool = None
        if last_jump_at is not None:
            until = float(last_jump_at) + CARRIER_JUMP_COOLDOWN_SEC
            if until > time.time():
                cool = until
        payload = {
            "id": carrier_id,
            "callsign": callsign,
            "name": name,
            "fuel": float(fuel),
            "capacity": capacity,
            "cargo_used": cargo_used,
            "system": system,
            "address": address,
            "cooldown_until": cool,
            "updated": time.time(),
        }
        same = (
            _as_float(self.data.get("fuel")) == payload["fuel"]
            and _as_float(self.data.get("cargo_used")) == payload["cargo_used"]
            and self.data.get("system") == payload["system"]
            and self.data.get("address") == payload["address"]
            and _as_float(self.data.get("cooldown_until")) == payload["cooldown_until"]
        )
        if same:
            return False
        self.data = payload
        self.save()
        return True

    def _latest_fuel_event(self, folder, limit: int = 6) -> dict | None:
        best: dict | None = None
        best_ts = -1.0
        for path in _journal_paths(folder, limit):
            try:
                with path.open(encoding="utf-8", errors="replace") as handle:
                    for line in handle:
                        if '"CarrierStats"' not in line and '"CarrierDepositFuel"' not in line:
                            continue
                        try:
                            event = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        etype = event.get("event")
                        if etype == "CarrierStats":
                            fuel = _as_float(event.get("FuelLevel"))
                            if fuel is None:
                                continue
                            ts = _event_ts(event.get("timestamp")) or 0.0
                            if ts < best_ts:
                                continue
                            best_ts = ts
                            best = {
                                "fuel": fuel,
                                "capacity": _as_float(event.get("FuelCapacity")),
                                "cargo_used": space_usage_used(event.get("SpaceUsage")),
                                "id": _as_int(event.get("CarrierID")),
                                "callsign": str(event.get("Callsign") or ""),
                                "name": str(event.get("Name") or ""),
                                "event_ts": ts,
                            }
                        elif etype == "CarrierDepositFuel":
                            fuel = _as_float(event.get("Total"))
                            if fuel is None:
                                continue
                            ts = _event_ts(event.get("timestamp")) or 0.0
                            if ts < best_ts:
                                continue
                            best_ts = ts
                            best = {
                                "fuel": fuel,
                                "capacity": None,
                                "cargo_used": best.get("cargo_used") if best else None,
                                "id": _as_int(event.get("CarrierID")),
                                "callsign": (best or {}).get("callsign") or "",
                                "name": (best or {}).get("name") or "",
                                "event_ts": ts,
                            }
            except OSError:
                continue
        return best

    def _carrier_timeline(self, folder, limit: int = 8) -> list[dict]:
        rows: list[tuple[float, int, dict]] = []
        index = 0
        for path in _journal_paths(folder, limit):
            try:
                with path.open(encoding="utf-8", errors="replace") as handle:
                    for line in handle:
                        if not any(
                            marker in line
                            for marker in (
                                '"CarrierStats"',
                                '"CarrierDepositFuel"',
                                '"CarrierJumpRequest"',
                                '"CarrierJumpCancelled"',
                                '"CarrierLocation"',
                                '"CarrierJump"',
                                '"Location"',
                                '"FSDJump"',
                            )
                        ):
                            continue
                        try:
                            event = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        etype = event.get("event")
                        if etype not in {
                            "CarrierStats",
                            "CarrierDepositFuel",
                            "CarrierJumpRequest",
                            "CarrierJumpCancelled",
                            "CarrierLocation",
                            "CarrierJump",
                            "Location",
                            "FSDJump",
                        }:
                            continue
                        # Location/FSDJump без координат для трития не нужны
                        if etype in ("Location", "FSDJump") and _star_pos(event) is None:
                            continue
                        ts = _event_ts(event.get("timestamp")) or 0.0
                        rows.append((ts, index, event))
                        index += 1
            except OSError:
                continue
        rows.sort(key=lambda item: (item[0], item[1]))
        return [event for _ts, _i, event in rows]


def _apply_pending_jump_fuel(fuel, pending: dict, to_pos, to_address) -> float | None:
    """Списать тритий за pending-прыжок, если Stats ещё не обновил остаток."""
    snapshot = _as_float(pending.get("fuel"))
    cargo = _as_float(pending.get("cargo_used"))
    if snapshot is None or cargo is None:
        return fuel
    # CarrierStats после прыжка уже дал верный FuelLevel — повторно не трогаем
    if fuel is not None and abs(float(fuel) - snapshot) > 0.5:
        return fuel
    cost = _jump_cost_between(
        pending.get("from_pos"),
        pending.get("from_address"),
        to_pos,
        to_address if to_address is not None else pending.get("address"),
        cargo,
        snapshot,
    )
    if cost is None:
        return fuel if fuel is not None else snapshot
    return max(0.0, snapshot - cost)


def _jump_cost_between(
    from_pos,
    from_address: int | None,
    to_pos,
    to_address: int | None,
    cargo_used: float,
    fuel: float,
) -> int | None:
    start = from_pos or galaxy.id64_position(from_address)
    end = to_pos or galaxy.id64_position(to_address)
    if not start or not end:
        return None
    return jump_tritium_cost(math.dist(start, end), cargo_used, fuel)


def _journal_paths(folder, limit: int = 6) -> list[Path]:
    try:
        files = sorted(
            Path(str(folder)).glob("Journal.*.log"),
            key=lambda item: item.stat().st_mtime,
            reverse=True,
        )
    except OSError:
        return []
    return files[: max(1, int(limit))]


def _star_pos(event: dict) -> tuple[float, float, float] | None:
    pos = event.get("StarPos")
    if isinstance(pos, (list, tuple)) and len(pos) == 3:
        try:
            return (float(pos[0]), float(pos[1]), float(pos[2]))
        except (TypeError, ValueError):
            return None
    return None


def _event_ts(value) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text).timestamp()
    except ValueError:
        return None


def _as_float(value) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _as_int(value) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None
