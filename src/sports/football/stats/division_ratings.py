"""Cross-division team strength ratings and form index (strictly prior-only).

Handles clubs moving up (promotion) or down (relegation) between tiers, plus
multi-tier cup matches, using only earlier matches (< before_date).
"""

from datetime import date
from typing import Dict, List, Optional

DEFAULT_TIER_STEP_GAP = 0.35  # expected goal-diff step per division tier


def compute_division_strength_offsets(
    matches: List[Dict],
    league_tiers: Dict[str, int],
    before_date: Optional[date] = None,
) -> Dict[int, float]:
    """Learn per-tier strength offsets from clubs that played across tiers before before_date."""
    # Track each team's average goal difference per tier before before_date
    team_tier_gd: Dict[str, Dict[int, List[float]]] = {}
    for m in matches:
        md = m.get("match_date")
        if before_date is not None and md is not None and md >= before_date:
            continue
        hs = m.get("home_score")
        as_ = m.get("away_score")
        if hs is None or as_ is None:
            continue
        tier = int(league_tiers.get(m.get("league", ""), 1))
        gd = float(hs) - float(as_)
        team_tier_gd.setdefault(m["home_team"], {}).setdefault(tier, []).append(gd)
        team_tier_gd.setdefault(m["away_team"], {}).setdefault(tier, []).append(-gd)

    # Empirical adjacent-tier drops from clubs appearing in multiple tiers
    step_diffs: List[float] = []
    for t_map in team_tier_gd.values():
        tiers_present = sorted(t_map.keys())
        if len(tiers_present) >= 2:
            for i in range(len(tiers_present) - 1):
                hi_t, lo_t = tiers_present[i], tiers_present[i + 1]
                if lo_t - hi_t == 1 and len(t_map[hi_t]) >= 5 and len(t_map[lo_t]) >= 5:
                    hi_avg = sum(t_map[hi_t]) / len(t_map[hi_t])
                    lo_avg = sum(t_map[lo_t]) / len(t_map[lo_t])
                    step_diffs.append(max(0.10, min(0.80, lo_avg - hi_avg)))

    learned_step = (
        round((DEFAULT_TIER_STEP_GAP * 5 + sum(step_diffs)) / (5 + len(step_diffs)), 3)
        if step_diffs
        else DEFAULT_TIER_STEP_GAP
    )
    return {t: round(-(t - 1) * learned_step, 3) for t in range(1, 7)}


def rate_team_across_divisions(
    team: str,
    current_league: str,
    current_tier: int,
    matches: List[Dict],
    league_tiers: Dict[str, int],
    before_date: Optional[date] = None,
    min_prior_games: int = 5,
) -> Dict:
    """Compute a team's division-adjusted rating & form index strictly from earlier games."""
    offsets = compute_division_strength_offsets(matches, league_tiers, before_date=before_date)
    cur_offset = offsets.get(int(current_tier), -(int(current_tier) - 1) * DEFAULT_TIER_STEP_GAP)

    prior = []
    for m in matches:
        md = m.get("match_date")
        if before_date is not None and md is not None and md >= before_date:
            continue
        if m.get("home_score") is None or m.get("away_score") is None:
            continue
        if m.get("home_team") != team and m.get("away_team") != team:
            continue
        is_home = m.get("home_team") == team
        gf = float(m["home_score"] if is_home else m["away_score"])
        ga = float(m["away_score"] if is_home else m["home_score"])
        pts = 3.0 if gf > ga else (1.0 if gf == ga else 0.0)
        m_tier = int(league_tiers.get(m.get("league", ""), current_tier))
        m_offset = offsets.get(m_tier, -(m_tier - 1) * DEFAULT_TIER_STEP_GAP)
        # Adjust performance by division-strength difference (m_offset - cur_offset)
        adj_gd = (gf - ga) + (m_offset - cur_offset)
        prior.append({"date": md, "tier": m_tier, "adj_gd": adj_gd, "pts": pts, "offset_diff": m_offset - cur_offset})

    prior.sort(key=lambda x: x["date"] or date.min)
    n = len(prior)
    if n < min_prior_games:
        return {
            "team": team,
            "sufficient_data": False,
            "prior_games": n,
            "rating": None,
            "form_index": None,
            "promoted_or_relegated": False,
            "note": "not enough data",
        }

    recent = prior[-10:]
    l5 = prior[-5:]
    avg_adj_gd = sum(r["adj_gd"] for r in recent) / len(recent)
    raw_form = sum(r["pts"] for r in l5) / (3.0 * len(l5))
    # Adjust form slightly when stepping up/down divisions
    avg_diff = sum(r["offset_diff"] for r in l5) / len(l5)
    adj_form = max(0.0, min(1.0, raw_form + avg_diff * 0.15))

    prev_tiers = {r["tier"] for r in recent}
    moved = any(t != int(current_tier) for t in prev_tiers)
    note = "Adjusted for promotion/relegation" if moved else "Same-division form"

    return {
        "team": team,
        "sufficient_data": True,
        "prior_games": n,
        "rating": round(avg_adj_gd, 3),
        "form_index": round(adj_form, 3),
        "promoted_or_relegated": moved,
        "note": note,
    }
