"""Tests for the league picker and registry: continental competitions, same-name
distinctness, never-hide-with-data, and api_id-based selection.

Run with: python -m pytest tests/test_league_picker.py -q
"""
import os
import sys

project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, project_root)

from src.core.league_registry import (
    get_picker_leagues,
    sync_league_registry_from_cache,
    competition_type_for,
    picker_region_for,
    is_continental_competition,
)

DB = os.path.join(project_root, "data", "matches.db")

# Permanent API ids under test.
UCL_ID = 2
EUROPA_ID = 3
CONFERENCE_ID = 848
WORLD_CUP_ID = 1
CAF_CL_ID = 12
LIBERTADORES_ID = 13


def _registry():
    sync_league_registry_from_cache(db_path=DB)
    return get_picker_leagues(db_path=DB, show_empty=True, favorite_api_ids=[39, 140, 2])


def test_continental_competitions_appear_with_and_without_data():
    """Champions League (has data) and Europa/Conference/CAF/Libertadores (no data)
    all appear when show_empty is on, keyed by permanent api_id."""
    rows = {r["api_id"]: r for r in _registry()}

    # Champions League has 189 saved matches -> appears with data, full stats.
    assert UCL_ID in rows, "Champions League missing from picker"
    ucl = rows[UCL_ID]
    assert ucl["name"] == "UEFA Champions League"
    assert ucl["competition_type"] == "continental"
    assert ucl["matches_saved"] == 189
    assert ucl["data_loading"] is False

    # Europa League has no saved matches yet -> marked Data loading, still present.
    assert EUROPA_ID in rows, "Europa League missing from picker (show_empty)"
    assert rows[EUROPA_ID]["data_loading"] is True
    assert rows[EUROPA_ID]["matches_saved"] == 0

    # Conference League (no data) still present.
    assert CONFERENCE_ID in rows, "Europa Conference League missing from picker"
    assert rows[CONFERENCE_ID]["data_loading"] is True

    # Continental competitions from other confederations appear.
    for cid in (WORLD_CUP_ID, CAF_CL_ID, LIBERTADORES_ID):
        assert cid in rows, f"api_id {cid} missing from picker"


def test_nothing_with_saved_matches_is_hidden():
    """Any competition with saved matches must appear even with only_with_data=True."""
    rows = {r["api_id"]: r for r in get_picker_leagues(
        db_path=DB, show_empty=False, favorite_api_ids=[39, 140, 2]
    )}
    assert UCL_ID in rows, "Champions League (has saved matches) was hidden"
    assert rows[UCL_ID]["data_loading"] is False


def test_same_name_leagues_stay_distinct():
    """Several leagues share the name 'Premier League' but must stay distinct by api_id."""
    rows = {r["api_id"]: r for r in _registry()}
    premier_ids = [aid for aid, r in rows.items() if r["name"] == "Premier League"]
    assert len(premier_ids) >= 4, f"Expected at least 4 Premier Leagues, got {len(premier_ids)}"
    # Each has a distinct country/label so no two look the same.
    labels = {rows[aid]["display_label"] for aid in premier_ids}
    assert len(labels) == len(premier_ids), "Same-name leagues collided on label"
    # Champions League is never confused with a domestic Premier League.
    assert rows[UCL_ID]["name"] != "Premier League"


def test_selection_is_keyed_by_api_id_not_name():
    """Selecting the Champions League stores api_id 2, never the name string."""
    rows = {r["api_id"]: r for r in _registry()}
    assert rows[UCL_ID]["api_id"] == 2
    assert rows[UCL_ID]["name"] == "UEFA Champions League"
    # display_label never collides with domestic leagues.
    assert "World" in rows[UCL_ID]["display_label"] or "🌍" in rows[UCL_ID]["display_label"]


def test_continental_grouping_and_region():
    """Continental competitions are grouped under their permanent region, sub-grouped
    above the country list."""
    rows = _registry()
    european = [r for r in rows if r["is_continental"] and r["region"] == "Europe"]
    european_ids = {r["api_id"] for r in european}
    assert UCL_ID in european_ids
    assert EUROPA_ID in european_ids
    assert CONFERENCE_ID in european_ids
    # Non-favourite/non-popular continental group name carries the region.
    conf_group = next(r for r in rows if r["api_id"] == CONFERENCE_ID)["group"]
    assert "Europe" in conf_group


def test_competition_type_heuristic():
    """Explicit competition types: league | cup | continental | international."""
    assert competition_type_for("UEFA Champions League", "World", "Cup") == "continental"
    assert competition_type_for("UEFA Europa League", "World", "Cup") == "continental"
    assert competition_type_for("World Cup", "World", "Cup") == "international"
    assert competition_type_for("Africa Cup of Nations", "World", "Cup") == "international"
    assert competition_type_for("Premier League", "England", "League") == "league"
    assert competition_type_for("FA Cup", "England", "Cup") == "cup"


def test_picker_region_for_world_competitions():
    """Region for World competitions comes from the competition, never the name."""
    assert picker_region_for(UCL_ID, "UEFA Champions League", "World", "International") == "Europe"
    assert picker_region_for(CAF_CL_ID, "CAF Champions League", "World", "International") == "Africa"
    assert picker_region_for(LIBERTADORES_ID, "CONMEBOL Libertadores", "World", "International") == "South America"
    assert picker_region_for(WORLD_CUP_ID, "World Cup", "World", "International") == "World"


def test_is_continental_competition():
    assert is_continental_competition("continental", "World") is True
    assert is_continental_competition("international", "World") is True
    assert is_continental_competition("league", "England") is False
    assert is_continental_competition("cup", "England") is False
