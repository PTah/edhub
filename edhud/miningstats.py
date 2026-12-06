# Created by nc.ai 1.2.15 on Papasha 2026-11-15 17:00:23
"""Счётчики добычи за сессию: качество камня, выработка, трюм, залежи Rhino.

Потоки журнала:
* `ProspectedAsteroid` — состав астероида (`Materials[].Proportion` в %);
* `MiningRefined` — 1 т в трюм; в SRV с lat/lon → точка залежи (как идея
  StratumScan, но без OCR: товар узнаём только после копки);
* `Cargo` / `MarketSell` — трюм и продажи.

Формулы кольцевой добычи — из EDMC Mining Analytics / Mining Analyser.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field

from . import mining

# Соседние MiningRefined одного ресурса на одном теле склеиваются в одну залежь.
DEPOSIT_MERGE_M = 200.0

# Окно привязки элемента к добытому минералу, секунды. Игра не связывает
# `MaterialCollected` с конкретной залежью, поэтому остаётся только близость
# по времени внутри одного сеанса копки. 2 с — как в StratumScan/
# PlanetarySurvey: тоньше окно рвётся на лагах, шире — цепляет соседнюю тонну.
MATERIAL_WINDOW_SEC = 2.0

# После этих событий связь «минерал ↔ элемент» заведомо рвётся: игрок сменил
# сеанс копки, планету или систему, либо вышел из игры.
MINING_SESSION_BREAKS: frozenset[str] = frozenset(
    {
        "LoadGame",
        "Shutdown",
        "Died",
        "Resurrect",
        "FSDJump",
        "CarrierJump",
        "SupercruiseEntry",
        "Liftoff",
        "DockSRV",
        "Embark",
        "Disembark",
    }
)
# События, означающие «ТРП на поверхности» / «ТРП больше не на поверхности».
SRV_LAUNCH = frozenset({"LaunchSRV"})
SRV_DISEMBARK: frozenset[str] = frozenset(
    {"DockSRV", "Embark", "Disembark", "Shutdown", "Died", "Resurrect", "FSDJump", "SupercruiseEntry", "Liftoff", "LoadGame"}
)


@dataclass
class Rock:
    """Один проспект: состав камня и доля целевого минерала."""

    target: str = ""
    share: float = 0.0
    content: str = ""  # High / Medium / Low — «богатство» камня из журнала
    motherlode: bool = False
    remaining: float | None = None
    materials: dict[str, float] = field(default_factory=dict)
    ts: float = 0.0
    body: str = ""


@dataclass
class SurfaceDeposit:
    """Залежь на поверхности: ресурс + координаты из Status при MiningRefined в SRV."""

    system: str
    body: str
    resource: str
    lat: float
    lon: float
    tons: int = 1
    body_id: int | None = None
    radius_m: float = 0.0
    ts: float = 0.0
    # время первой тонны у этой залежи: разница с ts даёт «сколько копали»
    first_ts: float = 0.0
    # сколько тонн уже уехало в постоянную базу (deposits.DepositStore),
    # чтобы тик не записывал одни и те же тонны по второму разу
    absorbed: int = 0

    def minutes(self) -> float:
        """Сколько минут заняла залежь (0 — если время не набралось)."""
        if not self.first_ts or not self.ts or self.ts <= self.first_ts:
            return 0.0
        return (self.ts - self.first_ts) / 60.0

    def tons_per_min(self) -> float:
        """Тонн в минуту по этой залежи; 0 — данных мало."""
        minutes = self.minutes()
        if self.tons < 2 or minutes < 0.5:
            return 0.0
        return self.tons / minutes


class MiningMetrics:
    """Живые метрики добычи. Живут в `GameState.mining`, сбрасываются на новый вход."""

    def __init__(self, target: str = "") -> None:
        self.target = target
        self.reset()

    # ------------------------------------------------------------ состояние
    def reset(self) -> None:
        self.prospected = 0  # сколько камней проспектировали в сессии
        self.motherlodes = 0
        self.already_mined = 0
        self.share_sum = 0.0
        self.share_count = 0  # камни, где целевой минерал вообще был
        self.best_share = 0.0
        self.pure_rocks = 0  # камни, где целевого минерала > 50%
        self.last_rock: Rock | None = None
        self.history_limit = 40
        self.history: list[Rock] = []
        self.refined: dict[str, int] = {}  # MiningRefined: минерал → тонны
        self.cargo: int = 0  # Cargo.Count — занято в трюме
        self.cargo_items: dict[str, int] = {}
        self.sold: dict[str, int] = {}  # MarketSell по минералам
        self.sold_cr: int = 0
        self.deposits: list[SurfaceDeposit] = []
        self.surface_tons: int = 0  # тонны с поверхности (SRV / Rhino)
        self.started: float = 0.0
        self.last_event_ts: float = 0.0
        # статистика «минерал × элемент»: сеанс копки и добытое в нём
        self.session_seq: int = 0
        self.aboard_srv: bool = False
        # сеанс → [(время, минерал)] и собранное сырьё того же сеанса
        self._mined_by_session: dict[int, list[tuple[float, str]]] = {}
        self._elements: dict[str, dict[str, int]] = {}
        self.elements_ambiguous: int = 0
        self.elements_unmatched: int = 0

    @property
    def elements(self) -> dict[str, dict[str, int]]:
        """«минерал → {элемент: штук}» — привязка по времени, не данные игры.

        Копия, чтобы UI не мог испортить счётчики сеанса.
        """
        return {mineral: dict(items) for mineral, items in self._elements.items()}

    # --------------------------------------------------------------- приём
    def apply(self, event: dict, now: float | None = None, *, surface: dict | None = None) -> bool:
        """Разобрать событие журнала. True — что-то поменялось для HUD."""
        name = str(event.get("event") or "")
        now = now or time.time()
        if name == "ProspectedAsteroid":
            return self._on_prospected(event, now)
        if name == "MiningRefined":
            return self._on_refined(event, now, surface=surface)
        if name == "MaterialCollected":
            return self._on_material(event, now)
        if name == "Cargo":
            return self._on_cargo(event, now)
        if name == "MarketSell":
            return self._on_sell(event, now)
        if name in ("LoadGame", "Fileheader"):
            self.reset()
            return True
        return False

    def boundary(self, event_name: str) -> None:
        """Граница сеанса копки: дальше связывать минерал с элементом нельзя.

        Вызывается из `GameState.apply` на переходах, после которых залежь,
        к которой относится `MiningRefined`, уже не та: вход в игру, взлёт,
        посадка ТРП в корабль, выход, прыжок, смерть.
        """
        name = str(event_name or "")
        if name == "LaunchSRV":
            self.aboard_srv = True
        elif name in SRV_DISEMBARK:
            self.aboard_srv = False
        if name in MINING_SESSION_BREAKS:
            self.session_seq += 1

    def _on_prospected(self, event: dict, now: float) -> bool:
        materials: dict[str, float] = {}
        for item in event.get("Materials") or []:
            if not isinstance(item, dict):
                continue
            label = _material_name(item)
            if not label:
                continue
            try:
                proportion = float(item.get("Proportion") or 0.0)
            except (TypeError, ValueError):
                continue
            materials[label] = max(materials.get(label, 0.0), proportion)

        target = self.target or _best_material(materials)
        share = 0.0
        for label, proportion in materials.items():
            if label.lower() == (target or "").lower():
                share = proportion
                target = label
                break

        remaining = event.get("Remaining")
        try:
            remaining_value: float | None = float(remaining) if remaining is not None else None
        except (TypeError, ValueError):
            remaining_value = None

        rock = Rock(
            target=target,
            share=share,
            content=str(event.get("Content_Localised") or event.get("Content") or ""),
            motherlode=bool(event.get("Motherlode")),
            remaining=remaining_value,
            materials=materials,
            ts=now,
            body=str(event.get("Body") or ""),
        )
        self.prospected += 1
        if rock.motherlode:
            self.motherlodes += 1
        if remaining_value is not None and remaining_value < 100:
            self.already_mined += 1
        if share > 0:
            self.share_sum += share
            self.share_count += 1
            self.best_share = max(self.best_share, share)
            if share > 50:
                self.pure_rocks += 1
        self.last_rock = rock
        self.history.append(rock)
        del self.history[: max(0, len(self.history) - self.history_limit)]
        self.last_event_ts = now
        return True

    def _on_refined(self, event: dict, now: float, *, surface: dict | None = None) -> bool:
        label = _material_name(event) or "?"
        self.refined[label] = self.refined.get(label, 0) + 1
        # тонна в сеансе: по ней потом ищется пара для `MaterialCollected`
        self._mined_by_session.setdefault(self.session_seq, []).append((now, label))
        if surface:
            self._note_surface_deposit(label, surface, now)
        self.last_event_ts = now
        return True

    def _on_material(self, event: dict, now: float) -> bool:
        """`MaterialCollected` (только Raw): запомнить и связать с минералом.

        Игра не даёт ссылки на залежь, поэтому элемент приписывается минералу,
        если в пределах `MATERIAL_WINDOW_SEC` в том же сеансе добывался ровно
        один минерал. Несколько кандидатов — счётчик «неоднозначных», ноль
        кандидатов — «без пары»; выдумывать связь нельзя, иначе матрица
        «минерал × элемент» начнёт врать.
        """
        if str(event.get("Category") or "").strip().lower() != "raw":
            return False
        key = mining.material_canonical(event.get("Name"))
        try:
            count = int(event.get("Count") or 0)
        except (TypeError, ValueError):
            return False
        if not key or count <= 0:
            return False
        mined = self._mined_by_session.get(self.session_seq) or []
        nearby = [
            (ts, mineral)
            for ts, mineral in mined
            if abs(ts - now) <= MATERIAL_WINDOW_SEC
        ]
        candidates = {mineral for _ts, mineral in nearby}
        if len(candidates) == 1:
            mineral = candidates.pop()
            bucket = self._elements.setdefault(mineral, {})
            bucket[key] = bucket.get(key, 0) + count
        elif candidates:
            self.elements_ambiguous += count
        else:
            self.elements_unmatched += count
        self.last_event_ts = now
        return True

    def _note_surface_deposit(self, resource: str, surface: dict, now: float) -> None:
        """Привязать тонну к залежи по lat/lon (склейка в радиусе DEPOSIT_MERGE_M)."""
        try:
            lat = float(surface["lat"])
            lon = float(surface["lon"])
        except (KeyError, TypeError, ValueError):
            return
        try:
            radius = float(surface.get("radius") or 0.0)
        except (TypeError, ValueError):
            radius = 0.0
        system = str(surface.get("system") or "").strip()
        body = str(surface.get("body") or "").strip()
        body_id = surface.get("body_id")
        try:
            body_id_int = int(body_id) if body_id is not None else None
        except (TypeError, ValueError):
            body_id_int = None

        self.surface_tons += 1
        for deposit in self.deposits:
            if deposit.resource.casefold() != resource.casefold():
                continue
            if body_id_int is not None and deposit.body_id is not None and body_id_int != deposit.body_id:
                continue
            if body and deposit.body and body.casefold() != deposit.body.casefold():
                continue
            R = radius or deposit.radius_m or 6_371_000.0
            if surface_distance_m(deposit.lat, deposit.lon, lat, lon, R) <= DEPOSIT_MERGE_M:
                deposit.tons += 1
                deposit.ts = now
                if not deposit.first_ts:
                    deposit.first_ts = now
                # уточняем центр средним (достаточно для сессии)
                n = deposit.tons
                deposit.lat = deposit.lat + (lat - deposit.lat) / n
                deposit.lon = deposit.lon + (lon - deposit.lon) / n
                if radius > 0:
                    deposit.radius_m = radius
                return

        self.deposits.append(
            SurfaceDeposit(
                system=system,
                body=body,
                resource=resource,
                lat=lat,
                lon=lon,
                tons=1,
                body_id=body_id_int,
                radius_m=radius,
                ts=now,
                first_ts=now,
            )
        )

    def _on_cargo(self, event: dict, now: float) -> bool:
        try:
            self.cargo = int(event.get("Count") or 0)
        except (TypeError, ValueError):
            self.cargo = 0
        items: dict[str, int] = {}
        for item in event.get("Inventory") or []:
            if not isinstance(item, dict):
                continue
            label = _material_name(item)
            if not label:
                continue
            try:
                items[label] = int(item.get("Count") or 0)
            except (TypeError, ValueError):
                continue
        self.cargo_items = items
        self.last_event_ts = now
        return True

    def _on_sell(self, event: dict, now: float) -> bool:
        label = _material_name(event)
        try:
            count = int(event.get("Count") or 0)
            total = int(event.get("TotalSale") or 0)
        except (TypeError, ValueError):
            return False
        if label and count > 0:
            self.sold[label] = self.sold.get(label, 0) + count
        self.sold_cr += max(0, total)
        self.last_event_ts = now
        return True

    # ------------------------------------------------------------- величины
    @property
    def avg_share(self) -> float:
        """Средний процент целевого минерала по камням, где он встретился."""
        if not self.share_count:
            return 0.0
        return self.share_sum / self.share_count

    @property
    def refined_total(self) -> int:
        return sum(self.refined.values())

    @property
    def hours(self) -> float:
        if not self.started:
            return 0.0
        return max(0.0, (self.last_event_ts or time.time()) - self.started) / 3600.0

    @property
    def tons_per_hour(self) -> float:
        hours = self.hours
        if hours <= 0:
            return 0.0
        return self.refined_total / hours

    def batch_value(self, price_index=None) -> int:
        """Сколько стоит трюм (по живому индексу цен, иначе по средним)."""
        return _hold_value(self.cargo_items or {name: count for name, count in self.refined.items()}, price_index)

    def surface_hold(self) -> dict[str, int]:
        """Тонны по ресурсам с залежей поверхности."""
        hold: dict[str, int] = {}
        for deposit in self.deposits:
            hold[deposit.resource] = hold.get(deposit.resource, 0) + int(deposit.tons)
        return hold

    def surface_value(self, price_index=None) -> int:
        """Оценка добытого на поверхности (рынок или galactic average)."""
        return _hold_value(self.surface_hold(), price_index)

    def has_data(self) -> bool:
        return bool(self.prospected or self.refined_total or self.cargo or self.deposits)

    def hud_text(self, now: float | None = None, price_index=None) -> str:
        """Строка для верхнего HUD: кольца и/или Rhino-сессия."""
        from .i18n import t
        from . import values

        if not self.has_data():
            return ""
        parts: list[str] = []
        if self.deposits:
            top = max(self.deposits, key=lambda item: (item.tons, item.resource.lower()))
            parts.append(t("mining.hud_deposits", n=len(self.deposits)))
            parts.append(f"{top.resource} ×{top.tons}")
            if self.surface_tons:
                parts.append(t("mining.hud_surface_tons", n=self.surface_tons))
            worth = self.surface_value(price_index)
            if worth > 0:
                parts.append(t("mining.hud_worth", value=values.credits(worth)))
            rate = self.tons_per_hour
            if rate > 0 and self.surface_tons:
                parts.append(t("mining.hud_tph", rate=f"{rate:.0f}"))
            return " · ".join(parts)

        rock = self.last_rock
        if rock is not None and rock.target:
            parts.append(f"{rock.target} {rock.share:.0f}%")
        if self.share_count >= 2:
            parts.append(t("mining.hud_avg", pct=f"{self.avg_share:.0f}"))
        if self.prospected:
            parts.append(t("mining.hud_rocks", n=self.prospected))
        if self.best_share > 0:
            parts.append(t("mining.hud_best", pct=f"{self.best_share:.0f}"))
        if self.refined_total:
            parts.append(t("mining.hud_tons", n=self.refined_total))
            rate = self.tons_per_hour
            if rate > 0:
                parts.append(t("mining.hud_tph", rate=f"{rate:.0f}"))
        if self.cargo:
            parts.append(t("mining.hud_cargo", n=self.cargo))
        if self.motherlodes:
            parts.append(t("mining.hud_motherlodes", n=self.motherlodes))
        return " · ".join(parts)

    def session_text(self, price_index=None) -> str:
        """Подробнее для вкладки «Добыча»: залежи + оценка."""
        from .i18n import t
        from . import values

        base = self.hud_text(price_index=price_index)
        if not self.deposits:
            return base
        lines = [base] if base else []
        ranked = sorted(self.deposits, key=lambda item: (-item.tons, item.resource.lower()))
        for deposit in ranked[:6]:
            lines.append(
                t(
                    "mining.deposit_line",
                    resource=deposit.resource,
                    tons=deposit.tons,
                    lat=f"{deposit.lat:.4f}",
                    lon=f"{deposit.lon:.4f}",
                    body=deposit.body or "—",
                )
            )
        worth = self.surface_value(price_index)
        if worth > 0:
            lines.append(t("mining.surface_worth", value=values.credits(worth)))
        return " · ".join(lines) if len(lines) == 1 else " | ".join(lines)


def element_columns(order: dict[tuple[int, int], str] | None = None) -> list[tuple[str, int]]:
    """Колонки матрицы: `(элемент, грейд)` в порядке обмена Material Trader.

    `order` — переопределение `{(линия, грейд): имя}`; по умолчанию порядок
    берётся из `mining.RAW_MATERIAL_LINES`.
    """
    if order is None:
        rows: list[tuple[str, int]] = []
        for _line, items in enumerate(mining.RAW_MATERIAL_LINES):
            rows.extend((name, grade) for grade, name in enumerate(items, start=1))
        return rows
    return [(name, grade) for (_line, grade), name in sorted(order.items())]


def element_matrix(
    elements: dict[str, dict[str, int]] | None,
    tonnes: dict[str, int] | None = None,
    *,
    columns: list[tuple[str, int]] | None = None,
    sort_by: str = "tons",
    descending: bool = True,
) -> tuple[list[tuple[str, int, list[int]]], tuple[str, int, list[int]] | None]:
    """Строки таблицы «добыто минерала × какие элементы с ним падали».

    Возвращает `(rows, total)`: строка — `(минерал, тонн, [штук по колонкам])`,
    `total` — сумма внизу. Тонны берутся из `refined`, поэтому минерал без
    привязанных элементов тоже попадает в таблицу — с нулями.
    """
    cols = columns
    if cols is None:
        cols = element_columns()
    tonnes_map = dict(tonnes or {})
    data = elements or {}
    names = set(tonnes_map) | set(data)
    rows: list[tuple[str, int, list[int]]] = []
    for mineral in names:
        per = data.get(mineral) or {}
        tons = int(tonnes_map.get(mineral, 0) or 0)
        values = [int(per.get(name, 0) or 0) for name, _grade in cols]
        if tons <= 0 and not any(values):
            continue
        rows.append((mineral, tons, values))
    if sort_by == "name":
        rows.sort(key=lambda row: row[0].casefold(), reverse=descending)
    else:
        index = next((i for i, (name, _g) in enumerate(cols) if name == sort_by), None)
        if index is None:
            rows.sort(key=lambda row: (row[1], sum(row[2])), reverse=descending)
        else:
            rows.sort(key=lambda row: (row[2][index], row[1]), reverse=descending)
    total: tuple[str, int, list[int]] | None = None
    if rows:
        total = (
            "",
            sum(row[1] for row in rows),
            [sum(row[2][i] for row in rows) for i in range(len(cols))],
        )
    return rows, total


def surface_distance_m(lat1: float, lon1: float, lat2: float, lon2: float, radius_m: float) -> float:
    """Расстояние по сфере планеты, метры."""
    if radius_m <= 0:
        radius_m = 6_371_000.0
    a, b = map(math.radians, (lat1, lat2))
    dlat = b - a
    dlon = math.radians((lon2 - lon1 + 180) % 360 - 180)
    h = math.sin(dlat / 2) ** 2 + math.cos(a) * math.cos(b) * math.sin(dlon / 2) ** 2
    return 2 * radius_m * math.asin(math.sqrt(max(0.0, min(1.0, h))))


def _material_name(item: dict) -> str:
    """Имя материала из журнала: `Type_Localised` / `Name_Localised` → человеческий вид."""
    for key in ("Name_Localised", "Type_Localised", "Name", "Type"):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            return _clean_name(value)
    return ""


def _clean_name(value: str) -> str:
    text = value.strip()
    if text.startswith("$") and text.endswith(";"):
        text = text[1:-1]
        for prefix in ("Codex_Ent_", "SAA_SignalType_"):
            if text.startswith(prefix):
                text = text[len(prefix) :]
        # игра пишет и `_Name`, и `_name` — регистр зависит от типа записи
        lower = text.lower()
        for suffix in ("_name", "_localised"):
            if lower.endswith(suffix):
                text = text[: -len(suffix)]
                break
        text = text.replace("_", " ")
    # для сырья есть точная таблица: `lead` → `Lead`, `sulfur` → `Sulphur`
    raw = mining.material_canonical(text)
    if mining.material_grade(raw):
        return raw
    return mining.canonical_mineral(text)


def _best_material(materials: dict[str, float]) -> str:
    """Самый дорогой минерал камня — если целевой не выбран явно."""
    if not materials:
        return ""
    return max(materials, key=lambda name: mining.hotspot_avg_price(name))


def _hold_value(hold: dict[str, int], price_index=None) -> int:
    total = 0
    for name, count in (hold or {}).items():
        if count <= 0:
            continue
        price = 0
        if price_index is not None:
            quote = price_index.best(name)
            if quote is not None:
                price = int(quote.price)
        if price <= 0:
            price = mining.hotspot_avg_price(name)
        total += price * int(count)
    return total
