"""Inline keyboards left in the chat: the buttons under notifications and «Открыть keykey».
Labels come from texts.BTN; callback data is CB(a=action, v=value)."""
from __future__ import annotations

from typing import Sequence

from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo

from keykey import texts as T
from keykey.config import get_config

SEP = ","  # separator inside CB.v (':' is reserved by CallbackData)


class CB(CallbackData, prefix="k"):
    a: str
    v: str = ""


def b(text: str, a: str, *v: object) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=CB(a=a, v=SEP.join(map(str, v))).pack())


def url(text: str, link: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, url=link)


def kb(*rows: Sequence[InlineKeyboardButton]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[list(r) for r in rows if r])


def chunk(items: Sequence[InlineKeyboardButton], n: int) -> list[list[InlineKeyboardButton]]:
    return [list(items[i:i + n]) for i in range(0, len(items), n)]


# ───────── the Mini App ─────────

def app_button(page: str = "", text: str | None = None) -> InlineKeyboardButton | None:
    """Opens the Mini App on a page ('contact/123', 'autoreply' …). None while WEBAPP_URL is not set."""
    base = get_config().webapp_url.rstrip("/")
    if not base:
        return None
    link = f"{base}/#{page}" if page else f"{base}/"
    return InlineKeyboardButton(text=text or T.BTN["app"], web_app=WebAppInfo(url=link))


def app(page: str = "") -> InlineKeyboardMarkup | None:
    button = app_button(page)
    return kb([button]) if button else None


# ───────── notifications ─────────

def notice(uid: int, notice_id: int, muted: bool, expandable: bool, opened: bool) -> InlineKeyboardMarkup:
    """Buttons under a notification. 'n*' actions never replace the notification with another screen."""
    B = T.BTN
    card = app_button(f"contact/{uid}", B["card"]) or b(B["card"], "ncard", uid)
    row = [card, b(("✅ " if muted else "") + B["mute"], "nmute", uid, notice_id, int(opened))]
    if expandable:
        row.append(b(B["less"], "nless", notice_id) if opened else b(B["more"], "nmore", notice_id))
    return kb(row)
