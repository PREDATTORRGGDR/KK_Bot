"""Module 4: unanswered chats and the morning/evening digest."""
from __future__ import annotations

import unicodedata
from dataclasses import dataclass

from keykey.db import Database
from keykey.prefs import Prefs
from keykey.tags import has_flag, get_contact_tags
from keykey.utils import now_ts

# Last real message per chat: bot sends (autoreplies, .спам) and bot-deleted messages don't count.
_SQL = """
WITH ranked AS (
    SELECT chat_id, text, msg_type, date, is_outgoing,
           ROW_NUMBER() OVER (PARTITION BY chat_id ORDER BY date DESC, message_id DESC) AS rn
    FROM messages
    WHERE via_bot = 0 AND deleted_by_bot = 0
)
SELECT r.chat_id, r.text, r.msg_type, r.date, c.first_name, c.last_name, c.username
FROM ranked r LEFT JOIN contacts c ON c.user_id = r.chat_id
WHERE r.rn = 1 AND r.is_outgoing = 0 AND r.date <= ? AND COALESCE(c.is_bot, 0) = 0
ORDER BY r.date ASC
"""


NO_REPLY_KINDS = {"sticker", "animation", "dice", "gift", "unique_gift"}  # nothing to answer to
ANSWER_EVENTS = ("autoreply", "ar_choice")  # the greeting, the «не беспокоить» text, a menu answer


def needs_reply(msg_type: str | None, text: str | None) -> bool:
    """A sticker, GIF, dice or a text of emoji and punctuation only does not wait for an answer."""
    if msg_type in NO_REPLY_KINDS:
        return False
    if msg_type == "text" and text and all(
            ch.isspace() or unicodedata.category(ch)[0] in "SP" or ch in "‍️⃣" for ch in text):
        return False
    return True


@dataclass(slots=True)
class Waiting:
    chat_id: int
    first_name: str | None
    last_name: str | None
    username: str | None
    waiting: int
    text: str | None
    msg_type: str


class UnansweredService:
    def __init__(self, db: Database, prefs: Prefs) -> None:
        self.db = db
        self.prefs = prefs

    async def list(self) -> list[Waiting]:
        """Chats where the last message is from the other side and older than the threshold."""
        now = now_ts()
        rows = await self.db.fetchall(_SQL, (now - int(self.prefs.unanswered_hours * 3600),))
        result = []
        for r in rows:
            if has_flag(await get_contact_tags(self.db, r["chat_id"]), "hide_unanswered"):
                continue
            if not await self._waits(r["chat_id"], r["date"]):
                continue
            result.append(Waiting(r["chat_id"], r["first_name"], r["last_name"], r["username"],
                                  now - r["date"], r["text"], r["msg_type"]))
        return result

    async def _last_incoming_id(self, chat_id: int) -> int:
        return int(await self.db.fetchval(
            "SELECT MAX(id) FROM messages WHERE chat_id = ? AND is_outgoing = 0", (chat_id,), 0))

    async def dismiss(self, chat_ids: list[int] | None = None) -> int:
        """«Отметить все»: these chats (all waiting ones by default) leave the list until the person writes again."""
        ids = [w.chat_id for w in await self.list()] if chat_ids is None else chat_ids
        for chat_id in ids:
            await self.db.execute(
                "INSERT INTO unanswered_seen (chat_id, last_id) VALUES (?, ?) "
                "ON CONFLICT(chat_id) DO UPDATE SET last_id = excluded.last_id",
                (chat_id, await self._last_incoming_id(chat_id)))
        return len(ids)

    async def _waits(self, chat_id: int, last_in: int) -> bool:
        """Does this chat really wait for the owner (see the two switches in the app's settings)?"""
        seen = await self.db.fetchval("SELECT last_id FROM unanswered_seen WHERE chat_id = ?", (chat_id,))
        if seen is not None and int(seen) >= await self._last_incoming_id(chat_id):
            return False  # marked as answered and nothing new since
        if self.prefs.autoreply_answers:
            answered = await self.db.fetchval(
                f"SELECT MAX(created_at) FROM events WHERE chat_id = ? AND kind IN ({','.join('?' * len(ANSWER_EVENTS))})",
                (chat_id, *ANSWER_EVENTS))
            if answered is not None and int(answered) >= last_in:
                return False  # the bot answered the person's last message and they wrote nothing after it
        if self.prefs.light_no_reply:
            rows = await self.db.fetchall(
                "SELECT msg_type, text FROM messages WHERE chat_id = ? AND is_outgoing = 0 AND deleted_by_bot = 0 "
                "AND id > COALESCE((SELECT MAX(id) FROM messages WHERE chat_id = ? AND is_outgoing = 1 "
                "AND via_bot = 0), 0) ORDER BY id DESC LIMIT 50", (chat_id, chat_id))  # id = arrival order
            if rows and not any(needs_reply(r["msg_type"], r["text"]) for r in rows):
                return False
        return True

    async def count(self) -> int:
        return len(await self.list())

    async def digest_data(self) -> dict:
        """Numbers for the digest since the previous one (or last 24 h)."""
        now = now_ts()
        since = int(await self.db.get_setting("last_digest_at", str(now - 86400)) or now - 86400)
        items = await self.list()
        events = {
            r["kind"]: r["n"] for r in await self.db.fetchall(
                "SELECT kind, COUNT(*) AS n FROM events WHERE created_at >= ? GROUP BY kind", (since,))
        }
        purged = await self.db.fetchval(
            "SELECT COUNT(*) FROM bot_deleted WHERE reason = 'mute' AND created_at >= ?", (since,), 0)
        await self.db.set_setting("last_digest_at", str(now))
        return {"items": sorted(items, key=lambda w: -w.waiting), "purged": int(purged),
                "deleted": int(events.get("deleted", 0)), "edited": int(events.get("edited", 0))}
