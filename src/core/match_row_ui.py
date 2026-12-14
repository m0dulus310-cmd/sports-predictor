"""Accessible whole-card clickable match rows, URL state (?match=ID), and popup CSS."""

import html
from typing import Dict, Optional, Tuple


def build_match_uid(sport: str, match_id: int) -> str:
    slug = (sport or "Football").strip().lower().replace(" ", "_")
    return f"{slug}:{int(match_id)}"


def build_teams_match_uid(sport: str, league: str, home_team: str, away_team: str) -> str:
    slug = (sport or "Football").strip().lower().replace(" ", "_")
    return f"teams:{slug}:{league}|{home_team}|{away_team}"


def parse_match_uid(uid: str) -> Optional[Dict]:
    if not uid or not isinstance(uid, str):
        return None
    raw = uid.strip()
    if raw.startswith("teams:"):
        rest = raw[len("teams:"):]
        if ":" not in rest:
            return None
        slug, payload = rest.split(":", 1)
        parts = payload.split("|")
        if len(parts) != 3:
            return None
        sport_map = {
            "football": "Football",
            "basketball": "Basketball",
            "american_football": "American Football",
            "ice_hockey": "Ice Hockey",
        }
        return {
            "kind": "teams",
            "sport": sport_map.get(slug, "Football"),
            "league": parts[0],
            "home_team": parts[1],
            "away_team": parts[2],
            "uid": raw,
        }
    if ":" not in raw:
        return None
    slug, mid_str = raw.split(":", 1)
    try:
        mid = int(mid_str)
    except ValueError:
        return None
    sport_map = {
        "football": "Football",
        "basketball": "Basketball",
        "american_football": "American Football",
        "ice_hockey": "Ice Hockey",
    }
    if slug not in sport_map:
        return None
    return {
        "kind": "id",
        "sport": sport_map[slug],
        "match_id": mid,
        "uid": raw,
    }


def render_clickable_match_row_html(
    match_uid: str,
    home_team: str,
    away_team: str,
    meta_line: str,
    center_pill: str,
    badges_html: str = "",
    sub_line: str = "",
    extra_html: str = "",
    h_avatar_html: str = "",
    a_avatar_html: str = "",
    is_featured: bool = False,
    is_bookmarked: bool = False,
    show_actions: bool = True,
    aria_when: str = "",
) -> str:
    """Render an accessible whole-card button + sibling bookmark/share buttons (no nested interactive elements)."""
    feat_cls = " card-featured" if is_featured else ""
    when_txt = f", {aria_when}" if aria_when else ""
    aria_lbl = html.escape(f"{home_team} v {away_team}{when_txt}, open match details")
    safe_uid = html.escape(match_uid)

    actions_html = ""
    if show_actions:
        bm_lbl = "Remove bookmark" if is_bookmarked else "Bookmark match"
        bm_icon = "★" if is_bookmarked else "☆"
        bm_cls = "ov-row-act-btn is-saved" if is_bookmarked else "ov-row-act-btn"
        actions_html = (
            f'<div class="ov-row-actions">'
            f'<button type="button" class="{bm_cls}" data-ov-bookmark="{safe_uid}" '
            f'aria-label="{html.escape(bm_lbl)} ({html.escape(home_team)} v {html.escape(away_team)})" '
            f'aria-pressed="{"true" if is_bookmarked else "false"}" title="{html.escape(bm_lbl)}">{bm_icon}</button>'
            f'<button type="button" class="ov-row-act-btn" data-ov-share="{safe_uid}" '
            f'aria-label="Copy link for {html.escape(home_team)} v {html.escape(away_team)}" '
            f'title="Copy match link">Share</button>'
            f'</div>'
        )

    return (
        f'<div class="ov-match-card-wrap{feat_cls}">'
        f'<button type="button" class="ov-match-row-btn" data-ov-match="{safe_uid}" '
        f'id="ov-row-{safe_uid}" aria-label="{aria_lbl}">'
        f'<div class="card-meta">{html.escape(meta_line)}</div>'
        f'<div class="match-row-head">'
        f'<div class="match-team-side">{h_avatar_html}<span class="match-team-name">{html.escape(home_team)}</span></div>'
        f'<div class="match-center-score">{center_pill}</div>'
        f'<div class="match-team-side match-team-away"><span class="match-team-name">{html.escape(away_team)}</span>{a_avatar_html}</div>'
        f'</div>'
        f'{f"<div class=\'ov-row-badges\'>{badges_html}</div>" if badges_html else ""}'
        f'{f"<div class=\'card-meta\' style=\'margin-top:0.35rem;\'>{html.escape(sub_line)}</div>" if sub_line else ""}'
        f'{extra_html}'
        f'</button>'
        f'{actions_html}'
        f'</div>'
    )


MATCH_POPUP_CSS = """
.ov-match-card-wrap {
    position: relative;
    display: flex;
    align-items: stretch;
    background: #121A16;
    border: 1px solid #1F2D26;
    border-radius: 14px;
    margin-bottom: 0.65rem;
    transition: transform 180ms cubic-bezier(0.22, 1, 0.36, 1), border-color 180ms ease, box-shadow 180ms ease;
}
.ov-match-card-wrap.card-featured {
    border-color: rgba(34, 197, 94, 0.5);
    box-shadow: 0 0 18px rgba(34, 197, 94, 0.08);
}
.ov-match-card-wrap:hover {
    transform: translateY(-2px);
    border-color: #22C55E;
    box-shadow: 0 6px 20px rgba(34, 197, 94, 0.14);
}
.ov-match-row-btn {
    flex: 1 1 auto;
    min-height: 44px;
    width: 100%;
    text-align: left;
    background: transparent;
    border: none;
    color: #F1F5F2;
    padding: 0.85rem 1rem;
    cursor: pointer;
    border-radius: 14px;
    font: inherit;
    transition: background-color 150ms ease, transform 120ms ease;
}
.ov-match-row-btn:active {
    transform: scale(0.992);
    background: rgba(34, 197, 94, 0.06);
}
.ov-match-row-btn:focus-visible, .ov-row-act-btn:focus-visible {
    outline: 2px solid #4ADE80;
    outline-offset: 2px;
}
.ov-row-actions {
    display: flex;
    flex-direction: column;
    justify-content: center;
    gap: 0.35rem;
    padding: 0.55rem 0.65rem 0.55rem 0;
    flex-shrink: 0;
}
.ov-row-act-btn {
    min-width: 44px;
    min-height: 36px;
    padding: 0.25rem 0.55rem;
    border-radius: 9px;
    border: 1px solid #1F2D26;
    background: #0E1512;
    color: #8FA39A;
    font-size: 0.8rem;
    cursor: pointer;
    transition: border-color 150ms ease, color 150ms ease, background-color 150ms ease;
}
.ov-row-act-btn:hover {
    border-color: #22C55E;
    color: #F1F5F2;
}
.ov-row-act-btn.is-saved {
    color: #4ADE80;
    border-color: rgba(74, 222, 128, 0.45);
}
.ov-row-badges { margin-top: 0.35rem; }

@media (max-width: 768px) {
    [data-testid="stDialog"] [role="dialog"] {
        width: 100vw !important;
        max-width: 100vw !important;
        height: 100dvh !important;
        max-height: 100dvh !important;
        margin: 0 !important;
        border-radius: 0 !important;
    }
}
@media (prefers-reduced-motion: reduce) {
    .ov-match-card-wrap, .ov-match-row-btn, .ov-row-act-btn {
        transition: none !important;
        transform: none !important;
    }
}
"""
