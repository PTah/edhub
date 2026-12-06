"""HUD-модель: числовые значения не должны ронять сборку текста.

Регресс из `error.log`:
`TypeError: sequence item 1: expected str instance, int found` — `Segment.text`
приводился к строке только в `__post_init__`, а `BioLine.text` делал `join`
без приведения. Исключение вылетало в кадре приложения, и оверлей замирал.
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("EDHUD_LANG", "ru")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from edhud.hudmodel import BioLine, Row, Segment  # noqa: E402


class NonStringSegmentTests(unittest.TestCase):
    def test_row_text_handles_numbers(self) -> None:
        row = Row([Segment("Body"), Segment(42)])
        self.assertEqual(row.text, "Body42")

    def test_row_tail_handles_numbers(self) -> None:
        """Хвост `Row` дописывается без разделителя — важно лишь отсутствие падения."""
        row = Row([Segment("Body")], [Segment(1234)])
        self.assertEqual(row.text, "Body1234")

    def test_bioline_text_handles_numbers(self) -> None:
        line = BioLine(segments=[Segment("Bacterium"), Segment(42)])
        self.assertEqual(line.text, "Bacterium42")

    def test_bioline_tail_handles_numbers(self) -> None:
        line = BioLine(segments=[Segment("Bacterium")], tail=[Segment(8000)])
        self.assertEqual(line.text, "Bacterium  8000")

    def test_none_becomes_empty(self) -> None:
        self.assertEqual(Row([Segment(None)]).text, "")
        self.assertEqual(BioLine(segments=[Segment(None)]).text, "")


if __name__ == "__main__":
    unittest.main()
