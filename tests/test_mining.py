# Created by nc.ai 1.2.15 on Papasha 2026-11-15 12:15:00
"""Вкладка «Добыча»: справочник материалов, индекс цен, разбор Spansh."""
import time

from edhud import hudmodel, mining, miningsearch, prices
from edhud.config import Config
from edhud.i18n import t
from edhud.miningui import (
    KIND_GEO,
    KIND_PML,
    KIND_RING,
    MiningTab,
    filter_rows_by_kind,
    rows_from_remote,
    rows_from_state,
)
from edhud.model import Body, GameState


# --------------------------------------------------------------- справочник
def test_material_grades_and_rows():
    assert mining.material_grade("Polonium") == 4
    assert mining.material_grade("Iron") == 1
    assert mining.material_grade("Нет такого") == 0

    materials = {"Iron": 23.5, "Polonium": 1.8, "Carbon": 10.8}
    rows = mining.material_rows(materials)
    assert rows[0][0] == "Polonium"  # редкое вперёд
    assert rows[0][2] == 4
    assert mining.format_materials(materials, limit=2).startswith("Polonium 1.8%")


def test_surface_site_signal_detection():
    assert mining.has_surface_site({"Planetary Mining Location": 6})
    assert mining.has_surface_site({"Geological": 3})
    assert not mining.has_surface_site({"Biological": 2})
    assert not mining.has_surface_site(None)


def test_ring_revenue_and_kind():
    hotspots = {"Alexandrite": 2, "Platinum": 1}
    assert mining.ring_revenue(hotspots, 100) == 236_000 * 100
    assert mining.ring_revenue(hotspots, 0) == 0
    assert mining.ring_kind([{"type": "Icy"}, {"type": "Rocky"}]) == "Icy · Rocky"


# -------------------------------------------------------------- индекс цен
def test_market_index_ingests_journal_and_eddn(tmp_path):
    index = prices.MarketIndex(tmp_path / "prices.json")

    event = {
        "event": "Market",
        "StarSystem": "Sol",
        "StationName": "Galileo",
        "Items": [
            {"Name": "Platinum", "SellPrice": 81_000},
            {"Name": "Gold", "SellPrice": 40_000},
            {"Name": "Biowaste", "SellPrice": 100},  # не добывается — мимо
        ],
    }
    assert index.ingest_market_event(event) == 2
    assert index.best("Platinum").price == 81_000
    assert index.best("Biowaste") is None

    better = {
        "event": "commodity",
        "systemName": "Achenar",
        "stationName": "Dawes",
        "commodities": [{"name": "Platinum", "sellPrice": 95_000}],
    }
    assert index.ingest_commodity(better) == 1
    quote = index.best("platinum")
    assert quote.price == 95_000 and quote.system == "Achenar"

    worse = dict(better, commodities=[{"name": "Platinum", "sellPrice": 1}])
    assert index.ingest_commodity(worse) == 0  # хуже — не перезаписываем
    assert index.best("Platinum").price == 95_000

    index.save()
    reloaded = prices.MarketIndex(tmp_path / "prices.json")
    assert len(reloaded) == 2
    assert reloaded.best("Platinum").price == 95_000


def test_market_index_prunes_stale_quotes(tmp_path):
    index = prices.MarketIndex(tmp_path / "prices.json", max_age_days=1.0)
    index.add("Platinum", "Old", "Old", 1000, updated=time.time() - 3 * 86400)
    assert index.prune() == 1
    assert len(index) == 0


# ------------------------------------------------------------------- Spansh
SPANSH_BODY = {
    "name": "Mercury",
    "system_name": "Sol",
    "system_id64": 10477373803,
    "body_id": 1,
    "subtype": "Metal-rich body",
    "distance": 0.0,
    "distance_to_arrival": 156.3,
    "is_landable": True,
    "signals": [
        {"name": "Planetary Mining Location", "count": 6},
        {"name": "Human", "count": 6},
    ],
    "materials": [{"name": "Iron", "share": 23.5}, {"name": "Polonium", "share": 1.8}],
    "rings": [],
}


def test_parse_spansh_body():
    body = miningsearch.parse_body(SPANSH_BODY)
    assert body is not None
    assert body.system == "Sol" and body.name == "Mercury"
    assert body.has_surface_site()
    assert body.share("Polonium") == 1.8
    assert body.best_material()[0] == "Polonium"
    assert body.signals_label() == f"{t('mining.pml')} ×6"


def test_pick_surface_sorts_by_material_share():
    rich = miningsearch.parse_body(SPANSH_BODY)
    poor = miningsearch.parse_body(
        {
            **SPANSH_BODY,
            "name": "Callisto",
            "materials": [{"name": "Polonium", "share": 0.4}],
        }
    )
    assert rich is not None and poor is not None
    picked = miningsearch.pick_surface([poor, rich], "Polonium")
    assert [body.name for body in picked] == ["Mercury", "Callisto"]

    # без материала — по расстоянию, но фильтр по точкам добычи остаётся
    star = miningsearch.parse_body({**SPANSH_BODY, "name": "Star", "is_landable": False})
    assert star is not None
    assert [body.name for body in miningsearch.pick_surface([rich, star])] == ["Mercury"]


def test_pick_rings_prefers_current_system():
    ringed = miningsearch.parse_body({**SPANSH_BODY, "name": "5", "rings": [{"type": "Icy"}]})
    local = miningsearch.parse_body({**SPANSH_BODY, "name": "6", "rings": [{"type": "Metallic"}]})
    assert ringed is not None and local is not None
    picked = miningsearch.pick_rings([ringed, local], "Sol")
    assert len(picked) == 2


# ------------------------------------------------------------- построение строк
def _state_with_bodies() -> GameState:
    state = GameState()
    state.system.name = "Test"
    geo = Body(body_id=1, name="Test 1", planet_class="Rocky body", landable=True)
    geo.geo_signals = 2
    geo.materials = {"Iron": 20.0, "Polonium": 2.5}
    geo.distance_ls = 500.0
    ring = Body(body_id=2, name="Test 2", planet_class="Icy body")
    ring.has_rings = True
    ring.hotspots = {"Alexandrite": 3}
    ring.materials = {"Iron": 10.0}
    state.system.bodies[1] = geo
    state.system.bodies[2] = ring
    return state


def test_rows_from_state(tmp_path):
    state = _state_with_bodies()
    index = prices.MarketIndex(tmp_path / "prices.json")
    index.add("Alexandrite", "Somewhere", "Sol", 250_000)

    rows = rows_from_state(state, index)
    assert len(rows) == 2
    geo_row = next(row for row in rows if row.body == "Test 1")
    assert geo_row.material == "Polonium" and geo_row.share == 2.5
    assert geo_row.kind == KIND_GEO
    ring_row = next(row for row in rows if row.body == "Test 2")
    assert ring_row.price == 250_000 and ring_row.price_exact
    assert ring_row.hotspots == {"Alexandrite": 3}
    assert ring_row.kind == KIND_RING
    assert [row.kind for row in filter_rows_by_kind(rows, KIND_GEO)] == [KIND_GEO]
    assert [row.kind for row in filter_rows_by_kind(rows, KIND_RING)] == [KIND_RING]
    assert filter_rows_by_kind(rows, KIND_PML) == []


def test_rows_from_state_pml_separate_from_geo():
    state = GameState()
    state.system.name = "RhinoSys"
    body = Body(body_id=1, name="Rhino 1", planet_class="Rocky body", landable=True)
    body.mining_locations = 12
    body.geo_signals = 3
    body.materials = {"Iron": 20.0, "Polonium": 1.2}
    state.system.bodies[1] = body

    rows = rows_from_state(state)
    assert len(rows) == 2
    pml_row = next(row for row in rows if row.pml_count)
    geo_row = next(row for row in rows if row.kind == KIND_GEO)
    assert pml_row.pml_count == 12
    assert pml_row.kind == KIND_PML
    assert pml_row.sites == f"{t('mining.pml')} ×12"
    assert pml_row.material == "" and pml_row.share == 0.0
    assert geo_row.sites == f"{t('mining.geological')} ×3"
    assert geo_row.material == "Polonium"
    assert rows[0] is pml_row  # больше PML — выше
    assert len(filter_rows_by_kind(rows, KIND_PML)) == 1
    assert len(filter_rows_by_kind(rows, KIND_GEO)) == 1


def test_rows_from_state_pml_only():
    state = GameState()
    state.system.name = "OnlyPml"
    icy = Body(body_id=1, name="Icy A", planet_class="Icy body", landable=True)
    icy.mining_locations = 4
    rocky = Body(body_id=2, name="Rocky B", planet_class="Rocky body", landable=True)
    rocky.mining_locations = 4
    state.system.bodies[1] = icy
    state.system.bodies[2] = rocky

    rows = rows_from_state(state)
    assert len(rows) == 2
    assert all(row.pml_count == 4 for row in rows)
    assert rows[0].body == "Rocky B"  # rocky выше icy при равном PML


def test_local_signature_tracks_pml():
    colors = {"bg": "#000", "panel": "#111", "fg": "#fff", "muted": "#888", "accent": "#f80", "row": "#111"}
    tab = MiningTab.__new__(MiningTab)
    tab.colors = colors

    state = GameState()
    state.system.name = "Sig"
    body = Body(body_id=7, name="P", planet_class="Rocky body")
    state.system.bodies[7] = body
    before = MiningTab._local_signature(tab, state)
    body.mining_locations = 9
    after = MiningTab._local_signature(tab, state)
    assert before != after
    assert after[1][0][1] == 9


def test_hud_shows_pml():
    state = GameState()
    state.system.name = "HudPml"
    body = Body(body_id=1, name="Hud 1", planet_class="Rocky body", landable=True)
    body.mining_locations = 8
    state.system.bodies[1] = body
    state.current_body_id = 1

    text = hudmodel.build_view(state, Config()).body_row.text
    assert "PML" in text
    assert "8" in text


def test_rows_from_remote_uses_price_index(tmp_path):
    body = miningsearch.parse_body(
        {**SPANSH_BODY, "rings": [{"type": "Metallic"}]}
    )
    assert body is not None
    index = prices.MarketIndex(tmp_path / "prices.json")
    rows = rows_from_remote([body], "Platinum", index)
    # поверхностная точка + кольцо
    assert len(rows) == 2
    ring_row = next(row for row in rows if row.rings)
    assert ring_row.price == mining.hotspot_avg_price("Platinum")  # индекса нет — средняя
    assert not ring_row.price_exact
