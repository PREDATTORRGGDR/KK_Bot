"""Module 3: autoreplies to incoming business messages with a per-chat cooldown."""
from __future__ import annotations

import asyncio
import logging

from aiogram import Bot
from aiogram.types import Message

from keykey.config import Config
from keykey.db import Database
from keykey.prefs import Prefs
from keykey.services.archive import ArchiveService
from keykey.services.connections import ConnectionInfo
from keykey.services.modes import ModesService
from keykey.tags import get_contact_tags, has_flag
from keykey.utils import now_ts

logger = logging.getLogger("keykey.autoreply")


class AutoReplyService:
    """Decides whether to answer and sends the reply through the business connection."""

    def __init__(self, db: Database, bot: Bot, config: Config, modes: ModesService, prefs: Prefs,
                 archive: ArchiveService) -> None:
        self.db = db
        self.bot = bot
        self.config = config
        self.modes = modes
        self.prefs = prefs
        self.archive = archive
        self._lock = asyncio.Lock()

    async def is_blacklisted(self, user_id: int) -> bool:
        return await self.db.fetchone("SELECT 1 FROM blacklist WHERE user_id = ?", (user_id,)) is not None

    async def owner_wrote(self, message: Message) -> None:
        """The owner talks to this person: the cooldown starts over from this message."""
        if message.sender_business_bot is not None or message.is_from_offline:
            return  # the bot's own sends and Telegram's automatic greetings are not the owner talking
        async with self._lock:
            await self.db.execute(
                "INSERT INTO autoreply_log (chat_id, last_sent_at) VALUES (?, ?) "
                "ON CONFLICT(chat_id) DO UPDATE SET last_sent_at = MAX(last_sent_at, excluded.last_sent_at)",
                (message.chat.id, int(message.date.timestamp())),
            )

    async def maybe_reply(self, message: Message, conn: ConnectionInfo) -> bool:
        """Send an autoreply if every rule allows it. Returns True if sent."""
        user = message.from_user
        chat_id = message.chat.id
        if user is None or user.id == self.config.owner_id or user.is_bot or message.sender_business_bot:
            return False
        if not (self.prefs.autoreply_on and conn.can_reply and conn.is_enabled):
            return False
        if await self.is_blacklisted(user.id):
            return False
        if has_flag(await get_contact_tags(self.db, chat_id), "no_autoreply"):
            return False

        mode, _source = await self.modes.effective_mode()
        if mode == "off":
            return False
        text, enabled = await self.modes.get_reply(mode)
        if not enabled or not text.strip():
            return False

        cooldown = await self.modes.cooldown_hours() * 3600
        async with self._lock:  # check-and-set so a burst of messages gets one reply
            last = await self.db.fetchval("SELECT last_sent_at FROM autoreply_log WHERE chat_id = ?", (chat_id,))
            now = now_ts()
            if last is not None and now - int(last) < cooldown:
                return False
            await self.db.execute(
                "INSERT INTO autoreply_log (chat_id, last_sent_at) VALUES (?, ?) "
                "ON CONFLICT(chat_id) DO UPDATE SET last_sent_at = excluded.last_sent_at",
                (chat_id, now),
            )
        try:
            sent = await self.bot.send_message(chat_id, text, business_connection_id=conn.id, parse_mode=None)
        except Exception:
            logger.exception("Autoreply to %s failed", chat_id)
            if last is None:
                await self.db.execute("DELETE FROM autoreply_log WHERE chat_id = ?", (chat_id,))
            else:
                await self.db.execute("UPDATE autoreply_log SET last_sent_at = ? WHERE chat_id = ?", (int(last), chat_id))
            return False
        try:
            await self.archive.save(sent, conn.id, outgoing=True, via_bot=True)
        except Exception:
            logger.exception("Cannot archive autoreply")
        await self.db.log_event("autoreply", chat_id, now)
        logger.info("Autoreply (%s) sent to %s", mode, chat_id)
        return True
