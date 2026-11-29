"""Business updates: connection, new / edited / deleted messages in the owner's chats."""
from __future__ import annotations

import logging

from aiogram import Bot, Router
from aiogram.types import BusinessConnection, BusinessMessagesDeleted, Message

from keykey.config import Config
from keykey.db import Database
from keykey.services.archive import ArchiveService, message_text
from keykey.services.autoreply import AutoReplyService
from keykey.services.connections import ConnectionService
from keykey.tags import get_contact_tags, has_flag
from keykey.utils import esc, notify_owner, safe_handler, truncate, user_label, yes_no

logger = logging.getLogger("keykey.business")


def get_router(config: Config) -> Router:
    router = Router(name="business")

    @router.business_connection()
    @safe_handler
    async def on_connection(bc: BusinessConnection, bot: Bot, connections: ConnectionService) -> None:
        if bc.user.id != config.owner_id:
            logger.warning("Business connection %s from foreign user %s ignored", bc.id, bc.user.id)
            return
        info = await connections.upsert(bc)
        state = "подключён к Telegram Business" if info.is_enabled else "отключён от Telegram Business"
        hint = "" if info.can_delete else "\nБез права удаления команды в чатах останутся видны."
        await notify_owner(
            bot, config,
            f"🔌 {state}.\nПрава: отвечать {yes_no(info.can_reply)} · удалять сообщения {yes_no(info.can_delete)}{hint}",
        )

    @router.business_message()
    @safe_handler
    async def on_message(message: Message, bot: Bot, db: Database, connections: ConnectionService,
                         archive: ArchiveService, autoreply: AutoReplyService) -> None:
        conn = await connections.get(message.business_connection_id)
        if conn is None:
            return
        try:
            await archive.save(message, conn.id)
        except Exception:
            logger.exception("Archive save failed for %s/%s", message.chat.id, message.message_id)

        sender = message.from_user
        if sender and sender.id == config.owner_id:
            return  # owner's own message: archived; inline commands come in stage 2

        try:
            if has_flag(await get_contact_tags(db, message.chat.id), "vip_push"):
                who = user_label(message.chat.id, message.chat.first_name, message.chat.last_name, message.chat.username)
                text = esc(truncate(message_text(message), 1500)) or "<i>[медиа]</i>"
                await notify_owner(bot, config, f"⭐ VIP {who}:\n{text}")
        except Exception:
            logger.exception("VIP push failed")

        await autoreply.maybe_reply(message, conn)

    @router.edited_business_message()
    @safe_handler
    async def on_edited(message: Message, connections: ConnectionService, archive: ArchiveService) -> None:
        conn = await connections.get(message.business_connection_id)
        if conn is None:
            return
        await archive.handle_edit(message, conn.id)

    @router.deleted_business_messages()
    @safe_handler
    async def on_deleted(event: BusinessMessagesDeleted, connections: ConnectionService,
                         archive: ArchiveService) -> None:
        conn = await connections.get(event.business_connection_id)
        if conn is None:
            return
        await archive.handle_deleted(event)

    return router
