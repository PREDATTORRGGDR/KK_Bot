"""The one screen left in the chat: the greeting with the «Открыть keykey» button."""
from __future__ import annotations

from aiogram.types import InlineKeyboardMarkup

from keykey import keyboards as K
from keykey import texts as T
from keykey.container import Services

Screen = tuple[str, InlineKeyboardMarkup | None]


async def home(svc: Services) -> Screen:
    connected = await svc.connections.active() is not None
    text = T.app_home(connected)
    if K.app_button() is None:
        text += "\n\n" + T.app_not_configured()
    return text, K.app()
