"""Shared helpers: formatting, owner notifications, error-safe handlers, RetryAfter."""
from __future__ import annotations

import asyncio
import functools
import html
import inspect
import logging
import sys
import time
from datetime import datetime
from logging.handlers import RotatingFileHandler
from typing import Any, Awaitable, Callable
from zoneinfo import ZoneInfo

from aiogram import Bot
from aiogram.client.session.middlewares.base import BaseRequestMiddleware, NextRequestMiddlewareType
from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter
from aiogram.methods import TelegramMethod
from aiogram.methods.base import Response, TelegramType
from aiogram.types import LinkPreviewOptions, Message

from keykey.config import Config

TG_TEXT_LIMIT = 4096
TG_CAPTION_LIMIT = 1024
NO_PREVIEW = LinkPreviewOptions(is_disabled=True)  # names are t.me links

logger = logging.getLogger("keykey")


def setup_logging(config: Config) -> None:
    """Console + rotating file log (logs/keykey.log, 5 MB x 5)."""
    config.log_dir.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s [keykey] %(name)s: %(message)s")
    file_handler = RotatingFileHandler(
        config.log_dir / "keykey.log", maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8"
    )
    file_handler.setFormatter(fmt)
    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(fmt)
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(file_handler)
    root.addHandler(console)
    root.setLevel(config.log_level.upper())
    logging.getLogger("aiogram.event").setLevel(logging.WARNING)


def now_ts() -> int:
    return int(time.time())


def fmt_ts(ts: int | None, tz: ZoneInfo) -> str:
    """Unix time -> 'dd.mm.YYYY HH:MM' in owner's TZ."""
    if not ts:
        return "—"
    return datetime.fromtimestamp(ts, tz).strftime("%d.%m.%Y %H:%M")


def esc(value: Any) -> str:
    """HTML-escape for parse_mode=HTML."""
    return html.escape("" if value is None else str(value), quote=False)


def truncate(text: str | None, limit: int) -> str:
    if not text:
        return ""
    return text if len(text) <= limit else text[: limit - 1] + "…"


def full_name(first: str | None, last: str | None) -> str:
    return " ".join(p for p in (first, last) if p).strip() or "Без имени"


def user_label(user_id: int | None, first: str | None = None, last: str | None = None,
               username: str | None = None) -> str:
    """'Имя @username <code>id</code>' (already HTML-escaped)."""
    parts = [esc(full_name(first, last))]
    if username:
        parts.append(f"@{esc(username)}")
    if user_id is not None:
        parts.append(f"<code>{user_id}</code>")
    return " ".join(parts)


def yes_no(flag: bool) -> str:
    return "✅" if flag else "❌"


async def notify_owner(bot: Bot, config: Config, text: str, **kwargs: Any) -> Message | None:
    """Send a ready text (built in texts.py) to the owner."""
    body = truncate(text, TG_TEXT_LIMIT)
    kwargs.setdefault("link_preview_options", NO_PREVIEW)
    try:
        return await bot.send_message(config.owner_id, body, **kwargs)
    except TelegramForbiddenError:
        logger.error("Owner has not started the bot (or blocked it): cannot deliver notification")
    except Exception:
        logger.exception("Failed to notify owner")
    return None


async def reply_owner(message: Message, text: str, **kwargs: Any) -> Message | None:
    """Answer the owner in the private chat with the bot."""
    kwargs.setdefault("link_preview_options", NO_PREVIEW)
    try:
        return await message.answer(truncate(text, TG_TEXT_LIMIT), **kwargs)
    except Exception:
        logger.exception("Failed to answer owner")
        return None


def safe_handler(func: Callable[..., Awaitable[Any]]) -> Callable[..., Awaitable[Any]]:
    """Wrap a handler in try/except so one failure never stops polling.

    aiogram passes all context data as kwargs; only the ones the handler declares are forwarded.
    """
    params = inspect.signature(func).parameters
    accepts_all = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())
    names = set(params)

    @functools.wraps(func)
    async def wrapper(event: Any, **kwargs: Any) -> Any:
        try:
            data = kwargs if accepts_all else {k: v for k, v in kwargs.items() if k in names}
            return await func(event, **data)
        except Exception:
            logger.exception("Handler %s failed", func.__name__)
            return None

    return wrapper


class RetryAfterMiddleware(BaseRequestMiddleware):
    """Session middleware: on flood-wait (TelegramRetryAfter) sleep and repeat the request."""

    def __init__(self, max_retries: int = 3) -> None:
        self.max_retries = max_retries

    async def __call__(
        self,
        make_request: NextRequestMiddlewareType[TelegramType],
        bot: Bot,
        method: TelegramMethod[TelegramType],
    ) -> Response[TelegramType]:
        attempt = 0
        while True:
            try:
                return await make_request(bot, method)
            except TelegramRetryAfter as exc:
                attempt += 1
                if attempt > self.max_retries:
                    raise
                logger.warning("Flood wait %ss on %s (retry %s/%s)",
                               exc.retry_after, type(method).__name__, attempt, self.max_retries)
                await asyncio.sleep(exc.retry_after + 0.5)
