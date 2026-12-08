# Created by nc.ai 1.2.15 on Papasha 2026-11-15 12:13:50
"""Вкладка «Добыча»: планетарные точки добычи и кольца с ценами.

Два источника строк:

* локальный — тела текущей системы из журнала (`mining_locations` / PML для
  Rhino, `geo_signals`, `hotspots`, `materials`);
* внешний — Spansh (`miningsearch`), поиск тел в радиусе от текущей системы
  по материалу поверхности.

Выручка считается по индексу цен (`prices.MarketIndex`), а если рынок ещё не
видели — по средней цене из `mining.HOTSPOT_AVG_PRICE_CR` (она помечается ≈).
"""
from __future__ import annotations

import threading
import time
import tkinter as tk
from dataclasses import dataclass, field
from tkinter import font as tkfont
from tkinter import ttk

from . import hotspots, mining, miningsearch, sellstations, values
from .i18n import t

COLUMNS: tuple[tuple[str, str, int, str], ...] = (
    ("system", "col.system", 150, "w"),
    ("body", "col.name", 190, "w"),
    ("subtype", "col.type", 130, "w"),
    ("sites", "col.sites", 170, "w"),
    ("material", "col.material", 120, "w"),
    ("share", "col.share", 70, "e"),
    ("ly", "col.ly_short", 70, "e"),
    ("ls", "col.dist", 80, "e"),
    ("minerals", "col.minerals", 200, "w"),
    ("density", "col.density", 80, "e"),
    ("deposits", "col.deposits", 150, "w"),
    ("price", "col.price", 110, "e"),
)


@dataclass
class MiningRow:
    """Строка таблицы: либо планетарная точка добычи, либо кольцо."""

    system: str
    body: str
    subtype: str = ""
    sites: str = ""
    material: str = ""
    share: float = 0.0
    distance_ly: float | None = None
    distance_ls: float | None = None
    rings: str = ""
    price: int = 0
    price_exact: bool = False
    density: float | None = None
    hotspots: dict[str, int] = field(default_factory=dict)
    body_id: int | None = None
    address: int | None = None
    planet_class: str | None = None
    pml_count: int = 0  # Planetary Mining Location (Rhino)
    kind: str = ""  # pml | geo | ring
    origin: str = "here"  # here | db | spansh
    # свои залежи этого тела из deposits.json: «Aluminium ×12 · 1.4 т/мин»
    deposits: str = ""
    deposit_points: int = 0
    deposit_rate: float = 0.0

    def sort_key(self, column: str):
        if column == "share":
            return self.share
        if column == "ly":
            return self.distance_ly if self.distance_ly is not None else 9e9
        if column == "ls":
            return self.distance_ls if self.distance_ls is not None else 9e9
        if column == "density":
            return self.density if self.density is not None else -1.0
        if column == "deposits":
            return (self.deposit_rate, self.deposit_points)
        if column == "price":
            return self.price
        return str(self.cells()[COLUMNS_INDEX.get(column, 1)]).lower()

    def cells(self) -> tuple[str, ...]:
        share = f"{self.share:.1f}%" if self.share > 0 else "—"
        ly = f"{self.distance_ly:.1f}" if self.distance_ly else "—"
        ls = f"{int(self.distance_ls):,}".replace(",", " ") if self.distance_ls else "—"
        if self.price > 0:
            price = f"{'≈' if not self.price_exact else ''}{self.price:,}".replace(",", " ")
        else:
            price = "—"
        method = mining.mineral_method(self.material)
        material = f"{self.material} · {t('mining.method_core' if method == 'core' else 'mining.method_laser')}" if (self.material and method) else (self.material or "—")
        return (
            self.system,
            self.body,
            self.subtype or "—",
            self.sites or "—",
            material,
            share,
            ly,
            ls,
            self.rings or "—",
            f"{self.density:.2f}" if self.density else "—",
            self.deposits or "—",
            price,
        )


COLUMNS_INDEX = {key: index for index, (key, _title, _w, _a) in enumerate(COLUMNS)}

KIND_ALL = ""
KIND_PML = "pml"
KIND_GEO = "geo"
KIND_RING = "ring"

# материалы для выпадающего списка: сначала редкие
MATERIAL_CHOICES: tuple[str, ...] = tuple(
    name
    for name, _grade in sorted(
        mining.RAW_MATERIAL_GRADE.items(),
        key=lambda item: (-item[1], item[0].lower()),
    )
)


def filter_rows_by_kind(rows: list[MiningRow], kind: str | None) -> list[MiningRow]:
    """Оставить только PML / геологию / кольца; пустой kind — всё."""
    want = (kind or "").strip()
    if not want:
        return list(rows)
    return [row for row in rows if row.kind == want]


def rows_from_spansh(
    hits: list,
    price_index=None,
    material: str | None = None,
) -> list[MiningRow]:
    """Строки из базы Spansh: кольца с известным составом и координатами системы."""
    rows: list[MiningRow] = []
    want = (material or "").strip()
    for hit in hits:
        if want and not any(name.lower() == want.lower() for name in hit.hotspots):
            continue
        name, price, exact = (
            _material_quote(want, price_index) if want else _best_hotspot(hit.hotspots, price_index)
        )
        rows.append(
            MiningRow(
                system=hit.system,
                body=hit.body,
                subtype=hit.kind or "",
                sites=_sites_label(sum(hit.hotspots.values()), hit.reserve),
                material=name,
                distance_ly=hit.distance_ly,
                rings=mining.format_hotspots(hit.hotspots),
                price=price,
                price_exact=exact,
                hotspots=dict(hit.hotspots),
                address=hit.address,
                density=hit.density,
                planet_class=hit.kind,
                kind=KIND_RING,
                origin="spansh",
            )
        )
    return rows


def _sites_label(count: int, reserve: str | None = None) -> str:
    """«хотспоты ×3 · Pristine» — сколько и насколько богатое кольцо."""
    label = t("mining.ring_sites", n=count)
    return f"{label} · {reserve}" if reserve else label


def _top_point(points, price_index=None):
    """Самая выгодная залежь: больше денег в минуту, затем тонн."""
    rows = list(points or [])
    if not rows:
        return None
    return max(rows, key=lambda point: (point.cr_per_min(price_index), int(point.tons), -point.lat))


def deposits_label(points, price_index=None, limit: int = 2) -> tuple[str, int]:
    """«Aluminium ×12 · 1.4 т/мин» по своим залежам тела: подпись и число точек.

    Пустой список — пустая подпись (колонка покажет «—»).
    """
    rows = list(points or [])
    if not rows:
        return "", 0
    ranked = sorted(rows, key=lambda point: (-point.cr_per_min(price_index), -point.tons))
    chunks: list[str] = []
    for point in ranked[: max(1, int(limit))]:
        rate = point.tons_per_min()
        if rate > 0:
            chunks.append(
                t(
                    "mining.deposits_route_short",
                    resource=point.resource,
                    tons=point.tons,
                    rate=t("mining.deposits_rate", rate=f"{rate:.1f} {t('mining.unit_tpm')}"),
                )
            )
        else:
            chunks.append(f"{point.resource} ×{point.tons}")
    more = len(ranked) - max(1, int(limit))
    if more > 0:
        chunks.append(f"+{more}")
    return " · ".join(chunks), len(rows)


def _deposit_cells(points, price_index=None) -> tuple[str, int, float]:
    """Колонка «Залежи»: подпись, число точек и выработка лучшей из них (т/мин)."""
    rows = list(points or [])
    if not rows:
        return "", 0, 0.0
    label, count = deposits_label(rows, price_index)
    top = _top_point(rows, price_index)
    return label, count, float(top.tons_per_min()) if top is not None else 0.0


def _best_deposit_guide(hit) -> str:
    """«курс 137°, 2.4 км» до лучшей залежи тела (пусто, если некуда вести)."""
    if hit is None or hit.point is None:
        return ""
    if hit.distance_m is None:
        return ""
    if hit.bearing is None:
        return _format_meters(hit.distance_m)
    return f"{hit.bearing:.0f}°, {_format_meters(hit.distance_m)}"


def _format_meters(meters: float) -> str:
    if meters >= 1000:
        return f"{meters / 1000:.1f} {t('unit.km')}"
    return f"{meters:.0f} {t('unit.m')}"


def _planet_class_rank(planet_class: str | None) -> int:
    """Меньше — лучше для Rhino: metal/rocky выше icy/water."""
    text = (planet_class or "").lower()
    if "metal" in text:
        return 0
    if "rocky" in text:
        return 1
    if "water" in text:
        return 3
    if "icy" in text or "ice" in text:
        return 4
    return 2


def _rows_sort_key(row: MiningRow) -> tuple:
    """Сначала больше PML, затем rocky/metal, surface раньше колец."""
    return (
        -int(row.pml_count or 0),
        _planet_class_rank(row.planet_class or row.subtype),
        0 if not row.hotspots else 1,
        row.system.lower(),
        row.body.lower(),
    )


def ring_hint(ring_types, reserve: str | None = None, density: float | None = None) -> str:
    """«Icy · Pristine · плотн. 10.01 — ядро: …, лазер: …» — что копать в кольце."""
    kinds = mining.ring_kinds(ring_types)
    if not kinds:
        return ""
    parts = [" · ".join(kinds)]
    if reserve:
        parts.append(reserve)
    if density:
        parts.append(t("mining.density_short", value=f"{density:.2f}"))
    head = " · ".join(parts)
    table = mining.ring_minerals(ring_types)
    chunks: list[str] = []
    for method, key in ((mining.METHOD_CORE, "mining.method_core"), (mining.METHOD_LASER, "mining.method_laser")):
        names = [name for name in table.get(method, []) if mining.is_high_value(name)][:3]
        if not names:
            names = table.get(method, [])[:3]
        if names:
            chunks.append(f"{t(key)}: {', '.join(names)}")
    body = "; ".join(chunks)
    return f"{head} — {body}" if body else head


def best_sell_hint(price_index, material: str | None, origin=None, jump_range: float | None = None) -> str:
    """«лучший сбыт: <станция> (<система>) — 1 200 000 cr · 45 ly · 3 прыж.»."""
    if price_index is None or not material:
        return ""
    choice = sellstations.best_sell(price_index, material, origin, jump_range)
    if choice is None:
        return ""
    return t("mining.best_sell_full", where=f"{choice.station} ({choice.system})", price=values.credits(choice.price),
             distance=(f"{choice.distance_ly:.0f} ly" if choice.distance_ly is not None else "—"),
             jumps=(str(choice.jumps) if choice.jumps else "—"))


def rows_from_state(state, price_index=None, material: str | None = None, deposit_store=None) -> list[MiningRow]:
    """Тела текущей системы: PML (Rhino), геология и кольца с хотспотами."""
    rows: list[MiningRow] = []
    system = state.system.name or ""
    want = (material or "").strip()
    for body in (state.system.bodies or {}).values():
        if getattr(body, "is_star", False):
            continue
        share_of: dict[str, float] = dict(getattr(body, "materials", {}) or {})
        body_hotspots: dict[str, int] = dict(getattr(body, "hotspots", {}) or {})
        planet_class = getattr(body, "planet_class", None)
        pml = getattr(body, "mining_locations", None)
        # свои залежи поверхности: состав известен только по факту копки,
        # поэтому фильтр материала к этой колонке применяем отдельно
        own = []
        if deposit_store is not None:
            own = deposit_store.for_body(getattr(body, "body_id", None), getattr(body, "name", "") or "")
            if want:
                own = [point for point in own if point.resource.casefold() == want.casefold()]
        dep_text, dep_count, dep_rate = _deposit_cells(own, price_index)
        # PML (Rhino): состав сайта журнал не отдаёт — material/share пустые.
        # Фильтр сырья поверхности к этим строкам не применяется.
        if pml:
            rows.append(
                MiningRow(
                    system=system,
                    body=body.name,
                    subtype=planet_class or "",
                    sites=f"{t('mining.pml')} ×{int(pml)}",
                    distance_ls=getattr(body, "distance_ls", None),
                    body_id=getattr(body, "body_id", None),
                    planet_class=planet_class,
                    pml_count=int(pml),
                    kind=KIND_PML,
                    deposits=dep_text,
                    deposit_points=dep_count,
                    deposit_rate=dep_rate,
                )
            )
        geo = getattr(body, "geo_signals", None)
        if geo and (not want or want in share_of):
            rows.append(
                MiningRow(
                    system=system,
                    body=body.name,
                    subtype=planet_class or "",
                    sites=f"{t('mining.geological')} ×{int(geo)}",
                    material=want or _best_material_name(share_of),
                    share=float(share_of.get(want) or 0.0) if want else _best_material_share(share_of),
                    distance_ls=getattr(body, "distance_ls", None),
                    body_id=getattr(body, "body_id", None),
                    planet_class=planet_class,
                    kind=KIND_GEO,
                )
            )
        if body_hotspots and (not want or want in body_hotspots):
            top_name, top_price, exact = (
                _material_quote(want, price_index) if want else _best_hotspot(body_hotspots, price_index)
            )
            rows.append(
                MiningRow(
                    system=system,
                    body=body.name,
                    subtype=" · ".join(getattr(body, "ring_types", None) or [])
                    or (planet_class or ""),
                    sites=_sites_label(sum(body_hotspots.values()), getattr(body, "reserve_level", None)),
                    material=top_name,
                    distance_ls=getattr(body, "distance_ls", None),
                    rings=mining.format_hotspots(body_hotspots),
                    price=top_price,
                    price_exact=exact,
                    density=getattr(body, "ring_density", None),
                    hotspots=body_hotspots,
                    body_id=getattr(body, "body_id", None),
                    planet_class=planet_class,
                    kind=KIND_RING,
                    deposits=dep_text,
                    deposit_points=dep_count,
                    deposit_rate=dep_rate,
                )
            )
        # свои залежи на теле без PML-счётчика (сигналы просеяли, точку нашли копкой)
        if own and not pml:
            top = _top_point(own, price_index)
            rows.append(
                MiningRow(
                    system=system,
                    body=body.name,
                    subtype=planet_class or "",
                    sites=t("mining.deposits_total", n=len(own)),
                    material=top.resource,
                    share=0.0,
                    distance_ls=getattr(body, "distance_ls", None),
                    body_id=getattr(body, "body_id", None),
                    planet_class=planet_class,
                    kind=KIND_PML,
                    price=top.unit_price(price_index),
                    price_exact=price_index is not None and price_index.best(top.resource) is not None,
                    deposits=dep_text,
                    deposit_points=dep_count,
                    deposit_rate=dep_rate,
                )
            )
    rows.sort(key=_rows_sort_key)
    return rows


def rows_from_hotspots(
    near: list[hotspots.NearRing],
    price_index=None,
    material: str | None = None,
) -> list[MiningRow]:
    """Строки из своей базы хотспотов: кольца с известным составом и расстоянием."""
    rows: list[MiningRow] = []
    want = (material or "").strip()
    for hit in near:
        ring = hit.ring
        if want and want not in ring.hotspots:
            continue
        name, price, exact = (
            _material_quote(want, price_index) if want else _best_hotspot(ring.hotspots, price_index)
        )
        rows.append(
            MiningRow(
                system=ring.system,
                body=ring.body_name,
                subtype=" · ".join(ring.ring_types) or (ring.planet_class or ""),
                sites=_sites_label(sum(ring.hotspots.values()), ring.reserve_level),
                material=name,
                distance_ly=hit.distance_ly,
                distance_ls=ring.distance_ls,
                rings=mining.format_hotspots(ring.hotspots),
                price=price,
                price_exact=exact,
                density=ring.density,
                hotspots=dict(ring.hotspots),
                body_id=ring.body_id,
                address=ring.address,
                planet_class=ring.planet_class,
                kind=KIND_RING,
                origin="db",
            )
        )
    return rows


def rows_from_remote(bodies: list[miningsearch.RemoteBody], material: str | None, price_index=None) -> list[MiningRow]:
    """Строки из ответа Spansh: поверхностные точки и кольца (PML и геология раздельно)."""
    rows: list[MiningRow] = []
    for body in bodies:
        signals = body.signals or {}
        pml = int(signals.get("Planetary Mining Location") or 0)
        geo = int(signals.get("Geological") or 0)
        if pml:
            rows.append(
                MiningRow(
                    system=body.system,
                    body=body.name,
                    subtype=body.subtype or "",
                    sites=f"{t('mining.pml')} ×{pml}",
                    distance_ly=body.distance_ly,
                    distance_ls=body.distance_ls,
                    body_id=body.body_id,
                    address=body.address,
                    planet_class=body.subtype,
                    pml_count=pml,
                    kind=KIND_PML,
                    origin="spansh",
                )
            )
        if geo:
            best_name, best_share = body.best_material() or ("", 0.0)
            rows.append(
                MiningRow(
                    system=body.system,
                    body=body.name,
                    subtype=body.subtype or "",
                    sites=f"{t('mining.geological')} ×{geo}",
                    material=best_name,
                    share=best_share,
                    distance_ly=body.distance_ly,
                    distance_ls=body.distance_ls,
                    body_id=body.body_id,
                    address=body.address,
                    planet_class=body.subtype,
                    kind=KIND_GEO,
                    origin="spansh",
                )
            )
        if body.ring_types:
            name = material or ""
            price = 0
            exact = False
            if name:
                quote = price_index.best(name) if price_index is not None else None
                if quote is not None:
                    price, exact = int(quote.price), True
                else:
                    price = mining.hotspot_avg_price(name)
            rows.append(
                MiningRow(
                    system=body.system,
                    body=body.name,
                    subtype=" · ".join(body.ring_types),
                    sites=t("mining.rings_n", n=len(body.ring_types)),
                    material=name,
                    distance_ly=body.distance_ly,
                    distance_ls=body.distance_ls,
                    rings="—",  # Spansh состав колец не отдаёт
                    price=price,
                    price_exact=exact,
                    body_id=body.body_id,
                    address=body.address,
                    kind=KIND_RING,
                    origin="spansh",
                )
            )
    rows.sort(key=_rows_sort_key)
    return rows


def _best_material_name(materials: dict[str, float]) -> str:
    rows = mining.material_rows(materials)
    return rows[0][0] if rows else ""


def _best_material_share(materials: dict[str, float]) -> float:
    rows = mining.material_rows(materials)
    return float(rows[0][1]) if rows else 0.0


def _material_quote(name: str, price_index) -> tuple[str, int, bool]:
    """Цена конкретного минерала: живой индекс цен, иначе средняя (≈)."""
    quote = price_index.best(name) if price_index is not None else None
    if quote is not None and int(quote.price) > 0:
        return name, int(quote.price), True
    return name, mining.hotspot_avg_price(name), False


def _best_hotspot(hotspots: dict[str, int], price_index) -> tuple[str, int, bool]:
    """Самый дорогой горячий минерал: сначала живой индекс цен, потом средняя."""
    best_exact = ("", 0)
    best_average = ("", 0)
    for name in hotspots:
        quote = price_index.best(name) if price_index is not None else None
        if quote is not None and int(quote.price) > best_exact[1]:
            best_exact = (name, int(quote.price))
        average = mining.hotspot_avg_price(name)
        if average > best_average[1]:
            best_average = (name, average)
    if best_exact[1] > 0:
        return best_exact[0], best_exact[1], True
    return best_average[0], best_average[1], False


class MiningTab:
    """Вкладка целиком: панель фильтров + таблица."""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        colors: dict,
        ui_family: str,
        ui_size: int,
        price_index=None,
        belt_store=None,
        hotspot_store=None,
        deposit_store=None,
        site_store=None,
        spansh_index=None,
        on_target=None,
        on_copy_system=None,
        on_status=None,
        default_radius: float = 25.0,
        cfg=None,
        on_columns_changed=None,
    ) -> None:
        self.colors = colors
        self.ui_family = ui_family
        self.ui_size = ui_size
        self.price_index = price_index
        self.belt_store = belt_store
        self.hotspot_store = hotspot_store
        self.deposit_store = deposit_store
        self.site_store = site_store
        self.spansh_index = spansh_index
        self.on_target = on_target or (lambda _name: None)
        self.on_copy_system = on_copy_system
        self.on_status = on_status or (lambda _text: None)
        self.cfg = cfg
        self.on_columns_changed = on_columns_changed
        self._column_widths = {key: width for key, _title, width, _a in COLUMNS}
        saved = getattr(cfg, "mining_columns", None) if cfg is not None else None
        if isinstance(saved, dict):
            for key, raw in saved.items():
                if key not in self._column_widths:
                    continue
                try:
                    self._column_widths[key] = max(40, int(raw))
                except (TypeError, ValueError):
                    continue
        self.frame = ttk.Frame(parent, style="ED.TFrame", padding=8)
        self._state = None
        self._rows: list[MiningRow] = []
        self._source = "here"  # here | db | spansh
        self._remote_bodies: list = []
        self._signature: tuple | None = None
        self._last_auto = 0.0
        self._sort_column = "ly"
        self._sort_desc = False
        self._searching = False
        self._radius = tk.StringVar(value=f"{int(default_radius)}")
        self._material = tk.StringVar(value="")
        self._kind_label = tk.StringVar(value=t("mining.filter_all"))
        self._status = tk.StringVar(value="")
        self._build()

    # ------------------------------------------------------------------ UI
    def _build(self) -> None:
        bar = tk.Frame(self.frame, bg=self.colors["bg"])
        bar.pack(fill="x", pady=(0, 6))

        radius_box = tk.Frame(bar, bg=self.colors["bg"])
        radius_box.pack(side="left", padx=(0, 10))
        self.radius_label = tk.Label(
            radius_box,
            text=t("mining.radius"),
            bg=self.colors["bg"],
            fg=self.colors["muted"],
            font=(self.ui_family, self.ui_size),
        )
        self.radius_label.pack(side="left")
        tk.Spinbox(
            radius_box,
            from_=1,
            to=100,
            width=4,
            textvariable=self._radius,
            bg=self.colors["panel"],
            fg=self.colors["fg"],
            buttonbackground=self.colors["panel"],
            insertbackground=self.colors["fg"],
            relief="flat",
        ).pack(side="left", padx=(4, 0))

        self.material_label = tk.Label(
            bar,
            text=t("mining.material"),
            bg=self.colors["bg"],
            fg=self.colors["muted"],
            font=(self.ui_family, self.ui_size),
        )
        self.material_label.pack(side="left")
        self.material_combo = ttk.Combobox(
            bar,
            textvariable=self._material,
            values=("",) + MATERIAL_CHOICES,
            width=16,
            state="readonly",
        )
        self.material_combo.pack(side="left", padx=(4, 10))
        self.material_combo.bind("<<ComboboxSelected>>", self._on_material_change)

        self.kind_label = tk.Label(
            bar,
            text=t("mining.kind"),
            bg=self.colors["bg"],
            fg=self.colors["muted"],
            font=(self.ui_family, self.ui_size),
        )
        self.kind_label.pack(side="left")
        self.kind_combo = ttk.Combobox(
            bar,
            textvariable=self._kind_label,
            values=self._kind_choice_labels(),
            width=14,
            state="readonly",
        )
        self.kind_combo.pack(side="left", padx=(4, 10))
        self.kind_combo.bind("<<ComboboxSelected>>", self._on_kind_change)

        self.search_button = tk.Button(
            bar,
            text=t("mining.search"),
            command=self.search,
            bg=self.colors["panel"],
            fg=self.colors["fg"],
            activebackground=self.colors["accent"],
            activeforeground=self.colors["bg"],
            relief="flat",
            padx=10,
            font=(self.ui_family, self.ui_size, "bold"),
        )
        self.search_button.pack(side="left", padx=(0, 6))
        self.local_button = tk.Button(
            bar,
            text=t("mining.here"),
            command=self.refresh,
            bg=self.colors["panel"],
            fg=self.colors["fg"],
            activebackground=self.colors["accent"],
            activeforeground=self.colors["bg"],
            relief="flat",
            padx=10,
            font=(self.ui_family, self.ui_size),
        )
        self.local_button.pack(side="left", padx=(0, 6))
        self.db_button = tk.Button(
            bar,
            text=t("mining.db_search"),
            command=self.search_db,
            bg=self.colors["panel"],
            fg=self.colors["fg"],
            activebackground=self.colors["accent"],
            activeforeground=self.colors["bg"],
            relief="flat",
            padx=10,
            font=(self.ui_family, self.ui_size),
        )
        self.db_button.pack(side="left", padx=(0, 6))
        self.deposits_button = tk.Button(
            bar,
            text=t("mining.deposits_btn"),
            command=self.search_deposits,
            bg=self.colors["panel"],
            fg=self.colors["fg"],
            activebackground=self.colors["accent"],
            activeforeground=self.colors["bg"],
            relief="flat",
            padx=10,
            font=(self.ui_family, self.ui_size),
        )
        self.deposits_button.pack(side="left", padx=(0, 6))
        self.sites_button = tk.Button(
            bar,
            text=t("mining.sites_btn"),
            command=self.open_sites,
            bg=self.colors["panel"],
            fg=self.colors["fg"],
            activebackground=self.colors["accent"],
            activeforeground=self.colors["bg"],
            relief="flat",
            padx=10,
            font=(self.ui_family, self.ui_size),
        )
        self.sites_button.pack(side="left", padx=(0, 6))
        self.save_button = tk.Button(
            bar,
            text=t("mining.save_belt"),
            command=self.save_selected,
            bg=self.colors["panel"],
            fg=self.colors["fg"],
            activebackground=self.colors["accent"],
            activeforeground=self.colors["bg"],
            relief="flat",
            padx=10,
            font=(self.ui_family, self.ui_size),
        )
        self.save_button.pack(side="left")

        self.rhino_tip = tk.Label(
            self.frame,
            text=t("mining.rhino_tip"),
            bg=self.colors["bg"],
            fg=self.colors["muted"],
            anchor="w",
            justify="left",
            wraplength=960,
            font=(self.ui_family, max(9, self.ui_size - 1)),
        )
        self.rhino_tip.pack(fill="x", pady=(0, 4))

        tk.Label(
            self.frame,
            textvariable=self._status,
            bg=self.colors["bg"],
            fg=self.colors["muted"],
            anchor="w",
            font=(self.ui_family, self.ui_size),
        ).pack(fill="x", pady=(0, 4))

        host = tk.Frame(self.frame, bg=self.colors["bg"])
        host.pack(fill="both", expand=True)
        host.grid_columnconfigure(0, weight=1)
        host.grid_rowconfigure(0, weight=1)

        style = ttk.Style()
        try:
            # высота строки по реальному междустрочному интервалу шрифта:
            # «кегль * 2 + 6» при крупном кегле оставляла текст без воздуха
            line = int(tkfont.Font(family=self.ui_family, size=self.ui_size).metrics("linespace"))
        except Exception:
            line = self.ui_size * 2
        style.configure(
            "Mining.Treeview",
            background=self.colors["row"],
            fieldbackground=self.colors["row"],
            foreground=self.colors["fg"],
            rowheight=max(18, line + 6),
            borderwidth=0,
        )
        style.configure(
            "Mining.Treeview.Heading",
            background=self.colors["panel"],
            foreground=self.colors["fg"],
        )
        columns = tuple(key for key, _title, _w, _a in COLUMNS)
        self.tree = ttk.Treeview(
            host,
            columns=columns,
            show="headings",
            style="Mining.Treeview",
            selectmode="browse",
        )
        for key, title_key, width, anchor in COLUMNS:
            self.tree.heading(
                key,
                text=t(title_key),
                anchor=anchor,
                command=lambda col=key: self.sort_by(col),
            )
            self.tree.column(
                key,
                width=self._column_widths.get(key, width),
                minwidth=40,
                anchor=anchor,
                stretch=False,
            )
        scroll = ttk.Scrollbar(host, orient="vertical", command=self.tree.yview)
        xscroll = ttk.Scrollbar(host, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=scroll.set, xscrollcommand=xscroll.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")
        xscroll.grid(row=1, column=0, sticky="ew")
        self.tree.bind("<Double-Button-1>", self._on_double_click)
        self.tree.bind("<ButtonRelease-1>", self._on_column_release, add="+")

    def _on_column_release(self, _event=None) -> None:
        if getattr(self, "tree", None) is None:
            return
        changed = False
        for key in self.tree["columns"]:
            try:
                width = max(40, int(self.tree.column(key, "width")))
            except (tk.TclError, TypeError, ValueError):
                continue
            if self._column_widths.get(key) != width:
                self._column_widths[key] = width
                changed = True
        if not changed:
            return
        if self.cfg is not None:
            self.cfg.mining_columns = dict(self._column_widths)
        if self.on_columns_changed is not None:
            self.on_columns_changed(dict(self._column_widths))

    def refresh_i18n(self, cfg=None) -> None:
        """Кнопки, заголовки и строки таблицы после смены языка."""
        if cfg is not None:
            self.cfg = cfg
            self.ui_family = getattr(cfg, "ui_font_family", None) or self.ui_family
            self.ui_size = int(getattr(cfg, "ui_font_size", None) or self.ui_size)
        current_kind = self._kind_now()
        for widget, key in (
            (getattr(self, "radius_label", None), "mining.radius"),
            (getattr(self, "material_label", None), "mining.material"),
            (getattr(self, "kind_label", None), "mining.kind"),
            (getattr(self, "search_button", None), "mining.search"),
            (getattr(self, "local_button", None), "mining.here"),
            (getattr(self, "db_button", None), "mining.db_search"),
            (getattr(self, "deposits_button", None), "mining.deposits_btn"),
            (getattr(self, "save_button", None), "mining.save_belt"),
            (getattr(self, "rhino_tip", None), "mining.rhino_tip"),
        ):
            if widget is None:
                continue
            try:
                widget.configure(text=t(key))
            except tk.TclError:
                pass
        if getattr(self, "kind_combo", None) is not None:
            try:
                self.kind_combo.configure(values=self._kind_choice_labels())
                self._kind_label.set(self._label_for_kind(current_kind))
            except tk.TclError:
                pass
        if getattr(self, "tree", None) is not None:
            for key, title_key, _width, anchor in COLUMNS:
                try:
                    self.tree.heading(key, text=t(title_key), anchor=anchor)
                except tk.TclError:
                    pass
        self._signature = None
        if self._source == "here":
            self.refresh(quiet=True)
        elif self._rows:
            self._render()

    # --------------------------------------------------------------- данные
    def set_state(self, state) -> None:
        """Каждый тик: если просканировали новое кольцо — таблица обновится сама."""
        self._state = state
        if self._source != "here":
            return
        signature = self._local_signature(state)
        if signature == self._signature:
            return
        now = time.monotonic()
        if now - self._last_auto < 0.5:
            return  # подождём следующего тика, чтобы не дёргать таблицу зря
        self._last_auto = now
        self._signature = signature
        self.refresh(quiet=True)

    def _local_signature(self, state) -> tuple:
        """Что показывает текущая система: PML, геология, минералы колец."""
        bodies = getattr(getattr(state, "system", None), "bodies", None) or {}
        return (
            getattr(getattr(state, "system", None), "name", "") or "",
            tuple(
                sorted(
                    (
                        int(getattr(body, "body_id", 0) or 0),
                        int(getattr(body, "mining_locations", 0) or 0),
                        int(getattr(body, "geo_signals", 0) or 0),
                        tuple(sorted((getattr(body, "hotspots", None) or {}).items())),
                    )
                    for body in bodies.values()
                    if getattr(body, "mining_locations", None)
                    or getattr(body, "geo_signals", None)
                    or getattr(body, "hotspots", None)
                )
            ),
        )

    def on_show(self) -> None:
        """Вкладку выбрали — показываем локальные данные, если ещё пусто."""
        if not self._rows:
            self.refresh()

    def search_deposits(self) -> None:
        """Показать свои залежи поверхности: все тела, где уже копали Rhino."""
        if self.deposit_store is None or not len(self.deposit_store):
            self._status.set(t("mining.deposits_none"))
            return
        material = self._material_now()
        want = mining.canonical_mineral(material) if material else ""
        store = self.deposit_store
        state = self._state
        body_id = getattr(state.status, "body_id", None) if state is not None else None
        lat = getattr(state.status, "lat", None) if state is not None else None
        lon = getattr(state.status, "lon", None) if state is not None else None
        radius = getattr(state.status, "planet_radius", None) if state is not None else None
        by_body: dict[tuple, list] = {}
        for point in store.list():
            if want and point.resource.casefold() != want.casefold():
                continue
            by_body.setdefault((point.system, point.body_id, point.body), []).append(point)
        rows: list[MiningRow] = []
        for (_system, _body_id, body_name), points in by_body.items():
            dep_text, dep_count, dep_rate = _deposit_cells(points, self.price_index)
            top = _top_point(points, self.price_index)
            own_body = _body_id is not None and body_id is not None and int(_body_id) == int(body_id)
            best = store.best(
                body_id=_body_id,
                body=body_name,
                lat=lat if own_body else None,
                lon=lon if own_body else None,
                radius_m=radius if own_body else None,
                resource=want or None,
                price_index=self.price_index,
            )
            rows.append(
                MiningRow(
                    system=_system,
                    body=body_name,
                    subtype=top.planet_class or "",
                    sites=t("mining.deposits_total", n=len(points)),
                    material=top.resource,
                    distance_ls=None,
                    body_id=_body_id,
                    address=top.address,
                    planet_class=top.planet_class,
                    kind=KIND_PML,
                    price=top.unit_price(self.price_index),
                    price_exact=self.price_index is not None and self.price_index.best(top.resource) is not None,
                    deposits=dep_text,
                    deposit_points=dep_count,
                    deposit_rate=dep_rate,
                    rings=_best_deposit_guide(best),
                )
            )
        rows.sort(key=lambda row: (-row.deposit_rate, -row.price, row.system.lower(), row.body.lower()))
        self._source = "deposits"
        self._rows = rows
        self._render()
        best_row = rows[0] if rows else None
        if best_row is None:
            self._status.set(t("mining.deposits_none"))
            return
        rate = t("mining.deposits_rate", rate=f"{best_row.deposit_rate:.1f} {t('mining.unit_tpm')}")
        self._status.set(
            t(
                "mining.deposits_status",
                n=len(rows),
                bodies=len(by_body),
                resource=best_row.material or "—",
                rate=rate,
            )
        )

    def refresh(self, *, quiet: bool = False) -> None:
        """Перечитать текущую систему из журнала."""
        if self._state is None:
            return
        material = self._material_now()
        self._source = "here"
        self._rows = rows_from_state(self._state, self.price_index, material, self.deposit_store)
        self._render()
        if not quiet or not self._rows:
            self._status.set(self._local_status_text(material))

    def _local_status_text(self, material: str) -> str:
        n = len(self._visible_rows())
        parts = [
            t("mining.local_status", n=n)
            if not material
            else t("mining.filter_status", n=n, material=material)
        ]
        kind = self._kind_now()
        if kind:
            parts.append(self._label_for_kind(kind))
        metrics = getattr(self._state, "mining", None)
        if metrics is not None:
            stats_text = metrics.session_text(self.price_index)
            if stats_text:
                parts.append(stats_text)
        loadout = self._loadout_hint_text()
        if loadout:
            parts.append(loadout)
        hint = self._ring_hint_text()
        if hint:
            parts.append(hint)
        sell = best_sell_hint(self.price_index, material, *self._sell_context())
        if sell:
            parts.append(sell)
        return " · ".join(parts)

    def _loadout_hint_text(self) -> str:
        """Ангар ТРП / mining laser / текущий тип ТРП — из Loadout и LaunchSRV."""
        state = self._state
        bits: list[str] = []
        if getattr(state, "has_vehicle_hangar", False):
            bits.append(t("mining.loadout_ok"))
        else:
            # Loadout ещё не пришёл — молчим, чтобы не пугать при старте.
            if getattr(state, "ship", None) or getattr(state, "jump_range", 0):
                bits.append(t("mining.loadout_no_hangar"))
        if getattr(state, "has_mining_laser", False) or getattr(state, "has_mining_tools", False):
            bits.append(t("mining.loadout_mining_laser"))
        elif getattr(state, "ship", None) or getattr(state, "jump_range", 0):
            bits.append(t("mining.loadout_no_mining_laser"))
        label = getattr(state, "srv_label", "") or ""
        in_srv = bool(getattr(getattr(state, "status", None), "srv", False) or state.mode == "SRV")
        if label and in_srv:
            bits.append(t("mining.srv_now", name=label))
        return " · ".join(bits)

    def _sell_context(self):
        """Координаты текущей системы и прыжковый радиус — для ранга сбыта."""
        state = self._state
        pos = getattr(getattr(state, "system", None), "star_pos", None)
        origin = (float(pos[0]), float(pos[1]), float(pos[2])) if pos and len(pos) == 3 else None
        return origin, float(getattr(state, "jump_range", 0.0) or 0.0)

    def _ring_hint_text(self) -> str:
        """Подсказка по самому дорогому кольцу текущей системы: тип, запас, что копать."""
        bodies = getattr(getattr(self._state, "system", None), "bodies", None) or {}
        candidates = [body for body in bodies.values() if getattr(body, "hotspots", None)]
        if not candidates:
            candidates = [body for body in bodies.values() if getattr(body, "has_rings", False)]
        if not candidates:
            return ""
        best = max(
            candidates,
            key=lambda body: sum(
                mining.hotspot_avg_price(name) * int(count or 0)
                for name, count in (getattr(body, "hotspots", None) or {}).items()
            ),
        )
        return ring_hint(
            getattr(best, "ring_types", None),
            getattr(best, "reserve_level", None),
            getattr(best, "ring_density", None),
        )

    def search_db(self) -> None:
        """Поиск по своей базе хотспотов: минерал + радиус от текущей системы."""
        if self.hotspot_store is None:
            return
        material = self._material_now()
        radius = self._radius_now()
        origin = getattr(getattr(self._state, "system", None), "star_pos", None)
        near = self.hotspot_store.search(origin, radius_ly=radius, mineral=material or None)
        self._source = "db"
        self._rows = rows_from_hotspots(near, self.price_index, material)
        from_base = 0
        if self.spansh_index is not None and self.spansh_index.exists():
            hits = self.spansh_index.search(origin, radius_ly=radius, mineral=material or None, limit=150)
            known = {(row.system.lower(), row.body.lower()) for row in self._rows}
            fresh = [hit for hit in hits if (hit.system.lower(), hit.body.lower()) not in known]
            from_base = len(fresh)
            self._rows += rows_from_spansh(fresh, self.price_index, material)
            self._rows.sort(
                key=lambda row: (
                    row.distance_ly if row.distance_ly is not None else 9e9,
                    -row.price,
                )
            )
        self._render()
        parts = [
            t(
                "mining.db_status",
                n=len(self._rows),
                total=len(self.hotspot_store),
                radius=int(radius),
                material=material or t("mining.any_material"),
            )
        ]
        if from_base:
            parts.append(t("mining.db_spansh", n=from_base))
        if near:
            first = near[0].ring
            hint = ring_hint(first.ring_types, first.reserve_level, first.density)
            if hint:
                parts.append(hint)
        sell = best_sell_hint(self.price_index, material, *self._sell_context())
        if sell:
            parts.append(sell)
        self._status.set(" · ".join(parts))

    def _on_material_change(self, _event=None) -> None:
        """Сменили минерал — перестраиваем то, что уже показано, и запоминаем цель."""
        material = self._material_now()
        self.on_target(material)
        if self._state is not None:
            self._state.mining.target = material
        if self._source == "db":
            self.search_db()
        elif self._source == "spansh":
            self._rows = rows_from_remote(self._remote_bodies, self._material_now() or None, self.price_index)
            self._render()
            self._status.set(t("mining.found", n=len(self._visible_rows())))
        else:
            self.refresh()

    def _on_kind_change(self, _event=None) -> None:
        """Сменили тип добычи — только перерисовка текущего набора строк."""
        self._render()
        if self._source == "here":
            self._status.set(self._local_status_text(self._material_now()))
        elif self._source == "spansh":
            self._status.set(t("mining.found", n=len(self._visible_rows())))
        elif self._source == "db":
            self._status.set(
                t(
                    "mining.db_status",
                    n=len(self._visible_rows()),
                    total=len(self.hotspot_store) if self.hotspot_store is not None else 0,
                    radius=int(self._radius_now()),
                    material=self._material_now() or t("mining.any_material"),
                )
            )

    def _kind_choice_labels(self) -> tuple[str, ...]:
        return tuple(self._label_for_kind(code) for code, _key in self._kind_choices())

    @staticmethod
    def _kind_choices() -> tuple[tuple[str, str], ...]:
        return (
            (KIND_ALL, "mining.filter_all"),
            (KIND_PML, "mining.filter_pml"),
            (KIND_GEO, "mining.filter_geo"),
            (KIND_RING, "mining.filter_rings"),
        )

    def _label_for_kind(self, kind: str) -> str:
        for code, key in self._kind_choices():
            if code == kind:
                return t(key)
        return t("mining.filter_all")

    def _kind_now(self) -> str:
        label = (self._kind_label.get() or "").strip()
        for code, key in self._kind_choices():
            if label == t(key):
                return code
        return KIND_ALL

    def _material_now(self) -> str:
        return (self._material.get() or "").strip()

    def _visible_rows(self) -> list[MiningRow]:
        return filter_rows_by_kind(self._rows, self._kind_now())

    def _radius_now(self) -> float:
        try:
            return float(self._radius.get() or 25)
        except ValueError:
            return 25.0

    def search(self) -> None:
        """Поиск у Spansh в фоне: тела в радиусе с точками добычи."""
        if self._searching:
            return
        system = ""
        if self._state is not None:
            system = self._state.system.name or ""
        if not system:
            self._status.set(t("mining.no_system"))
            return
        radius = self._radius_now()
        material = self._material_now() or None
        self._searching = True
        self.search_button.configure(state="disabled")
        self._status.set(t("mining.searching", system=system, radius=int(radius)))

        def work() -> None:
            try:
                bodies = miningsearch.search_bodies(
                    system,
                    radius_ly=radius,
                    pages=4,
                    on_page=lambda page, total: self._status_from_thread(
                        t("mining.page", page=page, total=total)
                    ),
                )
                rows = rows_from_remote(bodies, material, self.price_index)
            except Exception as exc:  # noqa: BLE001 — показываем текст ошибки
                self._ui(lambda: self._finish_search(None, str(exc), bodies=None))
                return
            self._ui(lambda: self._finish_search(rows, None, bodies=bodies))

        threading.Thread(target=work, name="edhud-mining-search", daemon=True).start()

    def _status_from_thread(self, text: str) -> None:
        self._ui(lambda: self._status.set(text))

    def _finish_search(self, rows: list[MiningRow] | None, error: str | None, bodies=None) -> None:
        self._searching = False
        self.search_button.configure(state="normal")
        if error:
            self._status.set(t("mining.error", error=error))
            return
        self._source = "spansh"
        self._remote_bodies = list(bodies or [])
        self._rows = rows or []
        self._render()
        text = t("mining.found", n=len(self._rows)) + " " + t("mining.spansh_note")
        sell = best_sell_hint(self.price_index, self._material_now(), *self._sell_context())
        self._status.set(f"{text} · {sell}" if sell else text)

    def _ui(self, callback) -> None:
        try:
            self.frame.after(0, callback)
        except tk.TclError:
            pass

    # ------------------------------------------------------------- таблица
    def _render(self) -> None:
        self.tree.delete(*self.tree.get_children())
        rows = self._sorted_rows()
        for row in rows:
            self.tree.insert("", "end", values=row.cells())
        if not rows:
            self._status.set(self._status.get() or t("mining.empty"))

    def _sorted_rows(self) -> list[MiningRow]:
        rows = list(self._visible_rows())
        try:
            rows.sort(key=lambda row: row.sort_key(self._sort_column), reverse=self._sort_desc)
        except TypeError:
            pass
        return rows

    def sort_by(self, column: str) -> None:
        if column == self._sort_column:
            self._sort_desc = not self._sort_desc
        else:
            self._sort_column = column
            self._sort_desc = column in ("share", "price")
        self._render()

    def _selected_row(self) -> MiningRow | None:
        selection = self.tree.selection()
        if not selection:
            return None
        values = self.tree.item(selection[0], "values")
        if not values:
            return None
        for row in self._rows:
            if row.cells() == tuple(values):
                return row
        return None

    def _on_double_click(self, _event=None) -> None:
        row = self._selected_row()
        if row is not None and row.system and self.on_copy_system is not None:
            self.on_copy_system(row.system)

    def save_selected(self) -> None:
        """Сохранить кольцо выбранного тела в «Пояса»."""
        row = self._selected_row()
        if row is None or self.belt_store is None:
            return
        if not row.hotspots:
            self._status.set(t("mining.no_hotspots"))
            return
        from .belts import SavedBelt

        belt = SavedBelt(
            system=row.system,
            body_id=int(row.body_id or 0),
            body_name=row.body,
            hotspots=dict(row.hotspots),
            address=row.address,
            planet_class=row.planet_class,
        )
        self.belt_store.upsert(belt)
        self._status.set(t("mining.saved", body=row.body))

    # ------------------------------------------------------------- участки
    def open_sites(self) -> None:
        """Окно участков: центр, граница, радиус сканера и покрытие."""
        if self.site_store is None:
            self._status.set(t("mining.sites_unavailable"))
            return
        from .sitesui import SitesWindow

        try:
            SitesWindow(self.frame, self.site_store, self.colors, self.ui_family, self.ui_size)
        except tk.TclError:
            pass
