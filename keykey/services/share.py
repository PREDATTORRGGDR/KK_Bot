"""«.контакт»: something the owner can forward so another person can write to this contact."""
from __future__ import annotations

import logging

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError

from keykey import texts as T
from keykey.config import Config
from keykey.db import Database
from keykey.utils import NO_PREVIEW

logger = logging.getLogger("keykey.share")


class ShareService:
    def __init__(self, db: Database, bot: Bot, config: Config) -> None:
        self.db = db
        self.bot = bot
        self.config = config

    async def send(self, user_id: int) -> str:
        """Send the owner a forwardable card; return the explanation of how far it can be relied on.

        Best first: a real contact card (only with a phone the person sent themselves), a @username link,
        a link by ID, which Telegram privacy settings can switch off.
        """
        row = await self.db.fetchone("SELECT * FROM contacts WHERE user_id = ?", (user_id,))
        first, last, username, phone = (
            (row["first_name"], row["last_name"], row["username"], row["phone"]) if row else (None, None, None, None))
        closed = False
        try:
            chat = await self.bot.get_chat(user_id)
        except TelegramAPIError as exc:  # Telegram may not show this chat to the bot
            logger.info("get_chat(%s) unavailable: %s", user_id, exc)
        else:
            closed = bool(chat.has_private_forwards)
            if chat.first_name:  # fresher than the archive
                first, last, username = chat.first_name, chat.last_name, chat.username

        owner = self.config.owner_id
        if phone:
            await self.bot.send_contact(owner, phone_number=phone, first_name=first or T.NO_NAME, last_name=last)
            return T.share_hint("phone")
        sent = await self.bot.send_message(owner, T.share_card(user_id, first, last, username),
                                           link_preview_options=NO_PREVIEW)
        if username:
            return T.share_hint("username")
        # Telegram silently drops a link by ID that it will not allow: check what actually arrived.
        linked = any(e.type == "text_mention" and e.user and e.user.id == user_id for e in sent.entities or [])
        if not linked:
            return T.share_hint("nolink")
        return T.share_hint("closed" if closed else "link")
