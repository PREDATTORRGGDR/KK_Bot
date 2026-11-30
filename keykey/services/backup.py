"""Per-chat backup: off by default, enabled from the contact card.

For enabled chats text, photos (shrunk to 1280 px) and stickers are kept forever, separately from the
30-day archive. The result is one zip with chat.html and the pictures.
"""
from __future__ import annotations

import asyncio
import json
import logging
import shutil
from pathlib import Path
from typing import Any, Coroutine

from aiogram import Bot
from aiogram.types import FSInputFile, Message
from PIL import Image, ImageOps

from keykey import texts as T
from keykey.config import Config
from keykey.db import Database
from keykey.prefs import Prefs
from keykey.services import chat_html
from keykey.services.media import download_file, extract_media, message_text, message_type
from keykey.utils import full_name, now_ts

logger = logging.getLogger("keykey.backup")

SAVED_MEDIA = {"photo", "sticker"}  # videos, voice and files are not kept
PHOTO_MAX = 1280
JPEG_QUALITY = 80
STICKER_EXT = {".webp", ".webm"}  # what a browser can show (.tgs cannot: its thumbnail is used)


def compress_photo(src: Path, dest: Path) -> None:
    """Shrink to at most PHOTO_MAX px. Keeps the original bytes if it cannot do better."""
    try:
        with Image.open(src) as original:
            small = max(original.size) <= PHOTO_MAX
            img = ImageOps.exif_transpose(original)
            img.thumbnail((PHOTO_MAX, PHOTO_MAX), Image.Resampling.LANCZOS)
            img.convert("RGB").save(dest, "JPEG", quality=JPEG_QUALITY, optimize=True, progressive=True)
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        logger.warning("Cannot compress %s: %s", src.name, exc)
        shutil.copyfile(src, dest)
        return
    if small and dest.stat().st_size >= src.stat().st_size:
        shutil.copyfile(src, dest)


class BackupService:
    def __init__(self, db: Database, bot: Bot, config: Config, prefs: Prefs) -> None:
        self.db = db
        self.bot = bot
        self.config = config
        self.prefs = prefs
        self._tasks: set[asyncio.Task[Any]] = set()
        self._media_lock = asyncio.Semaphore(1)  # one picture at a time: the container has little memory
        self._export_lock = asyncio.Lock()

    def folder(self, chat_id: int) -> Path:
        return self.config.backup_dir / str(chat_id)

    # ---------- state ----------

    async def enabled(self, chat_id: int) -> bool:
        return await self.db.fetchone("SELECT 1 FROM backup_chats WHERE chat_id = ?", (chat_id,)) is not None

    async def count(self, chat_id: int) -> int:
        return int(await self.db.fetchval("SELECT COUNT(*) FROM backup_messages WHERE chat_id = ?", (chat_id,), 0))

    async def chats(self) -> list:
        """Chats that have the backup on or already have saved messages."""
        return await self.db.fetchall(
            "SELECT x.chat_id, c.first_name, c.last_name, c.username, "
            "EXISTS(SELECT 1 FROM backup_chats b WHERE b.chat_id = x.chat_id) AS enabled, "
            "(SELECT COUNT(*) FROM backup_messages m WHERE m.chat_id = x.chat_id) AS n "
            "FROM (SELECT chat_id FROM backup_chats UNION SELECT chat_id FROM backup_messages) x "
            "LEFT JOIN contacts c ON c.user_id = x.chat_id ORDER BY c.last_seen DESC")

    async def enable(self, chat_id: int) -> int:
        """Turn the backup on and copy what the archive already holds. Returns the saved count."""
        await self.db.execute("INSERT OR IGNORE INTO backup_chats (chat_id, enabled_at) VALUES (?, ?)",
                              (chat_id, now_ts()))
        rows = await self.db.fetchall(
            "SELECT * FROM messages m WHERE chat_id = ? AND NOT EXISTS(SELECT 1 FROM bot_deleted b "
            "WHERE b.chat_id = m.chat_id AND b.message_id = m.message_id AND b.reason = 'command') "
            "ORDER BY date, message_id", (chat_id,))
        for r in rows:
            edits = await self.db.fetchall(
                "SELECT old_text, edited_at FROM message_edits WHERE chat_id = ? AND message_id = ? ORDER BY id",
                (chat_id, r["message_id"]))
            added = await self._insert(
                chat_id, r["message_id"], r["is_outgoing"], r["msg_type"], r["text"], r["file_unique_id"], r["date"],
                [[e["old_text"], e["edited_at"]] for e in edits], r["edited_at"], r["deleted_at"])
            if added and r["msg_type"] in SAVED_MEDIA and r["file_id"]:
                await self._store(chat_id, r["message_id"], r["msg_type"], r["file_id"], r["file_unique_id"],
                                  r["media_path"], None)
        return await self.count(chat_id)

    async def disable(self, chat_id: int) -> None:
        """Stop collecting. What is saved stays downloadable."""
        await self.db.execute("DELETE FROM backup_chats WHERE chat_id = ?", (chat_id,))

    # ---------- collecting ----------

    async def _insert(self, chat_id: int, message_id: int, is_outgoing: int, kind: str, text: str | None,
                      file_uid: str | None, date: int, history: list, edited_at: int | None,
                      deleted_at: int | None) -> bool:
        async with self.db.conn.execute(
            "INSERT OR IGNORE INTO backup_messages (chat_id, message_id, is_outgoing, msg_type, text, file_uid, "
            "date, history, edited_at, deleted_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (chat_id, message_id, int(is_outgoing), kind, text, file_uid, date,
             json.dumps(history, ensure_ascii=False) if history else None, edited_at, deleted_at),
        ) as cur:
            added = cur.rowcount > 0
        await self.db.conn.commit()
        return added

    async def record(self, message: Message, is_outgoing: bool, source: str | None = None,
                     edited_at: int | None = None) -> None:
        """A live message. Pictures are processed in the background so .мут stays fast."""
        chat_id, mid = message.chat.id, message.message_id
        if not await self.enabled(chat_id):
            return
        if await self.db.fetchone("SELECT 1 FROM bot_deleted WHERE chat_id = ? AND message_id = ? "
                                  "AND reason = 'command'", (chat_id, mid)):
            return  # the owner's .command is not part of the conversation
        media = extract_media(message)
        kind = message_type(message, media)
        added = await self._insert(chat_id, mid, is_outgoing, kind, message_text(message),
                                   media.file_unique_id if media else None, int(message.date.timestamp()), [],
                                   edited_at, None)
        if added and media and kind in SAVED_MEDIA:
            self._spawn(self._store(chat_id, mid, kind, media.file_id, media.file_unique_id, source,
                                    self._thumbnail(message)))

    async def edit(self, message: Message, is_outgoing: bool, ts: int) -> None:
        chat_id, mid = message.chat.id, message.message_id
        if not await self.enabled(chat_id):
            return
        row = await self.db.fetchone("SELECT * FROM backup_messages WHERE chat_id = ? AND message_id = ?",
                                     (chat_id, mid))
        if row is None:
            await self.record(message, is_outgoing, edited_at=ts)
            return
        media = extract_media(message)
        text = message_text(message)
        new_media = bool(media and media.file_unique_id != row["file_uid"])
        if text == row["text"] and not new_media:
            return
        history = json.loads(row["history"] or "[]")
        if text != row["text"]:
            history.append([row["text"], ts])
        await self.db.execute(
            "UPDATE backup_messages SET text = ?, history = ?, edited_at = ? WHERE chat_id = ? AND message_id = ?",
            (text, json.dumps(history, ensure_ascii=False) if history else None, ts, chat_id, mid))
        if new_media and media:
            if row["file"]:
                (self.folder(chat_id) / row["file"]).unlink(missing_ok=True)
            await self.db.execute(
                "UPDATE backup_messages SET msg_type = ?, file = NULL, file_uid = ? "
                "WHERE chat_id = ? AND message_id = ?", (media.kind, media.file_unique_id, chat_id, mid))
            if media.kind in SAVED_MEDIA:
                self._spawn(self._store(chat_id, mid, media.kind, media.file_id, media.file_unique_id, None,
                                        self._thumbnail(message)))

    async def attach(self, message: Message, source: str | None) -> None:
        """A picture that became available later (a rescued one-time photo)."""
        chat_id, mid = message.chat.id, message.message_id
        media = extract_media(message)
        if media is None or media.kind not in SAVED_MEDIA or not await self.enabled(chat_id):
            return
        updated = await self.db.execute(
            "UPDATE backup_messages SET msg_type = ?, file_uid = ? WHERE chat_id = ? AND message_id = ? "
            "AND file IS NULL", (media.kind, media.file_unique_id, chat_id, mid))
        if updated:
            await self._store(chat_id, mid, media.kind, media.file_id, media.file_unique_id, source,
                              self._thumbnail(message))

    async def mark_deleted(self, chat_id: int, message_ids: list[int], ts: int) -> None:
        for mid in message_ids:
            await self.db.execute(
                "UPDATE backup_messages SET deleted_at = COALESCE(deleted_at, ?) WHERE chat_id = ? AND message_id = ?",
                (ts, chat_id, mid))

    @staticmethod
    def _thumbnail(message: Message) -> str | None:
        """Still picture of an animated (.tgs) sticker."""
        s = message.sticker
        return s.thumbnail.file_id if s and s.is_animated and s.thumbnail else None

    def _spawn(self, coro: Coroutine[Any, Any, None]) -> None:
        task = asyncio.create_task(coro, name="keykey:backup-media")
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def drain(self) -> None:
        """Wait for pictures that are still being processed."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    async def _store(self, chat_id: int, message_id: int, kind: str, file_id: str, file_uid: str,
                     source: str | None, thumbnail: str | None) -> None:
        """Put the picture into the chat's backup folder. Never raises."""
        temp: Path | None = None
        try:
            async with self._media_lock:
                folder = self.folder(chat_id)
                folder.mkdir(parents=True, exist_ok=True)
                stem = f"{message_id}_{file_uid}"
                src = Path(source) if source and Path(source).is_file() else None
                if src is None or (thumbnail and src.suffix not in STICKER_EXT):
                    src = temp = await download_file(self.bot, thumbnail or file_id, folder / "tmp", stem, kind, 2)
                if src is None:
                    return
                if kind == "photo":
                    dest = folder / f"{stem}.jpg"
                    await asyncio.to_thread(compress_photo, src, dest)
                else:
                    suffix = src.suffix.lower()
                    if thumbnail and suffix not in STICKER_EXT:
                        suffix = ".webp" if suffix != ".jpg" else ".jpg"
                    if suffix not in STICKER_EXT | {".jpg"}:
                        return  # animated sticker without a still picture: the emoji stays
                    dest = folder / f"{stem}{suffix}"
                    await asyncio.to_thread(shutil.copyfile, src, dest)
                await self.db.execute(
                    "UPDATE backup_messages SET file = ? WHERE chat_id = ? AND message_id = ? AND file_uid = ?",
                    (dest.name, chat_id, message_id, file_uid))
        except Exception:
            logger.exception("Cannot back up media %s/%s", chat_id, message_id)
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)

    # ---------- download ----------

    async def send(self, chat_id: int) -> tuple[int, int] | None:
        """Send the chat's backup to the owner. Returns (messages, zip files) or None if empty."""
        async with self._export_lock:
            await self.drain()
            rows = [dict(r) for r in await self.db.fetchall(
                "SELECT m.*, COALESCE(m.deleted_at, d.created_at) AS gone FROM backup_messages m "
                "LEFT JOIN bot_deleted d ON d.chat_id = m.chat_id AND d.message_id = m.message_id "
                "AND d.reason != 'command' WHERE m.chat_id = ? ORDER BY m.date, m.message_id", (chat_id,))]
            if not rows:
                return None
            contact = await self.db.fetchone("SELECT * FROM contacts WHERE user_id = ?", (chat_id,))
            name = full_name(contact["first_name"], contact["last_name"]) if contact else str(chat_id)
            safe = "".join(ch for ch in name if ch.isalnum() or ch in "-_")[:40] or str(chat_id)
            tmp = self.config.backup_dir / f"tmp_{chat_id}"
            try:
                zips = await asyncio.to_thread(chat_html.build_zips, rows, self.folder(chat_id), tmp,
                                               f"backup_{safe}", name, self.prefs.zone)
                for i, path in enumerate(zips, 1):
                    await self.bot.send_document(
                        self.config.owner_id, FSInputFile(path),
                        caption=T.backup_caption(T.plain_name(name), len(rows), i, len(zips)), request_timeout=900)
                return len(rows), len(zips)
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
