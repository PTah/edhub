# Created by nc.ai 1.2.15 on Papasha 2026-11-21 11:43:56
"""Последний известный тритий в отсеке носителя — переживает перезапуск.

Журнал отдаёт остаток топлива только в событии `CarrierStats` (и в
`CarrierDepositFuel`), а оно появляется лишь когда игрок откроет управление
авианосцем. В новом журнале такого события нет — поэтому раньше остаток трития
пропадал и в шапке «Сводки», и в верхнем дашборде. Теперь последнее известное
значение лежит в `carrier.json`, а при первом запуске ищется в свежих журналах.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from . import config


class CarrierFuelStore:
    """`carrier.json`: id/позывной/остаток трития/ёмкость и время обновления."""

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
        payload = {
            "id": _as_int(getattr(carrier, "carrier_id", None)),
            "callsign": str(getattr(carrier, "callsign", "") or ""),
            "name": str(getattr(carrier, "name", "") or ""),
            "fuel": float(fuel),
            "capacity": _as_float(getattr(carrier, "fuel_capacity", None)),
            "updated": time.time(),
        }
        same = (
            _as_float(self.data.get("fuel")) == payload["fuel"]
            and _as_float(self.data.get("capacity")) == payload["capacity"]
            and self.data.get("callsign") == payload["callsign"]
        )
        if same:
            return False
        self.data = payload
        self.save()
        return True

    def seed(self, carrier) -> bool:
        """Подставить сохранённый остаток, если игра его ещё не рассказала."""
        fuel = self.data.get("fuel")
        if fuel is None:
            return False
        if getattr(carrier, "fuel_level", None) is not None:
            return False
        saved_id = _as_int(self.data.get("id"))
        carrier_id = _as_int(getattr(carrier, "carrier_id", None))
        if saved_id is not None and carrier_id is not None and saved_id != carrier_id:
            return False  # это чужой/старый носитель
        carrier.fuel_level = float(fuel)
        if self.data.get("capacity"):
            carrier.fuel_capacity = float(self.data["capacity"])
        if not getattr(carrier, "carrier_id", None) and saved_id is not None:
            carrier.carrier_id = saved_id
        if not getattr(carrier, "callsign", None) and self.data.get("callsign"):
            carrier.callsign = self.data["callsign"]
        if not getattr(carrier, "name", None) and self.data.get("name"):
            carrier.name = self.data["name"]
        return True

    def find_in_journals(self, folder, limit: int = 6) -> bool:
        """Найти последний `CarrierStats` в свежих журналах (для первого запуска)."""
        if self.data.get("fuel") is not None:
            return False
        try:
            files = sorted(
                Path(str(folder)).glob("Journal.*.log"),
                key=lambda item: item.stat().st_mtime,
                reverse=True,
            )
        except OSError:
            return False
        for path in files[: max(1, int(limit))]:
            found = self._scan_file(path)
            if found:
                return True
        return False

    def _scan_file(self, path: Path) -> bool:
        try:
            with path.open(encoding="utf-8", errors="replace") as handle:
                for line in handle:
                    if '"CarrierStats"' not in line:
                        continue
                    try:
                        event = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    fuel = _as_float(event.get("FuelLevel"))
                    if fuel is None:
                        continue
                    self.data = {
                        "id": _as_int(event.get("CarrierID")),
                        "callsign": str(event.get("Callsign") or ""),
                        "name": str(event.get("Name") or ""),
                        "fuel": fuel,
                        "capacity": _as_float(event.get("FuelCapacity")),
                        "updated": time.time(),
                    }
                    self.save()
                    return True
        except OSError:
            return False
        return False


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
