# Created by nc.ai 1.2.15 on Papasha 2026-12-06
"""Грейды сырья, номер точки PML и привязка «минерал × элемент».

Справочник грейдов долго был неполным и перепутанным: Chromium, Manganese и
Zinc стояли в G1, хотя они G2; Cadmium, Niobium, Molybdenum, Tin, Tungsten —
в G2 вместо G3; Selenium и Tellurium — в G3 вместо G4. Тесты фиксируют
таблицу по эталону семи линий обмена Material Trader.
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("EDHUD_LANG", "ru")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from edhud import mining  # noqa: E402
from edhud.miningstats import (  # noqa: E402
    MATERIAL_WINDOW_SEC,
    MiningMetrics,
    element_columns,
    element_matrix,
)
from edhud.model import GameState, Status, is_pml_target, pml_index  # noqa: E402


# ------------------------------------------------------------------ грейды
class GradeTests(unittest.TestCase):
    def test_seven_per_grade(self) -> None:
        """У каждого грейда ровно семь элементов — как в обмене Material Trader."""
        for grade in (1, 2, 3, 4):
            names = [name for name, value in mining.RAW_MATERIAL_GRADE.items() if value == grade]
            self.assertEqual(len(names), 7, f"GRADE {grade}: {sorted(names)}")

    def test_total_is_twenty_eight(self) -> None:
        self.assertEqual(len(mining.RAW_MATERIAL_GRADE), 28)

    def test_previously_missing_materials(self) -> None:
        """Lead, Rhenium, Boron раньше попадали в «без грейда»."""
        self.assertEqual(mining.material_grade("Lead"), 1)
        self.assertEqual(mining.material_grade("Rhenium"), 1)
        self.assertEqual(mining.material_grade("Boron"), 3)

    def test_previously_wrong_grades(self) -> None:
        """Эти значения были сдвинуты на грейд вниз."""
        self.assertEqual(mining.material_grade("Chromium"), 2)
        self.assertEqual(mining.material_grade("Manganese"), 2)
        self.assertEqual(mining.material_grade("Zinc"), 2)
        self.assertEqual(mining.material_grade("Cadmium"), 3)
        self.assertEqual(mining.material_grade("Niobium"), 3)
        self.assertEqual(mining.material_grade("Molybdenum"), 3)
        self.assertEqual(mining.material_grade("Tin"), 3)
        self.assertEqual(mining.material_grade("Tungsten"), 3)
        self.assertEqual(mining.material_grade("Selenium"), 4)
        self.assertEqual(mining.material_grade("Tellurium"), 4)

    def test_exchange_lines_cover_all_grades(self) -> None:
        """Семь линий по четыре грейда — все 28 элементов без повторов."""
        seen: list[str] = []
        for line in mining.RAW_MATERIAL_LINES:
            self.assertEqual(len(line), 4)
            for grade, name in enumerate(line, start=1):
                self.assertEqual(mining.material_grade(name), grade)
                seen.append(name)
        self.assertEqual(len(seen), 28)
        self.assertEqual(set(seen), set(mining.RAW_MATERIAL_GRADE))

    def test_order_matches_game_trader(self) -> None:
        order = mining.raw_material_order()
        self.assertEqual(order["Carbon"], (0, 1))
        self.assertEqual(order["Yttrium"], (0, 4))
        self.assertEqual(order["Antimony"], (6, 4))

    def test_canonical_names_from_journal(self) -> None:
        """Журнал пишет `$lead_name;` и `lead`, наша таблица — `Lead`."""
        self.assertEqual(mining.material_canonical("$lead_name;"), "Lead")
        self.assertEqual(mining.material_canonical("lead"), "Lead")
        self.assertEqual(mining.material_canonical("$Lead_Name;"), "Lead")
        self.assertEqual(mining.material_canonical("sulfur"), "Sulphur")
        self.assertEqual(mining.material_canonical("tellurium"), "Tellurium")
        self.assertEqual(mining.material_canonical(""), "")

    def test_material_choice_list_sorted_by_grade(self) -> None:
        """Список в интерфейсе строится по грейдам: редкие сверху."""
        choices = sorted(mining.RAW_MATERIAL_GRADE.items(), key=lambda item: (-item[1], item[0].lower()))
        self.assertEqual(choices[0][1], 4)
        self.assertEqual(choices[-1][1], 1)


# --------------------------------------------------------------- номер PML
class PmlIndexTests(unittest.TestCase):
    def test_extracts_index(self) -> None:
        self.assertEqual(pml_index("$PlanetaryMiningLocation_Name;:#index=7;"), "7")
        self.assertEqual(pml_index("$PlanetaryMiningLocation_Name;:#index=12;"), "12")

    def test_tolerates_case_and_spacing(self) -> None:
        self.assertEqual(pml_index("$planetarymininglocation_name;:#INDEX=4;"), "4")

    def test_without_index_is_still_pml(self) -> None:
        """Точка без номера остаётся точкой — просто номер неизвестен."""
        self.assertIsNone(pml_index("$PlanetaryMiningLocation_Name;"))
        self.assertTrue(is_pml_target("$PlanetaryMiningLocation_Name;"))

    def test_other_targets_are_not_pml(self) -> None:
        for name in ("Galileo", "Sol 4", "ABC-123", "", None):
            self.assertIsNone(pml_index(name), name)
            self.assertFalse(is_pml_target(name), name)

    def test_status_parses_destination(self) -> None:
        status = Status()
        status.update(
            {
                "Flags": 0,
                "Destination": {
                    "Name": "$PlanetaryMiningLocation_Name;:#index=3;",
                    "Body": 12,
                    "System": 55,
                },
            }
        )
        self.assertEqual(status.destination_pml_index, "3")
        self.assertEqual(status.destination_body, 12)
        self.assertEqual(status.destination_system, 55)

    def test_status_clears_when_target_gone(self) -> None:
        """Цель сняли — номер не должен остаться от прошлого кадра Status."""
        status = Status()
        status.update(
            {
                "Flags": 0,
                "Destination": {"Name": "$PlanetaryMiningLocation_Name;:#index=3;", "Body": 12},
            }
        )
        self.assertEqual(status.destination_pml_index, "3")
        status.update({"Flags": 0})
        self.assertIsNone(status.destination_pml_index)
        self.assertIsNone(status.destination_body)


# ------------------------------------------------- статистика «минерал × элемент»
class ElementMatrixTests(unittest.TestCase):
    def setUp(self) -> None:
        self.metrics = MiningMetrics()
        self.metrics.boundary("LaunchSRV")

    def test_element_attached_to_nearby_mineral(self) -> None:
        self.metrics.apply({"event": "MiningRefined", "Type": "$tritium_name;"}, now=1000.0)
        self.metrics.apply(
            {"event": "MaterialCollected", "Category": "Raw", "Name": "$tellurium_name;", "Count": 2},
            now=1001.0,
        )
        self.assertEqual(self.metrics.elements["Tritium"]["Tellurium"], 2)
        self.assertEqual(self.metrics.elements_unmatched, 0)

    def test_far_material_is_unmatched(self) -> None:
        """Вне окна связь не выдумывается: элемент уходит в «без пары»."""
        self.metrics.apply({"event": "MiningRefined", "Type": "$gold_name;"}, now=10.0)
        self.metrics.apply(
            {"event": "MaterialCollected", "Category": "Raw", "Name": "$iron_name;", "Count": 5},
            now=10.0 + MATERIAL_WINDOW_SEC + 5,
        )
        self.assertEqual(self.metrics.elements, {})
        self.assertEqual(self.metrics.elements_unmatched, 5)

    def test_two_minerals_in_window_are_ambiguous(self) -> None:
        """Два минерала рядом — связь неоднозначна, её нельзя приписать одному."""
        self.metrics.apply({"event": "MiningRefined", "Type": "$gold_name;"}, now=1.0)
        self.metrics.apply({"event": "MiningRefined", "Type": "$silver_name;"}, now=1.0)
        self.metrics.apply(
            {"event": "MaterialCollected", "Category": "Raw", "Name": "$zinc_name;", "Count": 3},
            now=1.5,
        )
        self.assertEqual(self.metrics.elements, {})
        self.assertEqual(self.metrics.elements_ambiguous, 3)

    def test_encoded_and_manufactured_ignored(self) -> None:
        """Только Category=Raw: закодированные и производственные данные не сырьё."""
        self.metrics.apply({"event": "MiningRefined", "Type": "$gold_name;"}, now=1.0)
        self.metrics.apply(
            {"event": "MaterialCollected", "Category": "Encoded", "Name": "$iron_name;", "Count": 9},
            now=1.0,
        )
        self.metrics.apply(
            {"event": "MaterialCollected", "Category": "Manufactured", "Name": "$zinc_name;", "Count": 4},
            now=1.0,
        )
        self.assertEqual(self.metrics.elements, {})
        self.assertEqual(self.metrics.elements_ambiguous, 0)
        self.assertEqual(self.metrics.elements_unmatched, 0)

    def test_session_boundary_breaks_association(self) -> None:
        """После взлёта старая тонна к новому элементу не относится."""
        self.metrics.apply({"event": "MiningRefined", "Type": "$gold_name;"}, now=1.0)
        self.metrics.boundary("Liftoff")
        self.metrics.apply(
            {"event": "MaterialCollected", "Category": "Raw", "Name": "$iron_name;", "Count": 2},
            now=1.1,
        )
        self.assertEqual(self.metrics.elements, {})
        self.assertEqual(self.metrics.elements_unmatched, 2)

    def test_reset_clears_elements(self) -> None:
        self.metrics.apply({"event": "MiningRefined", "Type": "$tritium_name;"}, now=1.0)
        self.metrics.apply(
            {"event": "MaterialCollected", "Category": "Raw", "Name": "$lead_name;", "Count": 1},
            now=1.0,
        )
        self.assertTrue(self.metrics.elements)
        self.metrics.reset()
        self.assertEqual(self.metrics.elements, {})
        self.assertEqual(self.metrics.elements_ambiguous, 0)
        self.assertEqual(self.metrics.elements_unmatched, 0)

    def test_columns_follow_trader_order(self) -> None:
        columns = element_columns()
        self.assertEqual(len(columns), 28)
        self.assertEqual(columns[0], ("Carbon", 1))
        self.assertEqual(columns[3], ("Yttrium", 4))
        self.assertEqual(columns[-1], ("Antimony", 4))

    def test_matrix_rows_and_total(self) -> None:
        elements = {"Tritium": {"Tellurium": 2}, "Gold": {"Iron": 1}}
        tonnes = {"Tritium": 5, "Gold": 3}
        rows, total = element_matrix(elements, tonnes)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0][0], "Tritium")  # сортировка по тоннам
        self.assertIsNotNone(total)
        assert total is not None
        self.assertEqual(total[1], 8)
        self.assertEqual(len(total[2]), 28)

    def test_matrix_keeps_mineral_without_elements(self) -> None:
        """Минерал, по которому элементов нет, всё равно виден — с нулями."""
        rows, _total = element_matrix({}, {"Alexandrite": 4})
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][1], 4)
        self.assertEqual(sum(rows[0][2]), 0)

    def test_matrix_skips_empty_rows(self) -> None:
        rows, total = element_matrix({}, {})
        self.assertEqual(rows, [])
        self.assertIsNone(total)

    def test_elements_property_is_copy(self) -> None:
        """UI не должно портить счётчики сеанса через возвращённый словарь."""
        self.metrics.apply({"event": "MiningRefined", "Type": "$tritium_name;"}, now=1.0)
        self.metrics.apply(
            {"event": "MaterialCollected", "Category": "Raw", "Name": "$lead_name;", "Count": 1},
            now=1.0,
        )
        copy = self.metrics.elements
        copy["Tritium"]["Lead"] = 999
        self.assertEqual(self.metrics.elements["Tritium"]["Lead"], 1)


class JournalWiringTests(unittest.TestCase):
    """События журнала должны доходить до статистики через `GameState.apply`.

    `MaterialCollected` раньше вообще не обрабатывался: обработчика не было,
    и матрица «минерал × элемент» не заполнилась бы никогда.
    """

    def make_state(self) -> GameState:
        state = GameState()
        state.apply(
            {
                "event": "Fileheader",
                "gameversion": "4.0",
                "timestamp": "2026-12-06T10:00:00Z",
            }
        )
        state.apply({"event": "LoadGame", "Commander": "Tester", "Ship": "Anaconda"})
        state.apply(
            {
                "event": "Location",
                "StarSystem": "Sol",
                "SystemAddress": 10477373803,
                "StarPos": [0.0, 0.0, 0.0],
            }
        )
        state.apply({"event": "LaunchSRV", "SRVType": "mev_rhino", "PlayerControlled": True})
        return state

    def test_material_collected_reaches_statistics(self) -> None:
        state = self.make_state()
        state.apply({"event": "MiningRefined", "Type": "$tritium_name;"})
        state.apply(
            {"event": "MaterialCollected", "Category": "Raw", "Name": "$tellurium_name;", "Count": 3}
        )
        self.assertEqual(state.mining.elements.get("Tritium", {}).get("Tellurium"), 3)

    def test_session_boundary_advances(self) -> None:
        """Взлёт/прыжок/вход закрывают сеанс копки."""
        state = self.make_state()
        before = state.mining.session_seq
        state.apply({"event": "Liftoff", "Latitude": 0.0, "Longitude": 0.0})
        self.assertGreater(state.mining.session_seq, before)

    def test_new_session_resets_elements(self) -> None:
        state = self.make_state()
        state.apply({"event": "MiningRefined", "Type": "$tritium_name;"})
        state.apply(
            {"event": "MaterialCollected", "Category": "Raw", "Name": "$lead_name;", "Count": 1}
        )
        self.assertTrue(state.mining.elements)
        state.apply({"event": "LoadGame", "Commander": "Tester", "Ship": "Anaconda"})
        self.assertEqual(state.mining.elements, {})


if __name__ == "__main__":
    unittest.main()
