"""Окна во время прогона не должны появляться на экране.

Регресс: во время отладки таблиц снимки делались с `EDHUD_TEST_SHOW_WINDOWS=1`,
окно EDHUD всплывало поверх игры, забирало фокус и мешало работать за
компьютером (его можно было случайно закрыть). Флаг удалён, эти тесты следят,
чтобы показ окон не вернулся ни флагом окружения, ни прямым вызовом.
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("EDHUD_LANG", "ru")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from edhud import testing  # noqa: E402

testing.hide_test_windows()

import tkinter as tk  # noqa: E402


class NoVisibleWindowsTests(unittest.TestCase):
    def test_env_flag_is_gone(self) -> None:
        """Флага «показать окна» не существует — ни как чтения переменной, ни как API."""
        self.assertFalse(
            hasattr(testing, "_SHOW"),
            "в edhud.testing снова появился переключатель показа окон",
        )
        root = Path(__file__).resolve().parent.parent
        # важно чтение переменной, а не упоминание в комментарии
        pattern = "environ.get(" + chr(34) + "EDHUD_TEST_SHOW_WINDOWS"
        offenders = []
        for path in list(root.glob("edhud/**/*.py")) + list(root.glob("tests/**/*.py")):
            text = path.read_text(encoding="utf-8", errors="replace")
            if pattern in text or "environ[" + chr(34) + "EDHUD_TEST_SHOW_WINDOWS" in text:
                offenders.append(str(path.relative_to(root)))
        self.assertEqual(offenders, [], "показ окон возвращён через переменную окружения")

    def test_toplevel_stays_transparent(self) -> None:
        """Любое окно теста прозрачно и не topmost, даже после deiconify/lift."""
        root = tk.Tk()
        try:
            child = tk.Toplevel(root)
            try:
                child.deiconify()
                child.lift()
                child.focus_force()
                self.assertEqual(float(child.attributes("-alpha")), 0.0)
                self.assertFalse(bool(child.attributes("-topmost")))
            finally:
                child.destroy()
        finally:
            root.destroy()

    def test_show_windows_helper_removed(self) -> None:
        """Симметричного «показать» API нет: прятать можно только всегда."""
        for name in ("show_test_windows", "show_windows", "unhide_test_windows"):
            self.assertFalse(hasattr(testing, name), f"вернулся режим показа окон: {name}")


if __name__ == "__main__":
    unittest.main()
