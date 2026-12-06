# Created by nc.ai 1.2.15 on Papasha 2026-12-06
"""Снимок окна EDHUD БЕЗ его появления на экране.

Зачем: раньше снимки делались через `EDHUD_TEST_SHOW_WINDOWS=1` и
`ImageGrab.grab()` — окно всплывало, забирало фокус и мешало работать за
компьютером (а ещё его можно было случайно закрыть).

Как работает:
  * окно создаётся mapped, но с `-alpha 0.0` — Tk всё раскладывает и
    рисует, однако на экране не видно ни пикселя и фокус не отбирается;
  * содержимое забирается через `PrintWindow(PW_RENDERFULLCONTENT)` —
    Windows просит само окно отрисовать себя в память;
  * никакого `deiconify`, `lift`, `focus_force`, `ImageGrab`.

Запуск:
  python tools/snapshot_window.py out.png [--tab route|bodies] [--font 12]
                                         [--scaling 1.5] [--size 1400x800]

Скрипт ничего не пишет в настоящий config.json: настройки берутся из него
только на чтение, сохранение замокано.
"""
from __future__ import annotations

import argparse
import ctypes
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from edhud import testing  # noqa: E402

# окна прячем всегда: у скрипта нет и не должно быть режима «показать»
testing.hide_test_windows()

import tkinter as tk  # noqa: E402
from unittest import mock  # noqa: E402

from PIL import Image  # noqa: E402

from edhud import winapi  # noqa: E402
from edhud.config import Config  # noqa: E402
from edhud.mainwindow import MainWindow  # noqa: E402
from edhud.model import Body, GameState  # noqa: E402
from edhud.route import Route, RouteHop  # noqa: E402

PW_RENDERFULLCONTENT = 0x00000002


def _print_window(hwnd: int, width: int, height: int) -> Image.Image | None:
    """Отрисовать окно в память через PrintWindow. None — если не вышло."""
    if not winapi.IS_WINDOWS or not hwnd:
        return None
    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32

    hdc_screen = user32.GetDC(0)
    if not hdc_screen:
        return None
    hdc = gdi32.CreateCompatibleDC(hdc_screen)
    bitmap = gdi32.CreateCompatibleBitmap(hdc_screen, width, height)
    old = gdi32.SelectObject(hdc, bitmap)
    try:
        ok = user32.PrintWindow(hwnd, hdc, PW_RENDERFULLCONTENT)
        if not ok:
            return None

        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [
                ("biSize", ctypes.c_uint32),
                ("biWidth", ctypes.c_int32),
                ("biHeight", ctypes.c_int32),
                ("biPlanes", ctypes.c_uint16),
                ("biBitCount", ctypes.c_uint16),
                ("biCompression", ctypes.c_uint32),
                ("biSizeImage", ctypes.c_uint32),
                ("biXPelsPerMeter", ctypes.c_int32),
                ("biYPelsPerMeter", ctypes.c_int32),
                ("biClrUsed", ctypes.c_uint32),
                ("biClrImportant", ctypes.c_uint32),
            ]

        header = BITMAPINFOHEADER()
        header.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        header.biWidth = width
        header.biHeight = -height  # отрицательная высота = сверху вниз
        header.biPlanes = 1
        header.biBitCount = 32
        header.biCompression = 0  # BI_RGB

        buffer = ctypes.create_string_buffer(width * height * 4)
        copied = gdi32.GetDIBits(hdc, bitmap, 0, height, buffer, ctypes.byref(header), 0)
        if not copied:
            return None
        return Image.frombuffer("RGBA", (width, height), buffer, "raw", "BGRA", 0, 1).convert("RGB")
    finally:
        gdi32.SelectObject(hdc, old)
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(hdc)
        user32.ReleaseDC(0, hdc_screen)


def _demo_state(tab: str) -> GameState:
    state = GameState()
    state.system.name = "Eord Prau RB-S b51-1"
    state.system.address = 66715203224697
    state.system.body_count = 9
    state.system.bodies[1] = Body(
        body_id=1,
        name="Eord Prau RB-S b51-1 A 1 g",
        planet_class="Gas giant with ammonia-based life",
        bio_signals=3,
        signals_known=True,
        landable=True,
        distance_ls=1234.0,
        atmosphere="Thin Carbon dioxide",
    )
    state.system.bodies[2] = Body(
        body_id=2,
        name="Eord Prau RB-S b51-1 2",
        planet_class="Rocky body",
        bio_signals=1,
        signals_known=True,
        landable=True,
        distance_ls=234.0,
    )
    state.route = Route(
        hops=[
            RouteHop(system=f"Eord Prau CK-G c27-{379 + i}", star_class="M", distance=75.9 + i)
            for i in range(40)
        ]
    )
    state.view_tab = tab
    return state


def snapshot(
    out: Path,
    *,
    tab: str = "bodies",
    font_size: int | None = None,
    scaling: float | None = None,
    size: str = "1400x800",
    config: bool = True,
) -> Path:
    """Сделать снимок окна. Окно на экране не появляется."""
    root = tk.Tk()
    root.withdraw()
    if scaling:
        root.tk.call("tk", "scaling", float(scaling))
    winapi.enable_dpi_awareness()

    if config:
        cfg = Config.load()
    else:
        cfg = Config()
    if font_size:
        cfg.ui_font_size = max(8, min(24, int(font_size)))
    cfg.allow_network = False
    cfg.remote_enabled = False

    with mock.patch.object(Config, "save", lambda self, path=None: path):
        window = MainWindow(root, cfg=cfg)
        window._layout_ready = True
        window.apply_look(cfg)
        window.win.geometry(size)
        # показать «по-настоящему» нужно только чтобы Tk разложил виджеты;
        # alpha=0 держит окно невидимым и без фокуса
        window.win.deiconify()
        window.win.attributes("-alpha", 0.0)
        state = _demo_state(tab)
        window.update_state(state)
        if tab == "bodies":
            window.nb.select(window.tab_bodies)
            window.update_state(state)
        for _ in range(10):
            window.win.update_idletasks()
            window.win.update()
            time.sleep(0.02)

        hwnd = winapi.hwnd_of(window.win)
        width = window.win.winfo_width()
        height = window.win.winfo_height()
        image = _print_window(hwnd, width, height)
        if image is None:
            raise RuntimeError("PrintWindow не отдал содержимое окна")
        out.parent.mkdir(parents=True, exist_ok=True)
        image.save(out)
        window.destroy()
    root.destroy()
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Снимок окна EDHUD без появления на экране")
    parser.add_argument("out", help="куда сохранить PNG")
    parser.add_argument("--tab", default="bodies", choices=("route", "bodies"))
    parser.add_argument("--font", type=int, help="кегль интерфейса (pt)")
    parser.add_argument("--scaling", type=float, help="tk scaling, например 1.5 для 150 %%")
    parser.add_argument("--size", default="1400x800", help="WxH окна")
    parser.add_argument(
        "--no-config",
        action="store_true",
        help="не читать настройки пользователя, взять дефолты",
    )
    args = parser.parse_args(argv)
    path = snapshot(
        Path(args.out),
        tab=args.tab,
        font_size=args.font,
        scaling=args.scaling,
        size=args.size,
        config=not args.no_config,
    )
    print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
