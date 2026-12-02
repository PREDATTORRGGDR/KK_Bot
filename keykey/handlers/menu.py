"""The owner's private chat with the bot. Settings moved to the Mini App: /start, /menu and /app answer
with the «Открыть keykey» button; what is left here are the guide pages, the buttons under notifications
and the media for autoreply menu options (the owner sends it to the bot after «Прикрепить медиа»)."""
from __future__ import annotations

import logging
import time
from typing import Awaitable, Callable

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from keykey import texts as T
from keykey.config import Config
from keykey.container import Services
from keykey.handlers import screens as S
from keykey.handlers.inline_commands import set_tag
from keykey.keyboards import CB, SEP
from keykey.services.ar_tree import MEDIA_KINDS
from keykey.services.media import extract_media
from keykey.utils import NO_PREVIEW, safe_handler

logger = logging.getLogger("keykey.menu")


# ───────── helpers ─────────

async def edit(cb: CallbackQuery, text: str, markup: InlineKeyboardMarkup | None) -> None:
    """Edit the message under the button; ignore 'not modified'."""
    try:
        await cb.message.edit_text(text, reply_markup=markup, link_preview_options=NO_PREVIEW)
    except TelegramBadRequest as exc:
        if "not modified" not in str(exc):
            raise


async def send_screen(message: Message, screen: tuple[str, InlineKeyboardMarkup | None]) -> None:
    await message.answer(screen[0], reply_markup=screen[1], link_preview_options=NO_PREVIEW)


async def send_unanswered(message: Message, svc: Services) -> None:
    full, safe = await S.unanswered(svc)
    try:
        await message.answer(full[0], reply_markup=full[1])
    except TelegramBadRequest as exc:  # tg://user links can be refused by the user's privacy settings
        if "BUTTON_USER" not in str(exc).upper():
            raise
        await message.answer(safe[0], reply_markup=safe[1])


# ───────── callback actions ─────────

Action = Callable[[CallbackQuery, Services, list[str]], Awaitable[str | None]]
ACTIONS: dict[str, Action] = {}


def action(name: str) -> Callable[[Action], Action]:
    def deco(fn: Action) -> Action:
        ACTIONS[name] = fn
        return fn
    return deco


@action("g")
async def a_guide(cb, svc, v):
    await edit(cb, *await S.guide(v[0] if v else ""))


@action("sg")
async def a_short_guide(cb, svc, v):
    await edit(cb, *await S.short_guide())


@action("ncard")
async def a_notice_card(cb, svc, v):
    text, markup = await S.card(svc, int(v[0]))
    await svc.bot.send_message(svc.config.owner_id, text, reply_markup=markup, link_preview_options=NO_PREVIEW)


@action("nmute")
async def a_notice_mute(cb, svc, v):
    uid, notice_id, opened = int(v[0]), int(v[1]), v[2] == "1"
    on = "mute" not in await svc.contacts.tags(uid)
    ok, _text = await set_tag(svc, uid, "mute", on)
    if not ok:
        return T.toast_need_rights()
    row = await svc.notices.get(notice_id)
    markup = await svc.notices.keyboard(uid, notice_id, bool(row and row["expanded"]), opened)
    await cb.message.edit_reply_markup(reply_markup=markup)
    return T.toast_mute(on)


async def toggle_notice(cb: CallbackQuery, svc: Services, notice_id: int, opened: bool) -> str | None:
    """«Подробнее» / «Скрыть»: swap the two stored renderings inside the same message."""
    row = await svc.notices.get(notice_id)
    if row is None or not row["expanded"]:
        return T.toast_expired()
    text = row["expanded"] if opened else row["compact"]
    markup = await svc.notices.keyboard(row["chat_id"], notice_id, True, opened)
    if cb.message.text is None:  # media notification: the text lives in the caption
        await cb.message.edit_caption(caption=text, reply_markup=markup)
    else:
        await edit(cb, text, markup)
    return None


@action("nmore")
async def a_notice_more(cb, svc, v):
    return await toggle_notice(cb, svc, int(v[0]), True)


@action("nless")
async def a_notice_less(cb, svc, v):
    return await toggle_notice(cb, svc, int(v[0]), False)


# ───────── router ─────────

def get_router(config: Config) -> Router:
    router = Router(name="menu")
    router.message.filter(F.chat.type == "private", F.from_user.id == config.owner_id)
    router.callback_query.filter(F.from_user.id == config.owner_id)

    @router.message(CommandStart())
    @router.message(Command("menu", "app", "help", "settings"))
    @safe_handler
    async def cmd_home(message: Message, svc: Services, state: FSMContext) -> None:
        await state.clear()
        await send_screen(message, await S.home(svc))

    @router.message(F.content_type.in_(set(MEDIA_KINDS)))
    @safe_handler
    async def on_media(message: Message, svc: Services) -> None:
        """Media for the autoreply option the owner picked in the app (one file, 10 minutes)."""
        waiting = svc.tree.waiting
        media = extract_media(message)
        if media is None or media.kind not in MEDIA_KINDS:
            return
        if waiting is None or waiting[1] < time.monotonic():
            svc.tree.waiting = None
            await message.answer(T.tree_media_late(), reply_markup=S.K.app("autoreply"))
            return
        svc.tree.waiting = None
        node = await svc.tree.get(waiting[0])
        if node is None:
            await message.answer(T.tree_media_late())
            return
        await svc.tree.set_media(node.id, media.kind, media.file_id)
        await message.answer(T.tree_media_saved(node.title, media.kind), reply_markup=S.K.app(f"node/{node.id}"))

    @router.callback_query(CB.filter())
    @safe_handler
    async def on_button(cb: CallbackQuery, callback_data: CB, svc: Services) -> None:
        handler = ACTIONS.get(callback_data.a)
        values = callback_data.v.split(SEP) if callback_data.v else []
        toast: str | None = None
        try:
            if handler is None or cb.message is None:
                toast = T.toast_stale()
            else:
                toast = await handler(cb, svc, values)
        except Exception:
            logger.exception("Button %s failed", callback_data.a)
            toast = T.toast_stale()
        if toast != "":
            try:
                await cb.answer(toast or None)
            except Exception:
                pass

    @router.callback_query()
    @safe_handler
    async def on_stale(cb: CallbackQuery) -> None:
        await cb.answer(T.toast_stale())

    return router
