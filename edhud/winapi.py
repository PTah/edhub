# Created by nc.ai 0.8.8.0 on macbook 2026-10-17 20:12:54
"""Windows-специфика оверлея: DPI, сквозной режим, «поверх всех» и fullscreen.

Эксклюзивный полноэкранный режим DirectX на Windows не даёт рисовать поверх себя
никаким сторонним окнам (это ограничение драйвера, а не наша недоработка).
Что можно и что сделано:
  * окно помечается `WS_EX_TOPMOST` и удерживается поверх каждые 2 секунды —
    игра/система иногда сбрасывают topmost, и оверлей «пропадает»;
  * `WS_EX_NOACTIVATE` — клики и фокус не забираются у игры;
  * `WS_EX_TRANSPARENT` — сквозной режим мыши;
  * DPI-awareness (Per-Monitor v2) — на 125/150 % масштабе шрифт не мылится;
  * exclusive DirectX fullscreen детектится через SHQueryUserNotificationState
    (QUNS_RUNNING_D3D_FULL_SCREEN); Borderless туда не попадает. Подсказка —
    переключиться в Borderless (Alt+Enter / Display Mode).
"""
from __future__ import annotations

import ctypes
import sys
import threading
from typing import Callable

IS_WINDOWS = sys.platform == "win32"

# shellapi.h — QUERY_USER_NOTIFICATION_STATE
QUNS_NOT_PRESENT = 1
QUNS_BUSY = 2
QUNS_RUNNING_D3D_FULL_SCREEN = 3
QUNS_PRESENTATION_MODE = 4
QUNS_ACCEPTS_NOTIFICATIONS = 5
QUNS_QUIET_TIME = 6
QUNS_APP = 7

GWL_STYLE = -16
GWL_EXSTYLE = -20
GWL_WNDPROC = -4
WS_CAPTION = 0x00C00000
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TOPMOST = 0x00000008
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
SWP_FRAMECHANGED = 0x0020
HWND_TOPMOST = -1
GA_ROOT = 2
GWLP_HWNDPARENT = -8
MONITOR_DEFAULTTONEAREST = 2
DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4


class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class _MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_ulong),
        ("rcMonitor", _RECT),
        ("rcWork", _RECT),
        ("dwFlags", ctypes.c_ulong),
    ]


def enable_dpi_awareness() -> bool:
    """Вызывать до создания окна Tk — иначе интерфейс будет мыльным."""
    if not IS_WINDOWS:
        return False
    try:
        if ctypes.windll.user32.SetProcessDpiAwarenessContext(
            ctypes.c_void_p(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)
        ):
            return True
    except (AttributeError, OSError):
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return True
    except (AttributeError, OSError):
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
        return True
    except (AttributeError, OSError):
        return False


def hwnd_of(widget) -> int:
    """HWND верхнего уровня для tkinter-виджета."""
    if not IS_WINDOWS:
        return 0
    try:
        user32 = ctypes.windll.user32
        return int(user32.GetAncestor(widget.winfo_id(), GA_ROOT))
    except Exception:
        try:
            return int(ctypes.windll.user32.GetParent(widget.winfo_id()))
        except Exception:
            return 0


def _user32():
    """Прототипы user32. Без них HWND_TOPMOST (−1) на 64-бит обрезается и ядро крутит z-order."""
    user32 = ctypes.windll.user32
    if getattr(_user32, "ready", False):
        return user32
    hwnd = ctypes.c_void_p
    user32.GetWindowLongW.argtypes = [hwnd, ctypes.c_int]
    user32.GetWindowLongW.restype = ctypes.c_long
    user32.SetWindowLongW.argtypes = [hwnd, ctypes.c_int, ctypes.c_long]
    user32.SetWindowLongW.restype = ctypes.c_long
    user32.SetWindowPos.argtypes = [
        hwnd,
        hwnd,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_uint,
    ]
    user32.SetWindowPos.restype = ctypes.c_int
    if hasattr(user32, "SetWindowLongPtrW"):
        user32.SetWindowLongPtrW.argtypes = [hwnd, ctypes.c_int, hwnd]
        user32.SetWindowLongPtrW.restype = ctypes.c_void_p
    _user32.ready = True
    return user32


def detach_owner(hwnd: int) -> bool:
    """Убрать owner у обычного Toplevel.

    Дочернее окно безрамочного root ломает NC-хиттест: стрелки ресайза
    «уезжают» в сторону от реального курсора. После отвязки рамка ведёт себя нормально.
    """
    if not IS_WINDOWS or not hwnd:
        return False
    try:
        user32 = _user32()
        handle = ctypes.c_void_p(hwnd)
        if hasattr(user32, "SetWindowLongPtrW"):
            user32.SetWindowLongPtrW(handle, GWLP_HWNDPARENT, ctypes.c_void_p(0))
        else:
            user32.SetWindowLongW(hwnd, GWLP_HWNDPARENT, 0)
        user32.SetWindowPos(
            handle,
            ctypes.c_void_p(0),
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED,
        )
        return True
    except Exception:
        return False


# --- широкая зона изменения размера -----------------------------------------
# Windows отдаёт курсор ресайза только в пределах системной рамки: у окна без
# толстой рамки это 1–2 px, и попасть по ним мышью почти невозможно (курсор
# приходится ловить самым кончиком стрелки). Перехватываем WM_NCHITTEST и
# расширяем край до RESIZE_GRIP пикселей внутрь клиентской области.
WM_NCHITTEST = 0x0084
HTCLIENT = 1
HTLEFT, HTRIGHT, HTTOP, HTTOPLEFT, HTTOPRIGHT = 10, 11, 12, 13, 14
HTBOTTOM, HTBOTTOMLEFT, HTBOTTOMRIGHT = 15, 16, 17
# Сколько пикселей от края считаются зоной ресайза. Системная рамка Windows
# даёт ~7 px при 100 %, но она визуально тонкая и на 150 % масштабе попасть
# в неё мышью тяжело; берём заметно больше.
RESIZE_GRIP = 10

_WNDPROC = ctypes.WINFUNCTYPE(
    ctypes.c_long, ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p
) if IS_WINDOWS else None

_subclasses: dict[int, tuple] = {}
_GRIP_RESIZABLE: dict[int, bool] = {}


def _hit_test(hwnd: int, lparam: int, grip: int) -> int:
    """Код HT* по координатам курсора: расширенная рамка + углы."""
    if not _GRIP_RESIZABLE.get(hwnd, True):
        return 0
    user32 = _user32()
    # координаты экрана упакованы в lparam как два знаковых 16-битных числа
    x = ctypes.c_short(lparam & 0xFFFF).value
    y = ctypes.c_short((lparam >> 16) & 0xFFFF).value
    rect = _RECT()
    if not user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(rect)):
        return 0
    left = x - rect.left <= grip
    right = rect.right - x <= grip
    top = y - rect.top <= grip
    bottom = rect.bottom - y <= grip
    if top and left:
        return HTTOPLEFT
    if top and right:
        return HTTOPRIGHT
    if bottom and left:
        return HTBOTTOMLEFT
    if bottom and right:
        return HTBOTTOMRIGHT
    if left:
        return HTLEFT
    if right:
        return HTRIGHT
    if top:
        return HTTOP
    if bottom:
        return HTBOTTOM
    return 0


def grip_for(hwnd: int, base: int = RESIZE_GRIP) -> int:
    """Ширина зоны ресайза в физических пикселях с учётом DPI монитора."""
    if not IS_WINDOWS:
        return base
    try:
        user32 = _user32()
        user32.GetDpiForWindow.argtypes = [ctypes.c_void_p]
        user32.GetDpiForWindow.restype = ctypes.c_uint
        dpi = int(user32.GetDpiForWindow(ctypes.c_void_p(hwnd)) or 96)
        if dpi <= 0:
            dpi = 96
        return max(base, round(base * dpi / 96))
    except Exception:
        return base


# Живые WndProc-объекты: ctypes-колбэк обязан существовать, пока его знает
# Windows. Без этой ссылки Python освобождал функцию, и окно падало на первом
# же сообщении (приложение закрывалось сразу после запуска).
_PROCS: dict[int, object] = {}


def enable_resize_edges(hwnd: int, grip: int | None = None, *, resizable: bool = True) -> bool:
    """Расширить зону изменения размера окна до краёв клиентской области.

    Окно остаётся обычным (с заголовком и системной анимацией), но курсор
    ресайза возникает за ``grip`` физических пикселей до края — попасть мышью
    легко даже по тонкой внутренней линии рамки.

    ``grip=None`` — взять RESIZE_GRIP с поправкой на DPI монитора.
    Повторный вызов безопасен: подкласс ставится один раз на hwnd.
    """
    if not IS_WINDOWS or not hwnd or _WNDPROC is None:
        return False
    _GRIP_RESIZABLE[hwnd] = bool(resizable)
    width = grip_for(hwnd) if grip is None else max(1, int(grip))
    if hwnd in _subclasses:
        old, _prev = _subclasses[hwnd]
        _subclasses[hwnd] = (old, width)
        return True
    try:
        user32 = _user32()
        user32.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(_RECT)]
        user32.GetWindowRect.restype = ctypes.c_int
        user32.DefWindowProcW.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint,
            ctypes.c_void_p,
            ctypes.c_void_p,
        ]
        user32.DefWindowProcW.restype = ctypes.c_long
        user32.CallWindowProcW.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_uint,
            ctypes.c_void_p,
            ctypes.c_void_p,
        ]
        user32.CallWindowProcW.restype = ctypes.c_long

        proc = _proc_for(hwnd)
        old = user32.SetWindowLongPtrW(
            ctypes.c_void_p(hwnd), GWL_WNDPROC, ctypes.cast(proc, ctypes.c_void_p)
        )
        if not old:
            return False
        # держим объект живым: иначе ctypes-колбэк освободится и окно упадёт
        _PROCS[hwnd] = proc
        _subclasses[hwnd] = (old, width)
        return True
    except Exception:
        _PROCS.pop(hwnd, None)
        return False


def _proc_for(hwnd: int):
    """WndProc для конкретного окна (Tk держит свой — вызываем его через CallWindowProc)."""
    grip = RESIZE_GRIP

    def proc(window, message, wparam, lparam):
        if message == WM_NCHITTEST:
            code = _hit_test(hwnd, lparam, _subclasses.get(hwnd, (0, grip))[1])
            if code:
                return code
        old = _subclasses.get(hwnd, (0,))[0]
        user32 = _user32()
        if old:
            return user32.CallWindowProcW(
                ctypes.c_void_p(old), ctypes.c_void_p(window), message, wparam, lparam
            )
        return user32.DefWindowProcW(ctypes.c_void_p(window), message, wparam, lparam)

    return _WNDPROC(proc)


def disable_resize_edges(hwnd: int) -> None:
    """Вернуть стандартное поведение (например, окно развернули на весь экран)."""
    _GRIP_RESIZABLE[hwnd] = False


def apply_overlay_styles(hwnd: int, click_through: bool, topmost: bool = True) -> bool:
    """Сквозной, неактивируемый, всегда сверху. Возвращает True при успехе."""
    if not IS_WINDOWS or not hwnd:
        return False
    try:
        user32 = _user32()
        style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        style |= WS_EX_LAYERED | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
        if click_through:
            style |= WS_EX_TRANSPARENT
        else:
            style &= ~WS_EX_TRANSPARENT
        if topmost:
            style |= WS_EX_TOPMOST
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)
        user32.SetWindowPos(
            hwnd,
            HWND_TOPMOST if topmost else 0,
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
        )
        return True
    except Exception:
        return False


def keep_topmost(hwnd: int) -> bool:
    """Повторно «прибивает» окно поверх всех, не показывая скрытое и не дёргая z-order зря."""
    if not IS_WINDOWS or not hwnd:
        return False
    try:
        user32 = _user32()
        style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE) or 0
        if style & WS_EX_TOPMOST:
            return True
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_TOPMOST)
        user32.SetWindowPos(
            hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE
        )
        return True
    except Exception:
        return False


def d3d_exclusive_fullscreen() -> bool | None:
    """Exclusive DirectX fullscreen (не Borderless).

    Windows выставляет QUNS_RUNNING_D3D_FULL_SCREEN, пока игра держит
    exclusive mode. Borderless/Windowed обычно дают ACCEPTS_NOTIFICATIONS.
    None — не Windows или API недоступен.
    """
    if not IS_WINDOWS:
        return None
    try:
        shell32 = ctypes.windll.shell32
        state = ctypes.c_int(0)
        # HRESULT S_OK == 0
        hr = int(shell32.SHQueryUserNotificationState(ctypes.byref(state)))
        if hr != 0:
            return None
        return int(state.value) == QUNS_RUNNING_D3D_FULL_SCREEN
    except (AttributeError, OSError, ValueError):
        return None


def foreground_fullscreen(exclude_hwnd: int = 0) -> bool | None:
    """Полноэкранное ли окно в фокусе (эвристика без различия exclusive/borderless).

    Для предупреждения оверлея используйте `d3d_exclusive_fullscreen`.
    """
    if not IS_WINDOWS:
        return None
    try:
        user32 = ctypes.windll.user32
        hwnd = int(user32.GetForegroundWindow() or 0)
        if not hwnd or hwnd == exclude_hwnd:
            return None
        if user32.IsZoomed(hwnd):
            return False
        rect = _RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return None
        monitor = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
        info = _MONITORINFO()
        info.cbSize = ctypes.sizeof(_MONITORINFO)
        if not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            return None
        mon = info.rcMonitor
        covers = (
            rect.left <= mon.left
            and rect.top <= mon.top
            and rect.right >= mon.right
            and rect.bottom >= mon.bottom
        )
        if not covers:
            return False
        style = user32.GetWindowLongW(hwnd, GWL_STYLE)
        # безрамочное окно на весь монитор — либо borderless, либо exclusive
        return not bool(style & WS_CAPTION)
    except Exception:
        return None


class TopmostKeeper(threading.Thread):
    """Фоновый «сторож» topmost + детектор exclusive DirectX fullscreen."""

    def __init__(
        self,
        hwnd_provider: Callable[[], int],
        interval: float = 2.0,
        on_fullscreen: Callable[[bool | None], None] | None = None,
    ) -> None:
        super().__init__(name="edhud-topmost", daemon=True)
        self.hwnd_provider = hwnd_provider
        self.interval = interval
        self.on_fullscreen = on_fullscreen
        self.fullscreen: bool | None = None
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def run(self) -> None:
        while not self._stop.is_set():
            try:
                hwnd = self.hwnd_provider()
                if hwnd:
                    keep_topmost(hwnd)
                    state = d3d_exclusive_fullscreen()
                    if state != self.fullscreen:
                        self.fullscreen = state
                        if self.on_fullscreen is not None:
                            self.on_fullscreen(state)
            except Exception:
                pass
            self._stop.wait(self.interval)
