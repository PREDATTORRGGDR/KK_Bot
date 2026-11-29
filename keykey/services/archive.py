"""Module 1: archive. Caches every business message, catches deletions and edits."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from aiogram import Bot
from aiogram.types import BusinessMessagesDeleted, Chat, FSInputFile, Message

from keykey.config import Config
from keykey.db import Database
from keykey.tags import get_contact_tags, has_flag
from keykey.utils import TG_CAPTION_LIMIT, esc, fmt_ts, notify_owner, now_ts, truncate, user_label

logger = logging.getLogger("keykey.archive")

TG_DOWNLOAD_LIMIT = 20 * 1024 * 1024  # Bot API getFile limit
DEFAULT_EXT = {
    "photo": ".jpg", "video": ".mp4", "animation": ".mp4", "voice": ".ogg",
    "video_note": ".mp4", "sticker": ".webp", "audio": ".mp3", "document": "",
}
MEDIA_KINDS = ("video", "animation", "document", "audio", "voice", "video_note", "sticker")  # animation before document
NOTICE_TEXT_LIMIT = 1500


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


class ArchiveService:
    """Stores messages and reports deleted/edited ones to the owner."""

    def __init__(self, db: Database, bot: Bot, config: Config) -> None:
        self.db = db
        self.bot = bot
        self.config = config

    # ---------- storing ----------

    async def upsert_contact(self, chat: Chat, ts: int, is_bot: bool = False) -> None:
        await self.db.execute(
            "INSERT INTO contacts (user_id, first_name, last_name, username, is_bot, first_seen, last_seen) "
            "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET "
            "first_name=excluded.first_name, last_name=excluded.last_name, username=excluded.username, "
            "is_bot=MAX(contacts.is_bot, excluded.is_bot), "
            "first_seen=MIN(COALESCE(contacts.first_seen, excluded.first_seen), excluded.first_seen), "
            "last_seen=MAX(COALESCE(contacts.last_seen, 0), excluded.last_seen)",
            (chat.id, chat.first_name, chat.last_name, chat.username, int(is_bot), ts, ts),
        )

    async def save(self, message: Message, connection_id: str) -> None:
        """Cache a business message right away (incl. owner's own) and download its media."""
        ts = int(message.date.timestamp())
        sender = message.from_user
        is_out = bool(sender and sender.id == self.config.owner_id)
        is_bot = bool(sender and sender.id == message.chat.id and sender.is_bot)
        await self.upsert_contact(message.chat, ts, is_bot)

        media = extract_media(message)
        path = await self.download(message.chat.id, message.message_id, media) if media else None
        await self.db.execute(
            "INSERT INTO messages (connection_id, chat_id, message_id, sender_id, is_outgoing, msg_type, text, "
            "file_id, file_unique_id, media_path, date) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(chat_id, message_id) DO NOTHING",
            (connection_id, message.chat.id, message.message_id, sender.id if sender else None, int(is_out),
             message_type(message, media), message_text(message),
             media.file_id if media else None, media.file_unique_id if media else None, path, ts),
        )

    async def download(self, chat_id: int, message_id: int, media: MediaInfo) -> str | None:
        """Download media to ./media/<chat_id>/. Never raises (view-once media can't be fetched)."""
        if media.file_size and media.file_size > TG_DOWNLOAD_LIMIT:
            logger.info("Media %s/%s is %s bytes: over 20 MB, keeping file_id only", chat_id, message_id, media.file_size)
            return None
        try:
            file = await self.bot.get_file(media.file_id)
            if not file.file_path:
                return None
            ext = Path(file.file_path).suffix or DEFAULT_EXT.get(media.kind, "")
            dest = self.config.media_dir / str(chat_id) / f"{message_id}_{media.file_unique_id}{ext}"
            dest.parent.mkdir(parents=True, exist_ok=True)
            await self.bot.download_file(file.file_path, destination=dest, timeout=120)
            return dest.as_posix()
        except Exception as exc:
            logger.warning("Cannot download media %s/%s (%s): %s", chat_id, message_id, media.kind, exc)
            return None

    # ---------- labels ----------

    async def contact_label(self, user_id: int | None) -> str:
        if user_id is None:
            return "неизвестно"
        row = await self.db.fetchone("SELECT * FROM contacts WHERE user_id = ?", (user_id,))
        if row is None:
            return user_label(user_id)
        return user_label(user_id, row["first_name"], row["last_name"], row["username"])

    async def sender_label(self, row) -> str:
        if row["is_outgoing"]:
            return "вас"
        return await self.contact_label(row["sender_id"])

    async def _should_notify(self, chat_id: int, is_outgoing: bool) -> bool:
        if is_outgoing and not self.config.notify_own:
            return False
        return not has_flag(await get_contact_tags(self.db, chat_id), "silent")

    # ---------- deletions ----------

    async def handle_deleted(self, event: BusinessMessagesDeleted) -> None:
        chat_id = event.chat.id
        tz = self.config.zone
        silent = has_flag(await get_contact_tags(self.db, chat_id), "silent")
        missing: list[int] = []
        for mid in event.message_ids:
            row = await self.db.fetchone(
                "SELECT * FROM messages WHERE chat_id = ? AND message_id = ?", (chat_id, mid)
            )
            if row is None:
                missing.append(mid)
                continue
            ts = now_ts()
            await self.db.execute("UPDATE messages SET deleted_at = ? WHERE id = ?", (ts, row["id"]))
            await self.db.log_event("deleted", chat_id, ts)
            if silent or not await self._should_notify(chat_id, bool(row["is_outgoing"])):
                continue
            await self._notify_deleted(row, tz)
        if missing and not silent:
            chat = await self.contact_label(chat_id)
            ids = ", ".join(str(m) for m in missing)
            await notify_owner(self.bot, self.config, f"🗑 сообщения нет в кэше ({ids}) | чат: {chat}")

    async def _notify_deleted(self, row, tz) -> None:
        text = row["text"]
        body = esc(truncate(text, NOTICE_TEXT_LIMIT)) if text else "<i>[без текста]</i>"
        kind = "" if row["msg_type"] == "text" else f"\n📎 {esc(row['msg_type'])}"
        notice = (
            f"🗑 Удалено | от {await self.sender_label(row)} | чат: {await self.contact_label(row['chat_id'])} "
            f"| {fmt_ts(row['date'], tz)} | {body}{kind}"
        )
        sent = await notify_owner(self.bot, self.config, notice)
        if row["file_id"] or row["media_path"]:
            await self.send_media(row, reply_to=sent.message_id if sent else None)

    async def send_media(self, row, reply_to: int | None = None) -> None:
        """Re-send cached media: local file first, then file_id."""
        sources = []
        if row["media_path"] and Path(row["media_path"]).is_file():
            sources.append(FSInputFile(row["media_path"]))
        if row["file_id"]:
            sources.append(row["file_id"])
        kind = row["msg_type"]
        caption = truncate(f"🔑 keykey: медиа сообщения {row['message_id']}", TG_CAPTION_LIMIT)
        for source in sources:
            try:
                await self._send_by_kind(kind, source, caption, reply_to)
                return
            except Exception as exc:
                logger.warning("Re-send of %s via %s failed: %s", kind, type(source).__name__, exc)
        if sources:
            await notify_owner(self.bot, self.config, f"медиа ({esc(kind)}) не удалось переслать")

    async def _send_by_kind(self, kind: str, source, caption: str, reply_to: int | None) -> None:
        chat = self.config.owner_id
        common = {"reply_to_message_id": reply_to} if reply_to else {}
        if kind == "photo":
            await self.bot.send_photo(chat, source, caption=caption, **common)
        elif kind == "video":
            await self.bot.send_video(chat, source, caption=caption, **common)
        elif kind == "animation":
            await self.bot.send_animation(chat, source, caption=caption, **common)
        elif kind == "audio":
            await self.bot.send_audio(chat, source, caption=caption, **common)
        elif kind == "voice":
            await self.bot.send_voice(chat, source, caption=caption, **common)
        elif kind == "video_note":
            await self.bot.send_video_note(chat, source, **common)
        elif kind == "sticker":
            await self.bot.send_sticker(chat, source, **common)
        else:
            await self.bot.send_document(chat, source, caption=caption, **common)

    # ---------- edits ----------

    async def handle_edit(self, message: Message, connection_id: str) -> None:
        chat_id, mid = message.chat.id, message.message_id
        tz = self.config.zone
        row = await self.db.fetchone("SELECT * FROM messages WHERE chat_id = ? AND message_id = ?", (chat_id, mid))
        new_text = message_text(message)
        ed = message.edit_date
        ts = (int(ed.timestamp()) if hasattr(ed, "timestamp") else int(ed)) if ed else now_ts()
        is_out = bool(message.from_user and message.from_user.id == self.config.owner_id)

        if row is None:
            await self.save(message, connection_id)
            if await self._should_notify(chat_id, is_out):
                await notify_owner(
                    self.bot, self.config,
                    f"✏️ сообщения нет в кэше ({mid}) | чат: {await self.contact_label(chat_id)}\n"
                    f"→ Стало: {esc(truncate(new_text, NOTICE_TEXT_LIMIT)) or '<i>[без текста]</i>'}",
                )
            return

        old_text = row["text"]
        media = extract_media(message)
        media_changed = bool(media and media.file_unique_id != row["file_unique_id"])
        if old_text == new_text and not media_changed:
            return  # nothing visible changed

        await self.db.execute(
            "INSERT INTO message_edits (chat_id, message_id, old_text, new_text, edited_at) VALUES (?, ?, ?, ?, ?)",
            (chat_id, mid, old_text, new_text, ts),
        )
        if media_changed and media:
            path = await self.download(chat_id, mid, media)
            await self.db.execute(
                "UPDATE messages SET text = ?, edited_at = ?, msg_type = ?, file_id = ?, file_unique_id = ?, "
                "media_path = ? WHERE id = ?",
                (new_text, ts, media.kind, media.file_id, media.file_unique_id, path, row["id"]),
            )
        else:
            await self.db.execute("UPDATE messages SET text = ?, edited_at = ? WHERE id = ?", (new_text, ts, row["id"]))
        await self.db.log_event("edited", chat_id, ts)

        if not await self._should_notify(chat_id, bool(row["is_outgoing"])):
            return
        extra = "\n📎 медиа заменено" if media_changed else ""
        await notify_owner(
            self.bot, self.config,
            f"✏️ Изменено | от {await self.sender_label(row)} | чат: {await self.contact_label(chat_id)} "
            f"| {fmt_ts(ts, tz)}\n"
            f"Было: {esc(truncate(old_text, NOTICE_TEXT_LIMIT)) or '<i>[без текста]</i>'}\n"
            f"→ Стало: {esc(truncate(new_text, NOTICE_TEXT_LIMIT)) or '<i>[без текста]</i>'}{extra}",
        )
