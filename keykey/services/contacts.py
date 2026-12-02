"""Module 2: contacts, tags, notes, contact cards and the «.инфо» dossier from the owner's own chat."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

from keykey import texts as T
from keykey.db import Database
from keykey.prefs import Prefs
from keykey.tags import TAG_REGISTRY, get_contact_tags, tag_icon
from keykey.utils import fmt_ts, full_name, now_ts

_TAG_RE = re.compile(r"^[\w-]{1,32}$")
HISTORY_SHOWN = 10


def normalize_tag(name: str) -> str | None:
    name = name.strip().lstrip("#").lower()
    return name if _TAG_RE.match(name) else None


@dataclass(slots=True)
class Contact:
    user_id: int
    first_name: str | None
    last_name: str | None
    username: str | None

    @property
    def name(self) -> str:
        """Escaped short name for confirmations."""
        return T.plain_name(self.first_name, self.last_name)

    @property
    def label(self) -> str:
        return T.person(self.first_name, self.last_name, self.username)


class ContactsService:
    def __init__(self, db: Database, prefs: Prefs) -> None:
        self.db = db
        self.prefs = prefs

    async def get(self, user_id: int) -> Contact:
        row = await self.db.fetchone("SELECT * FROM contacts WHERE user_id = ?", (user_id,))
        if row is None:
            return Contact(user_id, None, None, None)
        return Contact(row["user_id"], row["first_name"], row["last_name"], row["username"])

    async def exists(self, user_id: int) -> bool:
        return await self.db.fetchone("SELECT 1 FROM contacts WHERE user_id = ?", (user_id,)) is not None

    async def resolve(self, arg: str) -> int | None:
        """'123456' or '@username' (from the archive) -> user id."""
        arg = arg.strip()
        if arg.lstrip("-").isdigit():
            return int(arg)
        if arg.startswith("@") and len(arg) > 1:
            return await self.db.fetchval("SELECT user_id FROM contacts WHERE username = ? COLLATE NOCASE", (arg[1:],))
        return None

    async def tags(self, user_id: int) -> set[str]:
        return await get_contact_tags(self.db, user_id)

    async def add_tag(self, user_id: int, tag: str) -> bool:
        """True if the tag was newly added."""
        await self.db.execute("INSERT OR IGNORE INTO tags (name) VALUES (?)", (tag,))
        tag_id = await self.db.fetchval("SELECT id FROM tags WHERE name = ?", (tag,))
        return await self.db.execute(
            "INSERT OR IGNORE INTO contact_tags (user_id, tag_id, created_at) VALUES (?, ?, ?)",
            (user_id, tag_id, now_ts()),
        ) > 0

    async def remove_tag(self, user_id: int, tag: str) -> bool:
        return await self.db.execute(
            "DELETE FROM contact_tags WHERE user_id = ? AND tag_id = (SELECT id FROM tags WHERE name = ?)",
            (user_id, tag),
        ) > 0

    async def add_note(self, user_id: int, text: str) -> None:
        await self.db.execute("INSERT INTO notes (user_id, text, created_at) VALUES (?, ?, ?)",
                              (user_id, text.strip(), now_ts()))

    async def reset(self, user_id: int) -> None:
        await self.db.execute("DELETE FROM contact_tags WHERE user_id = ?", (user_id,))
        await self.db.execute("DELETE FROM notes WHERE user_id = ?", (user_id,))

    async def recent(self, limit: int = 10) -> list[Contact]:
        rows = await self.db.fetchall(
            "SELECT * FROM contacts WHERE is_bot = 0 ORDER BY last_seen DESC LIMIT ?", (limit,))
        return [Contact(r["user_id"], r["first_name"], r["last_name"], r["username"]) for r in rows]

    async def tagged(self, tag: str) -> list[Contact]:
        rows = await self.db.fetchall(
            "SELECT ct.user_id, c.first_name, c.last_name, c.username FROM contact_tags ct "
            "JOIN tags t ON t.id = ct.tag_id LEFT JOIN contacts c ON c.user_id = ct.user_id "
            "WHERE t.name = ? ORDER BY ct.created_at DESC", (tag,))
        return [Contact(r["user_id"], r["first_name"], r["last_name"], r["username"]) for r in rows]

    async def search(self, query: str, limit: int = 10) -> list[Contact]:
        q = f"%{query.strip().lstrip('@').lower()}%"
        rows = await self.db.fetchall(
            "SELECT * FROM contacts WHERE py_lower(COALESCE(first_name, '') || ' ' || COALESCE(last_name, '')) LIKE ? "
            "OR py_lower(COALESCE(username, '')) LIKE ? ORDER BY last_seen DESC LIMIT ?",
            (q, q, limit),
        )
        return [Contact(r["user_id"], r["first_name"], r["last_name"], r["username"]) for r in rows]

    async def tags_line(self, user_id: int) -> str:
        return " ".join(f"{tag_icon(t)}{t}" for t in sorted(await self.tags(user_id)))

    async def _notes(self, user_id: int) -> list[tuple[str, str]]:
        rows = await self.db.fetchall(
            "SELECT text, created_at FROM notes WHERE user_id = ? ORDER BY created_at DESC, id DESC LIMIT 5",
            (user_id,))
        return [(r["text"], fmt_ts(r["created_at"], self.prefs.zone)) for r in rows]

    def _icons(self) -> dict[str, str]:
        return {name: b.icon for name, b in TAG_REGISTRY.items()}

    async def card_text(self, user_id: int) -> str:
        c = await self.db.fetchone("SELECT * FROM contacts WHERE user_id = ?", (user_id,))
        contact = dict(c) if c else {"user_id": user_id}
        stats = await self.db.fetchone(
            "SELECT COUNT(*) AS n, MAX(date) AS last FROM messages WHERE chat_id = ?", (user_id,))
        purged = await self.db.fetchval(
            "SELECT COUNT(*) FROM bot_deleted WHERE chat_id = ? AND reason = 'mute'", (user_id,), 0)
        backup_on = await self.db.fetchone("SELECT 1 FROM backup_chats WHERE chat_id = ?", (user_id,)) is not None
        saved = await self.db.fetchval(
            "SELECT COUNT(*) FROM backup_messages WHERE chat_id = ?", (user_id,), 0)
        return T.card(
            contact, sorted(await self.tags(user_id)), await self._notes(user_id),
            fmt_ts(stats["last"], self.prefs.zone), int(stats["n"] or 0), int(purged), backup_on, int(saved),
            self._icons(),
        )

    async def info_text(self, user_id: int) -> str:
        """Everything the bot honestly knows from the owner's own conversation with this person."""
        c = await self.db.fetchone("SELECT * FROM contacts WHERE user_id = ?", (user_id,))
        contact = dict(c) if c else {"user_id": user_id}
        # The owner's .commands and bot copies are not counted.
        counts = await self.db.fetchone(
            "SELECT SUM(is_outgoing = 0) AS theirs, SUM(is_outgoing = 1 AND via_bot = 0 AND deleted_by_bot = 0) AS mine, "
            "SUM(is_outgoing = 0 AND deleted_at IS NOT NULL AND deleted_by_bot = 0) AS deleted, "
            "SUM(is_outgoing = 0 AND edited_at IS NOT NULL) AS edited FROM messages WHERE chat_id = ?", (user_id,))
        tz = self.prefs.zone
        hours = [0] * 12
        for r in await self.db.fetchall(
                "SELECT date FROM messages WHERE chat_id = ? AND is_outgoing = 0", (user_id,)):
            hours[datetime.fromtimestamp(r["date"], tz).hour // 2] += 1
        history = await self.db.fetchall(
            "SELECT first_name, last_name, username, seen_at FROM contact_history WHERE user_id = ? "
            "ORDER BY id DESC LIMIT ?", (user_id, HISTORY_SHOWN))
        return T.info(
            contact,
            {k: int(counts[k] or 0) for k in ("theirs", "mine", "deleted", "edited")},
            hours,
            [(fmt_ts(h["seen_at"], tz), full_name(h["first_name"], h["last_name"]), h["username"]) for h in history],
            sorted(await self.tags(user_id)), await self._notes(user_id), self._icons(), self.prefs.cache_days,
        )

    async def profile(self, user_id: int) -> dict:
        """Card and «.инфо» as data for the Mini App (same sources and rules as card_text / info_text)."""
        c = await self.db.fetchone("SELECT * FROM contacts WHERE user_id = ?", (user_id,))
        contact = dict(c) if c else {"user_id": user_id}
        tz = self.prefs.zone
        counts = await self.db.fetchone(
            "SELECT COUNT(*) AS total, MAX(date) AS last, SUM(is_outgoing = 0) AS theirs, "
            "SUM(is_outgoing = 1 AND via_bot = 0 AND deleted_by_bot = 0) AS mine, "
            "SUM(is_outgoing = 0 AND deleted_at IS NOT NULL AND deleted_by_bot = 0) AS deleted, "
            "SUM(is_outgoing = 0 AND edited_at IS NOT NULL) AS edited FROM messages WHERE chat_id = ?", (user_id,))
        hours = [0] * 24
        for r in await self.db.fetchall("SELECT date FROM messages WHERE chat_id = ? AND is_outgoing = 0", (user_id,)):
            hours[datetime.fromtimestamp(r["date"], tz).hour] += 1
        history = await self.db.fetchall(
            "SELECT first_name, last_name, username, seen_at FROM contact_history WHERE user_id = ? "
            "ORDER BY id DESC LIMIT ?", (user_id, HISTORY_SHOWN))
        notes = await self.db.fetchall(
            "SELECT id, text, created_at FROM notes WHERE user_id = ? ORDER BY created_at DESC, id DESC", (user_id,))
        purged = await self.db.fetchval(
            "SELECT COUNT(*) FROM bot_deleted WHERE chat_id = ? AND reason = 'mute'", (user_id,), 0)
        premium = contact.get("is_premium")
        return {
            "id": user_id, "name": full_name(contact.get("first_name"), contact.get("last_name")) or str(user_id),
            "username": contact.get("username"), "phone": contact.get("phone"),
            "premium": None if premium is None else bool(premium), "language": contact.get("language_code"),
            "first_seen": fmt_ts(contact.get("first_seen"), tz) if contact.get("first_seen") else None,
            "archive": {k: int(counts[k] or 0) for k in ("total", "theirs", "mine", "deleted", "edited")},
            "last": fmt_ts(counts["last"], tz) if counts["last"] else None, "purged": int(purged),
            "cache_days": self.prefs.cache_days, "hours": hours,
            "history": [{"when": fmt_ts(h["seen_at"], tz)[:10], "name": full_name(h["first_name"], h["last_name"]),
                         "username": h["username"]} for h in history],
            "notes": [{"id": n["id"], "text": n["text"], "when": fmt_ts(n["created_at"], tz)} for n in notes],
        }

    async def delete_note(self, user_id: int, note_id: int) -> bool:
        return await self.db.execute("DELETE FROM notes WHERE id = ? AND user_id = ?", (note_id, user_id)) > 0

    @staticmethod
    def display(c: Contact) -> str:
        return full_name(c.first_name, c.last_name) + (f" @{c.username}" if c.username else "")
