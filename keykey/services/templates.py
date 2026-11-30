"""«Заготовки»: the owner's saved texts, sent into a chat with «.название»."""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from aiogram import Bot
from aiogram.types import ReplyParameters

from keykey.db import Database
from keykey.services.archive import ArchiveService
from keykey.services.connections import ConnectionInfo
from keykey.utils import now_ts

logger = logging.getLogger("keykey.templates")

MAX_TEMPLATES = 60  # the list screen and its buttons stay within Telegram limits
_NAME_RE = re.compile(r"^[^\W_][\w-]{0,31}$")


@dataclass(slots=True)
class Template:
    id: int
    name: str
    text: str


def normalize_name(raw: str) -> str | None:
    """'.Привет' -> 'привет'; None if it is not one word of letters, digits, «_», «-» (up to 32)."""
    name = raw.strip().removeprefix(".").lower()
    return name if _NAME_RE.match(name) else None


class TemplatesService:
    def __init__(self, db: Database, bot: Bot, archive: ArchiveService) -> None:
        self.db = db
        self.bot = bot
        self.archive = archive

    async def all(self) -> list[Template]:
        rows = await self.db.fetchall("SELECT id, name, text FROM templates ORDER BY name")
        return [Template(r["id"], r["name"], r["text"]) for r in rows]

    async def get(self, name: str) -> Template | None:
        r = await self.db.fetchone("SELECT id, name, text FROM templates WHERE name = ?", (name,))
        return Template(r["id"], r["name"], r["text"]) if r else None

    async def by_id(self, template_id: int) -> Template | None:
        r = await self.db.fetchone("SELECT id, name, text FROM templates WHERE id = ?", (template_id,))
        return Template(r["id"], r["name"], r["text"]) if r else None

    async def full(self) -> bool:
        return int(await self.db.fetchval("SELECT COUNT(*) FROM templates", default=0)) >= MAX_TEMPLATES

    async def save(self, name: str, text: str) -> bool:
        """Create or replace the text. False = a new one does not fit the limit."""
        if await self.get(name) is None and await self.full():
            return False
        await self.db.execute(
            "INSERT INTO templates (name, text, created_at) VALUES (?, ?, ?) "
            "ON CONFLICT(name) DO UPDATE SET text = excluded.text", (name, text, now_ts()))
        return True

    async def rename(self, template_id: int, name: str) -> bool:
        """False = the name is taken by another template."""
        other = await self.get(name)
        if other is not None and other.id != template_id:
            return False
        await self.db.execute("UPDATE templates SET name = ? WHERE id = ?", (name, template_id))
        return True

    async def delete(self, template_id: int) -> bool:
        return await self.db.execute("DELETE FROM templates WHERE id = ?", (template_id,)) > 0

    async def send(self, conn: ConnectionInfo, chat_id: int, text: str, reply_to: int | None = None) -> None:
        """Send into the chat on the owner's behalf; archived as the owner's own answer."""
        reply = ReplyParameters(message_id=reply_to, allow_sending_without_reply=True) if reply_to else None
        sent = await self.bot.send_message(chat_id, text, business_connection_id=conn.id, parse_mode=None,
                                           reply_parameters=reply)
        try:
            await self.archive.save_owner_reply(sent, conn.id)
        except Exception:
            logger.exception("Cannot archive template message")
