"""Per-league accuracy gating and pooled-vs-separate comparison for Football.

Rules (strictly enforced, never lowered):
- Tested accuracy >= 60.0%
- Sample size >= 50 test matches
- Beats naive baseline by >= 3.0 percentage points
"""

from typing import Dict, List, Optional, Tuple

MIN_ACCURACY = 60.0
MIN_TEST_MATCHES = 50
MIN_EDGE_OVER_BASELINE = 3.0

SCORES_ONLY_BET_TYPES = ("match_winner", "double_chance", "over_under_25", "btts")


def evaluate_league_bet_type(
    predictions: List[Tuple[str, str, str]],
    coverage_tier: str = "full_stats",
    bet_type: str = "match_winner",
) -> Dict:
    """Evaluate a single league + bet type against the 60% / 50-match / +3pp rules.

    predictions: list of (predicted_pick, actual_outcome, baseline_pick)
    """
    n = len(predictions)
    if n == 0:
        return {
            "bet_type": bet_type,
            "accuracy": 0.0,
            "baseline_accuracy": 0.0,
            "edge_over_baseline": 0.0,
            "test_matches": 0,
            "qualified": False,
            "badge": "Not enough data yet",
            "fail_reason": "No finished test matches yet.",
            "scores_only_mode": coverage_tier != "full_stats",
        }

    correct = sum(1 for p, a, _ in predictions if p == a)
    base_correct = sum(1 for _, a, b in predictions if b == a)
    acc = round(100.0 * correct / n, 2)
    base_acc = round(100.0 * base_correct / n, 2)
    edge = round(acc - base_acc, 2)

    fails = []
    if n < MIN_TEST_MATCHES:
        fails.append(f"fewer than {MIN_TEST_MATCHES} test matches ({n})")
    if acc < MIN_ACCURACY:
        fails.append(f"accuracy {acc:.1f}% < {MIN_ACCURACY:.0f}%")
    if edge < MIN_EDGE_OVER_BASELINE:
        fails.append(f"edge {edge:+.1f}% < +{MIN_EDGE_OVER_BASELINE:.0f}%")

    qualified = len(fails) == 0
    badge = "Reliable" if qualified else ("Not enough data yet" if n < MIN_TEST_MATCHES else "Not reliable yet")
    return {
        "bet_type": bet_type,
        "accuracy": acc,
        "baseline_accuracy": base_acc,
        "edge_over_baseline": edge,
        "test_matches": n,
        "qualified": qualified,
        "badge": badge,
        "fail_reason": "; ".join(fails),
        "scores_only_mode": coverage_tier != "full_stats",
    }


def compare_pooled_vs_separate(
    separate_acc: float,
    pooled_acc: float,
    test_matches: int,
) -> Dict:
    """Compare per-league model vs pooled model (with league feature); use pooled only if it helps."""
    diff = round(float(pooled_acc) - float(separate_acc), 2)
    use_pooled = diff > 0.0 and test_matches >= 20
    return {
        "separate_accuracy": round(float(separate_acc), 2),
        "pooled_accuracy": round(float(pooled_acc), 2),
        "improvement_pp": diff,
        "use_pooled": use_pooled,
        "recommendation": "Use pooled model (with league feature)" if use_pooled else "Keep separate per-league model",
    }
