"""Bet-type hero cards with original per-bet-type SVG icons, honest qualification wording,
max-three-numbers cards, a thin tested-accuracy progress bar (60% marker), and paired
home/away bar visuals. All icons are original SVG shapes (no external assets)."""

import html
import math
from typing import Dict, List, Optional, Tuple

LIT_COLOR = "#4ADE80"
DIM_COLOR = "#2F4A3D"
TRACK_COLOR = "#1F3329"
WARN_COLOR = "#F59E0B"


def esc(s) -> str:
    return html.escape(str(s if s is not None else ""))


# ---------------------------------------------------------------------------
# SVG icon primitives
# ---------------------------------------------------------------------------

def _svg_open(size: int = 56) -> str:
    return (
        f'<svg viewBox="0 0 40 40" width="{size}" height="{size}" fill="none" '
        f'aria-hidden="true" style="display:inline-block;vertical-align:middle;">'
    )


def _svg_close() -> str:
    return "</svg>"


def _arc_path(cx: float, cy: float, r: float, a1_deg: float, a2_deg: float) -> str:
    a1, a2 = math.radians(a1_deg), math.radians(a2_deg)
    x1, y1 = cx + r * math.cos(a1), cy + r * math.sin(a1)
    x2, y2 = cx + r * math.cos(a2), cy + r * math.sin(a2)
    return f'M {x1:.2f} {y1:.2f} A {r} {r} 0 0 1 {x2:.2f} {y2:.2f}'


def _text(x: float, y: float, txt: str, size: int = 7) -> str:
    return (
        f'<text x="{x}" y="{y}" text-anchor="middle" font-size="{size}" '
        f'font-weight="700" fill="{LIT_COLOR}">{esc(txt)}</text>'
    )


# ---------------------------------------------------------------------------
# Per-bet-type icons
# ---------------------------------------------------------------------------

def icon_double_chance(lit: frozenset, center_text: str = "", size: int = 56) -> str:
    """Ring with three 120-degree segments (home, draw, away). `lit` holds covered keys."""
    spans = [("home", 90, 210), ("draw", 210, 330), ("away", 330, 450)]
    parts = [_svg_open(size)]
    for s, a1, a2 in spans:
        color = LIT_COLOR if s in lit else DIM_COLOR
        d = _arc_path(20.0, 20.0, 15.0, a1, a2)
        parts.append(f'<path d="{d}" stroke="{color}" stroke-width="2.5" fill="none"/>')
    if center_text:
        parts.append(_text(20.0, 24.0, center_text))
    parts.append(_svg_close())
    return "".join(parts)


def icon_match_winner(lit_side: str, center_text: str = "", size: int = 56) -> str:
    """Ring with a single lit segment (top half when home is favoured)."""
    parts = [_svg_open(size)]
    d_top = _arc_path(20.0, 20.0, 15.0, 90, 270)
    d_bot = _arc_path(20.0, 20.0, 15.0, 270, 450)
    color = LIT_COLOR if lit_side == "home" else DIM_COLOR
    parts.append(f'<path d="{d_top}" stroke="{color}" stroke-width="2.5" fill="none"/>')
    parts.append(f'<path d="{d_bot}" stroke="{DIM_COLOR}" stroke-width="2.5" fill="none"/>')
    if center_text:
        parts.append(_text(20.0, 24.0, center_text))
    parts.append(_svg_close())
    return "".join(parts)


def icon_btts(size: int = 56) -> str:
    """Two overlapping circles."""
    parts = [_svg_open(size)]
    parts.append(f'<circle cx="16" cy="20" r="9" stroke="{LIT_COLOR}" stroke-width="2.5" fill="none"/>')
    parts.append(f'<circle cx="24" cy="20" r="9" stroke="{LIT_COLOR}" stroke-width="2.5" fill="none"/>')
    parts.append(_svg_close())
    return "".join(parts)


def icon_over_under(line_value: float, total_range: float = 200.0, size: int = 56) -> str:
    """Horizontal bar with a marker at the line (2.5)."""
    parts = [_svg_open(size)]
    y = 20.0
    x1, x2 = 6.0, 34.0
    parts.append(f'<line x1="{x1}" y1="{y}" x2="{x2}" y2="{y}" stroke="{TRACK_COLOR}" stroke-width="2.5"/>')
    frac = max(0.0, min(1.0, line_value / total_range)) if total_range else 0.0
    mx = x1 + (x2 - x1) * frac
    parts.append(f'<circle cx="{mx:.1f}" cy="{y}" r="2.6" fill="{LIT_COLOR}"/>')
    parts.append(_svg_close())
    return "".join(parts)


def icon_corners(size: int = 56) -> str:
    """A small corner-flag shape."""
    parts = [_svg_open(size)]
    parts.append(f'<line x1="14" y1="8" x2="14" y2="34" stroke="{LIT_COLOR}" stroke-width="2.5"/>')
    parts.append(f'<path d="M14 14 L28 8 L28 20 Z" stroke="{LIT_COLOR}" stroke-width="2.5" fill="none"/>')
    parts.append(_svg_close())
    return "".join(parts)


def icon_shots_on_target(size: int = 56) -> str:
    """A target (concentric circles)."""
    parts = [_svg_open(size)]
    cx, cy = 20.0, 20.0
    for r in (12.0, 8.0, 4.0):
        parts.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" stroke="{LIT_COLOR}" stroke-width="2.5" fill="none"/>')
    parts.append(f'<circle cx="{cx}" cy="{cy}" r="1.6" fill="{LIT_COLOR}"/>')
    parts.append(_svg_close())
    return "".join(parts)


def icon_fallback(size: int = 56) -> str:
    """Consistent fallback for sport-specific bet types (game winner / spread / total)."""
    parts = [_svg_open(size)]
    parts.append(f'<circle cx="20" cy="20" r="10" stroke="{LIT_COLOR}" stroke-width="2.5" fill="none"/>')
    parts.append(f'<circle cx="20" cy="20" r="4" stroke="{LIT_COLOR}" stroke-width="2.5" fill="none"/>')
    parts.append(f'<circle cx="20" cy="20" r="1.4" fill="{LIT_COLOR}"/>')
    parts.append(_svg_close())
    return "".join(parts)


def double_chance_lit(pick: str) -> frozenset:
    p = (pick or "").strip().upper()
    if p.startswith("1X"):
        return frozenset({"home", "draw"})
    if p.startswith("12"):
        return frozenset({"home", "away"})
    if p.startswith("X2"):
        return frozenset({"draw", "away"})
    return frozenset()


def bet_type_icon_svg(bt: str, lit: Optional[frozenset] = None, lit_side: Optional[str] = None,
                       center_text: str = "", line_value: float = 2.5, size: int = 56) -> str:
    bt = (bt or "").lower()
    if bt in ("double_chance", "dc"):
        return icon_double_chance(frozenset(lit or ()), center_text=center_text, size=size)
    if bt in ("match_winner", "game_winner"):
        return icon_match_winner(lit_side or "home", center_text=center_text, size=size)
    if bt == "btts":
        return icon_btts(size=size)
    if bt in ("over_under_25", "over_under", "ou25"):
        return icon_over_under(line_value=line_value, size=size)
    if bt in ("corners",):
        return icon_corners(size=size)
    if bt in ("shots_on_target",):
        return icon_shots_on_target(size=size)
    return icon_fallback(size=size)


# ---------------------------------------------------------------------------
# Honest badge + tested-accuracy progress bar
# ---------------------------------------------------------------------------

def badge_and_progress_html(qualified: bool, tested_accuracy: Optional[float]) -> Tuple[str, str]:
    """Return (badge_html, progress_bar_html).

    Green (Reliable) only when qualified; otherwise amber 'Not reliable yet' with a
    thin progress bar showing tested accuracy against a 60% marker.
    """
    if qualified:
        badge = f'<span class="badge badge-reliable"><span aria-hidden="true">✓ </span>Reliable</span>'
    else:
        badge = f'<span class="badge badge-warning"><span aria-hidden="true">⚠ </span>Not reliable yet</span>'
    acc_txt = f"{tested_accuracy * 100:.1f}%" if tested_accuracy is not None else "Not tested"
    pct = max(0.0, min(100.0, tested_accuracy * 100.0)) if tested_accuracy is not None else 0.0
    color = LIT_COLOR if qualified else WARN_COLOR
    progress = (
        f'<div class="bet-progress-track" role="progressbar" aria-label="Tested accuracy {acc_txt} against the 60 percent bar">'
        f'<div class="bet-progress-fill" style="width:{pct:.1f}%;background:{color};"></div>'
        f'<div class="bet-progress-marker" style="left:60%;background:{color};"></div>'
        f'</div>'
    )
    return badge, progress


# ---------------------------------------------------------------------------
# Hero card per bet type
# ---------------------------------------------------------------------------

def render_bet_type_card_html(item: Dict) -> str:
    bt = str(item.get("type") or "match_winner")
    label = esc(item.get("bet_label") or bt)
    pick = esc(item.get("plain_pick") or "")
    qualified = bool(item.get("qualified"))
    tested_acc = item.get("tested_accuracy")
    sample = item.get("sample_size")
    odds = item.get("odds")

    badge, progress = badge_and_progress_html(qualified, tested_acc)

    lit = double_chance_lit(pick) if bt in ("double_chance", "dc") else None
    lit_side = None
    if bt in ("match_winner", "game_winner"):
        lit_side = "home" if "Home" in (pick or "") else "away"
    match_prob = item.get("model_prob") if item.get("model_prob") is not None else item.get("confidence")
    if isinstance(match_prob, (int, float)):
        center = f"{float(match_prob) * 100:.0f}%"
    elif tested_acc is not None:
        center = f"{tested_acc * 100:.0f}%"
    else:
        center = ""
    svg = bet_type_icon_svg(bt, lit=lit, lit_side=lit_side, center_text=center)
    if not qualified:
        # Honest colours: the ring/icon is amber unless the bet type is qualified.
        svg = svg.replace(LIT_COLOR, WARN_COLOR)

    parts = []
    parts.append('<div class="bet-card oddvault-enter" data-testid="bet-card" style="display:flex;gap:0.5rem;">')
    parts.append(f'<div class="bet-card-icon">{svg}</div>')
    parts.append('<div class="bet-card-body">')
    parts.append(f'<div class="bet-card-title">{label}: {pick}</div>')
    parts.append(f'<div class="bet-card-badge">{badge}</div>')
    if isinstance(match_prob, (int, float)):
        parts.append(f'<div class="bet-card-num">This match: <strong>{float(match_prob) * 100:.1f}%</strong></div>')
    if tested_acc is not None:
        sample_str = f" ({int(sample)} games · 60% bar)" if sample is not None else " (60% bar)"
        parts.append(f'<div class="bet-card-num">Bet type record: <strong>{tested_acc * 100:.1f}%</strong>{sample_str}</div>')
    if odds is not None:
        parts.append(f'<div class="bet-card-num">Odds: <strong>{esc(odds)}</strong></div>')
    parts.append(progress)
    reasons = list(item.get("reasons") or [])
    parts.append('<details class="bet-card-why">')
    parts.append('<summary>Why this pick?</summary>')
    if reasons:
        parts.append('<ul class="bet-card-why-list">')
        for r in reasons:
            parts.append(f'<li>{esc(r)}</li>')
        parts.append('</ul>')
    parts.append('</details>')
    parts.append('</div>')
    parts.append('</div>')

    acc_txt = f"{tested_acc * 100:.1f}%" if tested_acc is not None else "Not tested"
    if not qualified:
        sr = f"{label}, {acc_txt} tested accuracy, below the 60 percent bar, not reliable yet"
    else:
        sr = f"{label}, {acc_txt} tested accuracy, qualified (60 percent bar met)"
    sr_span = f'<span class="sr-only">{esc(sr)}</span>'
    return "".join(parts) + sr_span


# ---------------------------------------------------------------------------
# Paired home/away bars and expected total vs line
# ---------------------------------------------------------------------------

def render_pair_bars_html(pairs: List[Tuple[str, Optional[float]]]) -> str:
    """Two small bars, one per team, with the number at the end of each bar."""
    if not pairs:
        return ""
    max_val = max([v for _, v in pairs if v is not None], default=None)
    if max_val is None or max_val <= 0:
        max_val = 1.0
    parts = ['<div class="pair-bars" role="group" aria-label="Team comparison bars">']
    for lbl, val in pairs:
        val_txt = f"{val:.1f}" if val is not None else "N/A"
        if val is None:
            width = 0.0
        else:
            width = max(0.0, min(100.0, (val / max_val) * 100.0))
        parts.append('<div class="pair-bar-row" style="display:flex;align-items:center;gap:0.4rem;margin-bottom:0.25rem;">')
        parts.append(f'<span class="pair-bar-label">{esc(lbl)}</span>')
        parts.append(f'<div class="pair-bar-track" style="flex:1;">')
        parts.append(f'<div class="pair-bar-fill" style="width:{width:.1f}%;background:{LIT_COLOR};"></div>')
        parts.append(f'</div>')
        parts.append(f'<span class="pair-bar-value">{esc(val_txt)}</span>')
        parts.append('</div>')
    parts.append('</div>')
    return "".join(parts)


def render_expected_total_vs_line_html(expected_total: float, line: float) -> str:
    """One large projected total number with a marker against the betting line."""
    parts = [
        '<div class="expected-total-wrap" role="group" aria-label="Projected total with betting line marker">',
        f'<span class="expected-total-num">{expected_total:.1f}</span>',
        f'<span class="expected-total-vs">vs line {line:.1f}</span>',
    ]
    return "".join(parts)


def render_bet_type_cards_html(items: List[Dict]) -> str:
    """Render a list of bet-type hero cards (one per bet type)."""
    return "".join(render_bet_type_card_html(item) for item in items)
