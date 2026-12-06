# Edited by nc.ai 1.2.11 on Papasha 2026-11-14 19:07:27
"""Второй оверлей слева: текущие био-находки, как PlotBioSystem у SrvSurvey.

Окно без рамки, поверх игры и сквозное для мыши вместе с основным дашбордом.
Появляется, только когда командир сам снял биосигналы в этой системе.
Под списком — круговой радар ближайших биоточек (пешком / SRV / над планетой).
"""
from __future__ import annotations

import math

from . import winapi
from .config import MENU_ALPHA
from .hudmodel import BioBoard, BioLine
from .i18n import t
from .model import RadarBlip, RadarView

PAD = 10
BAR_W = 8
BAR_H = 3
RADAR_SIZE = 168
RADAR_PAD = 8
# зазор между названием био и ценой справа
TAIL_GAP = 16


class BioPanel:
    def __init__(self, root, cfg) -> None:
        import tkinter as tk

        self.tk = tk
        self.cfg = cfg
        self._board: BioBoard | None = None
        self._parent_visible = True
        self._width = 280
        self._height = 80
        self._x = 16
        self._y = 96
        self._drag: tuple[int, int] | None = None
        self._fonts: dict[tuple[int, bool], object] = {}
        self._signature: tuple | None = None
        self._mapped = False
        self._dim = False

        self.win = tk.Toplevel(root)
        self.win.title("EDHUD bio")
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.withdraw()
        self.canvas = tk.Canvas(self.win, highlightthickness=0, bd=0, bg=cfg.color("panel"))
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<ButtonPress-1>", self._drag_start)
        self.canvas.bind("<B1-Motion>", self._drag_move)
        self.canvas.bind("<ButtonRelease-1>", self._drag_end)
        self.apply_opacity()
        self._place_default()

    def hwnd(self) -> int:
        return winapi.hwnd_of(self.win)

    def wants_topmost(self) -> bool:
        return self._board is not None and self._parent_visible

    def apply_opacity(self) -> None:
        alpha = getattr(self.cfg, "bio_opacity", None)
        if alpha is None:
            alpha = self.cfg.opacity
        alpha = max(0.25, min(1.0, float(alpha)))
        if self._dim:
            # открыто меню игры — панель почти невидима, чтобы не мешать карте
            alpha = min(alpha, MENU_ALPHA)
        self.set_alpha(alpha)

    def set_dim(self, dim: bool) -> None:
        """Меню игры открыто/закрыто: держим панель максимально прозрачной."""
        want = bool(dim)
        if want == self._dim:
            return
        self._dim = want
        self.apply_opacity()

    def set_alpha(self, alpha: float) -> None:
        try:
            self.win.attributes("-alpha", alpha)
        except Exception:
            pass

    def move_to(self, x: int | None = None, y: int | None = None) -> None:
        self.win.update_idletasks()
        screen_w = self.win.winfo_screenwidth()
        screen_h = self.win.winfo_screenheight()
        if x is not None:
            self._x = max(0, min(int(x), max(0, screen_w - self._width)))
        if y is not None:
            self._y = max(0, min(int(y), max(0, screen_h - self._height)))
        self.cfg.bio_x = self._x
        self.cfg.bio_y = self._y
        self.win.geometry(f"{self._width}x{self._height}+{self._x}+{self._y}")

    def nudge(self, dx: int = 0, dy: int = 0) -> None:
        self.move_to(self._x + int(dx), self._y + int(dy))

    def apply_click_through(self, click_through: bool) -> None:
        if not self.wants_topmost():
            return
        self.win.update_idletasks()
        winapi.apply_overlay_styles(
            self.hwnd(),
            click_through=click_through,
            topmost=bool(getattr(self.cfg, "keep_topmost", True)),
        )

    def set_parent_visible(self, visible: bool) -> None:
        self._parent_visible = visible
        self._signature = None
        self._sync()

    def set_board(self, board: BioBoard | None) -> None:
        self._board = board
        signature = None if board is None or not self._parent_visible else tuple(board.plain())
        if signature == self._signature:
            return
        self._signature = signature
        self._sync()

    def _sync(self) -> None:
        if self._board is None or not self._parent_visible:
            if self._mapped:
                self.win.withdraw()
                self._mapped = False
            return
        self._draw(self._board)
        if self._mapped:
            return
        self.win.deiconify()
        self._mapped = True
        try:
            self.win.attributes("-topmost", True)
        except self.tk.TclError:
            pass
        self.apply_click_through(bool(self.cfg.click_through))

    def _place_default(self) -> None:
        self.win.update_idletasks()
        screen_h = self.win.winfo_screenheight()
        x = 16
        y = max(72, min(140, int(screen_h * 0.18)))
        if getattr(self.cfg, "bio_x", None) is not None:
            x = int(self.cfg.bio_x)
        if getattr(self.cfg, "bio_y", None) is not None:
            y = int(self.cfg.bio_y)
        self._x, self._y = x, y

    def _font(self, delta: int = 0, bold: bool = False):
        key = (delta, bold)
        if key not in self._fonts:
            from tkinter import font as tkfont

            family = self.cfg.font_family
            available = set(tkfont.families(self.win))
            for candidate in (family, "Consolas", "Cascadia Mono", "Segoe UI", "Menlo", "DejaVu Sans Mono"):
                if candidate in available:
                    family = candidate
                    break
            self._fonts[key] = tkfont.Font(
                family=family,
                size=max(7, int(self.cfg.font_size + delta)),
                weight="bold" if bold else "normal",
            )
        return self._fonts[key]

    def _text_width(self, segments, font) -> int:
        return sum(font.measure(segment.text) for segment in segments if segment.text)

    def _wrap_text(self, text: str, font, max_width: int) -> list[str]:
        """Перенос длинной подписи радара — иначе панель раздувается в ширину (номад/SRV)."""
        words = (text or "").split()
        if not words:
            return [""]
        limit = max(40, int(max_width))
        lines: list[str] = []
        current = words[0]
        for word in words[1:]:
            trial = f"{current} {word}"
            if font.measure(trial) <= limit:
                current = trial
                continue
            lines.append(current)
            current = word
            if font.measure(current) > limit:
                # сверхдлинное «слово» — режем по символам
                while font.measure(current) > limit and len(current) > 1:
                    cut = len(current)
                    while cut > 1 and font.measure(current[:cut] + "…") > limit:
                        cut -= 1
                    lines.append(current[:cut] + ("…" if cut < len(current) else ""))
                    current = current[cut:]
        if current:
            lines.append(current)
        return lines or [""]

    def _draw(self, board: BioBoard) -> None:
        canvas = self.canvas
        cfg = self.cfg
        canvas.delete("all")
        title_font = self._font(0, bold=True)
        font = self._font(-1)
        small = self._font(-2)
        title_h = title_font.metrics("linespace")
        line_h = font.metrics("linespace")
        radar = board.radar

        content = title_font.measure(board.title)
        for line in board.lines:
            extra = 18 if line.bars or line.bars_max else 0
            gap = TAIL_GAP if line.tail else 0
            content = max(content, extra + gap + self._text_width(line.segments + line.tail, font))
        for text, _style in board.footers:
            content = max(content, font.measure(text))
        if radar is not None:
            # размер круга радара, НЕ длина radar.title — иначе в SRV панель ×2 шире
            content = max(content, RADAR_SIZE + RADAR_PAD * 2)
        screen_w = self.win.winfo_screenwidth()
        width = min(screen_w - 24, max(280, content + PAD * 2 + 8))

        radar_title_lines: list[str] = []
        if radar is not None:
            radar_title_lines = self._wrap_text(radar.title, font, width - PAD * 2)

        height = PAD + title_h + 8
        for line in board.lines:
            if line.rule:
                height += 8
            height += line_h + 2
        if board.footers:
            height += 8 + line_h * len(board.footers)
        if radar is not None:
            height += 10 + line_h * max(1, len(radar_title_lines)) + RADAR_SIZE + RADAR_PAD + line_h
        height += PAD

        screen_h = self.win.winfo_screenheight()
        x = max(0, min(self._x, screen_w - width))
        y = self._y
        if y + height > screen_h:
            y = max(0, screen_h - height)
        self._width, self._height = width, height
        self._x, self._y = x, y
        self.win.geometry(f"{width}x{height}+{x}+{y}")

        canvas.configure(bg=cfg.color("panel"), width=width, height=height)
        canvas.create_rectangle(0, 0, width, height, fill=cfg.color("panel"), outline="")
        canvas.create_rectangle(0, 0, 3, height, fill=cfg.color("fg"), outline="")

        y = PAD
        canvas.create_text(
            PAD, y, anchor="nw", text=board.title, fill=cfg.color("fg"), font=title_font
        )
        y += title_h + 4
        canvas.create_line(PAD, y, width - PAD, y, fill=cfg.color("dim"))
        y += 4
        for line in board.lines:
            if line.rule:
                canvas.create_line(PAD, y + 2, width - PAD, y + 2, fill=cfg.color("dim"))
                y += 8
            y = self._draw_line(line, y, font, width, line_h)
        if board.footers:
            y += 4
            canvas.create_line(PAD, y, width - PAD, y, fill=cfg.color("dim"))
            y += 4
            for text, style in board.footers:
                canvas.create_text(PAD, y, anchor="nw", text=text, fill=cfg.color(style), font=font)
                y += line_h
        if radar is not None:
            y += 6
            canvas.create_line(PAD, y, width - PAD, y, fill=cfg.color("dim"))
            y += 4
            self._draw_radar(radar, y, width, font, small, title_lines=radar_title_lines)

    def _draw_line(self, line: BioLine, y: int, font, width: int, line_h: int) -> int:
        x = PAD
        if line.bars or line.bars_max:
            self._draw_bars(x, y, line, line_h)
            x += BAR_W + 8
        limit = width - PAD
        tail_w = self._text_width(line.tail, font)
        main_w = self._text_width(line.segments, font)
        if line.tail and tail_w + TAIL_GAP < limit - x:
            # цена колонкой справа; имя не залезает вплотную
            tail_x = limit - tail_w
            main_limit = min(x + main_w, tail_x - TAIL_GAP)
            if main_limit < x + 24:
                # длинное имя — чуть отодвигаем цену после текста
                tail_x = min(limit - tail_w, x + main_w + TAIL_GAP)
                main_limit = max(x, tail_x - TAIL_GAP)
        else:
            tail_x = None
            main_limit = limit
        self._draw_segments(line.segments, x, y, font, main_limit)
        if tail_x is not None:
            self._draw_segments(line.tail, tail_x, y, font, limit)
        return y + line_h + 2

    def _draw_bars(self, x: int, y: int, line: BioLine, line_h: int) -> None:
        canvas = self.canvas
        cfg = self.cfg
        filled = line.bars
        ghost = max(line.bars_max, line.bars)
        bottom = y + line_h - 2
        for level in range(1, 5):
            top = bottom - BAR_H
            if level <= filled:
                canvas.create_rectangle(x, top, x + BAR_W, bottom, fill=cfg.color("accent"), outline="")
            elif level <= ghost:
                canvas.create_rectangle(x, top, x + BAR_W, bottom, outline=cfg.color("dim"))
            bottom = top - 1

    def _draw_segments(self, segments, x: int, y: int, font, limit: int) -> None:
        canvas = self.canvas
        cfg = self.cfg
        cursor = x
        for segment in segments:
            if cursor >= limit or not segment.text:
                continue
            text = segment.text
            if cursor + font.measure(text) > limit:
                while text and font.measure(text + "…") > limit - cursor:
                    text = text[:-1]
                if not text:
                    break
                text += "…"
            canvas.create_text(
                cursor, y, anchor="nw", text=text, fill=cfg.color(segment.style), font=font
            )
            cursor += font.measure(text)

    def _draw_radar(
        self,
        radar: RadarView,
        top: int,
        width: int,
        font,
        small,
        title_lines: list[str] | None = None,
    ) -> None:
        canvas = self.canvas
        cfg = self.cfg
        title_style = "ok" if radar.ready else "warn"
        lines = title_lines or self._wrap_text(radar.title, font, width - PAD * 2)
        y = top
        line_h = font.metrics("linespace")
        for text in lines:
            canvas.create_text(PAD, y, anchor="nw", text=text, fill=cfg.color(title_style), font=font)
            y += line_h
        title_h = max(line_h, y - top)
        size = min(RADAR_SIZE, width - PAD * 2)
        cx = width // 2
        cy = top + title_h + RADAR_PAD + size // 2
        r = size // 2 - 4

        canvas.create_oval(cx - r, cy - r, cx + r, cy + r, outline=cfg.color("dim"), width=1)
        canvas.create_line(cx, cy - r, cx, cy + r, fill=cfg.color("dim"))
        canvas.create_line(cx - r, cy, cx + r, cy, fill=cfg.color("dim"))
        # кольцо интервала колонии: вне него можно брать 2-ю/3-ю пробу
        if radar.need_m > 0 and radar.range_m > 0:
            need_r = max(8, int(r * min(1.0, radar.need_m / radar.range_m)))
            ring = cfg.color("ok") if radar.ready else cfg.color("warn")
            canvas.create_oval(
                cx - need_r, cy - need_r, cx + need_r, cy + need_r, outline=ring, width=2, dash=(4, 3)
            )
            canvas.create_text(
                cx + need_r + 2,
                cy - need_r,
                anchor="sw",
                text=f"{radar.need_m} {t('hud.unit_m')}",
                fill=ring,
                font=small,
            )

        # треугольник «курс вперёд» в центре
        nose = 7
        canvas.create_polygon(
            cx,
            cy - nose,
            cx - 5,
            cy + 5,
            cx + 5,
            cy + 5,
            fill=cfg.color("fg"),
            outline="",
        )

        scale = r / max(radar.range_m, 1.0)
        for blip in radar.blips:
            self._draw_blip(blip, cx, cy, r, scale, small)

        # «С» на ободе: радар развёрнут по курсу, север вверху только без курса
        north_turn = (0.0 - float(radar.heading)) % 360.0 if radar.heading is not None else 0.0
        nrad = math.radians(north_turn)
        canvas.create_text(
            cx + int(math.sin(nrad) * (r - 9)),
            cy - int(math.cos(nrad) * (r - 9)),
            text=t("hud.north"),
            fill=cfg.color("muted"),
            font=small,
        )

        canvas.create_text(
            cx,
            cy + r + 2,
            anchor="n",
            text=t("hud.scale", dist=self._fmt_distance(radar.range_m)),
            fill=cfg.color("muted"),
            font=small,
        )

    @staticmethod
    def _fmt_distance(meters: float) -> str:
        if meters >= 1000:
            return f"{meters / 1000:.1f} {t('hud.unit_km')}".replace(".", ",")
        return f"{meters:.0f} {t('hud.unit_m')}"

    def _draw_blip(self, blip: RadarBlip, cx: int, cy: int, r: int, scale: float, font) -> None:
        canvas = self.canvas
        cfg = self.cfg
        turn = blip.turn if blip.turn is not None else (blip.bearing if blip.bearing is not None else 0.0)
        # 0° — вверх (курс), вправо положительный turn
        rad = math.radians(turn)
        dist = blip.distance_m
        on_rim = False
        if blip.kind == "away":
            # стрелка «отойти» на ободе
            px = cx + int(math.sin(rad) * (r - 2))
            py = cy - int(math.cos(rad) * (r - 2))
            self._draw_away_arrow(px, py, turn, cfg.color("warn"))
            canvas.create_text(
                px,
                py - 14,
                text=f"+{self._fmt_distance(blip.distance_m)}",
                fill=cfg.color("warn"),
                font=font,
            )
            return
        if dist * scale > r - 6:
            dist = (r - 6) / scale
            on_rim = True
        px = cx + int(math.sin(rad) * dist * scale)
        py = cy - int(math.cos(rad) * dist * scale)
        if blip.kind == "sample":
            color = cfg.color("ok") if blip.ready else cfg.color("bad")
            s = 5
            canvas.create_rectangle(px - s, py - s, px + s, py + s, fill=color, outline="")
            mark = str(blip.index or "")
            if mark:
                canvas.create_text(px, py, text=mark, fill=cfg.color("bg"), font=font)
        elif blip.kind == "spot":
            color = cfg.color("accent")
            s = 5
            canvas.create_polygon(px, py - s, px + s, py + s, px - s, py + s, fill=color, outline="")
        elif blip.kind == "prior":
            # чужая точка Canonn: ромб + название вида рядом
            color = cfg.color("gold")
            s = 5
            canvas.create_polygon(px, py - s, px + s, py, px, py + s, px - s, py, fill=color, outline="")
            if blip.label:
                anchor = "e" if px > cx else "w"
                canvas.create_text(
                    px - 10 if anchor == "e" else px + 10,
                    py - 11,
                    anchor=anchor,
                    text=str(blip.label)[:28],
                    fill=cfg.color("gold"),
                    font=font,
                )
        else:
            color = cfg.color("muted")
            s = 3
            canvas.create_oval(px - s, py - s, px + s, py + s, fill=color, outline="")
        if on_rim:
            canvas.create_oval(px - 7, py - 7, px + 7, py + 7, outline=color)
        # подпись расстояния: без неё точка читается как «неизвестно что»
        anchor = "e" if px > cx else "w"
        canvas.create_text(
            px - 9 if anchor == "e" else px + 9,
            py,
            anchor=anchor,
            text=self._fmt_distance(blip.distance_m),
            fill=cfg.color("muted"),
            font=font,
        )

    def _draw_away_arrow(self, x: int, y: int, turn: float, color: str) -> None:
        rad = math.radians(turn)
        dx, dy = math.sin(rad), -math.cos(rad)
        tip_x = x + int(dx * 8)
        tip_y = y + int(dy * 8)
        left = math.radians(turn + 140)
        right = math.radians(turn - 140)
        self.canvas.create_polygon(
            tip_x,
            tip_y,
            tip_x + int(math.sin(left) * 7),
            tip_y - int(math.cos(left) * 7),
            tip_x + int(math.sin(right) * 7),
            tip_y - int(math.cos(right) * 7),
            fill=color,
            outline="",
        )

    def _drag_start(self, event) -> None:
        if self.cfg.click_through:
            return
        self._drag = (event.x_root, event.y_root)

    def _drag_move(self, event) -> None:
        if self._drag is None:
            return
        dx = event.x_root - self._drag[0]
        dy = event.y_root - self._drag[1]
        self._drag = (event.x_root, event.y_root)
        self._x += dx
        self._y += dy
        self.win.geometry(f"{self._width}x{self._height}+{self._x}+{self._y}")

    def _drag_end(self, _event) -> None:
        self._drag = None
        self.cfg.bio_x = self._x
        self.cfg.bio_y = self._y
        try:
            self.cfg.save()
        except OSError:
            pass

    def destroy(self) -> None:
        try:
            self.win.destroy()
        except Exception:
            pass
