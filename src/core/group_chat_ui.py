"""Original OddVault messaging UI helpers & CSS (green & black theme, accessible, zero copied assets)."""

from datetime import date, datetime, timedelta, timezone
import hashlib
import html
import re
from typing import Any, Dict, Optional

_MENTION_RE = re.compile(r"(@[A-Za-z0-9_.-]{2,32})")

# Accessible high-contrast sender palette on dark #151E19 bubbles (>= 4.5:1)
_SENDER_PALETTE = (
    "#4ADE80",  # bright green
    "#60A5FA",  # sky blue
    "#FBBF24",  # amber
    "#F472B6",  # rose
    "#A78BFA",  # violet
    "#2DD4BF",  # teal
)


def sender_color(sender_id: str) -> str:
    h = int(hashlib.md5((sender_id or "").encode("utf-8")).hexdigest()[:8], 16)
    return _SENDER_PALETTE[h % len(_SENDER_PALETTE)]


def format_date_divider(dt: Optional[datetime], today: Optional[date] = None) -> str:
    if dt is None:
        return "Earlier"
    ref = today or datetime.now(timezone.utc).date()
    d = dt.date()
    if d == ref:
        return "Today"
    if d == ref - timedelta(days=1):
        return "Yesterday"
    return d.strftime("%b %d, %Y")


def should_group_messages(
    prev_msg: Optional[Dict[str, Any]],
    cur_msg: Dict[str, Any],
    window_seconds: int = 120,
) -> bool:
    """Group consecutive messages from the same sender within 2 minutes (120s)."""
    if not prev_msg or not cur_msg:
        return False
    if prev_msg.get("message_kind") == "system" or cur_msg.get("message_kind") == "system":
        return False
    if prev_msg.get("sender_id") != cur_msg.get("sender_id"):
        return False
    t1 = prev_msg.get("created_at")
    t2 = cur_msg.get("created_at")
    if not isinstance(t1, datetime) or not isinstance(t2, datetime):
        return False
    if t1.date() != t2.date():
        return False
    return 0 <= (t2 - t1).total_seconds() <= window_seconds


def highlight_mentions_html(safe_text: str) -> str:
    """Highlight @mentions inside already-HTML-escaped text."""
    return _MENTION_RE.sub(r'<span class="gc-mention">\1</span>', safe_text or "")


def render_chat_list_row_html(group: Dict[str, Any], is_selected: bool = False) -> str:
    sel_cls = " is-selected" if is_selected else ""
    icon = html.escape(group.get("icon") or "💬")
    name = html.escape(group.get("name") or "Group")
    raw_preview = group.get("last_message_preview") or "No messages yet"
    last_sender = (group.get("last_sender") or "").split("@", 1)[0].strip()
    if last_sender and raw_preview != "No messages yet" and not raw_preview.startswith(f"{last_sender}:"):
        preview = html.escape(f"{last_sender}: {raw_preview}")
    else:
        preview = html.escape(raw_preview)
    ts = group.get("last_activity_at")
    time_str = ts.strftime("%H:%M") if isinstance(ts, datetime) else ""
    unread = int(group.get("unread_count") or 0)
    unread_html = f'<span class="gc-unread-pill" aria-label="{unread} unread">{unread}</span>' if unread > 0 else ""
    muted_html = '<span class="gc-muted-tag" title="Muted" aria-label="Muted">🔕 Muted</span>' if group.get("group_muted") else ""
    return (
        f'<div class="gc-list-row{sel_cls}" role="listitem" aria-label="{name}, {unread} unread">'
        f'<div class="gc-list-avatar" aria-hidden="true">{icon}</div>'
        f'<div class="gc-list-body">'
        f'<div class="gc-list-top"><span class="gc-list-name">{name}</span><span class="gc-list-time">{html.escape(time_str)}</span></div>'
        f'<div class="gc-list-bot"><span class="gc-list-preview">{preview}</span>{muted_html}{unread_html}</div>'
        f'</div></div>'
    )


def render_chat_header_html(
    group: Dict[str, Any],
    typing_label: str = "",
) -> str:
    icon = html.escape(group.get("icon") or "💬")
    name = html.escape(group.get("name") or "Group")
    m_cnt = int(group.get("member_count") or 0)
    m_cap = int(group.get("member_cap") or 50)
    ann_tag = " · Announce-only" if group.get("announce_only") else ""
    sub = typing_label.strip() if typing_label.strip() else f"{m_cnt}/{m_cap} members{ann_tag}"
    return (
        f'<header class="gc-header" aria-label="Conversation header">'
        f'<div class="gc-header-left">'
        f'<div class="gc-list-avatar" aria-hidden="true">{icon}</div>'
        f'<div class="gc-header-meta">'
        f'<div class="gc-header-title">{name}</div>'
        f'<div class="gc-header-sub">{html.escape(sub)}</div>'
        f'</div></div>'
        f'</header>'
    )


def render_message_bubble_html(
    msg: Dict[str, Any],
    is_mine: bool,
    show_sender: bool = True,
    reply_msg: Optional[Dict[str, Any]] = None,
) -> str:
    kind = msg.get("message_kind", "text")
    if kind == "system":
        return f'<div class="gc-sys-msg" role="note">{msg["safe_text"]}</div>'

    side_cls = "gc-row-mine" if is_mine else "gc-row-other"
    grp_cls = " gc-first" if show_sender else " gc-grouped"
    sender_short = html.escape((msg.get("sender_id") or "").split("@", 1)[0])
    s_col = sender_color(msg.get("sender_id") or "")
    sender_html = (
        f'<div class="gc-sender" style="color:{s_col};">{sender_short}</div>'
        if (not is_mine and show_sender) else ""
    )

    reply_html = ""
    if reply_msg is not None:
        r_sender = html.escape((reply_msg.get("sender_id") or "").split("@", 1)[0])
        r_col = sender_color(reply_msg.get("sender_id") or "")
        r_txt = reply_msg["safe_text"][:90]
        r_id = int(reply_msg["id"])
        reply_html = (
            f'<button type="button" class="gc-reply-quote" style="border-left-color:{r_col};" '
            f'aria-label="Replying to {r_sender}, tap to jump to message" '
            f'onclick="document.getElementById(\'gc-msg-{r_id}\')?.scrollIntoView({{behavior:\'smooth\',block:\'center\'}});">'
            f'<div class="gc-reply-who" style="color:{r_col};">{r_sender}</div>'
            f'<div class="gc-reply-txt">{r_txt}</div>'
            f'</button>'
        )

    is_del = bool(msg.get("deleted_for_everyone") or msg.get("deleted"))
    body_cls = "gc-text gc-deleted-txt" if is_del else "gc-text"
    if kind == "match_share" and not is_del:
        m_uid = html.escape(msg.get("match_uid") or "")
        link_html = f' <a class="gc-match-link" href="?match={m_uid}">Open match</a>' if m_uid else ""
        body_html = (
            f'<div class="gc-match-card">'
            f'<div class="gc-match-badge">Shared for discussion, not advice</div>'
            f'<div class="gc-text">{msg["safe_text"]}{link_html}</div>'
            f'</div>'
        )
    else:
        body_html = f'<div class="{body_cls}">{highlight_mentions_html(msg["safe_text"])}</div>'

    ts = msg.get("created_at")
    t_str = ts.strftime("%H:%M") if isinstance(ts, datetime) else ""
    sr_label = f"{sender_short}, {t_str}, {html.escape(msg.get('text') or '')}"

    # Tick icons ONLY on my messages: Sending (clock), Sent (✓), Delivered (✓✓), or Failed
    tick_html = ""
    failed_html = ""
    if is_mine:
        st_val = msg.get("delivery_status", "delivered")
        if st_val == "failed":
            tick_html = '<span class="gc-tick gc-tick-fail" aria-label="Not sent">!</span>'
            failed_html = '<div class="gc-retry-note">Not sent, tap to retry</div>'
        else:
            tick = "✓✓" if st_val == "delivered" else ("✓" if st_val == "sent" else "🕒")
            tick_html = f'<span class="gc-tick" aria-label="{html.escape(st_val)}">{tick}</span>'

    reacts = msg.get("reactions") or {}
    react_chips = []
    for em, users in reacts.items():
        if users:
            react_chips.append(
                f'<span class="gc-react-chip" aria-label="{html.escape(em)} {len(users)}">{html.escape(em)} {len(users)}</span>'
            )
    react_html = f'<div class="gc-react-row">{"".join(react_chips)}</div>' if react_chips else ""

    chevron_html = (
        f'<span class="gc-hover-chev" aria-hidden="true">▾</span>'
        if (kind != "system" and not is_del) else ""
    )

    return (
        f'<div class="gc-msg-row {side_cls}{grp_cls}" id="gc-msg-{msg["id"]}" '
        f'data-gc-msg-id="{msg["id"]}" tabindex="0" role="article" aria-label="{sr_label}">'
        f'<div class="gc-bubble">'
        f'{chevron_html}{sender_html}{reply_html}{body_html}'
        f'<div class="gc-meta"><span>{html.escape(t_str)}</span>{tick_html}</div>'
        f'</div>'
        f'{failed_html}{react_html}'
        f'</div>'
    )


GROUP_CHAT_CSS = """
.gc-shell {
    background: radial-gradient(circle at top right, rgba(34,197,94,0.04), transparent 55%), #0A0F0D;
    border-radius: 14px;
}
.gc-list-row {
    display: flex; align-items: center; gap: 0.75rem;
    padding: 0 0.8rem; min-height: 72px; height: 72px;
    background: #121A16; border: 1px solid #1F2D26; border-radius: 12px;
    margin-bottom: 0.4rem; cursor: pointer;
    transition: border-color 120ms ease, background 120ms ease;
}
.gc-list-row:hover { border-color: rgba(34, 197, 94, 0.55); background: #14211A; }
.gc-list-row.is-selected { border-color: #22C55E; background: #15241D; }
.gc-list-avatar {
    width: 42px; height: 42px; border-radius: 50%; flex-shrink: 0;
    background: #1B2922; display: flex; align-items: center; justify-content: center; font-size: 1.15rem;
}
.gc-list-body { flex: 1 1 auto; min-width: 0; }
.gc-list-top, .gc-list-bot { display: flex; justify-content: space-between; align-items: center; gap: 0.4rem; }
.gc-list-name { font-weight: 600; color: #F1F5F2; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.gc-list-time { font-size: 11px; color: #8FA39A; flex-shrink: 0; }
.gc-list-preview { font-size: 0.84rem; color: #8FA39A; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.gc-unread-pill {
    background: #22C55E; color: #051B0E; font-weight: 700; font-size: 11px;
    padding: 2px 7px; border-radius: 999px; flex-shrink: 0;
}
.gc-muted-tag { font-size: 11px; color: #F59E0B; border: 1px solid rgba(245,158,11,0.4); border-radius: 6px; padding: 1px 6px; flex-shrink: 0; }

.gc-header {
    position: sticky; top: 0; z-index: 15;
    min-height: 56px; height: 56px;
    display: flex; align-items: center; justify-content: space-between;
    padding: 0 0.75rem;
    background: #101814; border: 1px solid #1F2D26; border-radius: 12px;
    margin-bottom: 0.45rem;
}
.gc-header-left { display: flex; align-items: center; gap: 0.65rem; min-width: 0; }
.gc-header-meta { min-width: 0; }
.gc-header-title { font-weight: 700; color: #F1F5F2; font-size: 1rem; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.gc-header-sub { font-size: 12px; color: #8FA39A; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

.gc-date-div, .gc-unread-div {
    text-align: center; margin: 10px auto; font-size: 12px; color: #8FA39A;
    background: #121A16; border: 1px solid #1F2D26; border-radius: 999px;
    padding: 3px 12px; width: fit-content; max-width: 90%;
}
.gc-sys-msg {
    text-align: center; margin: 10px auto; font-size: 12px; color: #8FA39A;
    padding: 2px 10px; max-width: 90%;
}
.gc-unread-div { border-color: #22C55E; color: #4ADE80; font-weight: 600; }

.gc-msg-row {
    display: flex; flex-direction: column; margin-top: 10px;
    animation: gcFadeIn 150ms cubic-bezier(0.22, 1, 0.36, 1);
    outline: none;
}
.gc-msg-row:focus-visible .gc-bubble { outline: 2px solid #4ADE80; outline-offset: 2px; }
.gc-msg-row.gc-grouped { margin-top: 2px; }
.gc-row-mine { align-items: flex-end; }
.gc-row-other { align-items: flex-start; }

.gc-bubble {
    max-width: 82%; padding: 8px 10px; border-radius: 12px;
    position: relative; overflow-wrap: anywhere; word-break: break-word;
}
@media (min-width: 768px) {
    .gc-bubble { max-width: 75%; }
}
.gc-row-mine .gc-bubble {
    background: #113823; border: 1px solid rgba(34, 197, 94, 0.45); color: #F1F5F2;
}
.gc-row-mine.gc-first .gc-bubble { border-top-right-radius: 4px; }
.gc-row-mine.gc-first .gc-bubble::after {
    content: ""; position: absolute; top: 0; right: -6px;
    width: 0; height: 0;
    border-top: 8px solid #113823; border-right: 7px solid transparent;
}
.gc-row-other .gc-bubble {
    background: #151E19; border: 1px solid #1F2D26; color: #F1F5F2;
}
.gc-row-other.gc-first .gc-bubble { border-top-left-radius: 4px; }
.gc-row-other.gc-first .gc-bubble::after {
    content: ""; position: absolute; top: 0; left: -6px;
    width: 0; height: 0;
    border-top: 8px solid #151E19; border-left: 7px solid transparent;
}

.gc-hover-chev {
    display: none; position: absolute; top: 4px; right: 7px;
    font-size: 12px; color: #8FA39A; opacity: 0; transition: opacity 120ms ease;
}
@media (hover: hover) {
    .gc-hover-chev { display: inline-block; }
    .gc-bubble:hover .gc-hover-chev { opacity: 1; }
}

.gc-sender { font-size: 12px; font-weight: 700; margin-bottom: 2px; }
.gc-text { font-size: 15px; line-height: 1.42; }
.gc-deleted-txt { font-style: italic; color: #8FA39A; }
.gc-mention { background: rgba(74, 222, 128, 0.16); color: #4ADE80; padding: 0 4px; border-radius: 4px; font-weight: 600; }
.gc-meta {
    display: flex; justify-content: flex-end; align-items: center; gap: 4px;
    font-size: 11px; color: #8FA39A; margin-top: 3px;
}
.gc-tick { color: #4ADE80; font-size: 11px; }
.gc-tick-fail { color: #EF4444; font-weight: 700; }
.gc-retry-note { font-size: 11px; color: #FCA5A5; margin-top: 2px; }

.gc-reply-quote {
    display: block; width: 100%; text-align: left; cursor: pointer;
    background: rgba(0,0,0,0.26); border: none; border-left: 3px solid #22C55E;
    padding: 5px 8px; border-radius: 6px; margin-bottom: 5px; font-size: 12px;
}
.gc-reply-quote:focus-visible { outline: 2px solid #4ADE80; outline-offset: 1px; }
.gc-reply-who { font-weight: 700; }
.gc-reply-txt { color: #CBD5CE; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

.gc-react-row { display: flex; gap: 4px; margin-top: 3px; flex-wrap: wrap; }
.gc-react-chip {
    background: #121A16; border: 1px solid #1F2D26; border-radius: 999px;
    padding: 2px 8px; font-size: 12px; color: #F1F5F2;
}
.gc-match-card { background: #0E1512; border: 1px solid #22C55E; border-radius: 10px; padding: 6px 8px; }
.gc-match-badge { font-size: 11px; color: #F59E0B; font-weight: 600; margin-bottom: 2px; }
.gc-match-link { color: #4ADE80; font-weight: 600; text-decoration: underline; }
.gc-pinned-bar {
    background: #121A16; border-left: 3px solid #22C55E; border-radius: 8px;
    padding: 6px 10px; margin-bottom: 6px; font-size: 13px; color: #F1F5F2;
}
.gc-composer-bar {
    position: sticky; bottom: 0; z-index: 15;
    background: #0E1512; border: 1px solid #1F2D26; border-radius: 16px;
    padding: 8px 10px; margin-top: 8px;
}
.gc-scroll-latest {
    display: inline-flex; align-items: center; gap: 6px; min-height: 44px;
    background: #143322; color: #F1F5F2; border: 1px solid #22C55E;
    border-radius: 999px; padding: 6px 14px; font-size: 13px; font-weight: 600;
    cursor: pointer; margin: 6px 0;
}
.gc-scroll-latest:focus-visible { outline: 2px solid #4ADE80; outline-offset: 2px; }
.gc-action-menu { animation: gcMenuPop 120ms cubic-bezier(0.22, 1, 0.36, 1); }

@keyframes gcFadeIn { from { opacity: 0; transform: translateY(6px); } to { opacity: 1; transform: translateY(0); } }
@keyframes gcMenuPop { from { opacity: 0; transform: scale(0.97); } to { opacity: 1; transform: scale(1); } }
@media (prefers-reduced-motion: reduce) {
    .gc-msg-row, .gc-action-menu, .gc-list-row { animation: none !important; transition: none !important; }
}
"""
