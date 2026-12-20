"""Poisson + Dixon-Coles score-grid prediction model for Football.

Every market (1X2, Double Chance, Over/Under 1.5/2.5/3.5, BTTS, Top Scores)
is derived from a single 8x8 score probability grid built from each team's
attack/defence strengths, shots on target, form, rest days, and home advantage.
"""

import math
from typing import Dict, List, Optional, Tuple

LEAGUE_AVG_HOME_GOALS = 1.48
LEAGUE_AVG_AWAY_GOALS = 1.18
DIXON_COLES_RHO = -0.10
MAX_GOALS_GRID = 7


def _poisson_pmf(k: int, lam: float) -> float:
    return math.exp(-lam) * (lam ** k) / math.factorial(k)


def _tau_dc(hg: int, ag: int, lam_h: float, lam_a: float, rho: float = DIXON_COLES_RHO) -> float:
    """Dixon-Coles low-score correlation adjustment for 0-0, 1-0, 0-1, 1-1."""
    if hg == 0 and ag == 0:
        return max(0.1, 1.0 - lam_h * lam_a * rho)
    if hg == 1 and ag == 0:
        return max(0.1, 1.0 + lam_a * rho)
    if hg == 0 and ag == 1:
        return max(0.1, 1.0 + lam_h * rho)
    if hg == 1 and ag == 1:
        return max(0.1, 1.0 - rho)
    return 1.0


def build_score_grid(lam_h: float, lam_a: float) -> List[List[float]]:
    """Build normalized (MAX_GOALS_GRID+1) x (MAX_GOALS_GRID+1) score probability matrix."""
    grid: List[List[float]] = []
    total = 0.0
    for hg in range(MAX_GOALS_GRID + 1):
        row = []
        p_h = _poisson_pmf(hg, lam_h)
        for ag in range(MAX_GOALS_GRID + 1):
            p = p_h * _poisson_pmf(ag, lam_a) * _tau_dc(hg, ag, lam_h, lam_a)
            row.append(p)
            total += p
        grid.append(row)
    if total > 0:
        for hg in range(MAX_GOALS_GRID + 1):
            for ag in range(MAX_GOALS_GRID + 1):
                grid[hg][ag] /= total
    return grid


def estimate_team_strengths(stats) -> Optional[Dict[str, float]]:
    """Compute shrunk, SOT-blended attack & defence multipliers from a TeamMatchStats row."""
    if stats is None or getattr(stats, "has_enough_data_l5", 0) != 1:
        return None
    if stats.l5_goals_for is None or stats.l5_goals_against is None:
        return None

    prior_n = float(getattr(stats, "prior_matches_count", None) or 5)
    shrink_w = prior_n / (prior_n + 4.0)

    # Blend L5 & L10 goals
    l5_gf = float(stats.l5_goals_for)
    l5_ga = float(stats.l5_goals_against)
    l10_gf = float(stats.l10_goals_for) if getattr(stats, "l10_goals_for", None) is not None else l5_gf
    l10_ga = float(stats.l10_goals_against) if getattr(stats, "l10_goals_against", None) is not None else l5_ga
    raw_gf = 0.60 * l5_gf + 0.40 * l10_gf
    raw_ga = 0.60 * l5_ga + 0.40 * l10_ga

    # Reduce lucky/unlucky variance using shots on target when available (~0.30 goals per SOT)
    sot_f = getattr(stats, "l5_shots_on_target_for", None)
    sot_a = getattr(stats, "l5_shots_on_target_against", None)
    if sot_f is not None:
        raw_gf = 0.68 * raw_gf + 0.32 * (float(sot_f) * 0.30)
    if sot_a is not None:
        raw_ga = 0.68 * raw_ga + 0.32 * (float(sot_a) * 0.30)

    league_avg_g = 1.33
    atk = shrink_w * (raw_gf / league_avg_g) + (1.0 - shrink_w) * 1.0
    dfn = shrink_w * (raw_ga / league_avg_g) + (1.0 - shrink_w) * 1.0

    # Form index adjustment (small, bounded +-7%)
    pts = float(getattr(stats, "l5_wins", 0) or 0) * 3.0 + float(getattr(stats, "l5_draws", 0) or 0)
    form_idx = pts / 15.0  # 0.0 to 1.0
    form_adj = 1.0 + (form_idx - 0.45) * 0.14

    # Rest days adjustment (fatigue if <= 2 days rest)
    rest = getattr(stats, "days_rest", None)
    rest_adj = 0.94 if (rest is not None and rest <= 2) else (1.02 if (rest is not None and rest >= 6) else 1.0)

    return {
        "attack": max(0.45, min(2.10, atk)),
        "defence": max(0.45, min(2.10, dfn)),
        "form_adj": form_adj,
        "rest_adj": rest_adj,
        "raw_gf": raw_gf,
        "raw_ga": raw_ga,
        "sot_f": float(sot_f) if sot_f is not None else None,
        "sot_a": float(sot_a) if sot_a is not None else None,
        "form_idx": form_idx,
        "days_rest": rest,
    }


def predict_poisson_markets(home_stats, away_stats, home_name: str = "Home", away_name: str = "Away") -> Dict:
    """Compute expected goals, score grid, and consistent probabilities for every market."""
    hs = estimate_team_strengths(home_stats)
    as_ = estimate_team_strengths(away_stats)
    if hs is None or as_ is None:
        return {
            "sufficient_data": False,
            "reason": "No prediction: not enough data (need 5+ prior matches for both teams).",
        }

    lam_h = LEAGUE_AVG_HOME_GOALS * hs["attack"] * as_["defence"] * hs["form_adj"] * hs["rest_adj"]
    lam_a = LEAGUE_AVG_AWAY_GOALS * as_["attack"] * hs["defence"] * as_["form_adj"] * as_["rest_adj"]
    lam_h = max(0.25, min(4.20, lam_h))
    lam_a = max(0.20, min(3.80, lam_a))

    grid = build_score_grid(lam_h, lam_a)

    p_h = sum(grid[i][j] for i in range(MAX_GOALS_GRID + 1) for j in range(i))
    p_d = sum(grid[i][i] for i in range(MAX_GOALS_GRID + 1))
    p_a = sum(grid[i][j] for i in range(MAX_GOALS_GRID + 1) for j in range(i + 1, MAX_GOALS_GRID + 1))

    p_1x = p_h + p_d
    p_x2 = p_d + p_a
    p_12 = p_h + p_a

    p_over_15 = sum(grid[i][j] for i in range(MAX_GOALS_GRID + 1) for j in range(MAX_GOALS_GRID + 1) if i + j >= 2)
    p_over_25 = sum(grid[i][j] for i in range(MAX_GOALS_GRID + 1) for j in range(MAX_GOALS_GRID + 1) if i + j >= 3)
    p_over_35 = sum(grid[i][j] for i in range(MAX_GOALS_GRID + 1) for j in range(MAX_GOALS_GRID + 1) if i + j >= 4)
    p_under_25 = 1.0 - p_over_25

    p_btts_yes = sum(grid[i][j] for i in range(1, MAX_GOALS_GRID + 1) for j in range(1, MAX_GOALS_GRID + 1))
    p_btts_no = 1.0 - p_btts_yes

    flat_scores = sorted(
        ((grid[i][j], f"{i}-{j}") for i in range(MAX_GOALS_GRID + 1) for j in range(MAX_GOALS_GRID + 1)),
        reverse=True,
    )[:3]

    # Specific data-backed reasons (no generic filler)
    reasons = [
        f"Expected goals: {home_name} {lam_h:.2f}, {away_name} {lam_a:.2f}.",
        f"Last 5–10 weighted goals/game: {home_name} {hs['raw_gf']:.2f} for / {hs['raw_ga']:.2f} against; {away_name} {as_['raw_gf']:.2f} for / {as_['raw_ga']:.2f} against.",
    ]
    if hs["sot_f"] is not None and as_["sot_f"] is not None:
        reasons.append(f"Shots on target (L5 avg): {home_name} {hs['sot_f']:.1f}, {away_name} {as_['sot_f']:.1f}.")
    if hs["days_rest"] is not None and as_["days_rest"] is not None:
        reasons.append(f"Rest days: {home_name} {hs['days_rest']}d, {away_name} {as_['days_rest']}d.")

    return {
        "sufficient_data": True,
        "lambda_home": round(lam_h, 4),
        "lambda_away": round(lam_a, 4),
        "home_attack": round(hs["attack"], 4),
        "home_defence": round(hs["defence"], 4),
        "away_attack": round(as_["attack"], 4),
        "away_defence": round(as_["defence"], 4),
        "prob_home": round(p_h, 4),
        "prob_draw": round(p_d, 4),
        "prob_away": round(p_a, 4),
        "prob_1x": round(p_1x, 4),
        "prob_x2": round(p_x2, 4),
        "prob_12": round(p_12, 4),
        "prob_over_15": round(p_over_15, 4),
        "prob_over_25": round(p_over_25, 4),
        "prob_under_25": round(p_under_25, 4),
        "prob_over_35": round(p_over_35, 4),
        "prob_btts_yes": round(p_btts_yes, 4),
        "prob_btts_no": round(p_btts_no, 4),
        "top_scores": [{"score": sc, "prob": round(pr, 4)} for pr, sc in flat_scores],
        "reasons": reasons,
    }
