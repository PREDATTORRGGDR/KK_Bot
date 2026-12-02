"""Inline keyboards left in the chat. Settings live in the Mini App: here are only the guide pages,
the buttons under notifications, links to chats and the «Открыть keykey» button.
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


# ───────── guide ─────────

def short_guide() -> InlineKeyboardMarkup:
    return kb([b(T.BTN["guide"], "g")], [x for x in [app_button()] if x])


def guide(page: str) -> InlineKeyboardMarkup:
    B = T.BTN
    keys = list(T.PAGES)
    opener = [x for x in [app_button()] if x]
    if page not in keys:
        return kb(*chunk([b(T.guide_button(k), "g", k) for k in keys], 2), [b(B["short_guide"], "sg")], opener)
    i = keys.index(page)
    turn = []
    if i > 0:
        turn.append(b(B["guide_prev"], "g", keys[i - 1]))
    if i < len(keys) - 1:
        turn.append(b(B["guide_next"], "g", keys[i + 1]))
    return kb(turn, [b(B["guide_index"], "g")], opener)


# ───────── notifications ─────────

def notice(uid: int, notice_id: int, muted: bool, expandable: bool, opened: bool) -> InlineKeyboardMarkup:
    """Buttons under a notification. 'n*' actions never replace the notification with another screen."""
    B = T.BTN
    card = app_button(f"contact/{uid}", B["card"]) or b(B["card"], "ncard", uid)
    row = [card, b(("✅ " if muted else "") + B["mute"], "nmute", uid, notice_id, int(opened))]
    if expandable:
        row.append(b(B["less"], "nless", notice_id) if opened else b(B["more"], "nmore", notice_id))
    return kb(row)


def unanswered(items: Sequence[tuple[str, str]]) -> InlineKeyboardMarkup:
    """items: (button label, link)."""
    rows = [[url(f"{T.BTN['open']} · {label}"[:60], link)] for label, link in items[:10]]
    rows.append([x for x in [app_button("home")] if x])
    return kb(*rows)
