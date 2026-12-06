"""Вкладка Summary «Carrier route»: локальный FC-плоттер (procgen) + опция Spansh."""
from __future__ import annotations

import threading
import tkinter as tk
from tkinter import ttk
from typing import Callable

from . import carrierroute
from .i18n import t
from .route import Route

COLUMNS: tuple[tuple[str, str, int, str], ...] = (
    ("idx", "carrier.col_idx", 40, "center"),
    ("system", "carrier.col_system", 180, "w"),
    ("leg", "carrier.col_leg", 90, "e"),
    ("fuel", "carrier.col_fuel", 90, "e"),
    ("tank", "carrier.col_tank", 90, "e"),
    ("restock", "carrier.col_restock", 110, "w"),
    ("note", "carrier.col_note", 140, "w"),
)

# ttk.Treeview: #1 = первая колонка (idx), #2 = система
_SYSTEM_COLUMN = "#2"


class _TreeCopyTip:
    """Тултип при наведении на имя системы в таблице прыжков."""

    def __init__(self, tree: ttk.Treeview, *, colors: dict, delay_ms: int = 280) -> None:
        self.tree = tree
        self.colors = colors
        self.delay_ms = delay_ms
        self._after: str | None = None
        self._tip: tk.Toplevel | None = None
        self._armed = False
        tree.bind("<Motion>", self._on_motion, add="+")
        tree.bind("<Leave>", self._hide, add="+")
        tree.bind("<ButtonPress>", self._hide, add="+")
        tree.bind("<MouseWheel>", self._hide, add="+")
        tree.bind("<Destroy>", self._hide, add="+")

    def _on_motion(self, event) -> None:
        if self._over_system(event):
            if self._tip is not None or self._armed:
                return
            self._armed = True
            self._after = self.tree.after(self.delay_ms, self._show)
            return
        self._hide()

    def _over_system(self, event) -> bool:
        try:
            row = self.tree.identify_row(event.y)
            col = self.tree.identify_column(event.x)
        except tk.TclError:
            return False
        if not row or col != _SYSTEM_COLUMN:
            return False
        values = self.tree.item(row, "values") or ()
        if len(values) < 2:
            return False
        return bool(str(values[1]).strip())

    def _cancel(self) -> None:
        if self._after is not None:
            try:
                self.tree.after_cancel(self._after)
            except tk.TclError:
                pass
            self._after = None
        self._armed = False

    def _hide(self, _event=None) -> None:
        self._cancel()
        tip = self._tip
        self._tip = None
        if tip is not None:
            try:
                tip.destroy()
            except tk.TclError:
                pass

    def _show(self) -> None:
        self._after = None
        self._armed = False
        if self._tip is not None:
            return
        try:
            px, py = self.tree.winfo_pointerxy()
            left = self.tree.winfo_rootx()
            top = self.tree.winfo_rooty()
            width = self.tree.winfo_width()
            height = self.tree.winfo_height()
        except tk.TclError:
            return
        if not (left <= px < left + width and top <= py < top + height):
            return
        # повторная проверка: курсор всё ещё над колонкой системы
        try:
            local_x = px - left
            local_y = py - top
            row = self.tree.identify_row(local_y)
            col = self.tree.identify_column(local_x)
        except tk.TclError:
            return
        if not row or col != _SYSTEM_COLUMN:
            return
        tip = tk.Toplevel(self.tree)
        tip.wm_overrideredirect(True)
        try:
            tip.wm_attributes("-topmost", True)
        except tk.TclError:
            pass
        label = tk.Label(
            tip,
            text=t("carrier.copy_tip"),
            justify="left",
            background=self.colors.get("panel", "#1a1a1a"),
            foreground=self.colors.get("text", "#e0e0e0"),
            relief="solid",
            borderwidth=1,
            font=("Segoe UI", 9),
            padx=8,
            pady=6,
        )
        label.pack()
        tip.update_idletasks()
        tw, th = tip.winfo_width(), tip.winfo_height()
        x, y = px + 14, py + 18
        screen_w = self.tree.winfo_screenwidth()
        screen_h = self.tree.winfo_screenheight()
        if x + tw > screen_w:
            x = max(0, px - tw - 8)
        if y + th > screen_h:
            y = max(0, py - th - 8)
        tip.wm_geometry(f"+{x}+{y}")
        self._tip = tip


class CarrierRouteTab:
    """Форма маршрута флотоносца: procgen по умолчанию, Spansh по галочке."""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        colors: dict,
        ui_family: str,
        ui_size: int,
        on_load_route: Callable[[Route], int] | None = None,
        on_copy_system: Callable[[str], None] | None = None,
        network_allowed: Callable[[], bool] | None = None,
        on_persist: Callable[[dict | None], None] | None = None,
        cfg=None,
        on_columns_changed: Callable[[dict[str, int]], None] | None = None,
    ) -> None:
        self.colors = colors
        self._ui_family = ui_family
        self._ui_size = ui_size
        self.on_load_route = on_load_route
        self.on_copy_system = on_copy_system
        self.network_allowed = network_allowed
        self.on_persist = on_persist
        self.cfg = cfg
        self.on_columns_changed = on_columns_changed
        self._column_widths = {key: width for key, _title, width, _anchor in COLUMNS}
        saved = getattr(cfg, "carrier_columns", None) if cfg is not None else None
        if isinstance(saved, dict):
            for key, raw in saved.items():
                if key not in self._column_widths:
                    continue
                try:
                    self._column_widths[key] = max(36, int(raw))
                except (TypeError, ValueError):
                    continue
        self._state = None
        self._busy = False
        self._jumps: list[carrierroute.CarrierJump] = []
        self._dest_touched = False
        self._fuel_touched = False
        self._used_touched = False
        # последнее значение из журнала: при прыжке/донате поле бака обновляем сами
        self._last_carrier_fuel: float | None = None
        self._last_carrier_used: float | None = None
        self._completed = False

        self.frame = ttk.Frame(parent, style="ED.TFrame", padding=8)
        self._build()

    # ---------------------------------------------------------------- UI
    def _font(self) -> tuple[str, int]:
        return (self._ui_family, self._ui_size)

    def _build(self) -> None:
        colors = self.colors
        font = self._font()
        bar = tk.Frame(self.frame, bg=colors["bg"])
        bar.pack(fill="x", pady=(0, 4))
        self._bar = bar

        self.source_lbl = tk.Label(bar, text=t("carrier.source"), bg=colors["bg"], fg=colors["muted"], font=font)
        self.source_lbl.pack(side="left")
        self.source = tk.Entry(
            bar,
            width=22,
            bg=colors["row"],
            fg=colors["text"],
            insertbackground=colors["text"],
            relief="flat",
            font=font,
        )
        self.source.pack(side="left", padx=(6, 10))

        self.dest_lbl = tk.Label(bar, text=t("carrier.dest"), bg=colors["bg"], fg=colors["muted"], font=font)
        self.dest_lbl.pack(side="left")
        self.dest = tk.Entry(
            bar,
            width=28,
            bg=colors["row"],
            fg=colors["text"],
            insertbackground=colors["text"],
            relief="flat",
            font=font,
        )
        self.dest.pack(side="left", padx=(6, 8))
        self.dest.bind("<Key>", self._mark_dest)

        self.reverse_btn = tk.Button(
            bar,
            text=t("carrier.reverse"),
            command=self._reverse,
            bg=colors["panel"],
            fg=colors["fg"],
            activebackground=colors["sel"],
            activeforeground=colors["fg"],
            relief="flat",
            font=font,
            padx=8,
        )
        self.reverse_btn.pack(side="left")

        row2 = tk.Frame(self.frame, bg=colors["bg"])
        row2.pack(fill="x", pady=(0, 4))
        self._row2 = row2

        self.used_lbl = tk.Label(row2, text=t("carrier.used"), bg=colors["bg"], fg=colors["muted"], font=font)
        self.used_lbl.pack(side="left")
        self.used = tk.Entry(
            row2,
            width=8,
            bg=colors["row"],
            fg=colors["text"],
            insertbackground=colors["text"],
            relief="flat",
            font=font,
        )
        self.used.insert(0, "0")
        self.used.pack(side="left", padx=(6, 10))
        self.used.bind("<Key>", self._mark_used)

        self.fuel_lbl = tk.Label(row2, text=t("carrier.fuel"), bg=colors["bg"], fg=colors["muted"], font=font)
        self.fuel_lbl.pack(side="left")
        self.fuel = tk.Entry(
            row2,
            width=8,
            bg=colors["row"],
            fg=colors["text"],
            insertbackground=colors["text"],
            relief="flat",
            font=font,
        )
        self.fuel.insert(0, "1000")
        self.fuel.pack(side="left", padx=(6, 10))
        self.fuel.bind("<Key>", self._mark_fuel)

        self.cargo_lbl = tk.Label(row2, text=t("carrier.cargo_tritium"), bg=colors["bg"], fg=colors["muted"], font=font)
        self.cargo_lbl.pack(side="left")
        self.cargo_tritium = tk.Entry(
            row2,
            width=8,
            bg=colors["row"],
            fg=colors["text"],
            insertbackground=colors["text"],
            relief="flat",
            font=font,
        )
        self.cargo_tritium.insert(0, "0")
        self.cargo_tritium.pack(side="left", padx=(6, 10))

        self.calc_fuel_var = tk.BooleanVar(value=True)
        self.calc_fuel = tk.Checkbutton(
            row2,
            text=t("carrier.calc_fuel"),
            variable=self.calc_fuel_var,
            bg=colors["bg"],
            fg=colors["text"],
            activebackground=colors["bg"],
            activeforeground=colors["text"],
            selectcolor=colors["panel"],
            font=font,
        )
        self.calc_fuel.pack(side="left", padx=(4, 8))

        self.spansh_var = tk.BooleanVar(value=False)
        self.spansh = tk.Checkbutton(
            row2,
            text=t("carrier.use_spansh"),
            variable=self.spansh_var,
            bg=colors["bg"],
            fg=colors["text"],
            activebackground=colors["bg"],
            activeforeground=colors["text"],
            selectcolor=colors["panel"],
            font=font,
        )
        self.spansh.pack(side="left", padx=(4, 0))

        # координаты из EDSM: по умолчанию считаем своими формулами
        self.edsm_coords_var = tk.BooleanVar(value=False)
        self.edsm_coords = tk.Checkbutton(
            row2,
            text=t("carrier.use_edsm"),
            variable=self.edsm_coords_var,
            bg=colors["bg"],
            fg=colors["text"],
            activebackground=colors["bg"],
            activeforeground=colors["text"],
            selectcolor=colors["panel"],
            font=font,
        )
        self.edsm_coords.pack(side="left", padx=(4, 0))

        row3 = tk.Frame(self.frame, bg=colors["bg"])
        row3.pack(fill="x", pady=(0, 6))
        self._row3 = row3
        self.calc_btn = tk.Button(
            row3,
            text=t("carrier.calc"),
            command=self._calc,
            bg=colors["panel"],
            fg=colors["fg"],
            activebackground=colors["sel"],
            activeforeground=colors["fg"],
            relief="flat",
            font=font,
            padx=10,
        )
        self.calc_btn.pack(side="left")
        self.load_btn = tk.Button(
            row3,
            text=t("carrier.load"),
            command=self._load,
            state="disabled",
            bg=colors["panel"],
            fg=colors["fg"],
            activebackground=colors["sel"],
            activeforeground=colors["fg"],
            disabledforeground=colors["muted"],
            relief="flat",
            font=font,
            padx=10,
        )
        self.load_btn.pack(side="left", padx=(8, 0))
        self.source.bind("<Return>", lambda _e: self._calc())
        self.dest.bind("<Return>", lambda _e: self._calc())

        self.status = tk.Label(
            self.frame,
            text=t("carrier.hint"),
            bg=colors["bg"],
            fg=colors["muted"],
            anchor="w",
            font=font,
            justify="left",
        )
        self.status.pack(fill="x", pady=(0, 6))

        host = tk.Frame(self.frame, bg=colors["bg"])
        host.pack(fill="both", expand=True)
        host.grid_columnconfigure(0, weight=1)
        host.grid_rowconfigure(0, weight=1)
        keys = tuple(key for key, *_rest in COLUMNS)
        self.tree = ttk.Treeview(host, columns=keys, show="headings", style="ED.Treeview")
        for key, title_key, width, anchor in COLUMNS:
            self.tree.heading(key, text=t(title_key), anchor=anchor)
            self.tree.column(
                key,
                width=self._column_widths.get(key, width),
                minwidth=36,
                anchor=anchor,
                stretch=False,
            )
        scroll = ttk.Scrollbar(host, orient="vertical", command=self.tree.yview)
        xscroll = ttk.Scrollbar(host, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=scroll.set, xscrollcommand=xscroll.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")
        xscroll.grid(row=1, column=0, sticky="ew")
        self.tree.tag_configure("restock", foreground=colors["warn"])
        self.tree.tag_configure("dest", foreground=colors["accent"])
        self.tree.bind("<Double-Button-1>", self._on_double)
        self.tree.bind("<ButtonRelease-1>", self._on_column_release, add="+")
        self._copy_tip = _TreeCopyTip(self.tree, colors=colors)

    def _on_column_release(self, _event=None) -> None:
        if getattr(self, "tree", None) is None:
            return
        changed = False
        for key in self.tree["columns"]:
            try:
                width = max(36, int(self.tree.column(key, "width")))
            except (tk.TclError, TypeError, ValueError):
                continue
            if self._column_widths.get(key) != width:
                self._column_widths[key] = width
                changed = True
        if not changed:
            return
        if self.cfg is not None:
            self.cfg.carrier_columns = dict(self._column_widths)
        if self.on_columns_changed is not None:
            self.on_columns_changed(dict(self._column_widths))

    # --------------------------------------------------------- state sync
    def set_state(self, state) -> None:
        self._state = state
        self._check_completed()
        self._fill_defaults(force=False)

    def on_show(self) -> None:
        self._fill_defaults(force=False)

    def snapshot(self) -> dict | None:
        """Сериализация активного маршрута для диска (или None)."""
        if len(self._jumps) < 2:
            return None
        result = carrierroute.CarrierRouteResult(jumps=list(self._jumps), raw={})
        payload = result.to_persist()
        payload.update(
            {
                "source": (self.source.get() or "").strip() or self._jumps[0].name,
                "destinations": (self.dest.get() or "").strip() or self._jumps[-1].name,
                "capacity_used": (self.used.get() or "").strip(),
                "fuel_loaded": (self.fuel.get() or "").strip(),
                "tritium_stored": (self.cargo_tritium.get() or "").strip(),
                "calculate_starting_fuel": bool(self.calc_fuel_var.get()),
                "use_spansh": bool(self.spansh_var.get()),
                "use_edsm": bool(self.edsm_coords_var.get()),
            }
        )
        return payload

    def restore(self, data: dict | None) -> bool:
        """Восстановить маршрут после рестарта. True — таблица заполнена."""
        parsed = carrierroute.CarrierRouteResult.from_persist(data if isinstance(data, dict) else None)
        if parsed is None:
            return False
        self._completed = False
        self._jumps = list(parsed.jumps)
        self._fill_tree(self._jumps)
        source = str((data or {}).get("source") or self._jumps[0].name).strip()
        dest = str((data or {}).get("destinations") or self._jumps[-1].name).strip()
        self.source.delete(0, "end")
        self.source.insert(0, source)
        self.dest.delete(0, "end")
        self.dest.insert(0, dest)
        self._dest_touched = True
        for entry, key in (
            (self.used, "capacity_used"),
            (self.fuel, "fuel_loaded"),
            (self.cargo_tritium, "tritium_stored"),
        ):
            raw = (data or {}).get(key)
            if raw is None or str(raw).strip() == "":
                continue
            entry.delete(0, "end")
            entry.insert(0, str(raw).strip())
            if entry is self.used:
                self._used_touched = True
            if entry is self.fuel:
                self._fuel_touched = True
        if "calculate_starting_fuel" in (data or {}):
            self.calc_fuel_var.set(bool((data or {}).get("calculate_starting_fuel")))
        if "use_spansh" in (data or {}):
            self.spansh_var.set(bool((data or {}).get("use_spansh")))
        if "use_edsm" in (data or {}):
            self.edsm_coords_var.set(bool((data or {}).get("use_edsm")))
        hops = len(self._jumps)
        jumps = max(0, hops - 1)
        fuel_total = parsed.total_fuel
        restock = parsed.restock_stops
        self.status.configure(
            text=t(
                "carrier.restored",
                hops=hops,
                jumps=jumps,
                fuel=f"{fuel_total:,.0f}".replace(",", " "),
                restock=restock,
            ),
            fg=self.colors["ok"],
        )
        can_load = hops >= 2 and self.on_load_route is not None
        self.load_btn.configure(state="normal" if can_load else "disabled")
        return True

    def _persist_now(self) -> None:
        if self.on_persist is None:
            return
        self.on_persist(self.snapshot())

    def _clear_route(self, *, completed: bool) -> None:
        self._jumps = []
        self._fill_tree([])
        self.load_btn.configure(state="disabled")
        if completed:
            self._completed = True
            self.status.configure(text=t("carrier.completed"), fg=self.colors["ok"])
        if self.on_persist is not None:
            self.on_persist(None)

    def _check_completed(self) -> None:
        if self._completed or self._busy or len(self._jumps) < 2:
            return
        state = self._state
        if state is None:
            return
        carrier = state.carrier
        if not carrierroute.carrier_reached_destination(
            self._jumps,
            system=getattr(carrier, "system", None),
            address=getattr(carrier, "address", None),
        ):
            return
        self._clear_route(completed=True)

    def _mark_dest(self, _event=None) -> None:
        self._dest_touched = True

    def _mark_fuel(self, _event=None) -> None:
        self._fuel_touched = True

    def _mark_used(self, _event=None) -> None:
        self._used_touched = True

    def _fill_defaults(self, force: bool = False) -> None:
        state = self._state
        if state is None:
            return
        carrier = state.carrier
        source = (carrier.system or state.system.name or "").strip()
        if source and (force or not (self.source.get() or "").strip()):
            self.source.delete(0, "end")
            self.source.insert(0, source)
        # бак и загрузка: всегда подтягиваем, когда журнал дал новое значение
        # (прыжок списал тритий / CarrierDepositFuel / CarrierStats)
        if carrier.fuel_level is not None:
            level = float(carrier.fuel_level)
            if force or self._last_carrier_fuel != level:
                self._last_carrier_fuel = level
                self._fuel_touched = False
                self.fuel.delete(0, "end")
                self.fuel.insert(0, f"{level:g}")
            elif not self._fuel_touched and not (self.fuel.get() or "").strip():
                self.fuel.insert(0, f"{level:g}")
        if carrier.cargo_used is not None:
            used = float(carrier.cargo_used)
            if force or self._last_carrier_used != used:
                self._last_carrier_used = used
                self._used_touched = False
                self.used.delete(0, "end")
                self.used.insert(0, f"{used:g}")
            elif not self._used_touched and not (self.used.get() or "").strip():
                self.used.insert(0, f"{used:g}")

    # -------------------------------------------------------------- theme
    def paint(self) -> None:
        colors = self.colors
        font = self._font()
        for frame in (self._bar, self._row2, self._row3):
            frame.configure(bg=colors["bg"])
        for label in (
            self.source_lbl,
            self.dest_lbl,
            self.used_lbl,
            self.fuel_lbl,
            self.cargo_lbl,
            self.status,
        ):
            label.configure(bg=colors["bg"], font=font)
        self.source_lbl.configure(fg=colors["muted"])
        self.dest_lbl.configure(fg=colors["muted"])
        self.used_lbl.configure(fg=colors["muted"])
        self.fuel_lbl.configure(fg=colors["muted"])
        self.cargo_lbl.configure(fg=colors["muted"])
        self.status.configure(fg=colors["muted"])
        for entry in (self.source, self.dest, self.used, self.fuel, self.cargo_tritium):
            entry.configure(
                bg=colors["row"],
                fg=colors["text"],
                insertbackground=colors["text"],
                font=font,
            )
        for button in (self.reverse_btn, self.calc_btn, self.load_btn):
            button.configure(
                bg=colors["panel"],
                fg=colors["fg"],
                activebackground=colors["sel"],
                activeforeground=colors["fg"],
                font=font,
            )
        self.load_btn.configure(disabledforeground=colors["muted"])
        for check in (self.calc_fuel, self.spansh, self.edsm_coords):
            check.configure(
                bg=colors["bg"],
                fg=colors["text"],
                activebackground=colors["bg"],
                activeforeground=colors["text"],
                selectcolor=colors["panel"],
                font=font,
            )
        self.tree.tag_configure("restock", foreground=colors["warn"])
        self.tree.tag_configure("dest", foreground=colors["accent"])
        self._copy_tip.colors = colors

    def refresh_texts(self) -> None:
        self.source_lbl.configure(text=t("carrier.source"))
        self.dest_lbl.configure(text=t("carrier.dest"))
        self.used_lbl.configure(text=t("carrier.used"))
        self.fuel_lbl.configure(text=t("carrier.fuel"))
        self.cargo_lbl.configure(text=t("carrier.cargo_tritium"))
        self.calc_fuel.configure(text=t("carrier.calc_fuel"))
        self.spansh.configure(text=t("carrier.use_spansh"))
        self.edsm_coords.configure(text=t("carrier.use_edsm"))
        self.reverse_btn.configure(text=t("carrier.reverse"))
        self.calc_btn.configure(text=t("carrier.calc"))
        self.load_btn.configure(text=t("carrier.load"))
        if not self._jumps and not self._busy:
            self.status.configure(text=t("carrier.hint"))
        for key, title_key, _width, anchor in COLUMNS:
            self.tree.heading(key, text=t(title_key), anchor=anchor)

    # ------------------------------------------------------------ actions
    def _reverse(self) -> None:
        src = (self.source.get() or "").strip()
        dst = (self.dest.get() or "").strip()
        self.source.delete(0, "end")
        self.source.insert(0, dst)
        self.dest.delete(0, "end")
        self.dest.insert(0, src)
        self._dest_touched = True

    def _parse_float(self, entry: tk.Entry, default: float = 0.0) -> float:
        text = (entry.get() or "").strip().replace(",", ".")
        if not text:
            return default
        return float(text)

    def _set_progress(self, state: str) -> None:
        known = {
            "resolve": t("carrier.state_resolve"),
            "queued": t("carrier.state_queued"),
            "local": t("carrier.state_local"),
            "catalog": t("carrier.state_catalog"),
            "ok": t("carrier.state_ok"),
        }
        text = known.get(state, t("carrier.progress", state=state))
        self.status.configure(text=text, fg=self.colors["muted"])

    def _position_hints(self, source: str, dest: str) -> dict:
        """Подсказки XYZ/id64 из текущего state (носитель / система командира)."""
        hints: dict = {}
        state = self._state
        if state is None:
            return hints
        src_key = source.casefold()
        dst_key = dest.casefold()
        carrier = state.carrier
        if carrier.system and carrier.system.casefold() == src_key:
            if carrier.star_pos is not None:
                hints["source_pos"] = tuple(float(v) for v in carrier.star_pos)
            if carrier.address:
                hints["source_id64"] = int(carrier.address)
        if state.system.name and state.system.name.casefold() == src_key and state.system.star_pos:
            hints.setdefault("source_pos", tuple(float(v) for v in state.system.star_pos))
            if state.system.address:
                hints.setdefault("source_id64", int(state.system.address))
        if state.system.name and state.system.name.casefold() == dst_key and state.system.star_pos:
            hints["dest_pos"] = tuple(float(v) for v in state.system.star_pos)
            if state.system.address:
                hints["dest_id64"] = int(state.system.address)
        if carrier.system and carrier.system.casefold() == dst_key:
            if carrier.star_pos is not None:
                hints["dest_pos"] = tuple(float(v) for v in carrier.star_pos)
            if carrier.address:
                hints["dest_id64"] = int(carrier.address)
        return hints

    def _calc(self) -> None:
        if self._busy:
            return
        use_spansh = bool(self.spansh_var.get())
        use_edsm = bool(self.edsm_coords_var.get())
        online = self.network_allowed() if self.network_allowed is not None else True
        # свой расчёт работает и офлайн по локальному кэшу систем; сеть нужна
        # для каталога реальных систем Spansh и для галочек EDSM/Spansh
        if (use_spansh or use_edsm) and not online:
            self.status.configure(text=t("carrier.offline"), fg=self.colors["warn"])
            if use_spansh:
                return
        source = (self.source.get() or "").strip()
        dest = (self.dest.get() or "").strip()
        if not source:
            self.status.configure(text=t("carrier.need_source"), fg=self.colors["warn"])
            return
        if not dest:
            self.status.configure(text=t("carrier.need_dest"), fg=self.colors["warn"])
            return
        try:
            used = self._parse_float(self.used, 0.0)
            fuel = self._parse_float(self.fuel, 1000.0)
            cargo = self._parse_float(self.cargo_tritium, 0.0)
        except ValueError:
            self.status.configure(text=t("carrier.bad_number"), fg=self.colors["warn"])
            return
        if fuel > carrierroute.MAX_FUEL_TANK:
            self.status.configure(
                text=t("carrier.fuel_cap", max=f"{carrierroute.MAX_FUEL_TANK:g}"),
                fg=self.colors["warn"],
            )
            return
        hints = self._position_hints(source, dest)
        self._busy = True
        self.calc_btn.configure(state="disabled")
        self.load_btn.configure(state="disabled")
        self.status.configure(
            text=t("carrier.searching_spansh" if use_spansh else "carrier.searching_local"),
            fg=self.colors["muted"],
        )

        def work() -> None:
            error = None
            result = None
            try:
                result = carrierroute.plot_carrier_route(
                    source,
                    dest,
                    engine="spansh" if use_spansh else "local",
                    capacity_used=used,
                    fuel_loaded=fuel,
                    tritium_stored=cargo,
                    calculate_starting_fuel=bool(self.calc_fuel_var.get()),
                    source_pos=hints.get("source_pos"),
                    source_id64=hints.get("source_id64"),
                    dest_pos=hints.get("dest_pos"),
                    dest_id64=hints.get("dest_id64"),
                    use_edsm=use_edsm and online,
                    allow_network=online,
                    progress=lambda state: self.frame.after(
                        0, lambda s=state: self._set_progress(s)
                    ),
                )
            except Exception as exc:  # noqa: BLE001
                error = str(exc)

            def apply() -> None:
                self._busy = False
                self.calc_btn.configure(state="normal")
                if result is None or not result.jumps:
                    self.status.configure(
                        text=t("carrier.error", error=error or t("carrier.empty")),
                        fg=self.colors["warn"],
                    )
                    # прежний успешный маршрут не трогаем — он должен переживать рестарт
                    can_load = len(self._jumps) >= 2 and self.on_load_route is not None
                    self.load_btn.configure(state="normal" if can_load else "disabled")
                    return
                self._completed = False
                self._jumps = list(result.jumps)
                self._fill_tree(self._jumps)
                hops = len(self._jumps)
                jumps = max(0, hops - 1)
                fuel_total = result.total_fuel
                restock = result.restock_stops
                self.status.configure(
                    text=t(
                        "carrier.done",
                        hops=hops,
                        jumps=jumps,
                        fuel=f"{fuel_total:,.0f}".replace(",", " "),
                        restock=restock,
                    ),
                    fg=self.colors["ok"],
                )
                can_load = hops >= 2 and self.on_load_route is not None
                self.load_btn.configure(state="normal" if can_load else "disabled")
                self._persist_now()

            self.frame.after(0, apply)

        threading.Thread(target=work, name="edhud-carrier-route", daemon=True).start()

    def _load(self) -> None:
        if self.on_load_route is None or len(self._jumps) < 2:
            return
        route = carrierroute.route_from_carrier_result(
            carrierroute.CarrierRouteResult(jumps=list(self._jumps), raw={})
        )
        count = self.on_load_route(route)
        if count:
            self.status.configure(text=t("carrier.loaded", n=count), fg=self.colors["ok"])

    def _fill_tree(self, jumps: list[carrierroute.CarrierJump]) -> None:
        self.tree.delete(*self.tree.get_children())
        for index, jump in enumerate(jumps):
            restock = "—"
            if jump.must_restock or jump.restock_amount > 0:
                restock = t("carrier.restock_yes", n=f"{jump.restock_amount:,.0f}".replace(",", " "))
            notes = []
            if jump.is_destination:
                notes.append(t("carrier.note_dest"))
            if jump.has_icy_ring:
                notes.append(t("carrier.note_ice"))
            tags = []
            if jump.must_restock or jump.restock_amount > 0:
                tags.append("restock")
            elif jump.is_destination:
                tags.append("dest")
            if jump.distance:
                # ≈ — координаты хотя бы одного конца плеча приблизительные (procgen)
                leg = f"≈{jump.distance:.1f}" if jump.approx else f"{jump.distance:.1f}"
            else:
                leg = "—"
            if jump.approx:
                notes.append(t("carrier.note_approx"))
            self.tree.insert(
                "",
                "end",
                values=(
                    str(index),
                    jump.name,
                    leg,
                    f"{jump.fuel_used:.0f}" if jump.fuel_used else "—",
                    f"{jump.fuel_in_tank:.0f}" if jump.fuel_in_tank else "—",
                    restock,
                    ", ".join(notes) if notes else "—",
                ),
                tags=tuple(tags),
            )

    def _on_double(self, _event=None) -> None:
        item = self.tree.focus()
        if not item:
            return
        values = self.tree.item(item, "values") or ()
        if len(values) < 2:
            return
        name = str(values[1]).strip()
        if name and self.on_copy_system is not None:
            self.on_copy_system(name)
