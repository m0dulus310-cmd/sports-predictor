"""Shared sport plug-in registry for OddVault.

Centralizes sport metadata, league lists, bet types, and capability flags so adding
new sports (like Ice Hockey / NHL) requires registering a plugin rather than duplicating
dispatch logic across UI and reporting modules.
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


@dataclass(frozen=True)
class SportPlugin:
    key: str
    display_name: str
    icon_name: str
    leagues: Tuple[str, ...]
    bet_types: Tuple[str, ...]
    draw_possible: bool = False
    min_prior_games: int = 5
    api_budget_group: str = "shared"
    description: str = ""


SPORT_REGISTRY: Dict[str, SportPlugin] = {}


def register_sport(plugin: SportPlugin) -> SportPlugin:
    SPORT_REGISTRY[plugin.display_name] = plugin
    return plugin


def get_sport_plugin(name_or_key: str) -> Optional[SportPlugin]:
    if not name_or_key:
        return None
    if name_or_key in SPORT_REGISTRY:
        return SPORT_REGISTRY[name_or_key]
    low = name_or_key.strip().lower()
    for p in SPORT_REGISTRY.values():
        if p.key == low or p.display_name.lower() == low:
            return p
    return None


def list_sport_plugins() -> List[SportPlugin]:
    return list(SPORT_REGISTRY.values())


def list_sport_names() -> Tuple[str, ...]:
    return tuple(SPORT_REGISTRY.keys())


# Register built-in sports
register_sport(
    SportPlugin(
        key="football",
        display_name="Football",
        icon_name="volleyball",
        leagues=(
            "Premier League",
            "La Liga",
            "Bundesliga",
            "Serie A",
            "Ligue 1",
            "Champions League",
        ),
        bet_types=("match_winner", "double_chance", "over_under_2_5", "btts"),
        draw_possible=True,
        min_prior_games=5,
        api_budget_group="football",
        description="European domestic leagues and UEFA Champions League.",
    )
)

register_sport(
    SportPlugin(
        key="basketball",
        display_name="Basketball",
        icon_name="circle-dot",
        leagues=("NBA",),
        bet_types=("game_winner", "point_spread", "total_points"),
        draw_possible=False,
        min_prior_games=5,
        api_budget_group="basketball",
        description="NBA regular season and playoffs.",
    )
)

register_sport(
    SportPlugin(
        key="american_football",
        display_name="American Football",
        icon_name="shield",
        leagues=("NFL",),
        bet_types=("game_winner", "point_spread", "total_points"),
        draw_possible=False,
        min_prior_games=3,
        api_budget_group="american_football",
        description="NFL regular season and playoffs.",
    )
)

register_sport(
    SportPlugin(
        key="ice_hockey",
        display_name="Ice Hockey",
        icon_name="snowflake",
        leagues=("NHL",),
        bet_types=("game_winner", "puck_line", "total_goals"),
        draw_possible=False,
        min_prior_games=5,
        api_budget_group="ice_hockey",
        description="NHL regular season and playoffs (regulation + OT winner, puck line -1.5, total goals O/U 5.5).",
    )
)
