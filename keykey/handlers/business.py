"""Business updates: connection, new / edited / deleted messages in the owner's chats."""
from __future__ import annotations

import logging

from aiogram import Router
from aiogram.types import BusinessConnection, BusinessMessagesDeleted, Message

from keykey import texts as T
from keykey.config import Config
from keykey.container import Services
from keykey.handlers.inline_commands import (auto_rescue, handle_chat_command, handle_rescue, is_rescue_dot,
                                             owner_talks, vanish_media)
from keykey.services.media import message_text
from keykey.tags import has_flag
from keykey.utils import fmt_ts, notify_owner, safe_handler

logger = logging.getLogger("keykey.business")


async def _save(svc: Services, message: Message, connection_id: str) -> None:
    try:
        await svc.archive.save(message, connection_id)
    except Exception:
        logger.exception("Archive save failed for %s/%s", message.chat.id, message.message_id)


def gift_alert(message: Message, who: str) -> str:
    """«🎁 Алекс дарит тебе подарок 🧸 за 50 ⭐». Regular gifts have no name, only their sticker's emoji."""
    if message.unique_gift:
        info = message.unique_gift
        g = info.gift
        return T.gift(who, f"{g.base_name} #{g.number}", None, None, info.text, True)
    info = message.gift
    emoji = (info.gift.sticker.emoji if info.gift.sticker else None) or "🎁"
    return T.gift(who, emoji, info.gift.star_count, info.convert_star_count, info.text, False)


def get_router(config: Config) -> Router:
    router = Router(name="business")

    @router.business_connection()
    @safe_handler
    async def on_connection(bc: BusinessConnection, svc: Services) -> None:
        if bc.user.id != config.owner_id:
            logger.warning("Business connection %s from foreign user %s ignored", bc.id, bc.user.id)
            return
        info = await svc.connections.upsert(bc)
        await notify_owner(svc.bot, config, T.connection(info.is_enabled, info.can_reply, info.can_delete,
                                                         info.can_delete_all))
        await svc.connections.check_rights(info)

    @router.business_message()
    @safe_handler
    async def on_message(message: Message, svc: Services) -> None:
        conn = await svc.connections.get(message.business_connection_id)
        if conn is None:
            return
        sender = message.from_user
        is_owner = bool(sender and sender.id == config.owner_id)
        if is_owner and (message.text or "").startswith("."):
            # Owner's command: delete it first (fastest possible), archive right after.
            try:
                if is_rescue_dot(message):
                    await handle_rescue(message, conn, svc)
                elif not await handle_chat_command(message, conn, svc):
                    await owner_talks(svc, message)  # «...ладно» and the like: ordinary text
            finally:
                await _save(svc, message, conn.id)
            return

        if is_owner:
            await svc.autoreply.owner_wrote(message)  # first: saving big media takes a while
            await vanish_media(message, conn, svc)  # before saving: album parts are handled concurrently
        await _save(svc, message, conn.id)  # cache before anything else (mute purge relies on it)
        if is_owner:
            await svc.dnd.owner_wrote(message)
            await auto_rescue(message, conn, svc)
            return

        tags = await svc.contacts.tags(message.chat.id)
        if message.gift or message.unique_gift:  # a service message: alert, never autoreply or delete it
            if svc.prefs.flag("notify_gifts") and not has_flag(tags, "silent"):
                await notify_owner(svc.bot, config, gift_alert(message, await svc.archive.contact_link(message.chat.id)))
            return

        if has_flag(tags, "purge"):
            if not await svc.archive.purge(message, conn):
                who = T.person(message.chat.first_name, message.chat.last_name, message.chat.username)
                logger.warning("Mute purge failed for %s/%s", message.chat.id, message.message_id)
                await svc.connections.check_rights(conn)
                if conn.can_delete_all:
                    await notify_owner(svc.bot, config, T.mute_delete_failed(who))
            return  # no autoreply, no pushes for muted

        if has_flag(tags, "vip_push") and not has_flag(tags, "silent"):
            who = await svc.archive.contact_link(message.chat.id)
            text = message_text(message)
            sent_at = fmt_ts(int(message.date.timestamp()), svc.prefs.zone)
            await svc.notices.send(message.chat.id, T.vip(who, text),
                                   T.vip(who, text, T.Details(message.chat.id, sent_at, "", [])))

        if not await svc.dnd.handle(message, conn, tags):
            await svc.autoreply.maybe_reply(message, conn)

    @router.edited_business_message()
    @safe_handler
    async def on_edited(message: Message, svc: Services) -> None:
        conn = await svc.connections.get(message.business_connection_id)
        if conn is None:
            return
        await svc.archive.handle_edit(message, conn.id)

    @router.deleted_business_messages()
    @safe_handler
    async def on_deleted(event: BusinessMessagesDeleted, svc: Services) -> None:
        conn = await svc.connections.get(event.business_connection_id)
        if conn is None:
            return
        await svc.archive.handle_deleted(event)

    return router
