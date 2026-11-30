"""Owner notifications with buttons: [Карточка] [Мут] [Подробнее ⇄ Скрыть].

The compact/expanded toggle that edits the notification in place is ported from
telegram-business-tracker (MIT, (c) 2026 Muhammaddiyor Tohirov). See THIRD_PARTY_NOTICES.md.
"""
from __future__ import annotations

from typing import Mapping

from aiogram import Bot

from keykey import keyboards as K
from keykey import texts as T
from keykey.config import Config
from keykey.db import Database
from keykey.services.media import NO_CAPTION_KINDS, send_media
from keykey.tags import get_contact_tags
from keykey.utils import TG_CAPTION_LIMIT, TG_TEXT_LIMIT, notify_owner, now_ts


class Notifier:
    def __init__(self, db: Database, bot: Bot, config: Config) -> None:
        self.db = db
        self.bot = bot
        self.config = config

    async def send(self, chat_id: int, compact: str, expanded: str = "", media: Mapping | None = None) -> None:
        """Send a notification about `chat_id`. `media` is an archive row: its file goes along."""
        caption_mode = bool(media) and media["msg_type"] not in NO_CAPTION_KINDS and len(compact) <= TG_CAPTION_LIMIT
        if len(expanded) > (TG_CAPTION_LIMIT if caption_mode else TG_TEXT_LIMIT):
            expanded = ""  # does not fit one message: no «Подробнее» button
        notice_id = await self.db.execute(
            "INSERT INTO notices (chat_id, compact, expanded, created_at) VALUES (?, ?, ?, ?)",
            (chat_id, compact, expanded, now_ts()))
        markup = await self.keyboard(chat_id, notice_id, bool(expanded), opened=False)
        if caption_mode and await self._media(media, caption=compact, reply_markup=markup):
            return
        sent = await notify_owner(self.bot, self.config, compact, reply_markup=markup)
        if media and not await self._media(media, reply_to_message_id=sent.message_id if sent else None):
            await notify_owner(self.bot, self.config, T.media_resend_failed(media["msg_type"]))

    async def _media(self, row: Mapping, caption: str | None = None, **kwargs) -> bool:
        extra = {k: v for k, v in kwargs.items() if v is not None}
        return await send_media(self.bot, self.config.owner_id, row["msg_type"], row["media_path"], row["file_id"],
                                caption=caption, upload_first=True, **extra) is not None

    async def get(self, notice_id: int):
        return await self.db.fetchone("SELECT * FROM notices WHERE id = ?", (notice_id,))

    async def keyboard(self, chat_id: int, notice_id: int, expandable: bool, opened: bool):
        muted = "mute" in await get_contact_tags(self.db, chat_id)
        return K.notice(chat_id, notice_id, muted, expandable, opened)
