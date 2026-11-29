"""Module 1: archive. Caches every business message, catches deletions and edits,
deletes messages on the bot's behalf (mute purge, commands, vanish) and cleans old cache."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from aiogram import Bot
from aiogram.types import BusinessMessagesDeleted, Chat, FSInputFile, Message

from keykey import texts as T
from keykey.config import Config
from keykey.db import Database
from keykey.prefs import Prefs
from keykey.services.connections import ConnectionInfo
from keykey.tags import get_contact_tags, has_flag, tags_with
from keykey.utils import TG_CAPTION_LIMIT, fmt_ts, notify_owner, now_ts

logger = logging.getLogger("keykey.archive")

TG_DOWNLOAD_LIMIT = 20 * 1024 * 1024  # Bot API getFile limit
DEFAULT_EXT = {
    "photo": ".jpg", "video": ".mp4", "animation": ".mp4", "voice": ".ogg",
    "video_note": ".mp4", "sticker": ".webp", "audio": ".mp3", "document": "",
}
MEDIA_KINDS = ("video", "animation", "document", "audio", "voice", "video_note", "sticker")  # animation before document
NO_CAPTION_KINDS = {"video_note", "sticker"}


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

    def __init__(self, db: Database, bot: Bot, config: Config, prefs: Prefs) -> None:
        self.db = db
        self.bot = bot
        self.config = config
        self.prefs = prefs

    # ---------- storing ----------

    async def upsert_contact(self, chat: Chat, ts: int, is_bot: bool = False) -> None:
        await self.db.execute(
            "INSERT INTO contacts (user_id, first_name, last_name, username, is_bot, first_seen, last_seen) "
            "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET "
            "first_name=COALESCE(excluded.first_name, contacts.first_name), "
            "last_name=COALESCE(excluded.last_name, contacts.last_name), "
            "username=COALESCE(excluded.username, contacts.username), "
            "is_bot=MAX(contacts.is_bot, excluded.is_bot), "
            "first_seen=MIN(COALESCE(contacts.first_seen, excluded.first_seen), excluded.first_seen), "
            "last_seen=MAX(COALESCE(contacts.last_seen, 0), excluded.last_seen)",
            (chat.id, chat.first_name, chat.last_name, chat.username, int(is_bot), ts, ts),
        )

    async def save(self, message: Message, connection_id: str, *, outgoing: bool | None = None,
                   via_bot: bool = False) -> None:
        """Cache a business message right away (incl. owner's own) and download its media."""
        ts = int(message.date.timestamp())
        sender = message.from_user
        is_out = outgoing if outgoing is not None else bool(sender and sender.id == self.config.owner_id)
        is_bot = bool(sender and sender.id == message.chat.id and sender.is_bot)
        via = via_bot or bool(message.sender_business_bot)
        await self.upsert_contact(message.chat, ts, is_bot)

        media = extract_media(message)
        path = await self.download(message.chat.id, message.message_id, media) if media else None
        await self.db.execute(
            "INSERT INTO messages (connection_id, chat_id, message_id, sender_id, is_outgoing, msg_type, text, "
            "file_id, file_unique_id, media_path, date, via_bot, deleted_by_bot, deleted_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, "
            "EXISTS(SELECT 1 FROM bot_deleted b WHERE b.chat_id = ?2 AND b.message_id = ?3), "
            "(SELECT b.created_at FROM bot_deleted b WHERE b.chat_id = ?2 AND b.message_id = ?3)) "
            "ON CONFLICT(chat_id, message_id) DO UPDATE SET via_bot = MAX(messages.via_bot, excluded.via_bot)",
            (connection_id, message.chat.id, message.message_id,
             sender.id if sender else (self.config.owner_id if is_out else None), int(is_out),
             message_type(message, media), message_text(message),
             media.file_id if media else None, media.file_unique_id if media else None, path, ts, int(via)),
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

    # ---------- bot-side deletion ----------

    async def mark_bot_deleted(self, chat_id: int, message_ids: list[int], reason: str) -> int:
        """Record a bot deletion BEFORE the API call, so the resulting deleted_business_messages
        update is ignored. Returns the mark timestamp (needed to roll back)."""
        ts = now_ts()
        for mid in message_ids:
            await self.db.conn.execute(
                "INSERT OR IGNORE INTO bot_deleted (chat_id, message_id, reason, created_at) VALUES (?, ?, ?, ?)",
                (chat_id, mid, reason, ts),
            )
            await self.db.conn.execute(
                "UPDATE messages SET deleted_by_bot = 1, deleted_at = COALESCE(deleted_at, ?) "
                "WHERE chat_id = ? AND message_id = ?",
                (ts, chat_id, mid),
            )
        await self.db.conn.commit()
        return ts

    async def delete_marked(self, conn: ConnectionInfo, chat_id: int, message_ids: list[int], ts: int) -> bool:
        """API call for messages already marked; rolls the mark back on failure."""
        try:
            await self.bot.delete_business_messages(business_connection_id=conn.id, message_ids=message_ids)
            return True
        except Exception as exc:
            logger.warning("delete_business_messages %s/%s failed: %s", chat_id, message_ids, exc)
            for mid in message_ids:
                await self.db.conn.execute(
                    "DELETE FROM bot_deleted WHERE chat_id = ? AND message_id = ? AND created_at = ?", (chat_id, mid, ts))
                await self.db.conn.execute(
                    "UPDATE messages SET deleted_by_bot = 0, deleted_at = NULL "
                    "WHERE chat_id = ? AND message_id = ? AND deleted_at = ?",
                    (chat_id, mid, ts),
                )
            await self.db.conn.commit()
            return False

    async def bot_delete(self, conn: ConnectionInfo, chat_id: int, message_ids: list[int], reason: str) -> bool:
        """Delete messages in a business chat (mark first, then API call)."""
        ts = await self.mark_bot_deleted(chat_id, message_ids, reason)
        return await self.delete_marked(conn, chat_id, message_ids, ts)

    async def purge(self, message: Message, conn: ConnectionInfo) -> bool:
        """Mute: the message is already archived (with media); now delete it from the chat."""
        if not conn.can_delete_all:
            return False
        return await self.bot_delete(conn, message.chat.id, [message.message_id], "mute")

    async def purged_count(self, chat_id: int | None = None, since: int = 0) -> int:
        if chat_id is None:
            return int(await self.db.fetchval(
                "SELECT COUNT(*) FROM bot_deleted WHERE reason = 'mute' AND created_at >= ?", (since,), 0))
        return int(await self.db.fetchval(
            "SELECT COUNT(*) FROM bot_deleted WHERE reason = 'mute' AND chat_id = ? AND created_at >= ?",
            (chat_id, since), 0))

    # ---------- labels ----------

    async def contact_label(self, user_id: int | None) -> str:
        if user_id is None:
            return "неизвестно"
        row = await self.db.fetchone("SELECT * FROM contacts WHERE user_id = ?", (user_id,))
        if row is None:
            return T.person(None, None, None, user_id)
        return T.person(row["first_name"], row["last_name"], row["username"])

    async def sender_label(self, row) -> str:
        if row["is_outgoing"]:
            return "<b>Ты</b>"
        return await self.contact_label(row["sender_id"])

    async def _should_notify(self, chat_id: int, is_outgoing: bool) -> bool:
        if is_outgoing and not self.config.notify_own:
            return False
        return not has_flag(await get_contact_tags(self.db, chat_id), "silent")

    # ---------- deletions ----------

    async def handle_deleted(self, event: BusinessMessagesDeleted) -> None:
        chat_id = event.chat.id
        silent = has_flag(await get_contact_tags(self.db, chat_id), "silent")
        missing: list[int] = []
        for mid in event.message_ids:
            if await self.db.fetchone("SELECT 1 FROM bot_deleted WHERE chat_id = ? AND message_id = ?", (chat_id, mid)):
                continue  # deleted by keykey itself (mute / command / vanish)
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
            await self._notify_deleted(row)
        if missing and not silent:
            await notify_owner(self.bot, self.config, T.deleted_missing(await self.contact_label(chat_id), missing))

    async def _notify_deleted(self, row) -> None:
        who = await self.sender_label(row)
        when = fmt_ts(row["date"], self.prefs.zone)
        kind = row["msg_type"]
        has_media = bool(row["file_id"] or row["media_path"])
        if has_media and kind not in NO_CAPTION_KINDS:
            caption = T.deleted(who, when, row["text"], kind, limit=600)
            if len(caption) <= TG_CAPTION_LIMIT and await self.send_media(row, caption=caption):
                return
        sent = await notify_owner(self.bot, self.config, T.deleted(who, when, row["text"], kind))
        if has_media and not await self.send_media(row, reply_to=sent.message_id if sent else None):
            await notify_owner(self.bot, self.config, T.media_resend_failed(kind))

    async def send_media(self, row, caption: str | None = None, reply_to: int | None = None) -> bool:
        """Re-send cached media to the owner: local file first, then file_id."""
        sources: list = []
        if row["media_path"] and Path(row["media_path"]).is_file():
            sources.append(FSInputFile(row["media_path"]))
        if row["file_id"]:
            sources.append(row["file_id"])
        for source in sources:
            try:
                await self._send_by_kind(row["msg_type"], source, caption, reply_to)
                return True
            except Exception as exc:
                logger.warning("Re-send of %s via %s failed: %s", row["msg_type"], type(source).__name__, exc)
        return False

    async def _send_by_kind(self, kind: str, source, caption: str | None, reply_to: int | None) -> None:
        chat = self.config.owner_id
        common = {"reply_to_message_id": reply_to} if reply_to else {}
        senders = {
            "photo": self.bot.send_photo, "video": self.bot.send_video, "animation": self.bot.send_animation,
            "audio": self.bot.send_audio, "voice": self.bot.send_voice,
        }
        if kind == "video_note":
            await self.bot.send_video_note(chat, source, **common)
        elif kind == "sticker":
            await self.bot.send_sticker(chat, source, **common)
        else:
            await senders.get(kind, self.bot.send_document)(chat, source, caption=caption, **common)

    # ---------- edits ----------

    async def handle_edit(self, message: Message, connection_id: str) -> None:
        chat_id, mid = message.chat.id, message.message_id
        row = await self.db.fetchone("SELECT * FROM messages WHERE chat_id = ? AND message_id = ?", (chat_id, mid))
        new_text = message_text(message)
        ed = message.edit_date
        ts = (int(ed.timestamp()) if hasattr(ed, "timestamp") else int(ed)) if ed else now_ts()
        is_out = bool(message.from_user and message.from_user.id == self.config.owner_id)

        if row is None:
            await self.save(message, connection_id)
            if self.prefs.notify_edits and await self._should_notify(chat_id, is_out):
                await notify_owner(self.bot, self.config,
                                   T.edited_missing(await self.contact_label(chat_id), mid, new_text))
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

        if not self.prefs.notify_edits or not await self._should_notify(chat_id, bool(row["is_outgoing"])):
            return
        await notify_owner(
            self.bot, self.config,
            T.edited(await self.sender_label(row), fmt_ts(ts, self.prefs.zone), old_text, new_text, media_changed),
        )

    # ---------- cleanup ----------

    async def cleanup(self) -> int:
        """Delete cache and media older than cache_days, except chats tagged vip / keep."""
        cutoff = now_ts() - self.prefs.cache_days * 86400
        keep_tags = tags_with("keep_cache")
        marks = ",".join("?" * len(keep_tags)) or "''"
        keep_sql = (f"SELECT ct.user_id FROM contact_tags ct JOIN tags t ON t.id = ct.tag_id "
                    f"WHERE t.name IN ({marks})")
        rows = await self.db.fetchall(
            f"SELECT id, chat_id, message_id, media_path FROM messages WHERE date < ? AND chat_id NOT IN ({keep_sql})",
            (cutoff, *keep_tags),
        )
        for r in rows:
            if r["media_path"]:
                try:
                    Path(r["media_path"]).unlink(missing_ok=True)
                except OSError as exc:
                    logger.warning("Cannot remove %s: %s", r["media_path"], exc)
            await self.db.conn.execute("DELETE FROM message_edits WHERE chat_id = ? AND message_id = ?",
                                       (r["chat_id"], r["message_id"]))
            await self.db.conn.execute("DELETE FROM messages WHERE id = ?", (r["id"],))
        await self.db.conn.commit()
        # empty media folders
        if self.config.media_dir.is_dir():
            for d in self.config.media_dir.iterdir():
                if d.is_dir() and not any(d.iterdir()):
                    d.rmdir()
        if rows:
            logger.info("Cleanup: removed %s cached messages older than %s days", len(rows), self.prefs.cache_days)
        return len(rows)
