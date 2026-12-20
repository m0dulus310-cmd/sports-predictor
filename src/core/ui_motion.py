"""Original CSS/SVG/JS UI motion and component helpers for OddVault (reduced-motion & compositor safe)."""

from datetime import datetime, timedelta, timezone
import html
import re
from typing import Dict, List, Optional

WAT_TZ = timezone(timedelta(hours=1))


def time_greeting_wat(now_dt: Optional[datetime] = None) -> str:
    """Return a time-of-day greeting in Nigeria Time (WAT)."""
    ref = now_dt or datetime.now(WAT_TZ)
    hour = ref.hour
    if 5 <= hour < 12:
        return "Good morning"
    if 12 <= hour < 17:
        return "Good afternoon"
    return "Good evening"


def email_initials(email: Optional[str]) -> str:
    """Derive 1-2 uppercase initials from an email handle (or 'OV' for guests)."""
    if not email or "@" not in str(email):
        return "OV"
    local = str(email).split("@", 1)[0]
    parts = [p for p in re.split(r"[._\-+\s]+", local) if p]
    if len(parts) >= 2:
        return (parts[0][0] + parts[1][0]).upper()
    clean = re.sub(r"[^A-Za-z0-9]", "", local)
    if len(clean) >= 2:
        return clean[:2].upper()
    return (clean[:1] or "O").upper()


_TEAM_SKIP_TOKENS = {"FC", "CF", "AC", "SC", "SV", "AFC", "AS", "SS", "UD", "SD", "CD", "RC", "US", "SL", "JK", "FK", "BK", "IF"}


def team_initials(team_name: Optional[str]) -> str:
    """Derive clean 2-3 character initials from a club or team name (no trademarked crests)."""
    raw = str(team_name or "").strip()
    if not raw:
        return "TM"
    words = [re.sub(r"[^A-Za-z0-9]", "", w) for w in raw.split()]
    words = [w for w in words if w]
    filtered = [w for w in words if w.upper() not in _TEAM_SKIP_TOKENS] or words
    if len(filtered) == 1:
        w = filtered[0].upper()
        return w[:3] if len(w) >= 3 else w.ljust(2, w[-1])
    if len(filtered) == 2:
        # e.g. 'Real Madrid' -> 'RM', 'AJ Auxerre' -> 'AJA' when first token is short tag
        if len(filtered[0]) <= 2 and filtered[0].isupper():
            return (filtered[0] + filtered[1][0]).upper()[:3]
        return (filtered[0][0] + filtered[1][0]).upper()
    return "".join(w[0] for w in filtered[:3]).upper()


def render_token_coin_svg(size: int = 16, tone: str = "ok") -> str:
    """Render an original compact OddVault token coin SVG icon."""
    sz = max(12, min(28, int(size)))
    stroke = "#F59E0B" if tone == "low" else ("#EF4444" if tone == "empty" else "#4ADE80")
    fill = "rgba(245, 158, 11, 0.16)" if tone == "low" else ("rgba(239, 68, 68, 0.16)" if tone == "empty" else "rgba(34, 197, 94, 0.18)")
    return (
        f'<svg viewBox="0 0 20 20" width="{sz}" height="{sz}" fill="none" aria-hidden="true" '
        'style="display:inline-block;vertical-align:middle;flex-shrink:0;">'
        f'<circle cx="10" cy="10" r="8.2" fill="{fill}" stroke="{stroke}" stroke-width="1.6"/>'
        f'<circle cx="10" cy="10" r="4.4" stroke="{stroke}" stroke-width="1.25" stroke-dasharray="2.4 1.6"/>'
        f'<circle cx="10" cy="10" r="1.6" fill="{stroke}"/>'
        '</svg>'
    )


def render_token_pill_skeleton_html() -> str:
    """Reserved fixed-slot skeleton pill so the top-right balance pill never shifts layout."""
    return (
        '<div class="token-pill-skeleton" aria-hidden="true">'
        '<span class="skel-dot"></span>'
        '<span class="skel-pill-txt"></span>'
        '</div>'
    )


def render_initials_circle_html(initials: str, variant: str = "team", size: int = 34) -> str:
    """Render an original circular initials avatar badge (team or user profile)."""
    safe_init = html.escape(str(initials or "OV")[:3].upper())
    cls = "avatar-circle avatar-user" if variant == "user" else "avatar-circle avatar-team"
    sz = max(24, min(56, int(size)))
    font_px = max(10, int(sz * 0.36))
    return (
        f'<span class="{cls}" style="width:{sz}px;height:{sz}px;font-size:{font_px}px;" '
        f'aria-hidden="true">{safe_init}</span>'
    )


def _empty_icon_svg(icon_kind: str) -> str:
    """Original lightweight geometric SVG icons for empty states (40x40, green & obsidian)."""
    kind = (icon_kind or "picks").lower()
    if kind == "results":
        inner = (
            '<path d="M9 28L16 20L22 24L31 12" stroke="#4ADE80" stroke-width="2.4" '
            'stroke-linecap="round" stroke-linejoin="round"/>'
            '<circle cx="31" cy="12" r="2.6" fill="#22C55E"/>'
        )
    elif kind == "history":
        inner = (
            '<rect x="10" y="10" width="20" height="20" rx="4" stroke="#22C55E" stroke-width="2"/>'
            '<path d="M15 17H25M15 22H21" stroke="#4ADE80" stroke-width="2.2" stroke-linecap="round"/>'
        )
    elif kind == "matches":
        inner = (
            '<rect x="9" y="11" width="22" height="19" rx="4" stroke="#22C55E" stroke-width="2"/>'
            '<path d="M15 8V13M25 8V13M9 17H31" stroke="#4ADE80" stroke-width="2" stroke-linecap="round"/>'
            '<circle cx="20" cy="23.5" r="2.2" fill="#22C55E"/>'
        )
    else:  # picks / radar target
        inner = (
            '<circle cx="20" cy="20" r="10.5" stroke="#22C55E" stroke-width="2" stroke-dasharray="4 3"/>'
            '<circle cx="20" cy="20" r="4.5" stroke="#4ADE80" stroke-width="2"/>'
            '<circle cx="20" cy="20" r="1.8" fill="#4ADE80"/>'
        )
    return (
        '<svg viewBox="0 0 40 40" width="42" height="42" fill="none" aria-hidden="true">'
        '<rect x="1" y="1" width="38" height="38" rx="12" fill="#101814" stroke="#4D735F" stroke-width="1.5"/>'
        f"{inner}</svg>"
    )


def render_empty_state_html(
    icon_kind: str,
    title: str,
    reason: str,
    details_html: str = "",
) -> str:
    """Render a consistent layered dark empty-state card with original icon and plain reason."""
    svg = _empty_icon_svg(icon_kind)
    safe_title = html.escape(str(title))
    safe_reason = html.escape(str(reason))
    extra = f'<div class="empty-meta">{details_html}</div>' if details_html else ""
    return (
        '<div class="empty-card oddvault-enter" style="--stagger-i:0;">'
        f'<div class="empty-icon">{svg}</div>'
        '<div class="empty-body">'
        f'<div class="empty-title">{safe_title}</div>'
        f'<div class="empty-reason">{safe_reason}</div>'
        f"{extra}"
        '</div></div>'
    )


def render_match_progress_html(
    state: str,
    kickoff_wat: str,
    progress_pct: float = 0.0,
    status_label: str = "",
) -> str:
    """Render a thin Kickoff->Fulltime timeline bar with optional pulsing live marker."""
    pct = max(0.0, min(100.0, float(progress_pct or 0.0)))
    scale_val = max(0.02, pct / 100.0) if state in ("live", "finished") else 0.0
    safe_ko = html.escape(str(kickoff_wat or "TBD"))
    safe_lbl = html.escape(str(status_label or ""))
    if state == "live":
        dot_pos = max(4.0, min(96.0, pct))
        dot_html = f'<span class="progress-live-dot" style="left:{dot_pos:.1f}%;"></span>'
        fill_cls = "progress-fill progress-fill-live"
        right_lbl = safe_lbl or "Live"
    elif state == "finished":
        dot_html = ""
        fill_cls = "progress-fill progress-fill-done"
        right_lbl = safe_lbl or "FT"
    else:
        dot_html = ""
        fill_cls = "progress-fill"
        right_lbl = safe_lbl or "Pre-match"
    return (
        '<div class="match-progress-wrap">'
        '<div class="match-progress-labels">'
        f'<span>KO · {safe_ko}</span>'
        f'<span>{right_lbl}</span>'
        '<span>FT</span>'
        '</div>'
        '<div class="progress-track">'
        f'<div class="{fill_cls}" style="transform:scaleX({scale_val:.3f});"></div>'
        f'{dot_html}'
        '</div></div>'
    )


def format_pnl_split_html(value: float, suffix: str = "u", decimals: int = 2) -> str:
    """Format a profit/loss number prominently with dimmed decimals (e.g. +12.45u)."""
    v = float(value or 0.0)
    sign = "+" if v > 0 else ("-" if v < 0 else "")
    abs_str = f"{abs(v):.{decimals}f}"
    int_part, dec_part = abs_str.split(".", 1)
    tone_cls = "pnl-pos" if v > 0 else ("pnl-neg" if v < 0 else "pnl-flat")
    safe_suf = html.escape(suffix)
    return (
        f'<span class="pnl-hero {tone_cls}">'
        f'<span class="pnl-int">{sign}{int_part}</span>'
        f'<span class="pnl-dec">.{dec_part}{safe_suf}</span>'
        '</span>'
    )


def render_kpi_card_html(
    label: str,
    value_html: str,
    delta_text: str = "",
    delta_tone: str = "neutral",
    subtext: str = "",
    stagger_idx: int = 0,
) -> str:
    """Render a layered KPI metric card with an optional vs-last-month change chip."""
    safe_lbl = html.escape(label)
    chip_html = ""
    if delta_text:
        tone_map = {
            "up": "kpi-chip kpi-chip-up",
            "down": "kpi-chip kpi-chip-down",
            "neutral": "kpi-chip kpi-chip-neutral",
        }
        cls = tone_map.get(delta_tone, "kpi-chip kpi-chip-neutral")
        chip_html = f'<span class="{cls}">{html.escape(delta_text)}</span>'
    sub_html = f'<div class="kpi-sub">{html.escape(subtext)}</div>' if subtext else ""
    return (
        f'<div class="kpi-card oddvault-enter" style="--stagger-i:{int(stagger_idx)};">'
        '<div class="kpi-top">'
        f'<span class="kpi-label">{safe_lbl}</span>'
        f'{chip_html}'
        '</div>'
        f'<div class="kpi-value">{value_html}</div>'
        f'{sub_html}'
        '</div>'
    )


def render_market_chips_html(chips: List[Dict]) -> str:
    """Render compact tested-accuracy chips for markets on Pick or Match cards."""
    if not chips:
        return ""
    parts = []
    for ch in chips:
        lbl = html.escape(str(ch.get("label", "")))
        acc = ch.get("accuracy")
        acc_str = f"{float(acc):.1%}" if acc is not None else "Not tested"
        qual = bool(ch.get("qualified"))
        cls = "market-chip market-chip-ok" if qual else "market-chip market-chip-muted"
        parts.append(f'<span class="{cls}"><strong>{lbl}</strong> · {acc_str}</span>')
    return f'<div class="market-chip-row">{"".join(parts)}</div>'


def render_confidence_ring_html(
    prob: float,
    tested_accuracy: Optional[float] = None,
    sample_size: int = 0,
    is_premium_value: bool = False,
) -> str:
    """Render an original SVG circular green progress ring beside tested accuracy & sample size."""
    clamped = max(0.0, min(1.0, float(prob or 0.0)))
    pct_val = round(clamped * 100.0, 1)
    pct_text = f"{round(clamped * 100)}%"

    radius = 18.0
    circumference = 2.0 * 3.14159265 * radius  # ~113.10
    target_offset = circumference * (1.0 - clamped)

    ring_color = "#4ADE80" if is_premium_value else "#22C55E"
    if tested_accuracy is not None and sample_size > 0:
        acc_html = (
            f'This match: <strong>{pct_val:.1f}%</strong> · Bet type record: '
            f'<span class="oddvault-count" data-target="{tested_accuracy * 100:.1f}" '
            f'data-decimals="1" data-suffix="%">{tested_accuracy:.1%}</span>'
            f' (<span class="oddvault-count" data-target="{int(sample_size)}" '
            f'data-decimals="0" data-suffix="">{int(sample_size)}</span> games · 60% bar)'
        )
    else:
        acc_html = f"This match: <strong>{pct_val:.1f}%</strong> · Bet type record: Not tested yet"

    return (
        f'<div class="conf-ring-row">'
        f'<div class="conf-ring-wrap" role="img" aria-label="Model confidence {html.escape(pct_text)}">'
        f'<svg viewBox="0 0 46 46" width="46" height="46" class="conf-ring-svg" aria-hidden="true">'
        f'<circle cx="23" cy="23" r="18" fill="none" stroke="#2F4A3D" stroke-width="4.2"/>'
        f'<circle cx="23" cy="23" r="18" fill="none" stroke="{ring_color}" stroke-width="4.2" '
        f'stroke-linecap="round" stroke-dasharray="{circumference:.2f}" '
        f'stroke-dashoffset="{target_offset:.2f}" class="conf-ring-arc" '
        f'style="--ring-circ:{circumference:.2f}; --ring-target:{target_offset:.2f};" '
        f'transform="rotate(-90 23 23)"/>'
        f'</svg>'
        f'<span class="conf-ring-label oddvault-count" data-target="{pct_val:.0f}" data-decimals="0" data-suffix="%">{pct_text}</span>'
        f'</div>'
        f'<div class="conf-ring-meta">'
        f'<div class="conf-ring-title">Model chance</div>'
        f'<div class="conf-ring-sub">{acc_html}</div>'
        f'</div>'
        f'</div>'
    )


def render_live_badge_html(text: str = "Live") -> str:
    """Render a subtle pulsing green dot badge for live matches."""
    safe_txt = html.escape(text)
    return (
        f'<span class="badge badge-live">'
        f'<span class="live-dot-wrap" aria-hidden="true">'
        f'<span class="live-dot-ring"></span><span class="live-dot-core"></span>'
        f"</span>{safe_txt}</span>"
    )


def render_skeleton_cards_html(count: int = 3) -> str:
    """Render lightweight compositor-safe shimmer skeleton cards while content loads."""
    cards = []
    for i in range(max(1, count)):
        cards.append(
            f'<div class="card skeleton-card oddvault-enter" style="--stagger-i:{i};" aria-hidden="true">'
            f'<div class="skel-bar skel-sm"></div>'
            f'<div class="skel-bar skel-lg"></div>'
            f'<div class="skel-bar skel-md"></div>'
            f'</div>'
        )
    return "".join(cards)


def render_sport_slider_html(active_idx: int, prev_idx: int) -> str:
    """Render a 3-segment sliding green bar indicator beneath the sport tabs."""
    a_idx = max(0, min(2, int(active_idx)))
    p_idx = max(0, min(2, int(prev_idx)))
    return (
        f'<div class="sport-slider-track" aria-hidden="true">'
        f'<div class="sport-slider-thumb" '
        f'style="--from-x:{p_idx * 100}%; --to-x:{a_idx * 100}%; transform:translateX({a_idx * 100}%);"></div>'
        f"</div>"
    )


def count_up_span(value: float, suffix: str = "", decimals: int = 0, prefix: str = "") -> str:
    """Return a target-populated span that counts up smoothly once if motion is allowed."""
    formatted = f"{prefix}{value:.{decimals}f}{suffix}"
    return (
        f'<span class="oddvault-count" data-target="{value:.{decimals}f}" '
        f'data-decimals="{int(decimals)}" data-prefix="{html.escape(prefix)}" '
        f'data-suffix="{html.escape(suffix)}" data-count-key="{html.escape(formatted)}">{html.escape(formatted)}</span>'
    )


COUNT_UP_JS_HTML = """
<script>
(() => {
    try {
        const doc = window.parent.document;
        if (doc && doc.documentElement && !doc.documentElement.lang) {
            doc.documentElement.lang = 'en';
        }
        // Keyboard focus memory + basic modal focus management across Streamlit reruns
        if (doc && !window.parent.__oddvaultA11yBound) {
            window.parent.__oddvaultA11yBound = true;
            doc.addEventListener('click', (ev) => {
                const btn = ev.target && ev.target.closest ? ev.target.closest('button, a, [tabindex]') : null;
                if (btn && !btn.closest('[role="dialog"]')) {
                    window.parent.__oddvaultLastTriggerText = (btn.innerText || btn.getAttribute('aria-label') || '').trim();
                }
            }, true);
            doc.addEventListener('keydown', (ev) => {
                if (ev.key !== 'Tab') return;
                const dlg = doc.querySelector('[data-testid="stDialog"] [role="dialog"], [data-baseweb="modal"] [role="dialog"]');
                if (!dlg) return;
                const focusable = Array.from(dlg.querySelectorAll('a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])')).filter(el => el.offsetParent !== null);
                if (!focusable.length) return;
                const first = focusable[0], last = focusable[focusable.length - 1];
                if (ev.shiftKey && doc.activeElement === first) {
                    ev.preventDefault(); last.focus();
                } else if (!ev.shiftKey && doc.activeElement === last) {
                    ev.preventDefault(); first.focus();
                }
            }, true);
        }
        if (doc) {
            const openDlg = doc.querySelector('[data-testid="stDialog"] [role="dialog"], [data-baseweb="modal"] [role="dialog"]');
            if (openDlg) {
                window.parent.__oddvaultHadDialog = true;
                if (!openDlg.contains(doc.activeElement)) {
                    const firstF = openDlg.querySelector('button[aria-label="Close"], input, select, button');
                    if (firstF) firstF.focus();
                }
            } else if (window.parent.__oddvaultHadDialog) {
                window.parent.__oddvaultHadDialog = false;
                const trigTxt = window.parent.__oddvaultLastTriggerText;
                if (trigTxt) {
                    const matchBtn = Array.from(doc.querySelectorAll('button')).find(b => (b.innerText || '').trim() === trigTxt);
                    if (matchBtn) matchBtn.focus();
                }
            }
        }
        if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
            return;
        }
        if (!window.parent.__oddvaultSeenValues) {
            window.parent.__oddvaultSeenValues = new Map();
        }
        const seenVals = window.parent.__oddvaultSeenValues;
        const els = doc.querySelectorAll('.oddvault-count, [data-testid="stMetricValue"]');
        const duration = 260;
        els.forEach((el, idx) => {
            if (el.dataset.ovDone === '1') return;
            el.dataset.ovDone = '1';
            let targetNum, decimals = 0, prefix = '', suffix = '', cacheKey = '';
            if (el.classList && el.classList.contains('oddvault-count')) {
                targetNum = parseFloat(el.dataset.target);
                decimals = parseInt(el.dataset.decimals || '0', 10);
                prefix = el.dataset.prefix || '';
                suffix = el.dataset.suffix || '';
                cacheKey = 'c:' + (el.dataset.countKey || (prefix + targetNum + suffix));
            } else {
                const raw = (el.innerText || '').trim();
                const m = raw.match(/^([^0-9\\-]*)(\\-?\\d+(?:\\.\\d+)?)(.*)$/);
                if (!m) return;
                prefix = m[1];
                targetNum = parseFloat(m[2]);
                decimals = m[2].includes('.') ? m[2].split('.')[1].length : 0;
                suffix = m[3];
                cacheKey = 'm:' + idx + ':' + prefix + ':' + suffix;
            }
            if (!Number.isFinite(targetNum) || targetNum === 0) return;
            const prev = seenVals.get(cacheKey);
            if (prev === targetNum) {
                return;
            }
            const startVal = (typeof prev === 'number' && Number.isFinite(prev)) ? prev : 0;
            seenVals.set(cacheKey, targetNum);
            const start = performance.now();
            const step = (now) => {
                const t = Math.min(1, (now - start) / duration);
                const eased = 1 - Math.pow(1 - t, 3);
                const cur = startVal + (targetNum - startVal) * eased;
                el.textContent = prefix + cur.toFixed(decimals) + suffix;
                if (t < 1) {
                    requestAnimationFrame(step);
                } else {
                    el.textContent = prefix + targetNum.toFixed(decimals) + suffix;
                }
            };
            requestAnimationFrame(step);
        });
    } catch (err) {
        // Sandboxed frame or SSR: keep static server-rendered value untouched.
    }
})();
</script>
"""
