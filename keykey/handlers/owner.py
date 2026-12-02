"""The owner's private chat with the bot. Everything is set up in the Mini App, so any command or text
the menu router did not handle gets the «Открыть keykey» button. Everyone else gets silence."""
from __future__ import annotations

import logging

from aiogram import Bot, F, Router
from aiogram.types import BotCommand, BotCommandScopeChat, MenuButtonWebApp, Message, WebAppInfo

from keykey import keyboards as K
from keykey import texts as T
from keykey.config import Config
from keykey.utils import reply_owner, safe_handler

logger = logging.getLogger("keykey.owner")

# The «/» list shows one command: the app. The «keykey» button next to the input field opens it too.
BOT_COMMANDS = [("app", "открыть keykey")]


async def set_owner_commands(bot: Bot, config: Config) -> None:
    """Command menu and the Mini App button, visible only in the owner's chat."""
    try:
        await bot.set_my_commands([BotCommand(command=c, description=d) for c, d in BOT_COMMANDS],
                                  scope=BotCommandScopeChat(chat_id=config.owner_id))
    except Exception:
        logger.exception("set_my_commands failed")
    if config.webapp_url:
        try:
            await bot.set_chat_menu_button(chat_id=config.owner_id, menu_button=MenuButtonWebApp(
                text="keykey", web_app=WebAppInfo(url=config.webapp_url.rstrip("/") + "/")))
        except Exception:
            logger.exception("set_chat_menu_button failed")


def get_router(config: Config) -> Router:
    router = Router(name="owner")
    router.message.filter(F.chat.type == "private", F.from_user.id == config.owner_id)

    @router.message(F.text)
    @safe_handler
    async def anything(message: Message) -> None:
        await reply_owner(message, T.in_app("Всё"), reply_markup=K.app())

    return router
