"""Вкладка Worth: triage био в системе + ближайшие системы с био (Spansh)."""
from __future__ import annotations

import threading
import tkinter as tk
from tkinter import ttk
from typing import Callable

from . import bio, biosearch, values
from .i18n import t
from .model import GameState


COLORS = {
    "bg": "#1a1d23",
    "panel": "#22262e",
    "text": "#e8eaed",
    "muted": "#9aa0a6",
    "accent": "#7cb3ff",
    "ok": "#81c995",
    "warn": "#fdd663",
    "row": "#1e2229",
    "sel": "#2a3140",
}


class WorthTab:
    def __init__(
        self,
        parent: tk.Misc,
        *,
        store=None,
        on_copy_system: Callable[[str], None] | None = None,
        cfg=None,
    ) -> None:
        self.store = store
        self.on_copy_system = on_copy_system
        self.cfg = cfg
        self._state: GameState | None = None
        self._body_rows: list = []
        self._bio_systems: list[biosearch.BioSystem] = []
        self._next: biosearch.BioSystem | None = None
        self._hunt_busy = False
        self._hunt_token = 0
        self._body_sig: tuple | None = None
        self._hunt_key: tuple | None = None

        self.frame = ttk.Frame(parent, style="ED.TFrame", padding=8)
        self._build()

    def _build(self) -> None:
        head = ttk.Frame(self.frame, style="ED.TFrame")
        head.pack(fill="x", pady=(0, 6))
        self.lbl_summary = ttk.Label(head, text=t("worth.empty"), style="ED.TLabel")
        self.lbl_summary.pack(side="left", fill="x", expand=True)
        ttk.Button(head, text=t("worth.refresh"), command=self.refresh).pack(side="right", padx=(6, 0))

        # --- тела текущей системы ---
        ttk.Label(self.frame, text=t("worth.bodies"), style="ED.Muted.TLabel").pack(anchor="w")
        body_wrap = ttk.Frame(self.frame, style="ED.TFrame")
        body_wrap.pack(fill="both", expand=True, pady=(2, 8))
        cols = ("name", "sig", "worth", "expected", "ff", "top")
        self.body_tree = ttk.Treeview(
            body_wrap,
            columns=cols,
            show="headings",
            height=8,
            selectmode="browse",
        )
        headings = {
            "name": t("worth.col_body"),
            "sig": t("worth.col_sig"),
            "worth": t("worth.col_span"),
            "expected": t("worth.col_expected"),
            "ff": t("worth.col_ff"),
            "top": t("worth.col_species"),
        }
        widths = {"name": 160, "sig": 40, "worth": 110, "expected": 80, "ff": 44, "top": 280}
        for key in cols:
            self.body_tree.heading(key, text=headings[key])
            self.body_tree.column(key, width=widths[key], anchor="w" if key in ("name", "top", "worth") else "center")
        scroll_b = ttk.Scrollbar(body_wrap, orient="vertical", command=self.body_tree.yview)
        self.body_tree.configure(yscrollcommand=scroll_b.set)
        self.body_tree.pack(side="left", fill="both", expand=True)
        scroll_b.pack(side="right", fill="y")
        self.body_tree.bind("<<TreeviewSelect>>", self._on_body_select)

        self.lbl_species = ttk.Label(
            self.frame, text="", style="ED.Muted.TLabel", wraplength=900, justify="left"
        )
        self.lbl_species.pack(anchor="w", fill="x", pady=(0, 8))

        # --- рядом с био ---
        box_head = ttk.Frame(self.frame, style="ED.TFrame")
        box_head.pack(fill="x", pady=(4, 2))
        ttk.Label(box_head, text=t("worth.boxels"), style="ED.Muted.TLabel").pack(side="left")
        ttk.Label(box_head, text=t("worth.radius"), style="ED.Muted.TLabel").pack(side="left", padx=(12, 4))
        radius0 = 200.0
        if self.cfg is not None:
            radius0 = float(getattr(self.cfg, "worth_bio_radius_ly", 200.0) or 200.0)
        self._radius = tk.StringVar(value=str(int(radius0)))
        self.radius_spin = ttk.Spinbox(
            box_head,
            from_=10,
            to=2000,
            increment=10,
            width=6,
            textvariable=self._radius,
            command=self._on_radius_commit,
        )
        self.radius_spin.pack(side="left")
        self.radius_spin.bind("<Return>", lambda _e: self._on_radius_commit())
        ttk.Label(box_head, text="ly", style="ED.Muted.TLabel").pack(side="left", padx=(2, 0))
        self.lbl_next = ttk.Label(box_head, text="", style="ED.TLabel")
        self.lbl_next.pack(side="left", padx=(12, 0))
        ttk.Button(box_head, text=t("worth.copy_next"), command=self._copy_next).pack(side="right")

        box_wrap = ttk.Frame(self.frame, style="ED.TFrame")
        box_wrap.pack(fill="both", expand=True, pady=(2, 4))
        bcols = ("name", "ly", "bio", "status")
        self.boxel_tree = ttk.Treeview(
            box_wrap,
            columns=bcols,
            show="headings",
            height=8,
            selectmode="browse",
        )
        bhead = {
            "name": t("worth.col_system"),
            "ly": t("worth.col_ly"),
            "bio": t("worth.col_bio"),
            "status": t("worth.col_status"),
        }
        bwidths = {"name": 300, "ly": 70, "bio": 70, "status": 100}
        for key in bcols:
            self.boxel_tree.heading(key, text=bhead[key])
            self.boxel_tree.column(key, width=bwidths[key], anchor="w" if key == "name" else "center")
        scroll_x = ttk.Scrollbar(box_wrap, orient="vertical", command=self.boxel_tree.yview)
        self.boxel_tree.configure(yscrollcommand=scroll_x.set)
        self.boxel_tree.pack(side="left", fill="both", expand=True)
        scroll_x.pack(side="right", fill="y")
        self.boxel_tree.bind("<Double-1>", self._copy_selected_boxel)

        self.lbl_hint = ttk.Label(
            self.frame, text=t("worth.hint"), style="ED.Muted.TLabel", wraplength=900, justify="left"
        )
        self.lbl_hint.pack(anchor="w", fill="x", pady=(4, 0))

    def set_state(self, state: GameState | None) -> None:
        """Каждый тик UI: тела обновляем при изменении, Spansh — только при смене системы."""
        self._state = state
        if state is None or not state.system.name:
            self._body_sig = None
            self._hunt_key = None
            self._clear_tree(self.body_tree)
            self._clear_tree(self.boxel_tree)
            self._body_rows = []
            self._bio_systems = []
            self._next = None
            self.lbl_summary.configure(text=t("worth.empty"))
            self.lbl_species.configure(text="")
            self.lbl_next.configure(text="")
            return
        body_sig = self._body_signature(state)
        if body_sig != self._body_sig:
            self._body_sig = body_sig
            self._render_bodies(state)
        hunt_key = self._system_hunt_key(state)
        if hunt_key != self._hunt_key:
            self._start_hunt(state, force=True)

    def on_show(self) -> None:
        """Вкладку открыли — догрузить Spansh, если ещё пусто/не в полёте."""
        if self._state is None:
            return
        self.set_state(self._state)
        if not self._hunt_busy and not self._bio_systems:
            self._start_hunt(self._state, force=True)

    def refresh(self) -> None:
        """Кнопка «Обновить» — тела + новый запрос Spansh."""
        state = self._state
        self._body_sig = None
        if state is None or not state.system.name:
            self.set_state(state)
            return
        self._render_bodies(state)
        self._start_hunt(state, force=True)

    @staticmethod
    def _body_signature(state: GameState) -> tuple:
        bodies = state.system.bodies or {}
        return (
            state.system.address,
            state.system.name,
            tuple(
                sorted(
                    (
                        int(getattr(body, "body_id", 0) or 0),
                        int(getattr(body, "bio_signals", 0) or 0),
                        tuple(getattr(body, "genuses", ()) or ()),
                        bool(getattr(body, "was_footfalled", False)),
                    )
                    for body in bodies.values()
                )
            ),
        )

    def _system_hunt_key(self, state: GameState) -> tuple:
        pos = state.system.star_pos
        pos_key = None
        if isinstance(pos, (list, tuple)) and len(pos) == 3:
            try:
                pos_key = (round(float(pos[0]), 2), round(float(pos[1]), 2), round(float(pos[2]), 2))
            except (TypeError, ValueError):
                pos_key = None
        return (state.system.address, (state.system.name or "").lower(), pos_key, round(self._radius_ly(), 1))

    def _render_bodies(self, state: GameState) -> None:
        self._clear_tree(self.body_tree)
        self._body_rows = []
        self.lbl_species.configure(text="")
        ranked = bio.system_bio_ranking(state.system, apply_first_footfall=True)
        total_lo = sum(w.minimum for _b, w in ranked)
        total_hi = sum(w.maximum for _b, w in ranked)
        total_exp = sum(w.expected for _b, w in ranked)
        ff = any(w.first_footfall for _b, w in ranked)
        span = bio.BioWorth(total_lo, total_exp, total_hi, sum(w.signals for _b, w in ranked), ff)
        summary = t(
            "worth.summary",
            system=state.system.name,
            span=bio.format_bio_worth(span) or "—",
            expected=values.credits(total_exp) if total_exp else "—",
            n=len(ranked),
        )
        if ff:
            summary += " ×5"
        self.lbl_summary.configure(text=summary)

        for body, worth in ranked:
            top = ""
            if worth.species:
                best = worth.species[0]
                top = f"{int(round(best.chance * 100))}% {best.label}"
            elif worth.genera:
                g = worth.genera[0]
                top = f"{int(round(g.chance * 100))}% {g.genus}"
            iid = self.body_tree.insert(
                "",
                "end",
                values=(
                    body.name,
                    str(body.bio_signals or 0),
                    bio.format_bio_worth(worth, short=True),
                    values.credits(worth.expected) if worth.expected else "—",
                    "FF+" if worth.first_footfall else ("FF" if body.was_footfalled else "—"),
                    top,
                ),
            )
            self._body_rows.append((iid, body, worth))

        if ranked:
            self.body_tree.selection_set(self._body_rows[0][0])
            self._show_species(self._body_rows[0][2])

    def _radius_ly(self) -> float:
        try:
            value = float(str(self._radius.get()).replace(",", ".").strip())
        except (TypeError, ValueError, tk.TclError):
            value = biosearch.DEFAULT_BIO_RADIUS_LY
        return max(10.0, min(2000.0, value))

    def _on_radius_commit(self) -> None:
        value = self._radius_ly()
        self._radius.set(str(int(value)))
        if self.cfg is not None:
            self.cfg.worth_bio_radius_ly = float(value)
            try:
                self.cfg.save()
            except OSError:
                pass
        if self._state is not None:
            self._start_hunt(self._state, force=True)

    def _start_hunt(self, state: GameState, *, force: bool = False) -> None:
        if self.store is None or not (state.system.name or state.system.star_pos):
            self.lbl_next.configure(text=t("worth.hunt_need_system"))
            return
        hunt_key = self._system_hunt_key(state)
        if not force and self._hunt_busy and hunt_key == self._hunt_key:
            return
        if not force and hunt_key == self._hunt_key and self._bio_systems:
            return
        self._hunt_key = hunt_key
        self._hunt_token += 1
        token = self._hunt_token
        self._hunt_busy = True
        self.lbl_next.configure(text=t("worth.hunt_loading"))
        name = state.system.name
        pos = state.system.star_pos
        store = self.store
        radius = self._radius_ly()
        if self.cfg is not None:
            self.cfg.worth_bio_radius_ly = float(radius)

        def work() -> None:
            error = None
            found: list[biosearch.BioSystem] = []
            try:
                found = biosearch.hunt_bio_systems(
                    name,
                    pos,
                    store,
                    radius_ly=radius,
                    limit_systems=40,
                )
            except Exception as exc:  # noqa: BLE001
                error = str(exc)

            def apply() -> None:
                self._apply_hunt(token, found, error)

            try:
                self.frame.after(0, apply)
            except tk.TclError:
                pass

        threading.Thread(target=work, name="edhud-worth-hunt", daemon=True).start()

    def _apply_hunt(
        self,
        token: int,
        systems: list[biosearch.BioSystem],
        error: str | None,
    ) -> None:
        if token != self._hunt_token:
            return
        self._hunt_busy = False
        self._clear_tree(self.boxel_tree)
        self._bio_systems = systems
        self._next = biosearch.next_bio(systems)
        if error:
            self.lbl_next.configure(text=t("worth.hunt_error", err=error[:80]))
            return
        if self._next is not None:
            self.lbl_next.configure(
                text=t(
                    "worth.next_bio",
                    name=self._next.name,
                    ly=f"{self._next.distance_ly:.1f}",
                    n=self._next.bio_signals,
                )
            )
        else:
            self.lbl_next.configure(text=t("worth.hunt_empty"))

        for system in systems:
            status = t("worth.visited") if system.visited else t("worth.new")
            self.boxel_tree.insert(
                "",
                "end",
                values=(
                    system.name,
                    f"{system.distance_ly:.1f}",
                    str(system.bio_signals),
                    status,
                ),
            )

    def _show_species(self, worth: bio.BioWorth) -> None:
        if not worth.species:
            if worth.genera:
                parts = [
                    f"{int(round(g.chance * 100))}% {g.genus} ({values.credits(g.expected)})"
                    for g in worth.genera[:8]
                ]
                self.lbl_species.configure(text=t("worth.species_line", text=" · ".join(parts)))
            else:
                self.lbl_species.configure(text=t("worth.no_species"))
            return
        parts = []
        for item in worth.species[:10]:
            pct = int(round(item.chance * 100))
            parts.append(f"{pct}% {item.label} ({values.credits(item.reward)})")
        self.lbl_species.configure(text=t("worth.species_line", text=" · ".join(parts)))

    def _on_body_select(self, _event=None) -> None:
        sel = self.body_tree.selection()
        if not sel:
            return
        iid = sel[0]
        for row_id, _body, worth in self._body_rows:
            if row_id == iid:
                self._show_species(worth)
                return

    def _copy_next(self) -> None:
        target = self._next
        if target is None and self._bio_systems:
            target = self._bio_systems[0]
        if target is None:
            return
        self._copy_name(target.name)

    def _copy_selected_boxel(self, _event=None) -> None:
        sel = self.boxel_tree.selection()
        if not sel:
            return
        values_row = self.boxel_tree.item(sel[0], "values")
        if not values_row:
            return
        name = str(values_row[0] or "").strip()
        if name:
            self._copy_name(name)

    def _copy_name(self, name: str) -> None:
        if self.on_copy_system is not None:
            self.on_copy_system(name)
            return
        try:
            self.frame.clipboard_clear()
            self.frame.clipboard_append(name)
        except tk.TclError:
            pass

    @staticmethod
    def _clear_tree(tree: ttk.Treeview) -> None:
        for iid in tree.get_children():
            tree.delete(iid)
