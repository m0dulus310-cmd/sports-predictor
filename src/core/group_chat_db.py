"""SQLite/SQLAlchemy persistent store for OddVault invite-only group chat.

Uses the same domain rules and constants as src/core/group_chat.py, persisted in
billing.db (separate from public matches.db/snapshot.db).
"""

from datetime import datetime, timedelta, timezone
import json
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
    ChatConsent,
    ChatGroup,
    ChatMember,
    ChatMessage,
    get_billing_session,
)


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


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
        "created_at": g.created_at,
    }


def _msg_to_dict(m: ChatMessage) -> Dict[str, Any]:
    return {
        "id": m.id,
        "group_id": m.group_id,
        "sender_id": m.sender_id,
        "text": m.text,
        "safe_text": escape_text(m.text),
        "created_at": m.created_at,
        "deleted": bool(m.deleted),
        "reported": bool(m.reported),
    }


class PersistentGroupChatStore:
    """Persistent DB-backed store for invite-only group chats."""

    def __init__(self, db_url_or_path: Optional[str] = None):
        self.db_url_or_path = db_url_or_path

    def _session(self):
        return get_billing_session(self.db_url_or_path)

    def _audit(self, sess, action: str, **details: Any) -> None:
        sess.add(
            ChatAuditLog(
                action=action,
                details_json=json.dumps(to_json_safe(details)),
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
                    joined_at=now,
                )
            )
            self._audit(sess, "group_created", group_id=g.id, owner_id=str(owner_id), name=g.name)
            sess.commit()
            sess.refresh(g)
            return _group_to_dict(g)
        finally:
            sess.close()

    def get_groups_for_user(self, user_id: str) -> List[Dict[str, Any]]:
        sess = self._session()
        try:
            rows = (
                sess.query(ChatGroup, ChatMember)
                .join(ChatMember, ChatMember.group_id == ChatGroup.id)
                .filter(
                    ChatMember.user_id == str(user_id),
                    ChatMember.role.in_(("owner", "moderator", "member")),
                )
                .order_by(ChatGroup.created_at.desc())
                .all()
            )
            out = []
            for g, m in rows:
                d = _group_to_dict(g)
                d["my_role"] = m.role
                d["my_muted"] = bool(m.muted)
                d["member_count"] = self._member_count(sess, g.id)
                out.append(d)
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
                    joined_at=_now(),
                )
            )
            self._audit(sess, "joined" if role == "member" else "joined_pending", group_id=g.id, user_id=str(user_id))
            sess.commit()
            d = _group_to_dict(g)
            d["my_role"] = role
            return d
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

    def set_group_paused(self, group_id: int, paused: bool, actor_id: str) -> None:
        sess = self._session()
        try:
            g = self._require_admin(sess, group_id, actor_id)
            g.paused = 1 if paused else 0
            self._audit(sess, "group_paused", group_id=int(group_id), paused=bool(paused))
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
            self._audit(sess, "group_closed", group_id=int(group_id), actor_id=str(actor_id))
            sess.commit()
        finally:
            sess.close()

    # ------------------------------------------------------------------
    # messages

    def send_message(self, group_id: int, user_id: str, text: str) -> Dict[str, Any]:
        sess = self._session()
        try:
            g = self._require_group(sess, group_id)
            if g.closed:
                raise GroupChatError("This group is closed.")
            m = self._membership(sess, group_id, user_id)
            if m is None or m.role not in ("owner", "moderator", "member"):
                raise GroupChatError("You need to be a member of that group to post.")
            if m.muted:
                raise GroupChatError("You are currently muted in this group.")
            if not isinstance(text, str) or not text.strip():
                raise GroupChatError("Message cannot be empty.")
            if len(text) > MAX_MESSAGE_LENGTH:
                raise GroupChatError(f"Messages are limited to {MAX_MESSAGE_LENGTH} characters.")
            if is_profane(text):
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
                    ChatMessage.text == text.strip(),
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
                text=text.strip(),
                created_at=now,
                deleted=0,
                reported=0,
            )
            sess.add(msg)
            sess.flush()
            self._audit(sess, "message_sent", group_id=int(group_id), message_id=msg.id, user_id=str(user_id))
            sess.commit()
            sess.refresh(msg)
            return _msg_to_dict(msg)
        finally:
            sess.close()

    def get_messages(self, group_id: int, user_id: str, limit: int = 100) -> List[Dict[str, Any]]:
        sess = self._session()
        try:
            self._require_group(sess, group_id)
            m = self._membership(sess, group_id, user_id)
            if m is None or m.role not in ("owner", "moderator", "member"):
                raise GroupChatError("You need to be a member of that group to read its messages.")
            rows = (
                sess.query(ChatMessage)
                .filter(ChatMessage.group_id == int(group_id), ChatMessage.deleted == 0)
                .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
                .limit(int(limit))
                .all()
            )
            rows.reverse()
            return [_msg_to_dict(r) for r in rows]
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
            sess.commit()
            return int(removed or 0)
        finally:
            sess.close()
