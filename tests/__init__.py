"""Общие настройки набора тестов (работают и под pytest, и под unittest).

Главное здесь — окна: прогон набора создаёт десятки `Tk`/`Toplevel`, и раньше
они всплывали на экране (`withdraw()` корня не мешает `Toplevel` показаться).
Теперь это лечится на уровне библиотеки — `edhud.testing.hide_test_windows()`,
а не только в `conftest.py` (который pytest-only).
"""
from __future__ import annotations

from edhud.testing import hide_test_windows

hide_test_windows()
