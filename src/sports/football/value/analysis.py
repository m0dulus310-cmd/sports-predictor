"""Value analysis: compare model probabilities with bookmaker implied probabilities.

Plain-English summary:
- Bookmaker odds include a profit margin (vig). We remove it so probabilities sum to 100%.
- A 'value pick' is one where OUR model thinks the chance is meaningfully higher
  than the bookmaker's. This does NOT guarantee a win — it just means the
  odds look generous relative to our estimate.
"""

import os
import sys
from typing import Dict, Optional, Tuple

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))


def odds_to_implied_prob(odds: Optional[float]) -> Optional[float]:
    """Convert decimal odds to implied probability (1/odds)."""
    if odds is None or odds <= 1.0:
        return None
    return 1.0 / odds


def remove_margin(probs: list) -> list:
    """Remove bookmaker margin so mutually exclusive probabilities sum to 1.0.

    If probs = [0.55, 0.30, 0.20] (sum=1.05), normalise to [0.524, 0.286, 0.190].
    If any outcome probability is missing, returns a list of Nones.
    """
    if not probs or any(p is None for p in probs):
        return [None] * len(probs)
    total = sum(probs)
    if total <= 0:
        return [None] * len(probs)
    return [p / total for p in probs]


def compute_double_chance_odds(
    home_odds: Optional[float],
    draw_odds: Optional[float],
    away_odds: Optional[float],
) -> Tuple[Optional[float], Optional[float], Optional[float]]:
    """Compute realistic (dutched) Double Chance decimal odds from 1X2 odds.

    Backing both outcomes in proportion to payout yields effective decimal odds:
    1X = 1 / (1/H + 1/D), X2 = 1 / (1/D + 1/A), 12 = 1 / (1/H + 1/A).
    """
    p_h = odds_to_implied_prob(home_odds)
    p_d = odds_to_implied_prob(draw_odds)
    p_a = odds_to_implied_prob(away_odds)

    dc_1x = round(1.0 / (p_h + p_d), 3) if (p_h and p_d and (p_h + p_d) < 1.0) else None
    dc_x2 = round(1.0 / (p_d + p_a), 3) if (p_d and p_a and (p_d + p_a) < 1.0) else None
    dc_12 = round(1.0 / (p_h + p_a), 3) if (p_h and p_a and (p_h + p_a) < 1.0) else None
    return dc_1x, dc_x2, dc_12


def bookmaker_probs_match_winner(home_odds, draw_odds, away_odds):
    """Return normalised (margin-free) bookmaker probs for H/D/A."""
    probs = [odds_to_implied_prob(home_odds), odds_to_implied_prob(draw_odds), odds_to_implied_prob(away_odds)]
    return remove_margin(probs)


def bookmaker_probs_over_under(over_odds, under_odds):
    """Return normalised bookmaker probs for over/under 2.5."""
    probs = [odds_to_implied_prob(over_odds), odds_to_implied_prob(under_odds)]
    return remove_margin(probs)


def bookmaker_probs_btts(yes_odds, no_odds):
    """Return normalised bookmaker probs for BTTS yes/no."""
    probs = [odds_to_implied_prob(yes_odds), odds_to_implied_prob(no_odds)]
    return remove_margin(probs)


def bookmaker_probs_double_chance(
    home_odds=None,
    draw_odds=None,
    away_odds=None,
    dc_1x_odds=None,
    dc_x2_odds=None,
    dc_12_odds=None,
):
    """Return margin-free bookmaker probs for [1X, X2, 12].

    Note: 1X, X2, 12 overlap and cover each underlying outcome twice, so their
    margin-free probabilities sum to 2.0 (e.g. P(1X) + P(A) = 1.0).
    """
    raw_dc = [
        odds_to_implied_prob(dc_1x_odds),
        odds_to_implied_prob(dc_x2_odds),
        odds_to_implied_prob(dc_12_odds),
    ]
    if all(p is not None for p in raw_dc):
        total = sum(raw_dc)
        if total > 0:
            # Each outcome is counted in two of the three DC markets -> sum of fair probs = 2.0
            return [min(0.999, 2.0 * p / total) for p in raw_dc]

    probs = bookmaker_probs_match_winner(home_odds, draw_odds, away_odds)
    if any(p is None for p in probs):
        return [None, None, None]
    p_home, p_draw, p_away = probs
    return [p_home + p_draw, p_draw + p_away, p_home + p_away]


def get_pick_odds_and_bookmaker_prob(
    match, bet_type: str, pick: str
) -> Tuple[Optional[float], Optional[float]]:
    """Return (decimal_odds, margin_free_bookmaker_prob) for a specific pick on a Match."""
    if match is None:
        return None, None

    if bet_type == "match_winner":
        probs = bookmaker_probs_match_winner(match.home_odds, match.draw_odds, match.away_odds)
        mapping = {
            "H": (match.home_odds, probs[0]),
            "D": (match.draw_odds, probs[1]),
            "A": (match.away_odds, probs[2]),
        }
        return mapping.get(pick, (None, None))

    if bet_type == "double_chance":
        dc_1x = getattr(match, "dc_1x_odds", None)
        dc_x2 = getattr(match, "dc_x2_odds", None)
        dc_12 = getattr(match, "dc_12_odds", None)
        if dc_1x is None and dc_x2 is None and dc_12 is None:
            dc_1x, dc_x2, dc_12 = compute_double_chance_odds(
                match.home_odds, match.draw_odds, match.away_odds
            )
        probs = bookmaker_probs_double_chance(
            match.home_odds,
            match.draw_odds,
            match.away_odds,
            dc_1x_odds=dc_1x,
            dc_x2_odds=dc_x2,
            dc_12_odds=dc_12,
        )
        mapping = {
            "1X": (dc_1x, probs[0]),
            "X2": (dc_x2, probs[1]),
            "12": (dc_12, probs[2]),
        }
        return mapping.get(pick, (None, None))

    if bet_type == "over_under_25":
        probs = bookmaker_probs_over_under(match.over_25_odds, match.under_25_odds)
        if pick in ("Over 2.5", "Over"):
            return match.over_25_odds, probs[0]
        if pick in ("Under 2.5", "Under"):
            return match.under_25_odds, probs[1]
        return None, None

    if bet_type == "btts":
        probs = bookmaker_probs_btts(match.btts_yes_odds, match.btts_no_odds)
        if pick == "Yes":
            return match.btts_yes_odds, probs[0]
        if pick == "No":
            return match.btts_no_odds, probs[1]
        return None, None

    return None, None


# Value threshold: model prob must exceed bookmaker prob by at least this much
VALUE_THRESHOLD = 0.05  # 5 percentage points


def is_value_pick(model_prob: float, bookmaker_prob: float, threshold: float = VALUE_THRESHOLD) -> bool:
    """Return True if model probability meaningfully exceeds bookmaker's."""
    if model_prob is None or bookmaker_prob is None:
        return False
    return (model_prob - bookmaker_prob) >= threshold


def value_edge(model_prob: float, bookmaker_prob: float) -> float:
    """How much higher (in percentage points) the model's estimate is."""
    if model_prob is None or bookmaker_prob is None:
        return 0.0
    return model_prob - bookmaker_prob


# Map bet type -> which pick label counts as "winning"
BET_TYPE_WIN_CONDITIONS = {
    "match_winner": lambda match, pick: (
        (pick == "H" and match.result == "H") or
        (pick == "A" and match.result == "A") or
        (pick == "D" and match.result == "D")
    ),
    "double_chance": lambda match, pick: (
        (pick == "1X" and match.result in ("H", "D")) or
        (pick == "X2" and match.result in ("A", "D")) or
        (pick == "12" and match.result in ("H", "A"))
    ),
    "over_under_25": lambda match, pick: (
        (pick in ("Over", "Over 2.5") and (match.home_score + match.away_score) > 2.5) or
        (pick in ("Under", "Under 2.5") and (match.home_score + match.away_score) < 2.5)
    ),
    "btts": lambda match, pick: (
        (pick == "Yes" and match.home_score > 0 and match.away_score > 0) or
        (pick == "No" and (match.home_score == 0 or match.away_score == 0))
    ),
}