"""Hover-expanding sidebar rail (72px -> 240px), mobile bottom bar + More drawer, and keyboard bridge JS."""

import html
from typing import Dict, Optional

from src.core.business_config import APP_BRAND_NAME
from src.core.lucide_icons import SPORT_ICON_NAMES, lucide_svg
from src.core.ui_motion import email_initials

SPORT_LIST = ("Football", "Basketball", "American Football", "Ice Hockey")


def _nav_item_btn(
    cmd: str,
    label: str,
    icon_name: str,
    is_active: bool = False,
    badge_txt: str = "",
    extra_cls: str = "",
) -> str:
    active_cls = " is-active" if is_active else ""
    aria_cur = ' aria-current="page"' if is_active else ""
    ico_stroke = "#4ADE80" if is_active else "currentColor"
    ico = lucide_svg(icon_name, size=20, stroke=ico_stroke, stroke_width=2.0, aria_label=None)
    b_html = f'<span class="ov-nav-mini-badge">{html.escape(badge_txt)}</span>' if badge_txt else ""
    safe_lbl = html.escape(label)
    return (
        f'<button type="button" class="ov-nav-btn{active_cls} {html.escape(extra_cls)}" '
        f'data-ov-nav="{html.escape(cmd)}" aria-label="{safe_lbl}" title="{safe_lbl}"{aria_cur}>'
        f'<span class="ov-nav-ico" aria-hidden="true">{ico}</span>'
        f'<span class="ov-nav-lbl">{safe_lbl}{b_html}</span>'
        f"</button>"
    )


def render_sidebar_and_mobile_nav_html(
    active_page: str,
    active_sport: str,
    user_ctx: Dict,
    sports_expanded: bool = False,
    more_drawer_open: bool = False,
    logo_svg: str = "",
    available_sports: Optional[tuple] = None,
) -> str:
    """Build both the desktop 72px->240px hover-expanding sidebar AND mobile <768px bottom bar + drawer."""
    sport_items_html = []
    for sp in (available_sports or SPORT_LIST):
        sp_active = (active_sport == sp)
        sp_ico = lucide_svg(
            SPORT_ICON_NAMES.get(sp, "trophy"),
            size=17,
            stroke="#4ADE80" if sp_active else "currentColor",
            stroke_width=2.0,
        )
        sp_cur = ' aria-current="true"' if sp_active else ""
        sp_cls = " is-active" if sp_active else ""
        sport_items_html.append(
            f'<button type="button" class="ov-nav-subbtn{sp_cls}" data-ov-nav="sport:{html.escape(sp)}" '
            f'aria-label="Switch sport to {html.escape(sp)}"{sp_cur}>'
            f'<span class="ov-nav-ico" aria-hidden="true">{sp_ico}</span>'
            f'<span class="ov-nav-lbl">{html.escape(sp)}</span>'
            f"</button>"
        )
    sports_group_body = "".join(sport_items_html)

    chevron_ico = lucide_svg("chevron-down" if sports_expanded else "chevron-right", size=16)
    trophy_ico = lucide_svg("trophy", size=20, stroke="#4ADE80" if sports_expanded else "currentColor")
    sports_open_cls = " is-open" if sports_expanded else ""
    sports_expanded_str = "true" if sports_expanded else "false"

    nav_rows = "".join([
        _nav_item_btn("page:Today", "Today", "calendar-clock", is_active=(active_page == "Today")),
        _nav_item_btn("page:Picks", "Picks", "flame", is_active=(active_page == "Picks")),
        _nav_item_btn("page:Match", "Match Predictor", "sliders-horizontal", is_active=(active_page == "Match")),
        _nav_item_btn("page:Results", "Results", "chart-column", is_active=(active_page == "Results")),
        _nav_item_btn("page:Dashboard", "Dashboard", "layout-dashboard", is_active=(active_page == "Dashboard")),
        _nav_item_btn("page:Groups", "Groups", "message-square", is_active=(active_page == "Groups")),
        _nav_item_btn("popup:Plans", "Plans", "crown", is_active=False),
        (
            f'<div class="ov-sport-group{sports_open_cls}">'
            f'<button type="button" class="ov-nav-btn ov-sport-toggle" data-ov-nav="toggle:sports" '
            f'aria-expanded="{sports_expanded_str}" aria-controls="ov-rail-sports-sub" '
            f'aria-label="Sports ({html.escape(active_sport)})" title="Sports: {html.escape(active_sport)}">'
            f'<span class="ov-nav-ico" aria-hidden="true">{trophy_ico}</span>'
            f'<span class="ov-nav-lbl">Sports <span class="ov-sport-chip">{html.escape(active_sport[:3].upper())}</span>'
            f'<span class="ov-chev" aria-hidden="true">{chevron_ico}</span></span>'
            f"</button>"
            f'<div id="ov-rail-sports-sub" class="ov-sport-sublist" role="group" aria-label="Choose sport">'
            f"{sports_group_body}</div></div>"
        ),
        _nav_item_btn("page:About", "Learn & About", "book-open", is_active=(active_page == "About")),
        _nav_item_btn("popup:Legal", "Legal", "scale", is_active=False),
    ])

    # Bottom account + settings area
    set_ico = lucide_svg("settings", size=20)
    if user_ctx.get("logged_in"):
        email = user_ctx.get("email", "")
        disp = user_ctx.get("display_name") or email.split("@", 1)[0]
        u_init = html.escape(email_initials(email))
        plan_lbl = html.escape(user_ctx["caps"]["name"])
        tok_txt = "∞ tokens" if user_ctx.get("unlimited") else f"{int(user_ctx.get('tokens_left') or 0)} tokens"
        logout_ico = lucide_svg("log-out", size=18)
        bottom_html = (
            f'<div class="ov-rail-account">'
            f'<button type="button" class="ov-nav-btn ov-acct-btn" data-ov-nav="page:Account" '
            f'aria-label="Account {html.escape(disp)} ({plan_lbl}, {tok_txt})">'
            f'<span class="ov-avatar-pill" aria-hidden="true">{u_init}</span>'
            f'<span class="ov-nav-lbl ov-acct-meta">'
            f'<span class="ov-acct-name">{html.escape(disp)}</span>'
            f'<span class="ov-acct-sub">{plan_lbl} · {html.escape(tok_txt)}</span>'
            f"</span></button>"
            f'<div class="ov-acct-actions">'
            f'<button type="button" class="ov-nav-btn ov-icon-act" data-ov-nav="action:logout" '
            f'aria-label="Sign out" title="Sign out">'
            f'<span class="ov-nav-ico" aria-hidden="true">{logout_ico}</span>'
            f'<span class="ov-nav-lbl">Sign out</span></button>'
            f'<button type="button" class="ov-nav-btn ov-icon-act" data-ov-nav="popup:Settings" '
            f'aria-label="Settings" title="Settings">'
            f'<span class="ov-nav-ico" aria-hidden="true">{set_ico}</span>'
            f'<span class="ov-nav-lbl">Settings</span></button>'
            f"</div></div>"
        )
        mobile_acct_block = (
            f'<div class="ov-drawer-acct">'
            f'<div class="ov-drawer-acct-info"><span class="ov-avatar-pill" aria-hidden="true">{u_init}</span>'
            f'<div><div class="ov-acct-name">{html.escape(disp)}</div>'
            f'<div class="ov-acct-sub">{plan_lbl} · {html.escape(tok_txt)}</div></div></div>'
            f'<div class="ov-drawer-acct-btns">'
            f'<button type="button" class="ov-drawer-btn" data-ov-nav="page:Account">Account</button>'
            f'<button type="button" class="ov-drawer-btn" data-ov-nav="action:logout">Sign out</button>'
            f'<button type="button" class="ov-drawer-btn ov-drawer-btn-pri" data-ov-nav="popup:Settings">Settings</button>'
            f"</div></div>"
        )
    else:
        login_ico = lucide_svg("log-in", size=19)
        signup_ico = lucide_svg("user-plus", size=19)
        bottom_html = (
            f'<div class="ov-rail-account">'
            f'<button type="button" class="ov-nav-btn ov-auth-pri" data-ov-nav="page:Account" aria-label="Sign in" title="Sign in">'
            f'<span class="ov-nav-ico" aria-hidden="true">{login_ico}</span>'
            f'<span class="ov-nav-lbl">Sign in</span></button>'
            f'<button type="button" class="ov-nav-btn" data-ov-nav="page:CreateAccount" aria-label="Create account" title="Create account">'
            f'<span class="ov-nav-ico" aria-hidden="true">{signup_ico}</span>'
            f'<span class="ov-nav-lbl">Create account</span></button>'
            f'<button type="button" class="ov-nav-btn" data-ov-nav="popup:Settings" aria-label="Settings" title="Settings">'
            f'<span class="ov-nav-ico" aria-hidden="true">{set_ico}</span>'
            f'<span class="ov-nav-lbl">Settings</span></button>'
            f"</div>"
        )
        mobile_acct_block = (
            f'<div class="ov-drawer-acct">'
            f'<div class="ov-acct-sub" style="margin-bottom:0.45rem;">Sign in to save picks &amp; claim 5 starter tokens</div>'
            f'<div class="ov-drawer-acct-btns">'
            f'<button type="button" class="ov-drawer-btn ov-drawer-btn-pri" data-ov-nav="page:Account">Sign in</button>'
            f'<button type="button" class="ov-drawer-btn" data-ov-nav="page:CreateAccount">Create account</button>'
            f'<button type="button" class="ov-drawer-btn" data-ov-nav="popup:Settings">Settings</button>'
            f"</div></div>"
        )

    # Mobile <768px Bottom Bar (5 main items: Today, Picks, Match, Results, More)
    def _mob_btn(cmd: str, label: str, icon_name: str, active: bool = False) -> str:
        cls = "ov-mob-btn is-active" if active else "ov-mob-btn"
        ac = ' aria-current="page"' if active else ""
        ico = lucide_svg(icon_name, size=20, stroke="#4ADE80" if active else "currentColor")
        return (
            f'<button type="button" class="{cls}" data-ov-nav="{html.escape(cmd)}" aria-label="{html.escape(label)}"{ac}>'
            f'<span aria-hidden="true">{ico}</span>'
            f'<span class="ov-mob-lbl">{html.escape(label)}</span></button>'
        )

    more_exp_str = "true" if more_drawer_open else "false"
    more_cls = "ov-mob-btn is-active" if more_drawer_open else "ov-mob-btn"
    more_ico = lucide_svg("menu", size=20, stroke="#4ADE80" if more_drawer_open else "currentColor")
    mobile_bar = (
        '<nav class="ov-bottom-bar" role="navigation" aria-label="Mobile quick navigation">'
        + _mob_btn("page:Today", "Today", "calendar-clock", active_page == "Today")
        + _mob_btn("page:Picks", "Picks", "flame", active_page == "Picks")
        + _mob_btn("page:Match", "Match", "sliders-horizontal", active_page == "Match")
        + _mob_btn("page:Results", "Results", "chart-column", active_page == "Results")
        + f'<button type="button" class="{more_cls}" data-ov-nav="toggle:more" aria-expanded="{more_exp_str}" '
          f'aria-controls="ov-mobile-more-drawer" aria-label="More options">'
          f'<span aria-hidden="true">{more_ico}</span><span class="ov-mob-lbl">More</span></button>'
        + "</nav>"
    )

    drawer_open_cls = " is-open" if more_drawer_open else ""
    drawer_aria_hidden = "false" if more_drawer_open else "true"
    close_x = lucide_svg("x", size=18)
    mobile_drawer = (
        f'<div id="ov-mobile-more-drawer" class="ov-more-backdrop{drawer_open_cls}" role="dialog" '
        f'aria-modal="true" aria-hidden="{drawer_aria_hidden}" aria-label="More navigation and account">'
        f'<div class="ov-more-sheet">'
        f'<div class="ov-more-head">'
        f'<span class="ov-more-title">{html.escape(APP_BRAND_NAME)} Menu</span>'
        f'<button type="button" class="ov-more-close" data-ov-nav="close:more" aria-label="Close menu">{close_x}</button>'
        f'</div>'
        f'<div class="ov-more-links">'
        + _nav_item_btn("page:Dashboard", "Dashboard", "layout-dashboard", active_page == "Dashboard")
        + _nav_item_btn("page:Groups", "Groups", "message-square", active_page == "Groups")
        + _nav_item_btn("popup:Plans", "Plans ($6 · $15 · $25)", "crown", False)
        + _nav_item_btn("page:About", "Learn & About", "book-open", active_page == "About")
        + _nav_item_btn("popup:Legal", "Legal & Privacy", "scale", False)
        + f'<div class="ov-more-sec-lbl">Switch Sport (Current: {html.escape(active_sport)})</div>'
        + f'<div class="ov-more-sports">{"".join(sport_items_html)}</div>'
        + f"</div>{mobile_acct_block}</div></div>"
    )

    sidebar_html = (
        f'<aside id="ov-sidebar-rail" class="ov-sidebar" role="navigation" aria-label="Primary sidebar navigation" tabindex="-1">'
        f'<div class="ov-rail-brand" title="{html.escape(APP_BRAND_NAME)}">'
        f'<span class="ov-rail-logo" aria-hidden="true">{logo_svg}</span>'
        f'<span class="ov-rail-brand-txt">{html.escape(APP_BRAND_NAME)}</span>'
        f"</div>"
        f'<div class="ov-rail-items">{nav_rows}</div>'
        f'<div class="ov-rail-bottom">{bottom_html}</div>'
        f"</aside>"
        + mobile_bar
        + mobile_drawer
    )
    # Strip multi-line leading whitespace so Streamlit markdown never treats HTML as code blocks
    return " ".join(line.strip() for line in sidebar_html.splitlines() if line.strip())


SIDEBAR_NAV_CSS = """
    /* Desktop hover-expanding sidebar rail (72px -> 240px overlay) */
    .ov-sidebar {
        position: fixed;
        top: 0;
        left: 0;
        bottom: 0;
        width: 72px;
        z-index: 9990;
        display: flex;
        flex-direction: column;
        justify-content: space-between;
        background: linear-gradient(180deg, #0D1511 0%, #090E0C 100%);
        border-right: 1.5px solid #4D735F;
        box-shadow: 4px 0 28px rgba(0, 0, 0, 0.55);
        padding: 0.75rem 0.55rem;
        overflow-x: hidden;
        overflow-y: auto;
        transition: width 200ms cubic-bezier(0.22, 1, 0.36, 1);
    }
    .ov-sidebar:hover,
    .ov-sidebar:focus-within {
        width: 240px;
        border-right-color: #22C55E;
        box-shadow: 10px 0 38px rgba(0, 0, 0, 0.72), 0 0 24px rgba(34, 197, 94, 0.14);
    }
    .ov-rail-brand {
        display: flex;
        align-items: center;
        gap: 0.72rem;
        padding: 0.25rem 0.45rem 0.75rem 0.45rem;
        margin-bottom: 0.45rem;
        border-bottom: 1px solid #25382E;
        white-space: nowrap;
        min-height: 44px;
    }
    .ov-rail-logo {
        width: 34px;
        height: 34px;
        display: inline-flex;
        align-items: center;
        justify-content: center;
        flex-shrink: 0;
    }
    .ov-rail-logo svg { width: 32px; height: 32px; }
    .ov-rail-brand-txt {
        font-weight: 800;
        font-size: 1.05rem;
        color: #F1F5F2;
        opacity: 0;
        transform: translateX(-4px);
        transition: opacity 160ms ease, transform 200ms cubic-bezier(0.22, 1, 0.36, 1);
    }
    .ov-sidebar:hover .ov-rail-brand-txt,
    .ov-sidebar:focus-within .ov-rail-brand-txt {
        opacity: 1;
        transform: translateX(0);
    }
    .ov-rail-items {
        display: flex;
        flex-direction: column;
        gap: 0.24rem;
        flex: 1 1 auto;
    }
    .ov-nav-btn, .ov-nav-subbtn {
        position: relative;
        width: 100%;
        min-height: 44px;
        display: flex;
        align-items: center;
        gap: 0.78rem;
        padding: 0.5rem 0.72rem;
        border: 1px solid transparent;
        border-radius: 11px;
        background: transparent;
        color: #DCE8E1;
        font-size: 0.9rem;
        font-weight: 600;
        text-align: left;
        white-space: nowrap;
        cursor: pointer;
        transition: opacity 160ms ease, transform 160ms cubic-bezier(0.22, 1, 0.36, 1);
    }
    .ov-nav-subbtn {
        min-height: 40px;
        padding-left: 1.05rem;
        font-size: 0.84rem;
        color: #B5C7BE;
    }
    .ov-nav-btn:hover, .ov-nav-subbtn:hover,
    .ov-nav-btn:focus-visible, .ov-nav-subbtn:focus-visible {
        background: #17261F;
        border-color: #4D735F;
        color: #F1F5F2;
    }
    .ov-nav-btn.is-active, .ov-nav-subbtn.is-active {
        background: linear-gradient(90deg, rgba(34, 197, 94, 0.20) 0%, rgba(18, 26, 22, 0.95) 100%);
        border-color: rgba(74, 222, 128, 0.55);
        color: #F1F5F2;
    }
    .ov-nav-btn.is-active::before {
        content: "";
        position: absolute;
        left: 0;
        top: 7px;
        bottom: 7px;
        width: 4px;
        border-radius: 999px;
        background: #4ADE80;
    }
    .ov-nav-ico {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        width: 24px;
        height: 24px;
        flex-shrink: 0;
    }
    .ov-nav-lbl {
        display: inline-flex;
        align-items: center;
        gap: 0.45rem;
        opacity: 0;
        transform: translateX(-4px);
        transition: opacity 160ms ease, transform 200ms cubic-bezier(0.22, 1, 0.36, 1);
        overflow: hidden;
    }
    .ov-sidebar:hover .ov-nav-lbl,
    .ov-sidebar:focus-within .ov-nav-lbl,
    .ov-more-sheet .ov-nav-lbl {
        opacity: 1;
        transform: translateX(0);
    }
    .ov-sport-sublist {
        display: none;
        flex-direction: column;
        gap: 0.16rem;
        margin: 0.15rem 0 0.25rem 0;
        padding-left: 0.25rem;
        border-left: 1.5px solid #2A4235;
    }
    .ov-sidebar:hover .ov-sport-group.is-open .ov-sport-sublist,
    .ov-sidebar:focus-within .ov-sport-group.is-open .ov-sport-sublist {
        display: flex;
    }
    .ov-sport-chip {
        font-size: 0.68rem;
        font-weight: 800;
        background: #1B2B23;
        color: #4ADE80;
        border: 1px solid #4D735F;
        border-radius: 999px;
        padding: 0.08rem 0.42rem;
    }
    .ov-chev {
        margin-left: auto;
        display: inline-flex;
        color: #9CB2A7;
    }
    .ov-rail-bottom {
        border-top: 1px solid #25382E;
        padding-top: 0.55rem;
        margin-top: 0.5rem;
    }
    .ov-rail-account {
        display: flex;
        flex-direction: column;
        gap: 0.22rem;
    }
    .ov-avatar-pill {
        width: 30px;
        height: 30px;
        border-radius: 999px;
        display: inline-flex;
        align-items: center;
        justify-content: center;
        background: rgba(34, 197, 94, 0.22);
        border: 1.5px solid #4ADE80;
        color: #4ADE80;
        font-weight: 800;
        font-size: 0.72rem;
        flex-shrink: 0;
    }
    .ov-acct-meta {
        flex-direction: column;
        align-items: flex-start !important;
        gap: 0.05rem !important;
        line-height: 1.2;
    }
    .ov-acct-name {
        font-size: 0.82rem;
        font-weight: 700;
        color: #F1F5F2;
        max-width: 150px;
        overflow: hidden;
        text-overflow: ellipsis;
    }
    .ov-acct-sub {
        font-size: 0.72rem;
        color: #9CB2A7;
    }
    .ov-auth-pri {
        background: rgba(34, 197, 94, 0.14);
        border-color: rgba(74, 222, 128, 0.45);
        color: #4ADE80;
    }
    /* Accessible visually-hidden bridge container for zero-reload Streamlit triggers */
    .st-key-ov_nav_bridge,
    .ov-bridge-anchor + [data-testid="stVerticalBlock"],
    [data-testid="stVerticalBlock"]:has(> .element-container .ov-bridge-anchor) {
        position: fixed !important;
        left: -9999px !important;
        top: 0 !important;
        width: 1px !important;
        height: 1px !important;
        overflow: hidden !important;
        opacity: 0.01 !important;
        pointer-events: none !important;
    }
    /* Space for 72px rail on desktop & tablet >= 768px */
    @media (min-width: 768px) {
        .block-container, [data-testid="stMainBlockContainer"] {
            padding-left: calc(72px + 1.35rem) !important;
        }
        .ov-bottom-bar, .ov-more-backdrop {
            display: none !important;
        }
    }
    /* Mobile & small tablets < 768px: Bottom nav bar + More drawer */
    @media (max-width: 767px) {
        .ov-sidebar {
            display: none !important;
        }
        html, body, [data-testid="stAppViewContainer"], section.main {
            max-width: 100vw !important;
            overflow-x: hidden !important;
        }
        [data-testid="stColumn"] {
            min-width: 0 !important;
            max-width: 100% !important;
        }
        .block-container, [data-testid="stMainBlockContainer"] {
            padding-bottom: 5.5rem !important;
        }
        .ov-bottom-bar {
            position: fixed;
            left: 0;
            right: 0;
            bottom: 0;
            width: 100%;
            max-width: 100vw;
            box-sizing: border-box;
            height: 64px;
            z-index: 9992;
            display: grid;
            grid-template-columns: repeat(5, minmax(0, 1fr));
            background: rgba(11, 18, 14, 0.98);
            border-top: 1.5px solid #4D735F;
            box-shadow: 0 -8px 26px rgba(0, 0, 0, 0.65);
            padding: 0.25rem 0.2rem;
            overflow: hidden;
        }
        .ov-mob-btn {
            min-height: 44px;
            min-width: 0;
            width: 100%;
            background: transparent;
            border: 1px solid transparent;
            border-radius: 10px;
            color: #B5C7BE;
            display: flex;
            flex-direction: column;
            align-items: center;
            justify-content: center;
            gap: 0.14rem;
            font-size: 0.68rem;
            font-weight: 700;
            padding: 0.15rem 0.1rem;
            cursor: pointer;
            overflow: hidden;
        }
        .ov-mob-btn.is-active {
            color: #4ADE80;
            background: rgba(34, 197, 94, 0.14);
            border-color: rgba(74, 222, 128, 0.45);
        }
        .ov-more-backdrop {
            display: none;
            position: fixed;
            inset: 0 0 64px 0;
            z-index: 9991;
            background: rgba(4, 9, 7, 0.78);
            align-items: flex-end;
            justify-content: center;
            padding: 0.75rem;
        }
        .ov-more-backdrop.is-open {
            display: flex;
        }
        .ov-more-sheet {
            width: 100%;
            max-width: 520px;
            max-height: 78vh;
            overflow-y: auto;
            background: linear-gradient(165deg, #16221C 0%, #0F1713 100%);
            border: 1.5px solid #4D735F;
            border-radius: 18px;
            padding: 1rem;
            box-shadow: 0 18px 44px rgba(0, 0, 0, 0.75);
        }
        .ov-more-head {
            display: flex;
            align-items: center;
            justify-content: space-between;
            margin-bottom: 0.65rem;
        }
        .ov-more-title {
            font-weight: 800;
            font-size: 1rem;
            color: #F1F5F2;
        }
        .ov-more-close {
            min-width: 44px;
            min-height: 44px;
            border-radius: 999px;
            background: #1B2922;
            border: 1.5px solid #4D735F;
            color: #F1F5F2;
            display: inline-flex;
            align-items: center;
            justify-content: center;
            cursor: pointer;
        }
        .ov-more-links {
            display: flex;
            flex-direction: column;
            gap: 0.28rem;
        }
        .ov-more-sec-lbl {
            font-size: 0.76rem;
            font-weight: 700;
            color: #9CB2A7;
            margin-top: 0.45rem;
        }
        .ov-more-sports {
            display: grid;
            grid-template-columns: repeat(3, 1fr);
            gap: 0.35rem;
            margin-bottom: 0.5rem;
        }
        .ov-more-sports .ov-nav-subbtn {
            padding: 0.45rem 0.5rem;
            justify-content: center;
            border: 1px solid #4D735F;
            min-height: 44px;
        }
        .ov-drawer-acct {
            margin-top: 0.7rem;
            padding-top: 0.7rem;
            border-top: 1px solid #2A3F34;
        }
        .ov-drawer-acct-info {
            display: flex;
            align-items: center;
            gap: 0.65rem;
            margin-bottom: 0.55rem;
        }
        .ov-drawer-acct-btns {
            display: flex;
            gap: 0.45rem;
            flex-wrap: wrap;
        }
        .ov-drawer-btn {
            flex: 1 1 auto;
            min-height: 44px;
            padding: 0.45rem 0.75rem;
            border-radius: 10px;
            border: 1.5px solid #4D735F;
            background: #121A16;
            color: #F1F5F2;
            font-weight: 700;
            cursor: pointer;
        }
        .ov-drawer-btn-pri {
            background: #22C55E;
            border-color: #22C55E;
            color: #06110B;
        }
    }
    /* User-selected Appearance Overrides (Settings popup) */
    .ov-pref-reduce-motion *, .ov-pref-reduce-motion *::before, .ov-pref-reduce-motion *::after {
        animation: none !important;
        transition: none !important;
    }
    .ov-pref-large-text, .ov-pref-large-text p, .ov-pref-large-text li, .ov-pref-large-text .card-meta {
        font-size: 1.08rem !important;
        line-height: 1.6 !important;
    }
    .ov-pref-high-contrast .card, .ov-pref-high-contrast [data-testid="stExpander"] {
        border-color: #4ADE80 !important;
        background: #0D1410 !important;
    }
    .ov-pref-high-contrast .card-meta, .ov-pref-high-contrast .stCaption {
        color: #E2ECE6 !important;
    }
"""


NAV_KEYBOARD_JS_HTML = """
<script>
(() => {
    try {
        const doc = window.parent.document;
        if (!doc) return;
        const BRIDGE_MAP = {
            "page:Today": "nav_bridge_Today",
            "page:Picks": "nav_bridge_Picks",
            "page:Match": "nav_bridge_Match",
            "page:Results": "nav_bridge_Results",
            "page:Dashboard": "nav_bridge_Dashboard",
            "page:Groups": "nav_bridge_Groups",
            "popup:Plans": "nav_bridge_Plans",
            "toggle:sports": "nav_bridge_Sports",
            "sport:Football": "nav_bridge_Sport_Football",
            "sport:Basketball": "nav_bridge_Sport_Basketball",
            "sport:American Football": "nav_bridge_Sport_NFL",
            "sport:Ice Hockey": "nav_bridge_Sport_IceHockey",
            "page:About": "nav_bridge_About",
            "popup:Legal": "nav_bridge_Legal",
            "popup:Settings": "nav_bridge_Settings",
            "page:Account": "nav_bridge_Account",
            "page:CreateAccount": "nav_bridge_CreateAccount",
            "action:logout": "nav_bridge_SignOut",
            "toggle:more": "nav_bridge_More",
            "close:more": "nav_bridge_MoreClose"
        };
        const LABEL_FALLBACK = {
            "page:Today": "Today",
            "page:Picks": "Picks",
            "page:Match": "Match",
            "page:Results": "Results",
            "page:Dashboard": "Dashboard",
            "page:Groups": "Groups",
            "popup:Plans": "Plans",
            "toggle:sports": "Sports",
            "sport:Football": "Football",
            "sport:Basketball": "Basketball",
            "sport:American Football": "American Football",
            "sport:Ice Hockey": "Ice Hockey",
            "page:About": "About",
            "popup:Legal": "Terms",
            "popup:Settings": "Settings",
            "page:Account": "Account",
            "page:CreateAccount": "Create account",
            "action:logout": "Sign out",
            "toggle:more": "More",
            "close:more": "Close More"
        };
        if (!window.parent.__ovSidebarBound) {
            window.parent.__ovSidebarBound = true;
            const clickBridge = (cmd) => {
                const stKey = BRIDGE_MAP[cmd];
                if (stKey) {
                    const byKey = doc.querySelector('.st-key-' + stKey + ' button');
                    if (byKey) { byKey.click(); return true; }
                }
                const lbl = LABEL_FALLBACK[cmd];
                if (lbl) {
                    const match = Array.from(doc.querySelectorAll('button')).find(
                        b => !b.closest('.ov-sidebar') && !b.closest('.ov-bottom-bar') && !b.closest('.ov-more-sheet')
                             && (b.innerText || '').trim() === lbl
                    );
                    if (match) { match.click(); return true; }
                }
                return false;
            };
            const setBridgeInput = (stKey, val) => {
                const inp = doc.querySelector('.st-key-' + stKey + ' input');
                if (!inp) return false;
                const setter = Object.getOwnPropertyDescriptor(window.parent.HTMLInputElement.prototype, 'value').set;
                setter.call(inp, val);
                inp.dispatchEvent(new Event('input', { bubbles: true }));
                inp.dispatchEvent(new Event('change', { bubbles: true }));
                return true;
            };
            doc.addEventListener('click', (ev) => {
                const shareBtn = ev.target && ev.target.closest ? ev.target.closest('[data-ov-share]') : null;
                if (shareBtn) {
                    ev.preventDefault();
                    ev.stopPropagation();
                    const uid = shareBtn.getAttribute('data-ov-share');
                    const url = new URL(window.parent.location.href);
                    url.searchParams.set('match', uid);
                    if (window.parent.navigator && window.parent.navigator.clipboard) {
                        window.parent.navigator.clipboard.writeText(url.toString()).catch(() => {});
                    }
                    const prevTxt = shareBtn.innerText;
                    shareBtn.innerText = 'Copied!';
                    setTimeout(() => { shareBtn.innerText = prevTxt; }, 1400);
                    return;
                }
                const bmBtn = ev.target && ev.target.closest ? ev.target.closest('[data-ov-bookmark]') : null;
                if (bmBtn) {
                    ev.preventDefault();
                    ev.stopPropagation();
                    const uid = bmBtn.getAttribute('data-ov-bookmark');
                    if (setBridgeInput('ov_match_uid_bridge', uid)) {
                        const b = doc.querySelector('.st-key-nav_bridge_MatchBookmark button');
                        if (b) b.click();
                    }
                    return;
                }
                const matchRow = ev.target && ev.target.closest ? ev.target.closest('[data-ov-match]') : null;
                if (matchRow) {
                    ev.preventDefault();
                    const uid = matchRow.getAttribute('data-ov-match');
                    window.parent.__ovLastOpenerId = matchRow.id || ('ov-row-' + uid);
                    window.parent.__ovSavedScrollY = window.parent.scrollY || 0;
                    const url = new URL(window.parent.location.href);
                    url.searchParams.set('match', uid);
                    window.parent.history.pushState({ ovMatch: uid }, '', url.toString());
                    if (setBridgeInput('ov_match_uid_bridge', uid)) {
                        const b = doc.querySelector('.st-key-nav_bridge_MatchOpen button');
                        if (b) b.click();
                    }
                    return;
                }
                const btn = ev.target && ev.target.closest ? ev.target.closest('[data-ov-nav]') : null;
                if (!btn) return;
                ev.preventDefault();
                clickBridge(btn.getAttribute('data-ov-nav'));
            }, true);
            window.parent.addEventListener('popstate', () => {
                const url = new URL(window.parent.location.href);
                if (!url.searchParams.get('match')) {
                    const dlg = doc.querySelector('[data-testid="stDialog"]');
                    if (dlg) {
                        const closeBtn = doc.querySelector('.st-key-match_popup_close_btn button');
                        if (closeBtn) closeBtn.click();
                    }
                }
            });
            doc.addEventListener('keydown', (ev) => {
                const active = doc.activeElement;
                if (!active) return;
                const rail = active.closest && active.closest('.ov-sidebar');
                const bar = active.closest && active.closest('.ov-bottom-bar');
                const drawer = active.closest && active.closest('.ov-more-backdrop');
                if (ev.key === 'Escape') {
                    if (drawer) { clickBridge('close:more'); return; }
                    if (rail) { active.blur(); return; }
                }
                if (rail && (ev.key === 'ArrowDown' || ev.key === 'ArrowUp')) {
                    const items = Array.from(rail.querySelectorAll('[data-ov-nav]')).filter(el => el.offsetParent !== null);
                    const idx = items.indexOf(active);
                    if (idx >= 0 && items.length) {
                        ev.preventDefault();
                        const next = items[(idx + (ev.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length];
                        next.focus();
                    }
                } else if (bar && (ev.key === 'ArrowRight' || ev.key === 'ArrowLeft')) {
                    const items = Array.from(bar.querySelectorAll('[data-ov-nav]'));
                    const idx = items.indexOf(active);
                    if (idx >= 0 && items.length) {
                        ev.preventDefault();
                        const next = items[(idx + (ev.key === 'ArrowRight' ? 1 : -1) + items.length) % items.length];
                        next.focus();
                    }
                } else if (drawer && (ev.key === 'ArrowDown' || ev.key === 'ArrowUp')) {
                    const items = Array.from(drawer.querySelectorAll('[data-ov-nav]'));
                    const idx = items.indexOf(active);
                    if (idx >= 0 && items.length) {
                        ev.preventDefault();
                        const next = items[(idx + (ev.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length];
                        next.focus();
                    }
                }
            }, true);
        }
    } catch (err) {}
})();
</script>
"""
