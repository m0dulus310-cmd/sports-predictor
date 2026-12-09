"""Value analysis: compare model probabilities with bookmaker implied probabilities.

Plain-English summary:
- Bookmaker odds include a profit margin (vig). We remove it so probabilities sum to 100%.
- A 'value pick' is one where OUR model thinks the chance is meaningfully higher
  than the bookmaker's. This does NOT guarantee a win — it just means the
  odds look generous relative to our estimate.
"""

import os
import sys
from typing import Dict, Optional

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))


def odds_to_implied_prob(odds: float) -> Optional[float]:
    """Convert decimal odds to implied probability (1/odds)."""
    if odds is None or odds <= 1.0:
        return None
    return 1.0 / odds


def remove_margin(probs: list) -> list:
    """Remove bookmaker margin so probabilities sum to 1.0.

    If probs = [0.55, 0.30, 0.20] (sum=1.05), normalise to [0.524, 0.286, 0.190].
    """
    total = sum(p for p in probs if p is not None)
    if total <= 0:
        return [None] * len(probs)
    return [p / total if p is not None else None for p in probs]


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


def bookmaker_probs_double_chance(home_odds, draw_odds, away_odds):
    """Derive double-chance implied probs from match-winner odds.

    1X = 1 - P(away win),  X2 = 1 - P(home win),  12 = 1 - P(draw)
    """
    probs = bookmaker_probs_match_winner(home_odds, draw_odds, away_odds)
    if any(p is None for p in probs):
        return [None, None, None]
    p_home, p_draw, p_away = probs
    dc_1x = p_home + p_draw
    dc_x2 = p_draw + p_away
    dc_12 = p_home + p_away
    # Normalise (should already sum ~1 but be safe)
    return remove_margin([dc_1x, dc_x2, dc_12])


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
        (pick == "Over" and (match.home_score + match.away_score) > 2.5) or
        (pick == "Under" and (match.home_score + match.away_score) < 2.5)
    ),
    "btts": lambda match, pick: (
        (pick == "Yes" and match.home_score > 0 and match.away_score > 0) or
        (pick == "No" and (match.home_score == 0 or match.away_score == 0))
    ),
}