# Created by nc.ai 1.2.15 on Papasha 2026-12-06
"""Окно участков планетарной добычи: карта покрытия, центр, граница.

Отдельный модуль, как `sites.py`: сама логика (геодезия, трек, покрытие)
не знает про tkinter и покрыта тестами без окон.
"""
from __future__ import annotations

import tkinter as tk

from . import sites
from .i18n import t

MAP_SIZE = 420


def _meters(value: float | None) -> str:
    if value is None:
        return "—"
    if value >= 1000.0:
        return f"{value / 1000.0:.2f} {t('hud.unit_km')}"
    return f"{round(value)} {t('hud.unit_m')}"


class SiteMapCanvas(tk.Canvas):
    """Круг участка, зелёное покрытие и пройденный трек."""

    def __init__(self, master, store: sites.SiteStore, colors: dict, **kwargs) -> None:
        size = int(kwargs.pop("size", MAP_SIZE))
        super().__init__(
            master,
            width=size,
            height=size,
            bg=colors.get("panel", "#0b1018"),
            highlightthickness=0,
            bd=0,
            **kwargs,
        )
        self.store = store
        self.colors = colors
        self.size = size
        self.site_key: str | None = None

    def show(self, key: str | None) -> None:
        self.site_key = key
        self.redraw()

    def _cover_run(
        self,
        cx: float,
        radius_px: float,
        start: int,
        end: int,
        step: float,
        y: float,
        fill: str,
    ) -> None:
        """Одна серия покрытых узлов строки — один прямоугольник на Canvas."""
        x0 = cx - radius_px + start * step
        x1 = cx - radius_px + end * step
        self.create_rectangle(x0, y, x1, y + step, outline="", fill=fill, tags=("cover",))

    def redraw(self) -> None:
        self.delete("all")
        site = self.store.get(self.site_key)
        pad = 12
        radius_px = (self.size - pad * 2) / 2.0
        cx = cy = self.size / 2.0
        if site is None or not site.center:
            self.create_text(
                cx,
                cy,
                text=t("site.map_empty"),
                fill=self.colors.get("muted", "#8a94a6"),
                justify="center",
                width=self.size - 24,
            )
            return
        self.create_oval(
            cx - radius_px,
            cy - radius_px,
            cx + radius_px,
            cy + radius_px,
            outline=self.colors.get("dim", "#7a5220"),
            width=1,
        )
        grid_result = sites.coverage_grid(site)
        if grid_result is not None:
            grid, _fraction = grid_result
            nodes = len(grid)
            step = (radius_px * 2.0) / max(1, nodes - 1)
            fill = self.colors.get("ok", "#7ddb6a")
            # Один прямоугольник на узел — это десятки тысяч элементов Canvas
            # и заметный лаг. Склеиваем горизонтальные серии узлов в отрезки:
            # строк сетки ~420, значит и элементов будет столько же.
            for row, line in enumerate(grid):
                y = cy - radius_px + row * step
                start: int | None = None
                for col, hit in enumerate(line):
                    if hit and start is None:
                        start = col
                    elif not hit and start is not None:
                        self._cover_run(cx, radius_px, start, col, step, y, fill)
                        start = None
                if start is not None:
                    self._cover_run(cx, radius_px, start, len(line), step, y, fill)
        # трек поверх покрытия: видно, где именно проехали
        track = self.colors.get("accent", "#54dfed")
        for segment in site.tracks:
            if len(segment) < 2:
                continue
            points: list[float] = []
            for lat, lon in segment:
                east, north = sites.project(
                    float(site.center["lat"]),
                    float(site.center["lon"]),
                    float(lat),
                    float(lon),
                    float(site.center.get("radius") or 0.0),
                )
                points.append(cx + east / site.radius_m * radius_px)
                points.append(cy - north / site.radius_m * radius_px)
            if len(points) >= 4:
                self.create_line(*points, fill=track, width=1)
        # центр и метки севера
        self.create_line(cx - 6, cy, cx + 6, cy, fill=self.colors.get("fg", "#ff7100"))
        self.create_line(cx, cy - 6, cx, cy + 6, fill=self.colors.get("fg", "#ff7100"))
        self.create_text(
            cx,
            pad / 2,
            text=t("hud.north"),
            fill=self.colors.get("muted", "#8a94a6"),
        )


class SitesWindow(tk.Toplevel):
    """Список участков слева, карта покрытия и параметры справа."""

    def __init__(self, master, store: sites.SiteStore, colors: dict, family: str, size: int) -> None:
        super().__init__(master)
        self.store = store
        self.colors = dict(colors)
        self.family = family
        self.size = size
        self.title(t("site.window"))
        self.configure(bg=self.colors.get("bg", "#05070a"))
        self._current: str | None = None

        outer = tk.Frame(self, bg=self.colors.get("bg", "#05070a"), padx=8, pady=8)
        outer.pack(fill="both", expand=True)

        left = tk.Frame(outer, bg=self.colors.get("bg", "#05070a"))
        left.pack(side="left", fill="y")
        tk.Label(
            left,
            text=t("site.list"),
            bg=self.colors.get("bg", "#05070a"),
            fg=self.colors.get("muted", "#8a94a6"),
            font=(family, size),
            anchor="w",
        ).pack(fill="x", pady=(0, 4))
        self.listbox = tk.Listbox(
            left,
            width=38,
            height=18,
            bg=self.colors.get("panel", "#0b1018"),
            fg=self.colors.get("text", "#e6e6e6"),
            selectbackground=self.colors.get("sel", "#2a1a0a"),
            selectforeground=self.colors.get("fg", "#ff7100"),
            highlightthickness=1,
            highlightbackground=self.colors.get("dim", "#7a5220"),
            relief="flat",
            font=(family, size),
            activestyle="none",
        )
        self.listbox.pack(fill="y", expand=False)
        self.listbox.bind("<<ListboxSelect>>", self._on_select)

        right = tk.Frame(outer, bg=self.colors.get("bg", "#05070a"))
        right.pack(side="left", fill="both", expand=True, padx=(10, 0))
        self.map = SiteMapCanvas(right, store, self.colors)
        self.map.pack()
        self.details = tk.Label(
            right,
            text="",
            bg=self.colors.get("bg", "#05070a"),
            fg=self.colors.get("muted", "#8a94a6"),
            font=(family, max(9, size - 1)),
            justify="left",
            anchor="w",
            wraplength=MAP_SIZE,
        )
        self.details.pack(fill="x", pady=(6, 0))

        form = tk.Frame(right, bg=self.colors.get("bg", "#05070a"))
        form.pack(fill="x", pady=(6, 0))
        tk.Label(
            form,
            text=t("site.scan_radius"),
            bg=self.colors.get("bg", "#05070a"),
            fg=self.colors.get("muted", "#8a94a6"),
            font=(family, size),
        ).pack(side="left")
        self.scan = tk.Spinbox(
            form,
            from_=100,
            to=50_000,
            increment=100,
            width=8,
            bg=self.colors.get("panel", "#0b1018"),
            fg=self.colors.get("text", "#e6e6e6"),
            insertbackground=self.colors.get("text", "#e6e6e6"),
            relief="flat",
        )
        self.scan.pack(side="left", padx=(4, 10))
        self.save_button = self._button(form, t("site.save_scan"), self._save_scan)
        self.save_button.pack(side="left")
        self._button(right, t("site.update"), self.refresh).pack(side="left", pady=(6, 0))

        self.refresh()

    def _button(self, parent, text: str, command) -> tk.Button:
        return tk.Button(
            parent,
            text=text,
            command=command,
            bg=self.colors.get("panel", "#0b1018"),
            fg=self.colors.get("fg", "#ff7100"),
            activebackground=self.colors.get("accent", "#54dfed"),
            activeforeground=self.colors.get("bg", "#05070a"),
            relief="flat",
            padx=10,
            font=(self.family, self.size),
        )

    # ------------------------------------------------------------------ UI
    def refresh(self) -> None:
        """Перестроить список участков, сохранив выбранный."""
        rows = sorted(
            self.store.list(),
            key=lambda site: (site.system.casefold(), site.body.casefold(), site.area),
        )
        self._keys = [site.key for site in rows]
        self.listbox.delete(0, "end")
        for site in rows:
            percent = sites.coverage_percent(site)
            cover = f"{percent:.0f}%" if percent is not None else "—"
            self.listbox.insert(
                "end", f"{site.system} · {site.body} · {site.title} · {cover}"
            )
        if self._keys:
            index = 0
            if self._current in self._keys:
                index = self._keys.index(self._current)
            self.listbox.selection_clear(0, "end")
            self.listbox.selection_set(index)
            self._current = self._keys[index]
        else:
            self._current = None
        self._update()

    def _on_select(self, _event=None) -> None:
        selection = self.listbox.curselection()
        if not selection:
            return
        index = int(selection[0])
        if 0 <= index < len(self._keys):
            self._current = self._keys[index]
            self._update()

    def _update(self) -> None:
        site = self.store.get(self._current)
        self.map.show(self._current)
        if site is None:
            self.details.configure(text=t("site.none"))
            return
        percent = sites.coverage_percent(site)
        area = site.area_m2 / 1e6
        lines = [
            t("site.line_body", system=site.system, body=site.body, area=site.title),
            t("site.line_radius", value=_meters(site.radius_m)),
            t("site.line_area", value=f"{area:.2f}"),
            t(
                "site.line_cover",
                pct=f"{percent:.1f}" if percent is not None else "—",
            ),
            t("site.line_track", n=sum(len(segment) for segment in site.tracks)),
        ]
        if not site.center:
            lines.append(t("site.no_center"))
        elif not site.boundary:
            lines.append(t("site.no_boundary"))
        self.details.configure(text="\n".join(lines))
        try:
            self.scan.delete(0, "end")
            self.scan.insert(0, str(round(site.scan_radius_m)))
        except tk.TclError:
            pass

    def _save_scan(self) -> None:
        site = self.store.get(self._current)
        if site is None:
            return
        try:
            value = float(self.scan.get().replace(",", "."))
        except ValueError:
            return
        try:
            self.store.set_scan_radius(site, value)
        except ValueError:
            return
        self.store.save()
        self._update()
