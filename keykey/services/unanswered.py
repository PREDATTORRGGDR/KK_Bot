"""Module 4: unanswered chats and the morning/evening digest."""
from __future__ import annotations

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
            result.append(Waiting(r["chat_id"], r["first_name"], r["last_name"], r["username"],
                                  now - r["date"], r["text"], r["msg_type"]))
        return result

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
