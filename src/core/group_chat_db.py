"""SQLite/SQLAlchemy persistent store for OddVault invite-only group chat.

Supports:
- Two-pane desktop & single-screen mobile chat list sorted by latest activity
- Unread counts & 'New messages' divider (WITHOUT 'seen by' read receipts)
- Replies, fixed-set emoji reactions, report, delete-for-me, delete-for-everyone (15m window / mod)
- Announce-only mode, pinned messages, user group mute, leave, block/unblock, global pause-all-chat
- Match sharing ('shared for discussion, not advice', never picks as advice)
- Strict safety: text-only, external URLs blocked (except OddVault ?match=), escaped HTML,
  rate limits, spam check, profanity filter, 90-day retention, zero message content in audit logs.
"""

from datetime import datetime, timedelta, timezone
import json
import re
from typing import Any, Dict, List, Optional

from src.core.group_chat import (
    COMMUNITY_GUIDELINES_VERSION,
    DEFAULT_MEMBER_CAP,
    MAX_MESSAGE_LENGTH,
    POLICY_VERSION,
    PRIVACY_VERSION,
    RATE_LIMIT_PER_MINUTE,
    REPEAT_MESSAGE_WINDOW_MIN,
    RETENTION_DAYS,
    TERMS_VERSION,
    GroupChatError,
    escape_text,
    generate_invite_code,
    is_profane,
    normalize_invite_code,
)
from src.core.json_safe import to_json_safe
from src.db.billing_models import (
    ChatAuditLog,
    ChatBan,
    ChatBlock,
    ChatConsent,
    ChatGlobalState,
    ChatGroup,
    ChatMember,
    ChatMessage,
    get_billing_session,
)

ALLOWED_REACTIONS = ("👍", "🔥", "⚽", "😂", "😮")
DELETE_FOR_EVERYONE_MINUTES = 15
_URL_RE = re.compile(r"(https?://\S+|www\.\S+)", re.IGNORECASE)


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _validate_text_safety(text: str) -> None:
    for m in _URL_RE.finditer(text or ""):
        token = m.group(0)
        if "?match=" not in token and "&match=" not in token:
            raise GroupChatError("External links are not allowed. Only OddVault match links (?match=...) can be shared.")


def _group_to_dict(g: ChatGroup) -> Dict[str, Any]:
    return {
        "id": g.id,
        "name": g.name,
        "description": g.description or "",
        "icon": g.icon or "💬",
        "owner_id": g.owner_id,
        "member_cap": int(g.member_cap or DEFAULT_MEMBER_CAP),
        "invite_code": g.invite_code,
        "invite_code_expiry": g.invite_code_expiry,
        "max_uses": g.max_uses,
        "owner_approves": bool(g.owner_approves),
        "paused": bool(g.paused),
        "closed": bool(g.closed),
        "announce_only": bool(getattr(g, "announce_only", 0)),
        "pinned_message_id": getattr(g, "pinned_message_id", None),
        "created_at": g.created_at,
    }


def _msg_to_dict(m: ChatMessage) -> Dict[str, Any]:
    is_del_all = bool(getattr(m, "deleted_for_everyone", 0) or m.deleted)
    raw_text = "This message was deleted" if is_del_all else m.text
    try:
        reactions = json.loads(getattr(m, "reactions_json", "{}") or "{}")
    except Exception:
        reactions = {}
    return {
        "id": m.id,
        "group_id": m.group_id,
        "sender_id": m.sender_id,
        "text": raw_text,
        "safe_text": escape_text(raw_text),
        "created_at": m.created_at,
        "deleted": is_del_all,
        "deleted_for_everyone": is_del_all,
        "reported": bool(m.reported),
        "reply_to_id": getattr(m, "reply_to_id", None),
        "reactions": reactions,
        "message_kind": getattr(m, "message_kind", "text") or "text",
        "match_uid": getattr(m, "match_uid", None),
        "delivery_status": getattr(m, "delivery_status", "delivered") or "delivered",
    }


class PersistentGroupChatStore:
    """Persistent DB-backed store for invite-only group chats."""

    def __init__(self, db_url_or_path: Optional[str] = None):
        self.db_url_or_path = db_url_or_path

    def _session(self):
        return get_billing_session(self.db_url_or_path)

    def _audit(self, sess, action: str, **details: Any) -> None:
        # Never store raw message content in audit logs
        safe_details = {k: v for k, v in details.items() if k not in ("text", "message_text")}
        sess.add(
            ChatAuditLog(
                action=action,
                details_json=json.dumps(to_json_safe(safe_details)),
                created_at=_now(),
            )
        )

    def _require_group(self, sess, group_id: int) -> ChatGroup:
        g = sess.query(ChatGroup).filter(ChatGroup.id == int(group_id)).first()
        if g is None:
            raise GroupChatError("That group does not exist.")
        return g

    def _membership(self, sess, group_id: int, user_id: str) -> Optional[ChatMember]:
        return (
            sess.query(ChatMember)
            .filter(ChatMember.group_id == int(group_id), ChatMember.user_id == str(user_id))
            .first()
        )

    def _require_admin(self, sess, group_id: int, user_id: str) -> ChatGroup:
        g = self._require_group(sess, group_id)
        m = self._membership(sess, group_id, user_id)
        if m is None or m.role not in ("owner", "moderator"):
            raise GroupChatError("Only the owner and moderators can do that.")
        return g

    def _member_count(self, sess, group_id: int) -> int:
        return (
            sess.query(ChatMember)
            .filter(
                ChatMember.group_id == int(group_id),
                ChatMember.role.in_(("owner", "moderator", "member")),
            )
            .count()
        )

    def _add_system_message(self, sess, group_id: int, text: str) -> None:
        sess.add(
            ChatMessage(
                group_id=int(group_id),
                sender_id="system",
                text=text,
                created_at=_now(),
                deleted=0,
                deleted_for_everyone=0,
                message_kind="system",
                delivery_status="delivered",
            )
        )

    # ------------------------------------------------------------------
    # global pause switch

    def is_all_chat_paused(self) -> bool:
        sess = self._session()
        try:
            row = sess.query(ChatGlobalState).filter(ChatGlobalState.key == "pause_all_chat").first()
            return bool(row and row.value == "1")
        finally:
            sess.close()

    def set_all_chat_paused(self, paused: bool) -> None:
        sess = self._session()
        try:
            row = sess.query(ChatGlobalState).filter(ChatGlobalState.key == "pause_all_chat").first()
            val = "1" if paused else "0"
            if row is None:
                sess.add(ChatGlobalState(key="pause_all_chat", value=val, updated_at=_now()))
            else:
                row.value = val
                row.updated_at = _now()
            self._audit(sess, "all_chat_paused", paused=bool(paused))
            sess.commit()
        finally:
            sess.close()

    # ------------------------------------------------------------------
    # consent

    def has_consent(self, user_id: str) -> bool:
        sess = self._session()
        try:
            row = sess.query(ChatConsent).filter(ChatConsent.user_id == str(user_id)).first()
            return bool(row and row.adult and row.community_guidelines and row.terms and row.privacy)
        finally:
            sess.close()

    def record_consent(self, user_id: str, consent: Dict[str, Any]) -> None:
        required = ["adult", "community_guidelines", "terms", "privacy"]
        if any(not consent.get(k) for k in required):
            raise GroupChatError(
                "You must confirm: being 18 or older, the Community Guidelines, the Terms, and the Privacy Policy."
            )
        sess = self._session()
        try:
            now = _now()
            row = sess.query(ChatConsent).filter(ChatConsent.user_id == str(user_id)).first()
            if row is None:
                row = ChatConsent(
                    user_id=str(user_id),
                    accepted_at=now,
                    policy_version=POLICY_VERSION,
                    community_guidelines_version=COMMUNITY_GUIDELINES_VERSION,
                    terms_version=TERMS_VERSION,
                    privacy_version=PRIVACY_VERSION,
                    adult=1,
                    community_guidelines=1,
                    terms=1,
                    privacy=1,
                )
                sess.add(row)
            else:
                row.accepted_at = now
                row.policy_version = POLICY_VERSION
                row.community_guidelines_version = COMMUNITY_GUIDELINES_VERSION
                row.terms_version = TERMS_VERSION
                row.privacy_version = PRIVACY_VERSION
                row.adult = 1
                row.community_guidelines = 1
                row.terms = 1
                row.privacy = 1
            self._audit(sess, "consent_recorded", user_id=str(user_id))
            sess.commit()
        finally:
            sess.close()

    # ------------------------------------------------------------------
    # groups

    def create_group(
        self,
        owner_id: str,
        name: str,
        description: str = "",
        icon: str = "💬",
        member_cap: int = DEFAULT_MEMBER_CAP,
    ) -> Dict[str, Any]:
        if not name or not name.strip():
            raise GroupChatError("Group name is required.")
        cap = int(member_cap)
        if cap < 1:
            raise GroupChatError("Member cap must be at least 1.")
        sess = self._session()
        try:
            code = generate_invite_code()
            while sess.query(ChatGroup.id).filter(ChatGroup.invite_code == code).first() is not None:
                code = generate_invite_code()
            now = _now()
            g = ChatGroup(
                name=name.strip(),
                description=(description or "").strip(),
                icon=(icon or "💬").strip()[:16],
                owner_id=str(owner_id),
                member_cap=cap,
                invite_code=code,
                created_at=now,
            )
            sess.add(g)
            sess.flush()
            sess.add(
                ChatMember(
                    group_id=g.id,
                    user_id=str(owner_id),
                    role="owner",
                    muted=0,
                    group_muted=0,
                    last_read_message_id=0,
                    joined_at=now,
                )
            )
            self._add_system_message(sess, g.id, f"{str(owner_id).split('@', 1)[0]} created this group")
            self._audit(sess, "group_created", group_id=g.id, owner_id=str(owner_id), name=g.name)
            sess.commit()
            sess.refresh(g)
            return _group_to_dict(g)
        finally:
            sess.close()

    def get_groups_for_user(self, user_id: str, search_query: str = "") -> List[Dict[str, Any]]:
        sess = self._session()
        try:
            q = (
                sess.query(ChatGroup, ChatMember)
                .join(ChatMember, ChatMember.group_id == ChatGroup.id)
                .filter(
                    ChatMember.user_id == str(user_id),
                    ChatMember.role.in_(("owner", "moderator", "member")),
                )
            )
            if search_query and search_query.strip():
                term = f"%{search_query.strip()}%"
                q = q.filter(ChatGroup.name.ilike(term))
            rows = q.all()
            out = []
            for g, m in rows:
                d = _group_to_dict(g)
                d["my_role"] = m.role
                d["my_muted"] = bool(m.muted)
                d["group_muted"] = bool(getattr(m, "group_muted", 0))
                d["last_read_message_id"] = int(getattr(m, "last_read_message_id", 0) or 0)
                d["member_count"] = self._member_count(sess, g.id)

                last_msg = (
                    sess.query(ChatMessage)
                    .filter(ChatMessage.group_id == g.id)
                    .order_by(ChatMessage.id.desc())
                    .first()
                )
                if last_msg is not None:
                    lm_dict = _msg_to_dict(last_msg)
                    sender_short = lm_dict["sender_id"].split("@", 1)[0]
                    d["last_message_preview"] = (
                        lm_dict["text"] if lm_dict["message_kind"] == "system"
                        else f"{sender_short}: {lm_dict['text']}"
                    )
                    d["last_activity_at"] = lm_dict["created_at"]
                else:
                    d["last_message_preview"] = "No messages yet"
                    d["last_activity_at"] = g.created_at

                unread = (
                    sess.query(ChatMessage.id)
                    .filter(
                        ChatMessage.group_id == g.id,
                        ChatMessage.id > d["last_read_message_id"],
                        ChatMessage.sender_id != str(user_id),
                        ChatMessage.message_kind != "system",
                        ChatMessage.deleted == 0,
                        ChatMessage.deleted_for_everyone == 0,
                    )
                    .count()
                )
                d["unread_count"] = int(unread)
                out.append(d)

            out.sort(key=lambda x: x["last_activity_at"] or datetime.min, reverse=True)
            return out
        finally:
            sess.close()

    def join_group_by_code(self, code: str, user_id: str) -> Dict[str, Any]:
        norm = normalize_invite_code(code)
        if norm is None:
            raise GroupChatError("That invite code is invalid.")
        sess = self._session()
        try:
            g = sess.query(ChatGroup).filter(ChatGroup.invite_code == norm).first()
            if g is None:
                raise GroupChatError("That invite code is invalid.")
            if g.paused:
                raise GroupChatError("Joining is currently paused for that group.")
            if g.invite_code_expiry is not None and _now() > g.invite_code_expiry:
                raise GroupChatError("That invite code has expired.")
            banned = (
                sess.query(ChatBan.id)
                .filter(ChatBan.group_id == g.id, ChatBan.user_id == str(user_id))
                .first()
            )
            if banned is not None:
                raise GroupChatError("This account has been banned from that group.")
            if self._membership(sess, g.id, user_id) is not None:
                raise GroupChatError("You are already a member of that group.")
            if self._member_count(sess, g.id) >= int(g.member_cap or DEFAULT_MEMBER_CAP):
                raise GroupChatError("That group is full.")
            role = "pending" if g.owner_approves else "member"
            sess.add(
                ChatMember(
                    group_id=g.id,
                    user_id=str(user_id),
                    role=role,
                    muted=0,
                    group_muted=0,
                    last_read_message_id=0,
                    joined_at=_now(),
                )
            )
            if role == "member":
                self._add_system_message(sess, g.id, f"{str(user_id).split('@', 1)[0]} joined with an invite code")
            self._audit(sess, "joined" if role == "member" else "joined_pending", group_id=g.id, user_id=str(user_id))
            sess.commit()
            d = _group_to_dict(g)
            d["my_role"] = role
            return d
        finally:
            sess.close()

    def leave_group(self, group_id: int, user_id: str) -> None:
        sess = self._session()
        try:
            m = self._membership(sess, group_id, user_id)
            if m is None:
                raise GroupChatError("You are not a member of that group.")
            if m.role == "owner":
                raise GroupChatError("The group owner cannot leave without closing the group.")
            sess.delete(m)
            self._add_system_message(sess, group_id, f"{str(user_id).split('@', 1)[0]} left the group")
            self._audit(sess, "member_left", group_id=int(group_id), user_id=str(user_id))
            sess.commit()
        finally:
            sess.close()

    def list_members(self, group_id: int, actor_id: str) -> List[Dict[str, Any]]:
        sess = self._session()
        try:
            self._require_group(sess, group_id)
            m = self._membership(sess, group_id, actor_id)
            if m is None or m.role not in ("owner", "moderator", "member"):
                raise GroupChatError("You need to be a member of that group.")
            rows = (
                sess.query(ChatMember)
                .filter(ChatMember.group_id == int(group_id))
                .order_by(ChatMember.joined_at.asc())
                .all()
            )
            return [
                {
                    "user_id": r.user_id,
                    "role": r.role,
                    "muted": bool(r.muted),
                    "joined_at": r.joined_at,
                }
                for r in rows
            ]
        finally:
            sess.close()

    def approve_membership(self, group_id: int, user_id: str, actor_id: Optional[str] = None) -> None:
        sess = self._session()
        try:
            if actor_id is not None:
                self._require_admin(sess, group_id, actor_id)
            m = self._membership(sess, group_id, user_id)
            if m is None or m.role != "pending":
                raise GroupChatError("That user is not awaiting approval.")
            m.role = "member"
            self._add_system_message(sess, group_id, f"{str(user_id).split('@', 1)[0]} joined the group")
            self._audit(sess, "membership_approved", group_id=int(group_id), user_id=str(user_id))
            sess.commit()
        finally:
            sess.close()

    def remove_membership(self, group_id: int, user_id: str, actor_id: str) -> None:
        sess = self._session()
        try:
            self._require_admin(sess, group_id, actor_id)
            m = self._membership(sess, group_id, user_id)
            if m is not None and m.role != "owner":
                sess.delete(m)
                self._add_system_message(sess, group_id, f"{str(user_id).split('@', 1)[0]} was removed")
                self._audit(sess, "member_removed", group_id=int(group_id), user_id=str(user_id), actor_id=str(actor_id))
                sess.commit()
        finally:
            sess.close()

    def ban_user(self, group_id: int, user_id: str, actor_id: str) -> None:
        sess = self._session()
        try:
            self._require_admin(sess, group_id, actor_id)
            m = self._membership(sess, group_id, user_id)
            if m is not None and m.role == "owner":
                raise GroupChatError("Cannot ban the group owner.")
            if m is not None:
                sess.delete(m)
            existing = (
                sess.query(ChatBan)
                .filter(ChatBan.group_id == int(group_id), ChatBan.user_id == str(user_id))
                .first()
            )
            if existing is None:
                sess.add(ChatBan(group_id=int(group_id), user_id=str(user_id), banned_at=_now()))
            self._add_system_message(sess, group_id, f"{str(user_id).split('@', 1)[0]} was banned")
            self._audit(sess, "user_banned", group_id=int(group_id), user_id=str(user_id), actor_id=str(actor_id))
            sess.commit()
        finally:
            sess.close()

    def set_member_muted(self, group_id: int, user_id: str, muted: bool, actor_id: str) -> None:
        sess = self._session()
        try:
            self._require_admin(sess, group_id, actor_id)
            m = self._membership(sess, group_id, user_id)
            if m is None:
                raise GroupChatError("That user is not a member of that group.")
            m.muted = 1 if muted else 0
            self._audit(sess, "member_muted", group_id=int(group_id), user_id=str(user_id), muted=bool(muted))
            sess.commit()
        finally:
            sess.close()

    def set_user_group_muted(self, group_id: int, user_id: str, muted: bool) -> None:
        sess = self._session()
        try:
            m = self._membership(sess, group_id, user_id)
            if m is None:
                raise GroupChatError("You are not a member of that group.")
            m.group_muted = 1 if muted else 0
            sess.commit()
        finally:
            sess.close()

    def set_group_paused(self, group_id: int, paused: bool, actor_id: str) -> None:
        sess = self._session()
        try:
            g = self._require_admin(sess, group_id, actor_id)
            g.paused = 1 if paused else 0
            self._add_system_message(sess, group_id, "Chat paused by moderator" if paused else "Chat resumed by moderator")
            self._audit(sess, "group_paused", group_id=int(group_id), paused=bool(paused))
            sess.commit()
        finally:
            sess.close()

    def set_announce_only(self, group_id: int, announce_only: bool, actor_id: str) -> None:
        sess = self._session()
        try:
            g = self._require_admin(sess, group_id, actor_id)
            g.announce_only = 1 if announce_only else 0
            self._add_system_message(
                sess,
                group_id,
                "Announce-only mode enabled (only owners and moderators can post)" if announce_only else "Everyone can send messages again",
            )
            self._audit(sess, "announce_only_set", group_id=int(group_id), value=bool(announce_only))
            sess.commit()
        finally:
            sess.close()

    def rename_group(self, group_id: int, new_name: str, actor_id: str) -> None:
        if not new_name or not new_name.strip():
            raise GroupChatError("Group name cannot be empty.")
        sess = self._session()
        try:
            g = self._require_admin(sess, group_id, actor_id)
            g.name = new_name.strip()[:120]
            self._add_system_message(sess, group_id, f"Group renamed to {g.name}")
            self._audit(sess, "group_renamed", group_id=int(group_id), name=g.name)
            sess.commit()
        finally:
            sess.close()

    def set_owner_approves(self, group_id: int, value: bool, actor_id: str) -> None:
        sess = self._session()
        try:
            g = self._require_admin(sess, group_id, actor_id)
            g.owner_approves = 1 if value else 0
            self._audit(sess, "owner_approves_set", group_id=int(group_id), value=bool(value))
            sess.commit()
        finally:
            sess.close()

    def regenerate_invite_code(self, group_id: int, actor_id: str) -> str:
        sess = self._session()
        try:
            g = self._require_admin(sess, group_id, actor_id)
            old = g.invite_code
            code = generate_invite_code()
            while sess.query(ChatGroup.id).filter(ChatGroup.invite_code == code).first() is not None:
                code = generate_invite_code()
            g.invite_code = code
            self._audit(sess, "invite_code_regenerated", group_id=int(group_id), old_code=old, new_code=code)
            sess.commit()
            return code
        finally:
            sess.close()

    def close_group(self, group_id: int, actor_id: str) -> None:
        sess = self._session()
        try:
            g = self._require_admin(sess, group_id, actor_id)
            g.closed = 1
            self._add_system_message(sess, group_id, "This group was closed")
            self._audit(sess, "group_closed", group_id=int(group_id), actor_id=str(actor_id))
            sess.commit()
        finally:
            sess.close()

    def pin_message(self, group_id: int, message_id: Optional[int], actor_id: str) -> None:
        sess = self._session()
        try:
            g = self._require_admin(sess, group_id, actor_id)
            if message_id is not None:
                msg = sess.query(ChatMessage).filter(ChatMessage.id == int(message_id), ChatMessage.group_id == int(group_id)).first()
                if msg is None:
                    raise GroupChatError("Message not found.")
            g.pinned_message_id = int(message_id) if message_id is not None else None
            self._audit(sess, "message_pinned", group_id=int(group_id), message_id=message_id)
            sess.commit()
        finally:
            sess.close()

    # ------------------------------------------------------------------
    # messages, replies, reactions, deletion, blocking, unread

    def send_message(
        self,
        group_id: int,
        user_id: str,
        text: str,
        reply_to_id: Optional[int] = None,
        message_kind: str = "text",
        match_uid: Optional[str] = None,
    ) -> Dict[str, Any]:
        sess = self._session()
        try:
            global_paused = sess.query(ChatGlobalState).filter(ChatGlobalState.key == "pause_all_chat").first()
            if global_paused and global_paused.value == "1":
                raise GroupChatError("All group chat is temporarily paused by the site owner.")
            g = self._require_group(sess, group_id)
            if g.closed:
                raise GroupChatError("This group is closed.")
            if g.paused:
                raise GroupChatError("This group chat is currently paused.")
            m = self._membership(sess, group_id, user_id)
            if m is None or m.role not in ("owner", "moderator", "member"):
                raise GroupChatError("You need to be a member of that group to post.")
            if getattr(g, "announce_only", 0) and m.role not in ("owner", "moderator"):
                raise GroupChatError("Only owners and moderators can post in announce-only mode.")
            if m.muted:
                raise GroupChatError("You are currently muted in this group.")
            if not isinstance(text, str) or not text.strip():
                raise GroupChatError("Message cannot be empty.")
            clean_txt = text.strip()
            if len(clean_txt) > MAX_MESSAGE_LENGTH:
                raise GroupChatError(f"Messages are limited to {MAX_MESSAGE_LENGTH} characters.")
            _validate_text_safety(clean_txt)
            if is_profane(clean_txt):
                raise GroupChatError("That message contains inappropriate language.")

            now = _now()
            recent_count = (
                sess.query(ChatMessage.id)
                .filter(
                    ChatMessage.sender_id == str(user_id),
                    ChatMessage.created_at > now - timedelta(minutes=1),
                    ChatMessage.deleted == 0,
                )
                .count()
            )
            if recent_count >= RATE_LIMIT_PER_MINUTE:
                raise GroupChatError(f"You can send at most {RATE_LIMIT_PER_MINUTE} messages per minute.")

            repeat_hit = (
                sess.query(ChatMessage.id)
                .filter(
                    ChatMessage.sender_id == str(user_id),
                    ChatMessage.text == clean_txt,
                    ChatMessage.created_at > now - timedelta(minutes=REPEAT_MESSAGE_WINDOW_MIN),
                    ChatMessage.deleted == 0,
                )
                .first()
            )
            if repeat_hit is not None:
                raise GroupChatError("You have already sent that message recently.")

            msg = ChatMessage(
                group_id=int(group_id),
                sender_id=str(user_id),
                text=clean_txt,
                created_at=now,
                deleted=0,
                deleted_for_everyone=0,
                reported=0,
                reply_to_id=int(reply_to_id) if reply_to_id is not None else None,
                reactions_json="{}",
                message_kind=message_kind,
                match_uid=match_uid,
                delivery_status="delivered",
            )
            sess.add(msg)
            sess.flush()
            m.last_read_message_id = max(int(getattr(m, "last_read_message_id", 0) or 0), msg.id)
            self._audit(sess, "message_sent", group_id=int(group_id), message_id=msg.id, user_id=str(user_id))
            sess.commit()
            sess.refresh(msg)
            return _msg_to_dict(msg)
        finally:
            sess.close()

    def share_match_to_group(
        self,
        group_id: int,
        user_id: str,
        match_label: str,
        league: str,
        kickoff_wat: str,
        match_uid: str,
    ) -> Dict[str, Any]:
        """Share a match card for discussion only (never posts OddVault picks as advice)."""
        card_text = f"{match_label} · {league} · {kickoff_wat} · ?match={match_uid} — Shared for discussion, not advice"
        return self.send_message(
            group_id=group_id,
            user_id=user_id,
            text=card_text,
            message_kind="match_share",
            match_uid=match_uid,
        )

    def get_messages(
        self,
        group_id: int,
        user_id: str,
        limit: int = 30,
        before_id: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        sess = self._session()
        try:
            self._require_group(sess, group_id)
            m = self._membership(sess, group_id, user_id)
            if m is None or m.role not in ("owner", "moderator", "member"):
                raise GroupChatError("You need to be a member of that group to read its messages.")
            blocked_ids = {
                b.blocked_id
                for b in sess.query(ChatBlock).filter(ChatBlock.blocker_id == str(user_id)).all()
            }
            q = sess.query(ChatMessage).filter(ChatMessage.group_id == int(group_id))
            if before_id is not None:
                q = q.filter(ChatMessage.id < int(before_id))
            rows = q.order_by(ChatMessage.id.desc()).limit(int(limit)).all()
            rows.reverse()

            out = []
            for r in rows:
                if r.sender_id in blocked_ids:
                    continue
                try:
                    hidden_for = json.loads(getattr(r, "deleted_by_users_json", "[]") or "[]")
                except Exception:
                    hidden_for = []
                if str(user_id) in hidden_for:
                    continue
                out.append(_msg_to_dict(r))
            return out
        finally:
            sess.close()

    def mark_group_read(self, group_id: int, user_id: str) -> None:
        """Advance member's last_read_message_id (never exposes 'seen by' receipts to others)."""
        sess = self._session()
        try:
            m = self._membership(sess, group_id, user_id)
            if m is None:
                return
            latest = (
                sess.query(ChatMessage.id)
                .filter(ChatMessage.group_id == int(group_id))
                .order_by(ChatMessage.id.desc())
                .first()
            )
            if latest and latest[0] > int(getattr(m, "last_read_message_id", 0) or 0):
                m.last_read_message_id = int(latest[0])
                sess.commit()
        finally:
            sess.close()

    def toggle_reaction(self, group_id: int, message_id: int, user_id: str, emoji: str) -> Dict[str, List[str]]:
        if emoji not in ALLOWED_REACTIONS:
            raise GroupChatError("Unsupported reaction emoji.")
        sess = self._session()
        try:
            m = self._membership(sess, group_id, user_id)
            if m is None or m.role not in ("owner", "moderator", "member"):
                raise GroupChatError("Only members can react.")
            msg = sess.query(ChatMessage).filter(ChatMessage.id == int(message_id), ChatMessage.group_id == int(group_id)).first()
            if msg is None or msg.deleted_for_everyone:
                raise GroupChatError("Cannot react to that message.")
            reactions = json.loads(msg.reactions_json or "{}")
            users = reactions.get(emoji, [])
            if str(user_id) in users:
                users.remove(str(user_id))
            else:
                users.append(str(user_id))
            if users:
                reactions[emoji] = users
            else:
                reactions.pop(emoji, None)
            msg.reactions_json = json.dumps(reactions)
            sess.commit()
            return reactions
        finally:
            sess.close()

    def delete_message_for_me(self, group_id: int, message_id: int, user_id: str) -> None:
        sess = self._session()
        try:
            msg = sess.query(ChatMessage).filter(ChatMessage.id == int(message_id), ChatMessage.group_id == int(group_id)).first()
            if msg is None:
                raise GroupChatError("Message not found.")
            hidden = json.loads(msg.deleted_by_users_json or "[]")
            if str(user_id) not in hidden:
                hidden.append(str(user_id))
                msg.deleted_by_users_json = json.dumps(hidden)
                sess.commit()
        finally:
            sess.close()

    def delete_message_for_everyone(self, group_id: int, message_id: int, actor_id: str) -> None:
        sess = self._session()
        try:
            m = self._membership(sess, group_id, actor_id)
            if m is None or m.role not in ("owner", "moderator", "member"):
                raise GroupChatError("Only group members can delete messages.")
            msg = sess.query(ChatMessage).filter(ChatMessage.id == int(message_id), ChatMessage.group_id == int(group_id)).first()
            if msg is None:
                raise GroupChatError("Message not found.")
            is_mod = m.role in ("owner", "moderator")
            if not is_mod:
                if msg.sender_id != str(actor_id):
                    raise GroupChatError("You can only delete your own messages for everyone.")
                if _now() - msg.created_at > timedelta(minutes=DELETE_FOR_EVERYONE_MINUTES):
                    raise GroupChatError(f"Messages can only be deleted for everyone within {DELETE_FOR_EVERYONE_MINUTES} minutes.")
            msg.deleted_for_everyone = 1
            msg.deleted = 1
            msg.text = "This message was deleted"
            msg.reactions_json = "{}"
            self._audit(sess, "message_deleted_for_everyone", group_id=int(group_id), message_id=int(message_id), actor_id=str(actor_id))
            sess.commit()
        finally:
            sess.close()

    def report_message(self, group_id: int, message_id: int, reporter_id: str) -> None:
        sess = self._session()
        try:
            msg = sess.query(ChatMessage).filter(ChatMessage.id == int(message_id), ChatMessage.group_id == int(group_id)).first()
            if msg is None:
                raise GroupChatError("Message not found.")
            msg.reported = 1
            self._audit(sess, "message_reported", group_id=int(group_id), message_id=int(message_id), reporter_id=str(reporter_id))
            sess.commit()
        finally:
            sess.close()

    def block_user(self, blocker_id: str, blocked_id: str) -> None:
        if str(blocker_id) == str(blocked_id):
            return
        sess = self._session()
        try:
            exists = (
                sess.query(ChatBlock.id)
                .filter(ChatBlock.blocker_id == str(blocker_id), ChatBlock.blocked_id == str(blocked_id))
                .first()
            )
            if exists is None:
                sess.add(ChatBlock(blocker_id=str(blocker_id), blocked_id=str(blocked_id), created_at=_now()))
                sess.commit()
        finally:
            sess.close()

    def prune_messages(self) -> int:
        sess = self._session()
        try:
            cutoff = _now() - timedelta(days=RETENTION_DAYS)
            removed = (
                sess.query(ChatMessage)
                .filter(ChatMessage.created_at < cutoff, ChatMessage.deleted == 0)
                .delete(synchronize_session=False)
            )
            sess.commit()
            return int(removed or 0)
        finally:
            sess.close()

    def purge_user(self, user_id: str) -> int:
        sess = self._session()
        try:
            removed = (
                sess.query(ChatMessage)
                .filter(ChatMessage.sender_id == str(user_id))
                .delete(synchronize_session=False)
            )
            sess.query(ChatConsent).filter(ChatConsent.user_id == str(user_id)).delete(synchronize_session=False)
            sess.query(ChatMember).filter(ChatMember.user_id == str(user_id)).delete(synchronize_session=False)
            sess.query(ChatBan).filter(ChatBan.user_id == str(user_id)).delete(synchronize_session=False)
            sess.query(ChatBlock).filter((ChatBlock.blocker_id == str(user_id)) | (ChatBlock.blocked_id == str(user_id))).delete(synchronize_session=False)
            sess.commit()
            return int(removed or 0)
        finally:
            sess.close()
