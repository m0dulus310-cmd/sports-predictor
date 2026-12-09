"""Value analysis module for comparing model vs bookmaker probabilities."""

from .analysis import (
    odds_to_implied_prob,
    remove_margin,
    compute_double_chance_odds,
    bookmaker_probs_match_winner,
    bookmaker_probs_over_under,
    bookmaker_probs_btts,
    bookmaker_probs_double_chance,
    get_pick_odds_and_bookmaker_prob,
    is_value_pick,
    value_edge,
    VALUE_THRESHOLD,
    BET_TYPE_WIN_CONDITIONS,
)

__all__ = [
    "odds_to_implied_prob",
    "remove_margin",
    "compute_double_chance_odds",
    "bookmaker_probs_match_winner",
    "bookmaker_probs_over_under",
    "bookmaker_probs_btts",
    "bookmaker_probs_double_chance",
    "get_pick_odds_and_bookmaker_prob",
    "is_value_pick",
    "value_edge",
    "VALUE_THRESHOLD",
    "BET_TYPE_WIN_CONDITIONS",
]