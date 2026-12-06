# Created by nc.ai 1.2.15 on Papasha 2026-12-06
"""Тесты не должны показывать окна на экране.

Проблема: `tk.Tk()` и `tk.Toplevel()` (MainWindow, панель био, настройки)
создают настоящие окна. `withdraw()` на корне не мешает `Toplevel` всплыть
поверх игры, а прогон набора создаёт десятки окон — они мешают работать.

Решение: любое созданное окно сразу делаем **полностью прозрачным** и не
topmost. Окно остаётся mapped, поэтому тесты геометрии и `update_idletasks`
работают как раньше, но на экране его не видно и фокус оно не забирает.
Корень `Tk()` дополнительно уводим в `withdraw()`: он тестам не нужен как
видимое окно, а `Toplevel` от этого не страдает.

Вызывается из `tests/__init__.py` и `tests/conftest.py`, то есть при любом
способе запуска: `unittest discover`, `pytest`, `python -m unittest`.

`EDHUD_TEST_SHOW_WINDOWS=1` отключает прятание — если окно действительно надо
посмотреть глазами.
"""
from __future__ import annotations

import os
import tkinter

_SHOW = os.environ.get("EDHUD_TEST_SHOW_WINDOWS") == "1"
_applied = False


def _transparent(win) -> None:  # type: ignore[no-untyped-def]
    """Сделать окно невидимым, но живым (mapped) для тестов геометрии."""
    if _SHOW:
        return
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
    if _SHOW:
        return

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
