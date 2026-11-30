"""Module 1: archive. Caches every business message, catches deletions and edits, rescues one-time
media, deletes messages on the bot's behalf (mute purge, commands, vanish) and cleans old cache."""
from __future__ import annotations

import logging
from pathlib import Path

from aiogram import Bot
from aiogram.types import BusinessMessagesDeleted, Chat, Message

from keykey import texts as T
from keykey.config import Config
from keykey.db import Database
from keykey.prefs import Prefs
from keykey.services.backup import BackupService
from keykey.services.connections import ConnectionInfo
from keykey.services.media import (TG_DOWNLOAD_LIMIT, MediaInfo, download_file, extract_media, message_text,
                                   message_type, send_media)
from keykey.services.notices import Notifier
from keykey.tags import get_contact_tags, has_flag, tags_with
from keykey.utils import fmt_ts, notify_owner, now_ts

logger = logging.getLogger("keykey.archive")

BATCH_LIMIT = 2800  # characters of text per combined «deleted» notification


class ArchiveService:
    """Stores messages and reports deleted/edited ones to the owner."""

    def __init__(self, db: Database, bot: Bot, config: Config, prefs: Prefs, backup: BackupService,
                 notices: Notifier) -> None:
        self.db = db
        self.bot = bot
        self.config = config
        self.prefs = prefs
        self.backup = backup
        self.notices = notices
        self._owner_replies: set[tuple[int, int]] = set()  # sent by the bot, yet the owner's own answers

    # ---------- storing ----------

    async def save_owner_reply(self, sent: Message, connection_id: str) -> None:
        """A «заготовка»: the bot sends it, but statistics and «неотвеченные» count it as the owner's answer."""
        key = (sent.chat.id, sent.message_id)
        self._owner_replies.add(key)  # before any await: the same message also arrives as an update
        await self.save(sent, connection_id, outgoing=True)
        await self.db.execute("UPDATE messages SET via_bot = 0 WHERE chat_id = ? AND message_id = ?", key)

    async def upsert_contact(self, chat: Chat, ts: int, is_bot: bool = False) -> None:
        # A chat with a first_name carries the whole profile: a missing last name / username was removed.
        await self.db.execute(
            "INSERT INTO contacts (user_id, first_name, last_name, username, is_bot, first_seen, last_seen) "
            "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET "
            "first_name=COALESCE(excluded.first_name, contacts.first_name), "
            "last_name=CASE WHEN excluded.first_name IS NULL THEN contacts.last_name ELSE excluded.last_name END, "
            "username=CASE WHEN excluded.first_name IS NULL THEN contacts.username ELSE excluded.username END, "
            "is_bot=MAX(contacts.is_bot, excluded.is_bot), "
            "first_seen=MIN(COALESCE(contacts.first_seen, excluded.first_seen), excluded.first_seen), "
            "last_seen=MAX(COALESCE(contacts.last_seen, 0), excluded.last_seen)",
            (chat.id, chat.first_name, chat.last_name, chat.username, int(is_bot), ts, ts),
        )
        if chat.first_name is None:
            return
        last = await self.db.fetchone(
            "SELECT first_name, last_name, username FROM contact_history WHERE user_id = ? ORDER BY id DESC LIMIT 1",
            (chat.id,))
        if last is None or tuple(last) != (chat.first_name, chat.last_name, chat.username):
            await self.db.execute(
                "INSERT INTO contact_history (user_id, first_name, last_name, username, seen_at) VALUES (?, ?, ?, ?, ?)",
                (chat.id, chat.first_name, chat.last_name, chat.username, ts))

    async def _update_profile(self, message: Message) -> None:
        """Premium, app language and the phone (only from the person's own shared contact)."""
        sender = message.from_user
        if sender is None or sender.id != message.chat.id or message.sender_business_bot:
            return
        contact = message.contact
        phone = contact.phone_number if contact and contact.user_id == sender.id else None
        await self.db.execute(
            "UPDATE contacts SET is_premium = ?, language_code = COALESCE(?, language_code), "
            "phone = COALESCE(?, phone) WHERE user_id = ?",
            (int(bool(sender.is_premium)), sender.language_code, phone, sender.id))

    async def save(self, message: Message, connection_id: str, *, outgoing: bool | None = None,
                   via_bot: bool = False) -> None:
        """Cache a business message right away (incl. owner's own) and download its media."""
        ts = int(message.date.timestamp())
        sender = message.from_user
        is_out = outgoing if outgoing is not None else bool(sender and sender.id == self.config.owner_id)
        is_bot = bool(sender and sender.id == message.chat.id and sender.is_bot)
        via = ((via_bot or bool(message.sender_business_bot))
               and (message.chat.id, message.message_id) not in self._owner_replies)
        await self.upsert_contact(message.chat, ts, is_bot)
        await self._update_profile(message)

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
        try:
            await self.backup.record(message, is_out, path)
        except Exception:
            logger.exception("Backup of %s/%s failed", message.chat.id, message.message_id)

    async def download(self, chat_id: int, message_id: int, media: MediaInfo, attempts: int = 1) -> str | None:
        """Download media to ./media/<chat_id>/. Never raises."""
        if media.file_size and media.file_size > TG_DOWNLOAD_LIMIT:
            logger.info("Media %s/%s is %s bytes: over 20 MB, keeping file_id only", chat_id, message_id, media.file_size)
            return None
        dest = await download_file(self.bot, media.file_id, self.config.media_dir / str(chat_id),
                                   f"{message_id}_{media.file_unique_id}", media.kind, attempts)
        return dest.as_posix() if dest else None

    # ---------- one-time media ----------

    async def rescue(self, original: Message, connection_id: str, *, manual: bool) -> bool | None:
        """Send the owner the file of a replied-to message (Telegram puts it inside the reply while it
        is still unopened). True = sent, False = Telegram gave no file, None = already rescued."""
        chat_id, mid = original.chat.id, original.message_id
        query = "SELECT * FROM messages WHERE chat_id = ? AND message_id = ?"
        media = extract_media(original)
        row = await self.db.fetchone(query, (chat_id, mid))
        if row is None:
            if media is None:
                return False
            await self.save(original, connection_id)
            row = await self.db.fetchone(query, (chat_id, mid))
        if not manual and row["rescued_at"]:
            return None
        kind = media.kind if media else row["msg_type"]
        file_id = media.file_id if media else row["file_id"]
        if not file_id:
            return False
        stale = bool(media and media.file_unique_id != row["file_unique_id"])  # archived without the file
        path = None if stale else row["media_path"]
        if not (path and Path(path).is_file()):
            info = media or MediaInfo(kind, file_id, row["file_unique_id"], None)
            path = await self.download(chat_id, mid, info, attempts=3)
            await self.db.execute(
                "UPDATE messages SET msg_type = ?, file_id = ?, file_unique_id = ?, media_path = ? WHERE id = ?",
                (kind, file_id, info.file_unique_id, path, row["id"]))
        if stale:
            await self.backup.attach(original, path)
        caption = T.rescued(await self.contact_link(chat_id), original.caption)
        # Upload the bytes first: Telegram refuses to re-send view-once files by file_id.
        sent = await send_media(self.bot, self.config.owner_id, kind, path, file_id, caption=caption,
                                upload_first=True)
        if sent is None:
            return False
        if kind in ("video_note", "sticker"):  # these cannot carry a caption
            await notify_owner(self.bot, self.config, caption, reply_to_message_id=sent.message_id)
        await self.db.execute("UPDATE messages SET rescued_at = ? WHERE chat_id = ? AND message_id = ?",
                              (now_ts(), chat_id, mid))
        return True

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

    async def contact_link(self, user_id: int) -> str:
        """Clickable name of a contact."""
        row = await self.db.fetchone("SELECT * FROM contacts WHERE user_id = ?", (user_id,))
        if row is None:
            return T.link(user_id, None, None, None)
        return T.link(user_id, row["first_name"], row["last_name"], row["username"])

    async def _should_notify(self, chat_id: int, is_outgoing: bool, event: str) -> bool:
        if not self.prefs.notify(event, is_outgoing):
            return False
        return not has_flag(await get_contact_tags(self.db, chat_id), "silent")

    async def _edit_history(self, chat_id: int, message_id: int) -> list[tuple[str, str]]:
        rows = await self.db.fetchall(
            "SELECT old_text, edited_at FROM message_edits WHERE chat_id = ? AND message_id = ? ORDER BY id",
            (chat_id, message_id))
        return [(r["old_text"] or "", fmt_ts(r["edited_at"], self.prefs.zone)) for r in rows]

    # ---------- deletions ----------

    async def handle_deleted(self, event: BusinessMessagesDeleted) -> None:
        chat_id = event.chat.id
        await self.backup.mark_deleted(chat_id, list(event.message_ids), now_ts())
        missing: list[int] = []
        caught: list[dict] = []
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
            if await self._should_notify(chat_id, bool(row["is_outgoing"]), "deleted"):
                caught.append({**dict(row), "deleted_at": ts})

        who = await self.contact_link(chat_id)
        caught.sort(key=lambda r: r["message_id"])
        texts = [r for r in caught if not (r["file_id"] or r["media_path"])]
        if len(texts) > 1:
            await self._notify_deleted_batch(who, chat_id, texts)
        for row in caught:
            if row not in texts or len(texts) == 1:
                await self._notify_deleted(who, row)
        if missing and await self._should_notify(chat_id, False, "deleted"):
            await self.notices.send(chat_id, T.deleted_missing(who, len(missing)))

    async def _notify_deleted(self, who: str, row: dict) -> None:
        tz = self.prefs.zone
        has_media = bool(row["file_id"] or row["media_path"])
        limit = 500 if has_media else 1500
        args = (who, row["msg_type"], row["text"], bool(row["is_outgoing"]))
        details = T.Details(row["chat_id"], fmt_ts(row["date"], tz), fmt_ts(row["deleted_at"], tz),
                            await self._edit_history(row["chat_id"], row["message_id"]))
        await self.notices.send(row["chat_id"], T.deleted(*args, limit=limit),
                                T.deleted(*args, limit=limit, details=details), media=row if has_media else None)

    async def _notify_deleted_batch(self, who: str, chat_id: int, rows: list[dict]) -> None:
        """Several deleted texts arrive as one notification (split only if too long)."""
        tz = self.prefs.zone
        groups: list[list[tuple[str, str, bool]]] = [[]]
        size = 0
        for row in rows:
            text = T.batch_text(row["text"], row["msg_type"])
            if groups[-1] and size + len(text) > BATCH_LIMIT:
                groups.append([])
                size = 0
            groups[-1].append((fmt_ts(row["date"], tz), text, bool(row["is_outgoing"])))
            size += len(text)
        for group in groups:
            await self.notices.send(chat_id, T.deleted_batch(who, group), T.deleted_batch(who, group, True))

    # ---------- edits ----------

    async def handle_edit(self, message: Message, connection_id: str) -> None:
        chat_id, mid = message.chat.id, message.message_id
        new_text = message_text(message)
        ed = message.edit_date
        ts = (int(ed.timestamp()) if hasattr(ed, "timestamp") else int(ed)) if ed else now_ts()
        is_out = bool(message.from_user and message.from_user.id == self.config.owner_id)
        try:
            await self.backup.edit(message, is_out, ts)
        except Exception:
            logger.exception("Backup of edit %s/%s failed", chat_id, mid)
        row = await self.db.fetchone("SELECT * FROM messages WHERE chat_id = ? AND message_id = ?", (chat_id, mid))
        if row["via_bot"] if row is not None else message.sender_business_bot is not None:
            return  # the bot edits its own message («.love»): nothing to report

        if row is None:
            await self.save(message, connection_id)
            if await self._should_notify(chat_id, is_out, "edited"):
                await self.notices.send(chat_id, T.edited_missing(await self.contact_link(chat_id), new_text))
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

        if not await self._should_notify(chat_id, bool(row["is_outgoing"]), "edited"):
            return
        args = (await self.contact_link(chat_id), old_text, new_text, media_changed, bool(row["is_outgoing"]))
        earlier = (await self._edit_history(chat_id, mid))[:-1]  # the last one is shown as «old»
        details = T.Details(chat_id, fmt_ts(row["date"], self.prefs.zone), fmt_ts(ts, self.prefs.zone), earlier)
        await self.notices.send(chat_id, T.edited(*args), T.edited(*args, details=details))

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
        await self.db.conn.execute("DELETE FROM notices WHERE created_at < ?", (cutoff,))
        await self.db.conn.commit()
        # empty media folders
        if self.config.media_dir.is_dir():
            for d in self.config.media_dir.iterdir():
                if d.is_dir() and not any(d.iterdir()):
                    d.rmdir()
        if rows:
            logger.info("Cleanup: removed %s cached messages older than %s days", len(rows), self.prefs.cache_days)
        return len(rows)
