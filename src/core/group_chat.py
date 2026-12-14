"""Invite-only group chat domain logic (backend-agnostic, in-memory store).

Pure Python on purpose: these rules are the single source of truth.
A hosted database (Supabase Postgres) can be plugged in later; the store
below is used for development and tests.
"""

from __future__ import annotations

import html
import secrets
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

INVITE_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0, O, 1, I
DEFAULT_MEMBER_CAP = 50
MAX_MESSAGE_LENGTH = 500
RATE_LIMIT_PER_MINUTE = 20
REPEAT_MESSAGE_WINDOW_MIN = 5
RETENTION_DAYS = 90

POLICY_VERSION = "1.0"
COMMUNITY_GUIDELINES_VERSION = "1.0"
TERMS_VERSION = "1.0"
PRIVACY_VERSION = "1.0"

PROFANITY_WORDS = {
    "idiot",
    "stupid",
    "hate",
    "scam",
    "fake",
    "cheat",
    "loser",
}


class GroupChatError(Exception):
    """User-facing error for group chat operations."""


def normalize_invite_code(code: str) -> Optional[str]:
    """Return the canonical uppercase code, or None if malformed."""
    if not isinstance(code, str):
        return None
    cleaned = code.strip().upper()
    parts = cleaned.split("-")
    if len(parts) != 3 or parts[0] != "OM":
        return None
    seg1, seg2 = parts[1], parts[2]
    if len(seg1) != 4 or len(seg2) != 4:
        return None
    alphabet = set(INVITE_CODE_ALPHABET)
    if any(ch not in alphabet for ch in seg1 + seg2):
        return None
    return f"OM-{seg1}-{seg2}"


def generate_invite_code(existing=None) -> str:
    """Generate a unique OM-XXXX-XXXX code."""
    existing = set(existing or [])
    while True:
        seg1 = "".join(secrets.choice(INVITE_CODE_ALPHABET) for _ in range(4))
        seg2 = "".join(secrets.choice(INVITE_CODE_ALPHABET) for _ in range(4))
        code = f"OM-{seg1}-{seg2}"
        if code not in existing:
            return code


def escape_text(text: str) -> str:
    """Escape user text so it can be rendered as HTML safely."""
    return html.escape(str(text))


def is_profane(text: str) -> bool:
    """Return True if the text contains a profanity word."""
    if not isinstance(text, str):
        return False
    lower = text.lower()
    return any(word in lower for word in PROFANITY_WORDS)


def _now() -> datetime:
    return datetime.now()


class GroupChatStore:
    """In-memory store implementing the group chat rules."""

    def __init__(self):
        self.groups: Dict[str, Dict[str, Any]] = {}
        self.members: Dict[Tuple[str, str], Dict[str, Any]] = {}
        self.messages: Dict[str, List[Dict[str, Any]]] = {}
        self.consents: Dict[str, Dict[str, Any]] = {}
        self.audit: List[Dict[str, Any]] = []
        self.banned: set = set()
        self._user_message_times: Dict[str, List[datetime]] = {}
        self._user_sent_texts: Dict[Tuple[str, str], List[datetime]] = {}
        self._group_seq = 0

    # ------------------------------------------------------------------
    # internals

    def _audit(self, action: str, **details: Any) -> None:
        self.audit.append({"time": _now(), "action": action, **details})

    def _membership(self, group_id: str, user_id: str) -> Optional[Dict[str, Any]]:
        return self.members.get((user_id, group_id))

    def _is_member(self, group_id: str, user_id: str) -> bool:
        m = self._membership(group_id, user_id)
        return m is not None and m["role"] in ("owner", "moderator", "member")

    def _member_count(self, group_id: str) -> int:
        return sum(
            1
            for (u, g) in self.members
            if g == group_id and self.members[(u, g)]["role"] in ("owner", "moderator", "member")
        )

    def _require_group(self, group_id: str) -> Dict[str, Any]:
        if group_id not in self.groups:
            raise GroupChatError("That group does not exist.")
        return self.groups[group_id]

    def _require_admin(self, group_id: str, user_id: str) -> Dict[str, Any]:
        group = self._require_group(group_id)
        m = self._membership(group_id, user_id)
        if m is None or m["role"] not in ("owner", "moderator"):
            raise GroupChatError("Only the owner and moderators can do that.")
        return group

    def _add_membership(self, group_id: str, user_id: str, role: str) -> None:
        self.members[(user_id, group_id)] = {
            "user_id": user_id,
            "group_id": group_id,
            "role": role,
            "muted": False,
            "joined_at": _now(),
        }

    def _find_group_by_code(self, code: str) -> Optional[Dict[str, Any]]:
        for g in self.groups.values():
            if g["invite_code"] == code:
                return g
        return None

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
        member_cap = int(member_cap)
        if member_cap < 1:
            raise GroupChatError("Member cap must be at least 1.")
        group_id = f"g{self._group_seq}"
        self._group_seq += 1
        code = generate_invite_code()
        group: Dict[str, Any] = {
            "id": group_id,
            "name": name.strip(),
            "description": description.strip(),
            "icon": icon or "💬",
            "owner_id": owner_id,
            "member_cap": member_cap,
            "invite_code": code,
            "invite_code_expiry": None,
            "max_uses": None,
            "owner_approves": False,
            "paused": False,
            "closed": False,
            "created_at": _now(),
        }
        self.groups[group_id] = group
        self._add_membership(group_id, owner_id, "owner")
        self._audit("group_created", group_id=group_id, owner_id=owner_id, name=group["name"])
        return group

    def get_groups_for_user(self, user_id: str) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for gid, g in self.groups.items():
            m = self._membership(gid, user_id)
            if m and m["role"] in ("owner", "moderator", "member"):
                out.append(g)
        return out

    def get_group(self, group_id: str) -> Dict[str, Any]:
        if group_id not in self.groups:
            raise GroupChatError("That group does not exist.")
        return self.groups[group_id]

    def join_group_by_code(self, code: str, user_id: str) -> Dict[str, Any]:
        code = normalize_invite_code(code)
        if code is None:
            raise GroupChatError("That invite code is invalid.")
        group = self._find_group_by_code(code)
        if group is None:
            raise GroupChatError("That invite code is invalid.")
        if group["paused"]:
            raise GroupChatError("Joining is currently paused for that group.")
        expiry = group.get("invite_code_expiry")
        if expiry is not None and _now() > expiry:
            raise GroupChatError("That invite code has expired.")
        if (group["id"], user_id) in self.banned:
            raise GroupChatError("This account has been banned from that group.")
        if self._membership(group["id"], user_id) is not None:
            raise GroupChatError("You are already a member of that group.")
        if self._member_count(group["id"]) >= group["member_cap"]:
            raise GroupChatError("That group is full.")
        role = "pending" if group.get("owner_approves") else "member"
        self._add_membership(group["id"], user_id, role)
        if role == "member":
            self._audit("joined", group_id=group["id"], user_id=user_id)
        else:
            self._audit("joined_pending", group_id=group["id"], user_id=user_id)
        return group

    def add_membership(self, group_id: str, user_id: str, role: str = "member") -> None:
        group = self._require_group(group_id)
        if role not in ("member", "moderator", "owner"):
            raise GroupChatError("Unsupported role.")
        if (user_id, group_id) in self.members:
            raise GroupChatError("That user is already a member of that group.")
        self._add_membership(group_id, user_id, role)
        self._audit("membership_added", group_id=group_id, user_id=user_id, role=role)

    def approve_membership(self, group_id: str, user_id: str) -> None:
        m = self._membership(group_id, user_id)
        if m is None or m["role"] != "pending":
            raise GroupChatError("That user is not awaiting approval.")
        m["role"] = "member"
        self._audit("membership_approved", group_id=group_id, user_id=user_id)

    # ------------------------------------------------------------------
    # membership management (owner / moderator only)

    def remove_membership(self, group_id: str, user_id: str, actor_id: str) -> None:
        group = self._require_admin(group_id, actor_id)
        self._require_group(group_id)
        if (user_id, group_id) in self.members:
            del self.members[(user_id, group_id)]
            self._audit("member_removed", group_id=group_id, user_id=user_id, actor_id=actor_id)

    def ban_user(self, group_id: str, user_id: str, actor_id: str) -> None:
        self._require_admin(group_id, actor_id)
        self.banned.add((group_id, user_id))
        if (user_id, group_id) in self.members:
            del self.members[(user_id, group_id)]
        self._audit("user_banned", group_id=group_id, user_id=user_id, actor_id=actor_id)

    def unban_user(self, group_id: str, user_id: str, actor_id: str) -> None:
        self._require_admin(group_id, actor_id)
        self.banned.discard((group_id, user_id))
        self._audit("user_unbanned", group_id=group_id, user_id=user_id, actor_id=actor_id)

    def set_member_muted(self, group_id: str, user_id: str, muted: bool, actor_id: str) -> None:
        self._require_admin(group_id, actor_id)
        m = self._membership(group_id, user_id)
        if m is None:
            raise GroupChatError("That user is not a member of that group.")
        m["muted"] = bool(muted)
        self._audit("member_muted", group_id=group_id, user_id=user_id, muted=bool(muted))

    def set_group_paused(self, group_id: str, paused: bool, actor_id: str) -> None:
        self._require_admin(group_id, actor_id)
        self._require_group(group_id)["paused"] = bool(paused)
        self._audit("group_paused", group_id=group_id, paused=bool(paused))

    def set_owner_approves(self, group_id: str, value: bool, actor_id: str) -> None:
        self._require_admin(group_id, actor_id)
        self._require_group(group_id)["owner_approves"] = bool(value)
        self._audit("owner_approves_set", group_id=group_id, value=bool(value))

    def set_invite_expiry(self, group_id: str, days: Optional[int], actor_id: str) -> None:
        self._require_admin(group_id, actor_id)
        group = self._require_group(group_id)
        if days is None:
            group["invite_code_expiry"] = None
        else:
            group["invite_code_expiry"] = _now() + timedelta(days=int(days))
        self._audit("invite_expiry_set", group_id=group_id, days=days)

    def set_max_uses(self, group_id: str, uses: Optional[int], actor_id: str) -> None:
        self._require_admin(group_id, actor_id)
        group = self._require_group(group_id)
        group["max_uses"] = uses
        self._audit("max_uses_set", group_id=group_id, uses=uses)

    def regenerate_invite_code(self, group_id: str, actor_id: str) -> str:
        self._require_admin(group_id, actor_id)
        group = self._require_group(group_id)
        old = group["invite_code"]
        code = generate_invite_code()
        group["invite_code"] = code
        self._audit("invite_code_regenerated", group_id=group_id, old_code=old, new_code=code)
        return code

    def close_group(self, group_id: str, actor_id: str) -> None:
        self._require_admin(group_id, actor_id)
        self._require_group(group_id)["closed"] = True
        self._audit("group_closed", group_id=group_id, actor_id=actor_id)

    # ------------------------------------------------------------------
    # messages

    def send_message(self, group_id: str, user_id: str, text: str) -> Dict[str, Any]:
        group = self._require_group(group_id)
        if group["closed"]:
            raise GroupChatError("This group is closed.")
        if not self._is_member(group_id, user_id):
            raise GroupChatError("You need to be a member of that group to post.")
        if not isinstance(text, str) or not text.strip():
            raise GroupChatError("Message cannot be empty.")
        if len(text) > MAX_MESSAGE_LENGTH:
            raise GroupChatError(f"Messages are limited to {MAX_MESSAGE_LENGTH} characters.")
        if is_profane(text):
            raise GroupChatError("That message contains inappropriate language.")
        now = _now()
        # rate limit: at most RATE_LIMIT_PER_MINUTE messages per minute per user
        times = [t for t in self._user_message_times.get(user_id, []) if t > now - timedelta(minutes=1)]
        if len(times) >= RATE_LIMIT_PER_MINUTE:
            raise GroupChatError(f"You can send at most {RATE_LIMIT_PER_MINUTE} messages per minute.")
        # repeated message check
        key = (user_id, text.strip())
        sent = [t for t in self._user_sent_texts.get(key, []) if t > now - timedelta(minutes=REPEAT_MESSAGE_WINDOW_MIN)]
        if sent:
            raise GroupChatError("You have already sent that message recently.")
        msg = {
            "id": f"m{len(self.audit)}_{self._group_seq}",
            "group_id": group_id,
            "sender_id": user_id,
            "text": text,
            "created_at": now,
            "deleted": False,
            "reported": False,
        }
        self.messages.setdefault(group_id, []).append(msg)
        self._user_message_times.setdefault(user_id, []).append(now)
        self._user_sent_texts.setdefault(key, []).append(now)
        self._audit("message_sent", group_id=group_id, message_id=msg["id"], user_id=user_id)
        return msg

    def get_messages(self, group_id: str, user_id: str) -> List[Dict[str, Any]]:
        self._require_group(group_id)
        if not self._is_member(group_id, user_id):
            raise GroupChatError("You need to be a member of that group to read its messages.")
        return [m for m in self.messages.get(group_id, []) if not m["deleted"]]

    # ------------------------------------------------------------------
    # consent

    def record_consent(self, user_id: str, consent: Dict[str, Any]) -> None:
        required = ["adult", "community_guidelines", "terms", "privacy"]
        missing = [k for k in required if not consent.get(k)]
        if missing:
            raise GroupChatError(
                "You must confirm: being 18 or older, the Community Guidelines, the Terms, and the Privacy Policy."
            )
        now = _now()
        self.consents[user_id] = {
            "accepted_at": now,
            "policy_version": POLICY_VERSION,
            "community_guidelines_version": COMMUNITY_GUIDELINES_VERSION,
            "terms_version": TERMS_VERSION,
            "privacy_version": PRIVACY_VERSION,
            "adult": True,
            "community_guidelines": True,
            "terms": True,
            "privacy": True,
        }
        self._audit("consent_recorded", user_id=user_id)

    # ------------------------------------------------------------------
    # retention / purge

    def prune_messages(self) -> int:
        cutoff = _now() - timedelta(days=RETENTION_DAYS)
        removed = 0
        for gid in list(self.messages.keys()):
            before = len(self.messages[gid])
            self.messages[gid] = [m for m in self.messages[gid] if not (m["created_at"] < cutoff and not m["deleted"])]
            removed += before - len(self.messages[gid])
        return removed

    def purge_user(self, user_id: str) -> int:
        removed = 0
        for gid in list(self.messages.keys()):
            before = len(self.messages[gid])
            self.messages[gid] = [m for m in self.messages[gid] if m["sender_id"] != user_id]
            removed += before - len(self.messages[gid])
        self.consents.pop(user_id, None)
        for key in [k for k in self.members if k[0] == user_id]:
            del self.members[key]
        return removed

    # ------------------------------------------------------------------
    # audit

    def get_audit(self) -> List[Dict[str, Any]]:
        return list(self.audit)
