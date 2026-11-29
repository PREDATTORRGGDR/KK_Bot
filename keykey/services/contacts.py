"""Module 2: contacts, tags, notes and contact cards."""
from __future__ import annotations

import re
from dataclasses import dataclass

from keykey import texts as T
from keykey.db import Database
from keykey.prefs import Prefs
from keykey.tags import TAG_REGISTRY, get_contact_tags, tag_icon
from keykey.utils import fmt_ts, full_name, now_ts

_TAG_RE = re.compile(r"^[\w-]{1,32}$")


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

    async def card_text(self, user_id: int) -> str:
        c = await self.db.fetchone("SELECT * FROM contacts WHERE user_id = ?", (user_id,))
        contact = dict(c) if c else {"user_id": user_id}
        stats = await self.db.fetchone(
            "SELECT COUNT(*) AS n, MIN(date) AS first, MAX(date) AS last FROM messages WHERE chat_id = ?", (user_id,))
        notes = await self.db.fetchall(
            "SELECT text, created_at FROM notes WHERE user_id = ? ORDER BY created_at DESC LIMIT 5", (user_id,))
        purged = await self.db.fetchval(
            "SELECT COUNT(*) FROM bot_deleted WHERE chat_id = ? AND reason = 'mute'", (user_id,), 0)
        tz = self.prefs.zone
        return T.card(
            contact, sorted(await self.tags(user_id)),
            [(n["text"], fmt_ts(n["created_at"], tz)) for n in notes],
            fmt_ts(stats["first"], tz), fmt_ts(stats["last"], tz), int(stats["n"] or 0), int(purged),
            {name: b.icon for name, b in TAG_REGISTRY.items()},
        )

    @staticmethod
    def display(c: Contact) -> str:
        return full_name(c.first_name, c.last_name) + (f" @{c.username}" if c.username else "")
