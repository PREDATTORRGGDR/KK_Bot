"""Media helpers: pull a file out of a message, download it, send it back to the owner.

`extract_media`, `is_one_time` and the re-send fallback chain (file_id -> upload bytes -> document)
are adapted from vestige-bot (MIT, (c) 2026 manch1915); download retries from natursavebot
(MIT, (c) 2026 Mnemora contributors). See THIRD_PARTY_NOTICES.md.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from aiogram import Bot
from aiogram.types import FSInputFile, Message

logger = logging.getLogger("keykey.media")

TG_DOWNLOAD_LIMIT = 20 * 1024 * 1024  # Bot API getFile limit
DEFAULT_EXT = {
    "photo": ".jpg", "video": ".mp4", "animation": ".mp4", "voice": ".ogg",
    "video_note": ".mp4", "sticker": ".webp", "audio": ".mp3", "document": "",
}
MEDIA_KINDS = ("video", "animation", "document", "audio", "voice", "video_note", "sticker")  # animation before document
NO_CAPTION_KINDS = {"video_note", "sticker"}
ONE_TIME_KINDS = {"photo", "video", "voice", "video_note"}
# Spellings Telegram uses (or used) to mark self-destructing content; aiogram keeps unknown fields in model_extra.
ONE_TIME_FLAGS = ("view_once", "is_one_time", "one_time", "self_destruct", "ttl_seconds")


@dataclass(slots=True)
class MediaInfo:
    kind: str
    file_id: str
    file_unique_id: str
    file_size: int | None


def extract_media(message: Message) -> MediaInfo | None:
    if message.photo:
        p = message.photo[-1]
        return MediaInfo("photo", p.file_id, p.file_unique_id, p.file_size)
    for kind in MEDIA_KINDS:
        obj = getattr(message, kind, None)
        if obj is not None:
            return MediaInfo(kind, obj.file_id, obj.file_unique_id, getattr(obj, "file_size", None))
    return None


def message_text(message: Message) -> str | None:
    """Text, caption or a short description of non-text content."""
    if message.text:
        return message.text
    if message.caption:
        return message.caption
    if message.contact:
        return f"[контакт] {message.contact.first_name} {message.contact.phone_number}"
    if message.venue:
        return f"[место] {message.venue.title}, {message.venue.address}"
    if message.location:
        return f"[геолокация] {message.location.latitude}, {message.location.longitude}"
    if message.poll:
        return f"[опрос] {message.poll.question}"
    if message.dice:
        return f"[кубик] {message.dice.emoji} {message.dice.value}"
    if message.sticker and message.sticker.emoji:
        return message.sticker.emoji
    return None


def message_type(message: Message, media: MediaInfo | None) -> str:
    if media:
        return media.kind
    ct = message.content_type
    return str(getattr(ct, "value", ct))


def is_one_time(message: Message) -> bool:
    """Best effort: the Bot API has no documented view-once flag, so check every known spelling."""
    candidates: list[Any] = [message]
    media = extract_media(message)
    if media is not None and media.kind != "photo":
        candidates.append(getattr(message, media.kind, None))
    for candidate in candidates:
        extra = getattr(candidate, "model_extra", None) or {}
        for name in ONE_TIME_FLAGS:
            value = extra.get(name)
            if isinstance(value, int) and value > 0:  # bool is an int: True counts too
                return True
    return False


async def download_file(bot: Bot, file_id: str, folder: Path, stem: str, kind: str, attempts: int = 1) -> Path | None:
    """Download `file_id` into folder/stem.<ext>. Never raises: returns None if Telegram refuses."""
    for attempt in range(1, attempts + 1):
        try:
            file = await bot.get_file(file_id)
            if not file.file_path:
                return None
            ext = Path(file.file_path).suffix or DEFAULT_EXT.get(kind, "")
            dest = folder / f"{stem}{ext}"
            dest.parent.mkdir(parents=True, exist_ok=True)
            await bot.download_file(file.file_path, destination=dest, timeout=120)
            return dest
        except Exception as exc:
            logger.info("Cannot download %s (attempt %s/%s): %s", kind, attempt, attempts, exc)
            if attempt < attempts:
                await asyncio.sleep(0.5)
    return None


async def send_media(bot: Bot, chat_id: int, kind: str, path: str | None, file_id: str | None, *,
                     caption: str | None = None, upload_first: bool = False, **kwargs: Any) -> Message | None:
    """Re-send saved media. Tries the local file and the file_id (in the order asked), then falls back
    to a plain document (e.g. the owner does not accept voice messages)."""
    local = FSInputFile(path) if path and Path(path).is_file() else None
    sources = [s for s in ((local, file_id) if upload_first else (file_id, local)) if s]
    sender = getattr(bot, f"send_{kind}", None) if kind in DEFAULT_EXT else None
    sender = sender or bot.send_document
    extra = dict(kwargs)
    if kind not in NO_CAPTION_KINDS:
        extra["caption"] = caption
    for source in sources:
        try:
            return await sender(chat_id, source, **extra)
        except Exception as exc:
            logger.warning("Re-send of %s via %s failed: %s", kind, type(source).__name__, exc)
    if local is not None and kind != "document":
        try:
            return await bot.send_document(chat_id, local, caption=caption, **kwargs)
        except Exception as exc:
            logger.warning("Sending %s as a document failed: %s", kind, exc)
    return None
