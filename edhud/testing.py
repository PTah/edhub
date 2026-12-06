# Created by nc.ai 1.2.15 on Papasha 2026-12-06
"""Окна тестов не должны появляться на экране. Точка. Без исключений.

Проблема: `tk.Tk()` и `tk.Toplevel()` (MainWindow, панель био, настройки)
создают настоящие окна. `withdraw()` на корне не мешает `Toplevel` всплыть
поверх игры, а прогон набора создаёт десятки окон — они мешают работать и
забирают фокус.

Решение: любое созданное окно сразу делается **полностью прозрачным**
(`-alpha 0.0`) и не topmost. Окно остаётся mapped, поэтому геометрия,
`update_idletasks` и отрисовка работают как в жизни, но на экране его нет и
фокус оно не забирает. Корень `Tk()` вдобавок уводим в `withdraw()`.

Раньше здесь был обходной флаг `EDHUD_TEST_SHOW_WINDOWS=1`, который окна
показывал. Он удалён: показ окна во время прогона — это вмешательство в
чужую работу (окно всплывает поверх игры, крадёт фокус, его можно случайно
закрыть). Если нужно УВИДЕТЬ окно, снимайте его без показа на экране:

    python tools/snapshot_window.py out.png --tab bodies --font 12

Скрипт берёт содержимое через `PrintWindow`, окно при этом прозрачное.

Вызывается из `tests/__init__.py` и `tests/conftest.py`, то есть при любом
способе запуска: `unittest discover`, `pytest`, `python -m unittest`.
"""
from __future__ import annotations

import tkinter

_applied = False


def _transparent(win) -> None:  # type: ignore[no-untyped-def]
    """Сделать окно невидимым, но живым (mapped) для раскладки и отрисовки."""
    try:
        win.attributes("-alpha", 0.0)
    except tkinter.TclError:
        pass
    try:
        win.attributes("-topmost", False)
    except tkinter.TclError:
        pass


def hide_test_windows() -> None:
    """Пропатчить tkinter так, чтобы ни одно окно тестов не попало на экран."""
    global _applied
    if _applied:
        return
    _applied = True

    orig_tk_init = tkinter.Tk.__init__
    orig_toplevel_init = tkinter.Toplevel.__init__
    orig_deiconify = tkinter.Toplevel.deiconify
    orig_wm_deiconify = tkinter.Toplevel.wm_deiconify
    orig_lift = tkinter.Toplevel.lift
    orig_tk_lift = tkinter.Tk.lift
    orig_focus_force = tkinter.Toplevel.focus_force
    orig_tk_focus_force = tkinter.Tk.focus_force

    def quiet_tk_init(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        orig_tk_init(self, *args, **kwargs)
        # корень тестам нужен только как родитель; на экране ему делать нечего
        try:
            self.withdraw()
        except tkinter.TclError:
            pass
        _transparent(self)

    def quiet_toplevel_init(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        orig_toplevel_init(self, *args, **kwargs)
        _transparent(self)

    def quiet_deiconify(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        _transparent(self)
        result = orig_deiconify(self, *args, **kwargs)
        _transparent(self)
        return result

    def quiet_wm_deiconify(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        _transparent(self)
        result = orig_wm_deiconify(self, *args, **kwargs)
        _transparent(self)
        return result

    def quiet_lift(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        _transparent(self)
        return orig_lift(self, *args, **kwargs)

    def quiet_tk_lift(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        _transparent(self)
        return orig_tk_lift(self, *args, **kwargs)

    def quiet_focus_force(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        _transparent(self)
        return orig_focus_force(self, *args, **kwargs)

    def quiet_tk_focus_force(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        _transparent(self)
        return orig_tk_focus_force(self, *args, **kwargs)

    tkinter.Tk.__init__ = quiet_tk_init  # type: ignore[method-assign]
    tkinter.Toplevel.__init__ = quiet_toplevel_init  # type: ignore[method-assign]
    tkinter.Toplevel.deiconify = quiet_deiconify  # type: ignore[method-assign]
    tkinter.Toplevel.wm_deiconify = quiet_wm_deiconify  # type: ignore[method-assign]
    tkinter.Toplevel.lift = quiet_lift  # type: ignore[method-assign]
    tkinter.Tk.lift = quiet_tk_lift  # type: ignore[method-assign]
    tkinter.Toplevel.focus_force = quiet_focus_force  # type: ignore[method-assign]
    tkinter.Tk.focus_force = quiet_tk_focus_force  # type: ignore[method-assign]
