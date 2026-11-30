"""«Не беспокоить»: each person gets one prepared message, everything they send after it is deleted."""
from __future__ import annotations

import asyncio
import logging

from aiogram import Bot
from aiogram.types import Message

from keykey import texts as T
from keykey.config import Config
from keykey.db import Database
from keykey.prefs import Prefs
from keykey.services.archive import ArchiveService
from keykey.services.autoreply import AutoReplyService
from keykey.services.connections import ConnectionInfo
from keykey.tags import has_flag
from keykey.utils import notify_owner, now_ts

logger = logging.getLogger("keykey.dnd")

TELEGRAM_SERVICE_ID = 777000  # login codes: never answer, never delete


class DndService:
    """State of one «не беспокоить» session lives in dnd_chats and is dropped when the mode is switched."""

    def __init__(self, db: Database, bot: Bot, config: Config, prefs: Prefs, archive: ArchiveService,
                 autoreply: AutoReplyService) -> None:
        self.db = db
        self.bot = bot
        self.config = config
        self.prefs = prefs
        self.archive = archive
        self.autoreply = autoreply
        self._locks: dict[int, asyncio.Lock] = {}
        self._complained = False  # one «cannot delete» notice per session

    def _lock(self, chat_id: int) -> asyncio.Lock:
        return self._locks.setdefault(chat_id, asyncio.Lock())

    async def set_on(self, on: bool) -> None:
        if on == self.prefs.dnd_on:
            return
        await self.db.execute("DELETE FROM dnd_chats")  # a new session warns everybody again
        await self.prefs.set_dnd_on(on)
        self._complained = False

    async def owner_wrote(self, message: Message) -> None:
        """The owner writes to this person: stop deleting their messages until the mode is switched."""
        if not self.prefs.dnd_on or message.sender_business_bot is not None or message.is_from_offline:
            return  # the bot's own sends and Telegram's automatic greetings are not the owner talking
        async with self._lock(message.chat.id):
            await self.db.execute(
                "INSERT INTO dnd_chats (chat_id, owner_talks) VALUES (?, 1) "
                "ON CONFLICT(chat_id) DO UPDATE SET owner_talks = 1", (message.chat.id,))

    async def handle(self, message: Message, conn: ConnectionInfo, tags: set[str]) -> bool:
        """Incoming message. True = the mode governs this chat, the ordinary autoreply must stay silent."""
        user = message.from_user
        if not self.prefs.dnd_on or user is None or message.sender_business_bot is not None:
            return False
        if user.id in (self.config.owner_id, TELEGRAM_SERVICE_ID) or user.is_bot:
            return False
        # The owner's own exceptions: «пропускать», VIP and the blacklist. «Тихо» and «игнор» are not exceptions.
        if has_flag(tags, "dnd_pass") or await self.autoreply.is_blacklisted(user.id):
            return False
        if not (conn.is_enabled and conn.can_reply):
            return False  # nobody is deleted without having been told

        chat_id = message.chat.id
        async with self._lock(chat_id):  # a burst of messages gets one warning
            row = await self.db.fetchone("SELECT * FROM dnd_chats WHERE chat_id = ?", (chat_id,))
            if row is None:
                await self._warn(message, conn)
                return True
        if row["owner_talks"] or message.message_id <= row["warn_message_id"]:
            return True  # sent before the warning reached them
        if message.media_group_id and message.media_group_id == row["media_group_id"]:
            return True  # the rest of the album that triggered the warning
        if not (conn.can_delete_all and await self.archive.bot_delete(conn, chat_id, [message.message_id], "dnd")):
            logger.warning("DND delete failed for %s/%s", chat_id, message.message_id)
            if not self._complained:
                self._complained = True
                who = await self.archive.contact_link(chat_id)
                await notify_owner(self.bot, self.config, T.dnd_delete_failed(who))
        return True

    async def _warn(self, message: Message, conn: ConnectionInfo) -> None:
        chat_id = message.chat.id
        try:
            sent = await self.bot.send_message(chat_id, self.prefs.dnd_text, business_connection_id=conn.id,
                                               parse_mode=None)
        except Exception:
            logger.exception("DND message to %s failed", chat_id)
            return  # not recorded: the next message tries again, nothing is deleted
        await self.db.execute(
            "INSERT INTO dnd_chats (chat_id, warn_message_id, media_group_id) VALUES (?, ?, ?)",
            (chat_id, sent.message_id, message.media_group_id))
        try:
            await self.archive.save(sent, conn.id, outgoing=True, via_bot=True)
        except Exception:
            logger.exception("Cannot archive DND message")
        await self.db.log_event("autoreply", chat_id, now_ts())
