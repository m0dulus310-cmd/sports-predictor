"""Daily Telegram notifications for morning qualified picks and evening result recaps.

Reads TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, and TELEGRAM_ENABLED from .env via Settings.
Never prints or logs bot tokens, chat IDs, or full Telegram API URLs.
Safe to run twice a day (deduplicates via data/telegram_state.json).
"""

import argparse
from datetime import date
import json
import os
import sys
from typing import Callable, Dict, List, Optional

import requests

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from src.core.daily_log import sanitize_secrets
from src.core.json_safe import to_json_safe
from src.core.settings import get_settings, reload_settings
from src.core.today_matches import format_kickoff_wat, format_plain_english_pick, now_wat
from src.core.weekly_report import DEFAULT_OVERRIDES_PATH, build_weekly_report
from src.db.models import (
    AmericanFootballMatch,
    AmericanFootballPredictionLog,
    BasketballMatch,
    BasketballPredictionLog,
    Match,
    PredictionLog,
    get_session,
    init_db,
)
from src.sports.american_football.picks.top_picks import load_nfl_backtest_results
from src.sports.basketball.picks.top_picks import load_basketball_backtest_results
from src.sports.football.picks.top_picks import load_backtest_results, load_ucl_backtest_results

TELEGRAM_STATE_FILE = os.path.join(PROJECT_ROOT, "data", "telegram_state.json")
TELEGRAM_API_BASE = "https://api.telegram.org"
DISCLAIMER_FOOTER = "Note: Picks aren't guaranteed. 18+ only — bet only what you can afford to lose."


def load_telegram_state(state_file: str = TELEGRAM_STATE_FILE) -> Dict:
    if os.path.exists(state_file):
        try:
            with open(state_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                data.setdefault("enabled", True)
                data.setdefault("morning_sent_dates", {})
                data.setdefault("evening_sent_dates", {})
                return data
        except Exception:
            pass
    return {"enabled": True, "morning_sent_dates": {}, "evening_sent_dates": {}}


def save_telegram_state(state: Dict, state_file: str = TELEGRAM_STATE_FILE):
    os.makedirs(os.path.dirname(state_file), exist_ok=True)
    with open(state_file, "w", encoding="utf-8") as f:
        json.dump(to_json_safe(state), f, indent=2)


def set_telegram_enabled(enabled: bool, state_file: str = TELEGRAM_STATE_FILE) -> Dict:
    state = load_telegram_state(state_file)
    state["enabled"] = bool(enabled)
    save_telegram_state(state, state_file)
    return state


def is_telegram_enabled(state_file: str = TELEGRAM_STATE_FILE) -> bool:
    settings = reload_settings()
    if not getattr(settings, "TELEGRAM_ENABLED", True):
        return False
    state = load_telegram_state(state_file)
    return bool(state.get("enabled", True))


def find_chat_ids(
    token: Optional[str] = None,
    http_get: Optional[Callable] = None,
) -> Dict:
    """Fetch recent chats that messaged your Telegram bot without printing the bot token."""
    settings = reload_settings()
    bot_token = token or settings.get_telegram_bot_token()
    if not bot_token:
        return {
            "ok": False,
            "chats": [],
            "error": "TELEGRAM_BOT_TOKEN is not set in .env yet.",
        }

    url = f"{TELEGRAM_API_BASE}/bot{bot_token}/getUpdates"
    getter = http_get or requests.get
    try:
        resp = getter(url, timeout=15)
        resp.raise_for_status()
        payload = resp.json()
        if not payload.get("ok"):
            err = sanitize_secrets(str(payload.get("description") or "Telegram API returned ok=false"), [bot_token])
            return {"ok": False, "chats": [], "error": err}

        seen = {}
        for upd in payload.get("result") or []:
            msg = upd.get("message") or upd.get("edited_message") or upd.get("channel_post") or {}
            chat = msg.get("chat") or {}
            cid = chat.get("id")
            if cid is not None:
                label = " ".join(p for p in (chat.get("first_name"), chat.get("last_name")) if p)
                if chat.get("username"):
                    label = f"{label} (@{chat['username']})".strip()
                seen[str(cid)] = label or chat.get("title") or "Telegram Chat"

        chats = [{"chat_id": k, "label": v} for k, v in seen.items()]
        return {"ok": True, "chats": chats, "error": None}
    except Exception as exc:
        err = sanitize_secrets(f"Could not contact Telegram: {exc}", [bot_token])
        return {"ok": False, "chats": [], "error": err}


def _send_telegram_text(
    text: str,
    token: Optional[str] = None,
    chat_id: Optional[str] = None,
    http_post: Optional[Callable] = None,
) -> Dict:
    settings = reload_settings()
    bot_token = token or settings.get_telegram_bot_token()
    target_chat = chat_id or settings.get_telegram_chat_id()
    if not bot_token or not target_chat:
        return {
            "ok": False,
            "error": "TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID is not set in .env.",
        }

    url = f"{TELEGRAM_API_BASE}/bot{bot_token}/sendMessage"
    poster = http_post or requests.post
    try:
        resp = poster(url, json={"chat_id": target_chat, "text": text}, timeout=15)
        resp.raise_for_status()
        payload = resp.json()
        if not payload.get("ok"):
            err = sanitize_secrets(
                str(payload.get("description") or "Telegram API error"),
                [bot_token, target_chat],
            )
            return {"ok": False, "error": err}
        return {"ok": True, "error": None}
    except Exception as exc:
        err = sanitize_secrets(f"Telegram send failed: {exc}", [bot_token, target_chat])
        return {"ok": False, "error": err}


def _qualified_types_map(db_path: str, overrides_path: str) -> Dict[str, set]:
    report = build_weekly_report(db_path=db_path, overrides_path=overrides_path)
    paused = report["paused_bet_types"]

    fb_bt = (load_backtest_results() or {}).get("results", {})
    ucl_bt = (load_ucl_backtest_results() or {}).get("results", {})
    bb_bt = (load_basketball_backtest_results() or {}).get("results", {})
    nfl_bt = (load_nfl_backtest_results() or {}).get("results", {})

    return {
        "football_domestic": {k for k, v in fb_bt.items() if v.get("qualified")} - {b for s, b in paused if s == "football"},
        "football_ucl": {k for k, v in ucl_bt.items() if v.get("qualified")} - {b for s, b in paused if s == "football"},
        "basketball": {k for k, v in bb_bt.items() if v.get("qualified")} - {b for s, b in paused if s == "basketball"},
        "american_football": {k for k, v in nfl_bt.items() if v.get("qualified")} - {b for s, b in paused if s == "american_football"},
    }


def _collect_logged_qualified_picks_for_date(
    db_path: str,
    target_date: date,
    overrides_path: str = DEFAULT_OVERRIDES_PATH,
    max_picks: int = 5,
) -> Dict:
    """Return ONLY qualified picks that are actually saved in the predictions log for target_date."""
    q_map = _qualified_types_map(db_path, overrides_path)
    session = get_session(db_path)

    collected: List[Dict] = []

    # Football
    fb_rows = (
        session.query(PredictionLog, Match)
        .join(Match, PredictionLog.match_id == Match.id)
        .filter(Match.match_date == target_date)
        .all()
    )
    for log_row, m in fb_rows:
        allowed = q_map["football_ucl"] if m.league == "Champions League" else q_map["football_domestic"]
        if log_row.bet_type not in allowed:
            continue
        if log_row.prediction_date and m.match_date and log_row.prediction_date > m.match_date:
            continue
        collected.append({
            "sport": "Football",
            "league": m.league,
            "match": f"{m.home_team} vs {m.away_team}",
            "kickoff_wat": format_kickoff_wat(m),
            "plain_pick": format_plain_english_pick(log_row.bet_type, log_row.pick, m.home_team, m.away_team),
            "odds": log_row.odds,
            "tested_accuracy": log_row.tested_accuracy or 0.0,
            "sample_size": log_row.sample_size or 0,
            "is_value": bool(log_row.is_value),
            "value_edge": log_row.value_edge if log_row.value_edge is not None else -999.0,
            "prob": log_row.model_prob if log_row.model_prob is not None else (log_row.confidence or 0.0),
        })

    # Basketball
    bb_rows = (
        session.query(BasketballPredictionLog, BasketballMatch)
        .join(BasketballMatch, BasketballPredictionLog.match_id == BasketballMatch.id)
        .filter(BasketballMatch.match_date == target_date)
        .all()
    )
    for log_row, m in bb_rows:
        if log_row.bet_type not in q_map["basketball"]:
            continue
        if log_row.prediction_date and m.match_date and log_row.prediction_date > m.match_date:
            continue
        collected.append({
            "sport": "Basketball",
            "league": m.league,
            "match": f"{m.home_team} vs {m.away_team}",
            "kickoff_wat": format_kickoff_wat(m),
            "plain_pick": format_plain_english_pick(log_row.bet_type, log_row.pick, m.home_team, m.away_team),
            "odds": log_row.odds,
            "tested_accuracy": log_row.tested_accuracy or 0.0,
            "sample_size": log_row.sample_size or 0,
            "is_value": bool(log_row.is_value),
            "value_edge": log_row.value_edge if log_row.value_edge is not None else -999.0,
            "prob": log_row.model_prob if log_row.model_prob is not None else (log_row.confidence or 0.0),
        })

    # American Football
    nfl_rows = (
        session.query(AmericanFootballPredictionLog, AmericanFootballMatch)
        .join(AmericanFootballMatch, AmericanFootballPredictionLog.match_id == AmericanFootballMatch.id)
        .filter(AmericanFootballMatch.match_date == target_date)
        .all()
    )
    for log_row, m in nfl_rows:
        if log_row.bet_type not in q_map["american_football"]:
            continue
        if log_row.prediction_date and m.match_date and log_row.prediction_date > m.match_date:
            continue
        collected.append({
            "sport": "American Football",
            "league": m.league,
            "match": f"{m.home_team} vs {m.away_team}",
            "kickoff_wat": format_kickoff_wat(m),
            "plain_pick": format_plain_english_pick(log_row.bet_type, log_row.pick, m.home_team, m.away_team),
            "odds": log_row.odds,
            "tested_accuracy": log_row.tested_accuracy or 0.0,
            "sample_size": log_row.sample_size or 0,
            "is_value": bool(log_row.is_value),
            "value_edge": log_row.value_edge if log_row.value_edge is not None else -999.0,
            "prob": log_row.model_prob if log_row.model_prob is not None else (log_row.confidence or 0.0),
        })

    total_today_matches = (
        session.query(Match).filter(Match.match_date == target_date).count()
        + session.query(BasketballMatch).filter(BasketballMatch.match_date == target_date).count()
        + session.query(AmericanFootballMatch).filter(AmericanFootballMatch.match_date == target_date).count()
    )
    session.close()

    collected.sort(
        key=lambda x: (1 if x["is_value"] else 0, x["value_edge"], x["prob"] * x["tested_accuracy"]),
        reverse=True,
    )
    return {
        "picks": collected[:max_picks],
        "total_today_matches": total_today_matches,
        "any_qualified_rules": any(bool(v) for v in q_map.values()),
    }


def build_morning_message(
    db_path: str,
    target_date: Optional[date] = None,
    overrides_path: str = DEFAULT_OVERRIDES_PATH,
) -> Dict:
    """Build the 8:00 AM WAT morning Telegram message strictly from logged qualified picks."""
    target_date = target_date or now_wat().date()
    data = _collect_logged_qualified_picks_for_date(db_path, target_date, overrides_path=overrides_path)
    picks = data["picks"]

    date_hdr = target_date.strftime("%a %d %b %Y")
    lines = [
        f"OddVault — Morning Picks ({date_hdr})",
        "Honest picks. Tested accuracy.",
        "",
    ]

    if picks:
        for idx, p in enumerate(picks, 1):
            odds_part = f"Odds {p['odds']:.2f}" if p.get("odds") else "Odds N/A"
            acc_part = f"This match: {p['prob']:.1%} | Bet type record: {p['tested_accuracy']:.1%} ({p['sample_size']} games)"
            lines.append(f"{idx}. {p['match']} ({p['league']}) · {p['kickoff_wat']}")
            lines.append(f"   Pick: {p['plain_pick']} | {odds_part}")
            lines.append(f"   {acc_part}")
            lines.append("")
    else:
        if data["total_today_matches"] == 0:
            reason = "No supported matches are saved in the database for today."
        elif not data["any_qualified_rules"]:
            reason = "No bet types currently pass the 60%+ tested accuracy and baseline rules."
        else:
            reason = "Today's matches don't have enough prior team data or confidence to qualify yet."
        lines.append(f"No qualified picks today ({reason})")
        lines.append("")

    lines.append(DISCLAIMER_FOOTER)
    return {"text": "\n".join(lines), "picks_count": len(picks), "date": target_date.isoformat()}


def build_evening_message(
    db_path: str,
    target_date: Optional[date] = None,
    overrides_path: str = DEFAULT_OVERRIDES_PATH,
) -> Dict:
    """Build the evening Telegram recap showing how today's picks turned out and running accuracy."""
    target_date = target_date or now_wat().date()
    session = get_session(db_path)

    day_items = []
    for log_cls, m_cls, sport_lbl in (
        (PredictionLog, Match, "Football"),
        (BasketballPredictionLog, BasketballMatch, "Basketball"),
        (AmericanFootballPredictionLog, AmericanFootballMatch, "American Football"),
    ):
        rows = (
            session.query(log_cls, m_cls)
            .join(m_cls, log_cls.match_id == m_cls.id)
            .filter(m_cls.match_date == target_date)
            .all()
        )
        for lr, m in rows:
            score_str = f"{m.home_score}-{m.away_score}" if m.home_score is not None and m.away_score is not None else "vs"
            plain = format_plain_english_pick(lr.bet_type, lr.pick, m.home_team, m.away_team)
            day_items.append({
                "sport": sport_lbl,
                "match": f"{m.home_team} {score_str} {m.away_team}",
                "plain_pick": plain,
                "status": lr.status or "pending",
            })
    session.close()

    ov = build_weekly_report(db_path=db_path, overrides_path=overrides_path)["overall"]
    right_today = sum(1 for x in day_items if x["status"] == "correct")
    resolved_today = sum(1 for x in day_items if x["status"] in ("correct", "incorrect"))

    date_hdr = target_date.strftime("%a %d %b %Y")
    lines = [
        f"OddVault — Evening Results ({date_hdr})",
        "Honest picks. Tested accuracy.",
        "",
    ]

    if day_items:
        lines.append(f"Today's settled picks: {right_today}/{resolved_today} right")
        for it in day_items:
            tag = "Right" if it["status"] == "correct" else ("Wrong" if it["status"] == "incorrect" else "Pending")
            lines.append(f"- {it['match']} | {it['plain_pick']} -> {tag}")
        lines.append("")
    else:
        lines.append("No picks were logged for today's matches.")
        lines.append("")

    if ov["resolved"] > 0:
        lines.append(
            f"Running real accuracy: {ov['correct']}/{ov['resolved']} ({ov['accuracy']:.1%}) | "
            f"Pending: {ov['pending']}"
        )
    else:
        lines.append(f"Running real accuracy: 0 resolved picks yet (Pending: {ov['pending']})")

    lines.append("")
    lines.append(DISCLAIMER_FOOTER)
    return {
        "text": "\n".join(lines),
        "resolved_today": resolved_today,
        "right_today": right_today,
        "overall": ov,
        "date": target_date.isoformat(),
    }


def send_morning_picks(
    db_path: str,
    target_date: Optional[date] = None,
    state_file: str = TELEGRAM_STATE_FILE,
    overrides_path: str = DEFAULT_OVERRIDES_PATH,
    token: Optional[str] = None,
    chat_id: Optional[str] = None,
    http_post: Optional[Callable] = None,
) -> Dict:
    """Send today's morning Telegram picks once per day safely."""
    if not is_telegram_enabled(state_file):
        return {"ok": True, "status": "disabled", "sent": False, "error": None}

    target_date = target_date or now_wat().date()
    day_key = target_date.isoformat()
    state = load_telegram_state(state_file)
    if day_key in state.get("morning_sent_dates", {}):
        return {"ok": True, "status": "already_sent", "sent": False, "error": None}

    msg = build_morning_message(db_path=db_path, target_date=target_date, overrides_path=overrides_path)
    text_to_send = msg["text"]
    try:
        from src.core.daily_log import check_fixtures_stale_alert
        stale = check_fixtures_stale_alert()
        if stale.get("is_stale"):
            text_to_send = f"{text_to_send}\n\n{stale['message']}"
    except Exception:
        pass
    res = _send_telegram_text(text_to_send, token=token, chat_id=chat_id, http_post=http_post)
    if not res["ok"]:
        return {"ok": False, "status": "failed", "sent": False, "error": res["error"], "picks_count": msg["picks_count"]}

    state.setdefault("morning_sent_dates", {})[day_key] = {
        "sent_at": now_wat().strftime("%Y-%m-%d %H:%M:%S WAT"),
        "picks_count": msg["picks_count"],
    }
    save_telegram_state(state, state_file)
    return {"ok": True, "status": "sent", "sent": True, "error": None, "picks_count": msg["picks_count"]}


def send_evening_results(
    db_path: str,
    target_date: Optional[date] = None,
    state_file: str = TELEGRAM_STATE_FILE,
    overrides_path: str = DEFAULT_OVERRIDES_PATH,
    token: Optional[str] = None,
    chat_id: Optional[str] = None,
    http_post: Optional[Callable] = None,
) -> Dict:
    """Send today's evening Telegram results recap once per day safely."""
    if not is_telegram_enabled(state_file):
        return {"ok": True, "status": "disabled", "sent": False, "error": None}

    target_date = target_date or now_wat().date()
    day_key = target_date.isoformat()
    state = load_telegram_state(state_file)
    if day_key in state.get("evening_sent_dates", {}):
        return {"ok": True, "status": "already_sent", "sent": False, "error": None}

    msg = build_evening_message(db_path=db_path, target_date=target_date, overrides_path=overrides_path)
    res = _send_telegram_text(msg["text"], token=token, chat_id=chat_id, http_post=http_post)
    if not res["ok"]:
        return {"ok": False, "status": "failed", "sent": False, "error": res["error"]}

    state.setdefault("evening_sent_dates", {})[day_key] = {
        "sent_at": now_wat().strftime("%Y-%m-%d %H:%M:%S WAT"),
        "resolved_today": msg["resolved_today"],
        "right_today": msg["right_today"],
    }
    save_telegram_state(state, state_file)
    return {"ok": True, "status": "sent", "sent": True, "error": None, "resolved_today": msg["resolved_today"]}


def send_odds_health_alert(
    db_path: str,
    state_file: str = TELEGRAM_STATE_FILE,
    odds_state_file: Optional[str] = None,
    stale_hours: float = 3.0,
    token: Optional[str] = None,
    chat_id: Optional[str] = None,
    http_post: Optional[Callable] = None,
) -> Dict:
    """Send a deduplicated Telegram alert if upcoming odds are >3h old or odds budget is exhausted."""
    if not is_telegram_enabled(state_file):
        return {"ok": True, "status": "disabled", "sent": False, "error": None}

    from src.core.odds_refresh import (
        DEFAULT_ODDS_STATE_FILE,
        format_odds_freshness,
        load_odds_refresh_state,
        select_eligible_odds_matches,
    )
    from src.core.settings import get_settings

    ostate = load_odds_refresh_state(odds_state_file or DEFAULT_ODDS_STATE_FILE)
    settings = get_settings()
    today_str = now_wat().date().isoformat()
    used_today = int(ostate.get("daily_odds_requests", {}).get(today_str, 0))
    budget_exhausted = used_today >= int(settings.ODDS_DAILY_BUDGET)

    stale_count = 0
    sess = get_session(db_path)
    try:
        eligible = select_eligible_odds_matches(sess, horizon_hours=24)
        for m in eligible:
            if m.odds_updated_at is not None and format_odds_freshness(m.odds_updated_at, stale_hours=stale_hours).get("is_stale"):
                stale_count += 1
    finally:
        sess.close()

    if not budget_exhausted and stale_count == 0:
        return {"ok": True, "status": "healthy", "sent": False, "error": None}

    state = load_telegram_state(state_file)
    alert_key = f"{today_str}:{'budget' if budget_exhausted else 'stale'}"
    if alert_key in state.get("odds_alert_keys", {}):
        return {"ok": True, "status": "already_sent", "sent": False, "error": None}

    reasons = []
    if budget_exhausted:
        reasons.append(f"Daily odds budget used up ({used_today}/{settings.ODDS_DAILY_BUDGET}).")
    if stale_count > 0:
        reasons.append(f"{stale_count} upcoming match(es) have odds older than {stale_hours:.0f} hours.")

    text = f"OddVault Odds Alert\n" + "\n".join(reasons)
    res = _send_telegram_text(text, token=token, chat_id=chat_id, http_post=http_post)
    if not res["ok"]:
        return {"ok": False, "status": "failed", "sent": False, "error": res["error"]}

    state.setdefault("odds_alert_keys", {})[alert_key] = now_wat().strftime("%Y-%m-%d %H:%M:%S WAT")
    save_telegram_state(state, state_file)
    return {"ok": True, "status": "sent", "sent": True, "error": None}


def send_sport_health_alert(
    db_path: str,
    state_file: str = TELEGRAM_STATE_FILE,
    token: Optional[str] = None,
    chat_id: Optional[str] = None,
    http_post: Optional[Callable] = None,
) -> Dict:
    """Send a deduplicated Telegram alert if any active sport's data is >24h stale."""
    if not is_telegram_enabled(state_file):
        return {"ok": True, "status": "disabled", "sent": False, "error": None}

    from src.core.sport_health import get_sport_health_summary

    stale_sports = [r for r in get_sport_health_summary(db_path) if r.get("is_stale_24h")]
    if not stale_sports:
        return {"ok": True, "status": "healthy", "sent": False, "error": None}

    today_str = now_wat().date().isoformat()
    alert_key = f"sport_stale:{today_str}:{','.join(r['sport'] for r in stale_sports)}"
    state = load_telegram_state(state_file)
    if alert_key in state.get("sport_alert_keys", {}):
        return {"ok": True, "status": "already_sent", "sent": False, "error": None}

    lines = ["OddVault Sport Health Alert (>24h stale)"] + [f"- {r['sport']}: {r['status_note']}" for r in stale_sports]
    res = _send_telegram_text("\n".join(lines), token=token, chat_id=chat_id, http_post=http_post)
    if not res["ok"]:
        return {"ok": False, "status": "failed", "sent": False, "error": res["error"]}

    state.setdefault("sport_alert_keys", {})[alert_key] = now_wat().strftime("%Y-%m-%d %H:%M:%S WAT")
    save_telegram_state(state, state_file)
    return {"ok": True, "status": "sent", "sent": True, "error": None}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Telegram daily notifications helper")
    parser.add_argument("--find-chat-id", action="store_true", help="Look up your Telegram chat ID after messaging your bot")
    parser.add_argument("--morning", action="store_true", help="Send today's morning picks message once")
    parser.add_argument("--evening", action="store_true", help="Send today's evening results message once")
    parser.add_argument("--enable", action="store_true", help="Turn Telegram messages back on")
    parser.add_argument("--disable", action="store_true", help="Turn Telegram messages off")
    parser.add_argument("--status", action="store_true", help="Show Telegram notification status")
    parser.add_argument("--db", default=None, help="Database path")
    args = parser.parse_args()

    db_path = args.db or os.path.join(PROJECT_ROOT, "data", "matches.db")
    init_db(db_path)

    if args.enable:
        set_telegram_enabled(True)
        print("Telegram notifications ENABLED.")
    elif args.disable:
        set_telegram_enabled(False)
        print("Telegram notifications DISABLED.")
    elif args.status:
        st = load_telegram_state()
        print(f"Telegram enabled: {is_telegram_enabled()}")
        print(f"Morning messages sent dates: {sorted(st.get('morning_sent_dates', {}).keys())[-5:]}")
        print(f"Evening messages sent dates: {sorted(st.get('evening_sent_dates', {}).keys())[-5:]}")
    elif args.find_chat_id:
        res = find_chat_ids()
        if not res["ok"]:
            print(f"Error: {res['error']}")
            sys.exit(1)
        if not res["chats"]:
            print("No messages found yet. Open your bot in Telegram, send 'hi', and run this command again.")
        else:
            print("Found Telegram chat(s):")
            for c in res["chats"]:
                print(f"  Chat ID: {c['chat_id']} ({c['label']})")
            print("\nAdd this line to your .env file:\n  TELEGRAM_CHAT_ID=<your Chat ID>")
    elif args.morning:
        out = send_morning_picks(db_path)
        print(f"Morning Telegram status: {out['status']} | error={out.get('error')}")
    elif args.evening:
        out = send_evening_results(db_path)
        print(f"Evening Telegram status: {out['status']} | error={out.get('error')}")
    else:
        parser.print_help()
