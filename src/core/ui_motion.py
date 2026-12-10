"""Original CSS/SVG/JS UI motion helpers for OddVault (reduced-motion & compositor safe)."""

import html
from typing import Optional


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
            f'<span class="oddvault-count" data-target="{tested_accuracy * 100:.1f}" '
            f'data-decimals="1" data-suffix="%">{tested_accuracy:.1%}</span>'
            f' tested (<span class="oddvault-count" data-target="{int(sample_size)}" '
            f'data-decimals="0" data-suffix="">{int(sample_size)}</span> games)'
        )
    else:
        acc_html = "Not tested yet"

    return (
        f'<div class="conf-ring-row">'
        f'<div class="conf-ring-wrap" role="img" aria-label="Model confidence {html.escape(pct_text)}">'
        f'<svg viewBox="0 0 46 46" width="46" height="46" class="conf-ring-svg">'
        f'<circle cx="23" cy="23" r="18" fill="none" stroke="#1F2D26" stroke-width="4.2"/>'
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
        f'data-suffix="{html.escape(suffix)}">{html.escape(formatted)}</span>'
    )


COUNT_UP_JS_HTML = """
<script>
(() => {
    try {
        if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
            return;
        }
        const doc = window.parent.document;
        if (!window.parent.__oddvaultCounted) {
            window.parent.__oddvaultCounted = new WeakSet();
        }
        const seen = window.parent.__oddvaultCounted;
        const els = doc.querySelectorAll('.oddvault-count, [data-testid="stMetricValue"]');
        const duration = 380;
        els.forEach((el) => {
            if (seen.has(el)) return;
            seen.add(el);
            let targetNum, decimals = 0, prefix = '', suffix = '';
            if (el.classList && el.classList.contains('oddvault-count')) {
                targetNum = parseFloat(el.dataset.target);
                decimals = parseInt(el.dataset.decimals || '0', 10);
                prefix = el.dataset.prefix || '';
                suffix = el.dataset.suffix || '';
            } else {
                const raw = (el.innerText || '').trim();
                const m = raw.match(/^([^0-9\\-]*)(\\-?\\d+(?:\\.\\d+)?)(.*)$/);
                if (!m) return;
                prefix = m[1];
                targetNum = parseFloat(m[2]);
                decimals = m[2].includes('.') ? m[2].split('.')[1].length : 0;
                suffix = m[3];
            }
            if (!Number.isFinite(targetNum) || targetNum === 0) return;
            const start = performance.now();
            const step = (now) => {
                const t = Math.min(1, (now - start) / duration);
                const eased = 1 - Math.pow(1 - t, 3);
                el.textContent = prefix + (targetNum * eased).toFixed(decimals) + suffix;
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
