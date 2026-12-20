"""Original OddVault messaging UI helpers & CSS (green & black theme, accessible, zero copied assets)."""

from datetime import date, datetime, timedelta, timezone
import hashlib
import html
import re
from typing import Any, Dict, Optional

_MENTION_RE = re.compile(r"(@[A-Za-z0-9_.-]{2,32})")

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


def highlight_mentions_html(safe_text: str) -> str:
    """Highlight @mentions inside already-HTML-escaped text."""
    return _MENTION_RE.sub(r'<span class="gc-mention">\1</span>', safe_text or "")


def render_chat_list_row_html(group: Dict[str, Any], is_selected: bool = False) -> str:
    sel_cls = " is-selected" if is_selected else ""
    icon = html.escape(group.get("icon") or "💬")
    name = html.escape(group.get("name") or "Group")
    preview = html.escape(group.get("last_message_preview") or "No messages yet")
    ts = group.get("last_activity_at")
    time_str = ts.strftime("%H:%M") if isinstance(ts, datetime) else ""
    unread = int(group.get("unread_count") or 0)
    unread_html = f'<span class="gc-unread-pill" aria-label="{unread} unread">{unread}</span>' if unread > 0 else ""
    muted_html = '<span class="gc-muted-tag" title="Muted">Muted</span>' if group.get("group_muted") else ""
    return (
        f'<div class="gc-list-row{sel_cls}">'
        f'<div class="gc-list-avatar" aria-hidden="true">{icon}</div>'
        f'<div class="gc-list-body">'
        f'<div class="gc-list-top"><span class="gc-list-name">{name}</span><span class="gc-list-time">{html.escape(time_str)}</span></div>'
        f'<div class="gc-list-bot"><span class="gc-list-preview">{preview}</span>{muted_html}{unread_html}</div>'
        f'</div></div>'
    )


def render_message_bubble_html(
    msg: Dict[str, Any],
    is_mine: bool,
    show_sender: bool = True,
    reply_msg: Optional[Dict[str, Any]] = None,
) -> str:
    kind = msg.get("message_kind", "text")
    if kind == "system":
        return f'<div class="gc-sys-msg" role="status">{msg["safe_text"]}</div>'

    side_cls = "gc-row-mine" if is_mine else "gc-row-other"
    grp_cls = " gc-grouped" if not show_sender else ""
    sender_short = html.escape((msg.get("sender_id") or "").split("@", 1)[0])
    s_col = sender_color(msg.get("sender_id") or "")
    sender_html = (
        f'<div class="gc-sender" style="color:{s_col};">{sender_short}</div>'
        if (not is_mine and show_sender) else ""
    )

    reply_html = ""
    if reply_msg is not None:
        r_sender = html.escape((reply_msg.get("sender_id") or "").split("@", 1)[0])
        r_txt = reply_msg["safe_text"][:90]
        reply_html = (
            f'<div class="gc-reply-quote" aria-label="Replying to {r_sender}">'
            f'<div class="gc-reply-who">{r_sender}</div>'
            f'<div class="gc-reply-txt">{r_txt}</div>'
            f'</div>'
        )

    is_del = bool(msg.get("deleted_for_everyone") or msg.get("deleted"))
    body_cls = "gc-text gc-deleted-txt" if is_del else "gc-text"
    if kind == "match_share" and not is_del:
        m_uid = html.escape(msg.get("match_uid") or "")
        link_html = f' <a class="gc-match-link" href="?match={m_uid}">Open match</a>' if m_uid else ""
        body_html = (
            f'<div class="gc-match-card">'
            f'<div class="gc-match-badge">Shared for discussion, not advice</div>'
            f'<div>{msg["safe_text"]}{link_html}</div>'
            f'</div>'
        )
    else:
        body_html = f'<div class="{body_cls}">{highlight_mentions_html(msg["safe_text"])}</div>'

    ts = msg.get("created_at")
    t_str = ts.strftime("%H:%M") if isinstance(ts, datetime) else ""
    # Tick icons only for Sending / Sent / Delivered — NEVER 'seen by' read receipts
    tick_html = ""
    if is_mine:
        st_val = msg.get("delivery_status", "delivered")
        tick = "✓✓" if st_val == "delivered" else ("✓" if st_val == "sent" else "🕒")
        tick_html = f'<span class="gc-tick" aria-label="{html.escape(st_val)}">{tick}</span>'

    reacts = msg.get("reactions") or {}
    react_chips = []
    for em, users in reacts.items():
        if users:
            react_chips.append(f'<span class="gc-react-chip">{html.escape(em)} {len(users)}</span>')
    react_html = f'<div class="gc-react-row">{"".join(react_chips)}</div>' if react_chips else ""

    return (
        f'<div class="gc-msg-row {side_cls}{grp_cls}" id="gc-msg-{msg["id"]}">'
        f'<div class="gc-bubble">'
        f'{sender_html}{reply_html}{body_html}'
        f'<div class="gc-meta"><span>{html.escape(t_str)}</span>{tick_html}</div>'
        f'</div>'
        f'{react_html}'
        f'</div>'
    )


GROUP_CHAT_CSS = """
.gc-list-row {
    display: flex; align-items: center; gap: 0.7rem;
    padding: 0.65rem 0.75rem; min-height: 48px;
    background: #121A16; border: 1px solid #1F2D26; border-radius: 12px;
    margin-bottom: 0.35rem; cursor: pointer;
}
.gc-list-row.is-selected { border-color: #22C55E; background: #15241D; }
.gc-list-avatar {
    width: 40px; height: 40px; border-radius: 50%; flex-shrink: 0;
    background: #1B2922; display: flex; align-items: center; justify-content: center; font-size: 1.15rem;
}
.gc-list-body { flex: 1 1 auto; min-width: 0; }
.gc-list-top, .gc-list-bot { display: flex; justify-content: space-between; align-items: center; gap: 0.4rem; }
.gc-list-name { font-weight: 600; color: #F1F5F2; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.gc-list-time { font-size: 0.75rem; color: #8FA39A; flex-shrink: 0; }
.gc-list-preview { font-size: 0.82rem; color: #8FA39A; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.gc-unread-pill {
    background: #22C55E; color: #051B0E; font-weight: 700; font-size: 0.72rem;
    padding: 0.08rem 0.45rem; border-radius: 999px; flex-shrink: 0;
}
.gc-muted-tag { font-size: 0.72rem; color: #F59E0B; border: 1px solid rgba(245,158,11,0.4); border-radius: 6px; padding: 0.02rem 0.35rem; }

.gc-date-div, .gc-sys-msg, .gc-unread-div {
    text-align: center; margin: 0.7rem auto; font-size: 0.78rem; color: #8FA39A;
    background: #121A16; border: 1px solid #1F2D26; border-radius: 999px;
    padding: 0.2rem 0.75rem; width: fit-content; max-width: 90%;
}
.gc-unread-div { border-color: #22C55E; color: #4ADE80; font-weight: 600; }

.gc-msg-row { display: flex; flex-direction: column; margin-top: 0.55rem; animation: gcFadeIn 180ms ease; }
.gc-msg-row.gc-grouped { margin-top: 0.15rem; }
.gc-row-mine { align-items: flex-end; }
.gc-row-other { align-items: flex-start; }

.gc-bubble {
    max-width: 82%; padding: 0.55rem 0.8rem; border-radius: 14px; position: relative; word-wrap: break-word;
}
.gc-row-mine .gc-bubble {
    background: #143322; border: 1px solid rgba(34, 197, 94, 0.45); color: #F1F5F2;
    border-bottom-right-radius: 4px;
}
.gc-row-other .gc-bubble {
    background: #151E19; border: 1px solid #1F2D26; color: #F1F5F2;
    border-bottom-left-radius: 4px;
}
.gc-sender { font-size: 0.78rem; font-weight: 600; margin-bottom: 0.15rem; }
.gc-text { font-size: 0.94rem; line-height: 1.42; }
.gc-deleted-txt { font-style: italic; color: #8FA39A; }
.gc-mention { background: rgba(74, 222, 128, 0.16); color: #4ADE80; padding: 0 0.25rem; border-radius: 4px; font-weight: 600; }
.gc-meta { display: flex; justify-content: flex-end; gap: 0.35rem; font-size: 0.7rem; color: #8FA39A; margin-top: 0.2rem; }
.gc-tick { color: #4ADE80; }
.gc-reply-quote {
    background: rgba(0,0,0,0.25); border-left: 3px solid #22C55E; padding: 0.3rem 0.5rem;
    border-radius: 6px; margin-bottom: 0.35rem; font-size: 0.8rem;
}
.gc-reply-who { font-weight: 600; color: #4ADE80; }
.gc-reply-txt { color: #CBD5CE; }
.gc-react-row { display: flex; gap: 0.25rem; margin-top: 0.2rem; flex-wrap: wrap; }
.gc-react-chip {
    background: #121A16; border: 1px solid #1F2D26; border-radius: 999px;
    padding: 0.08rem 0.45rem; font-size: 0.76rem; color: #F1F5F2;
}
.gc-match-card { background: #0E1512; border: 1px solid #22C55E; border-radius: 10px; padding: 0.45rem 0.6rem; }
.gc-match-badge { font-size: 0.72rem; color: #F59E0B; font-weight: 600; margin-bottom: 0.2rem; }
.gc-match-link { color: #4ADE80; font-weight: 600; text-decoration: underline; }
.gc-pinned-bar {
    background: #121A16; border-left: 3px solid #22C55E; border-radius: 8px;
    padding: 0.45rem 0.75rem; margin-bottom: 0.5rem; font-size: 0.85rem; color: #F1F5F2;
}
@keyframes gcFadeIn { from { opacity: 0; transform: translateY(4px); } to { opacity: 1; transform: translateY(0); } }
@media (prefers-reduced-motion: reduce) { .gc-msg-row { animation: none !important; } }
"""
