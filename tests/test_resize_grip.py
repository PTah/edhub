"""Зона изменения размера окна: курсор ресайза ловится легко.

Проблема с экрана: у окна Summary курсор ресайза появлялся только когда самый
кончик стрелки касался пиксельной рамки — попасть мышью было почти невозможно.
Причина: Windows отдаёт HT-код ресайза только в пределах системной рамки, а у
окна с тонкой рамкой это 1–2 px.
"""
from __future__ import annotations

import ctypes
import os
import sys
import time
import unittest
from pathlib import Path

os.environ.setdefault("EDHUD_LANG", "ru")
PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT))

from edhud import testing, winapi  # noqa: E402

testing.hide_test_windows()


def _nchittest(hwnd: int, x: int, y: int) -> int:
    """Спросить окно, что оно думает про точку экрана."""
    user32 = ctypes.windll.user32
    user32.SendMessageW.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    user32.SendMessageW.restype = ctypes.c_long
    lparam = ((y & 0xFFFF) << 16) | (x & 0xFFFF)
    return int(user32.SendMessageW(ctypes.c_void_p(hwnd), winapi.WM_NCHITTEST, 0, lparam))


def _window_rect(hwnd: int):
    user32 = ctypes.windll.user32
    user32.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(winapi._RECT)]
    user32.GetWindowRect.restype = ctypes.c_int
    rect = winapi._RECT()
    user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(rect))
    return rect


@unittest.skipUnless(sys.platform == "win32", "WinAPI только на Windows")
class ResizeGripTests(unittest.TestCase):
    def setUp(self) -> None:
        import tkinter as tk

        self.root = tk.Tk()
        self.root.geometry("600x400+300+300")
        self.root.update()
        time.sleep(0.15)
        self.root.update()
        self.hwnd = winapi.hwnd_of(self.root)

    def tearDown(self) -> None:
        try:
            self.root.destroy()
        except Exception:
            pass

    def test_center_stays_client(self) -> None:
        winapi.enable_resize_edges(self.hwnd, grip=6)
        rect = _window_rect(self.hwnd)
        code = _nchittest(self.hwnd, rect.left + 300, rect.top + 200)
        self.assertEqual(code, winapi.HTCLIENT, "центр окна должен остаться клиентом")

    def test_edges_and_corners_give_resize_codes(self) -> None:
        winapi.enable_resize_edges(self.hwnd, grip=6)
        rect = _window_rect(self.hwnd)
        mid_x = rect.left + 300
        mid_y = rect.top + 200
        cases = {
            "left": (rect.left + 2, mid_y, winapi.HTLEFT),
            "right": (rect.right - 3, mid_y, winapi.HTRIGHT),
            "top": (mid_x, rect.top + 2, winapi.HTTOP),
            "bottom": (mid_x, rect.bottom - 3, winapi.HTBOTTOM),
            "topleft": (rect.left + 2, rect.top + 2, winapi.HTTOPLEFT),
            "bottomright": (rect.right - 3, rect.bottom - 3, winapi.HTBOTTOMRIGHT),
        }
        for name, (x, y, expected) in cases.items():
            code = _nchittest(self.hwnd, x, y)
            self.assertEqual(code, expected, f"{name}: получено HT={code}, ждали {expected}")

    def test_grip_is_wider_than_default_border(self) -> None:
        """Ключевое: зона захвата 4 px внутри окна — это уже ресайз, не клиент."""
        winapi.enable_resize_edges(self.hwnd, grip=6)
        rect = _window_rect(self.hwnd)
        x = rect.left + 4  # вглубь окна, где системная рамка уже не работает
        code = _nchittest(self.hwnd, x, rect.top + 200)
        self.assertEqual(code, winapi.HTLEFT, "4 px от края — уже должна быть зона ресайза")

    def test_disabled_when_not_resizable(self) -> None:
        """У развёрнутого окна расширенную зону не включаем.

        Системная рамка Windows сама отдаёт HTLEFT примерно на 7 px от края,
        поэтому нашу добавку проверяем за её пределами (9 px): при
        resizable=False там должен быть обычный клиент.
        """
        winapi.enable_resize_edges(self.hwnd, grip=10, resizable=False)
        rect = _window_rect(self.hwnd)
        code = _nchittest(self.hwnd, rect.left + 9, rect.top + 200)
        self.assertNotEqual(
            code,
            winapi.HTLEFT,
            "при resizable=False расширенная зона ресайза не должна включаться",
        )
        winapi.enable_resize_edges(self.hwnd, grip=10, resizable=True)
        code = _nchittest(self.hwnd, rect.left + 9, rect.top + 200)
        self.assertEqual(code, winapi.HTLEFT, "при resizable=True зона должна работать")

    def test_repeat_call_is_safe(self) -> None:
        for _ in range(5):
            self.assertTrue(winapi.enable_resize_edges(self.hwnd, grip=6))
        self.assertIn(self.hwnd, winapi._subclasses)

    def test_callback_survives_garbage_collection(self) -> None:
        """Регресс: приложение закрывалось сразу после запуска.

        ctypes-колбэк WndProc не сохранялся в Python-ссылке. Сборщик мусора
        освобождал функцию, Windows вызывала освобождённую память — окно
        падало, и EDHUD «мгновенно закрывался». Держим ссылку в _PROCS.
        """
        import gc

        self.assertTrue(winapi.enable_resize_edges(self.hwnd, grip=10))
        self.assertIn(self.hwnd, winapi._PROCS, "ссылка на WndProc не сохранена")
        for _ in range(30):
            gc.collect()
            self.root.geometry(f"600x{400 + _ % 3}+300+300")
            self.root.update()
        self.assertTrue(self.root.winfo_exists(), "окно исчезло после сборки мусора")
        rect = _window_rect(self.hwnd)
        self.assertEqual(
            _nchittest(self.hwnd, rect.left + 4, rect.top + 100),
            winapi.HTLEFT,
            "после GC перехват края перестал работать",
        )


@unittest.skipUnless(sys.platform == "win32", "WinAPI только на Windows")
class SummaryWindowResizeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = __import__("tkinter").Tk()
        self.root.withdraw()
        from edhud.mainwindow import MainWindow

        self.window = MainWindow(self.root)
        self.window.show()
        for _ in range(6):
            self.window.win.update()
            time.sleep(0.03)

    def tearDown(self) -> None:
        try:
            self.window.destroy()
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass

    def test_summary_window_has_wide_grip(self) -> None:
        hwnd = winapi.hwnd_of(self.window.win)
        self.assertIn(hwnd, winapi._subclasses, "подкласс WndProc не установлен")
        rect = _window_rect(hwnd)
        self.assertEqual(_nchittest(hwnd, rect.left + 300, rect.top + 200), winapi.HTCLIENT)
        self.assertEqual(_nchittest(hwnd, rect.left + 3, rect.top + 200), winapi.HTLEFT)
        self.assertEqual(_nchittest(hwnd, rect.left + 300, rect.bottom - 3), winapi.HTBOTTOM)


if __name__ == "__main__":
    unittest.main()
