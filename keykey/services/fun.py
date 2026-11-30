"""Module 7: chat tricks — .спам, .печатает, .исчез, .кубик, .монетка."""
from __future__ import annotations

import asyncio
import logging
import secrets
from typing import Any, Awaitable, Callable, Coroutine

from aiogram import Bot
from aiogram.exceptions import TelegramRetryAfter
from aiogram.types import Message

from keykey import texts as T
from keykey.db import Database
from keykey.services.archive import ArchiveService
from keykey.services.connections import ConnectionInfo, ConnectionService
from keykey.utils import notify_owner, now_ts

logger = logging.getLogger("keykey.fun")

SpamDone = Callable[[int, int, bool], Awaitable[None]]

SPAM_DELAY_MAX = 3600
TYPING_MAX = 60
TYPING_REPEAT = 4
VANISH_MIN, VANISH_MAX = 3, 3600
ALBUMS_KEPT = 50


class FunService:
    def __init__(self, db: Database, bot: Bot, archive: ArchiveService, connections: ConnectionService) -> None:
        self.db = db
        self.bot = bot
        self.archive = archive
        self.connections = connections
        self._tasks: set[asyncio.Task[Any]] = set()
        self._spam: dict[int, asyncio.Task[Any]] = {}
        self._albums: dict[str, int] = {}  # media_group_id -> seconds of an album sent with «.исчез N»

    def spawn(self, coro: Coroutine[Any, Any, Any], name: str) -> asyncio.Task[Any]:
        """Background task with a strong reference and error logging."""
        async def runner() -> None:
            try:
                await coro
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Background task %s failed", name)

        task = asyncio.create_task(runner(), name=f"keykey:{name}")
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def _send(self, conn: ConnectionInfo, chat_id: int, text: str) -> Message:
        sent = await self.bot.send_message(chat_id, text, business_connection_id=conn.id, parse_mode=None)
        try:
            await self.archive.save(sent, conn.id, outgoing=True, via_bot=True)
        except Exception:
            logger.exception("Cannot archive bot message")
        return sent

    # ---------- .спам (background, one per chat, stoppable with .стоп) ----------

    def spam_running(self, chat_id: int) -> bool:
        task = self._spam.get(chat_id)
        return task is not None and not task.done()

    def start_spam(self, conn: ConnectionInfo, chat_id: int, count: int, text: str, delay: float,
                   on_done: SpamDone) -> None:
        """Send `count` copies with `delay` s between them in background; on_done(sent, count, stopped)."""
        self._spam[chat_id] = self.spawn(self._spam_run(conn, chat_id, count, text, delay, on_done), "spam")

    def stop_spam(self, chat_id: int) -> bool:
        task = self._spam.get(chat_id)
        if task is None or task.done():
            return False
        task.cancel()
        return True

    async def _spam_run(self, conn: ConnectionInfo, chat_id: int, count: int, text: str, delay: float,
                        on_done: SpamDone) -> None:
        sent, stopped = 0, False
        try:
            for i in range(count):
                for _attempt in range(3):
                    try:
                        await self._send(conn, chat_id, text)
                        sent += 1
                        break
                    except TelegramRetryAfter as exc:  # middleware already retried; wait once more
                        await asyncio.sleep(exc.retry_after + 1)
                else:
                    break
                if i < count - 1 and delay > 0:
                    await asyncio.sleep(delay)
        except asyncio.CancelledError:
            stopped = True
        except Exception:
            logger.exception("spam stopped by error after %s/%s", sent, count)
        finally:
            self._spam.pop(chat_id, None)
        try:
            await on_done(sent, count, stopped)
        except Exception:
            logger.exception("spam on_done failed")

    async def typing(self, conn: ConnectionInfo, chat_id: int, seconds: int) -> None:
        """Show «печатает…» for `seconds` (≤60), refreshing every 4 s, in background."""
        seconds = max(1, min(TYPING_MAX, seconds))

        async def loop() -> None:
            end = asyncio.get_running_loop().time() + seconds
            while True:
                await self.bot.send_chat_action(chat_id, "typing", business_connection_id=conn.id)
                left = end - asyncio.get_running_loop().time()
                if left <= TYPING_REPEAT:
                    if left > 0:
                        await asyncio.sleep(left)
                    return
                await asyncio.sleep(TYPING_REPEAT)

        await self.bot.send_chat_action(chat_id, "typing", business_connection_id=conn.id)  # fail fast
        self.spawn(loop(), "typing")

    async def vanish(self, conn: ConnectionInfo, chat_id: int, seconds: int, text: str) -> None:
        """Send text and delete it after `seconds`. Survives restarts via pending_deletes."""
        sent = await self._send(conn, chat_id, text)
        await self.schedule_delete(conn, chat_id, sent.message_id, seconds)

    async def schedule_delete(self, conn: ConnectionInfo, chat_id: int, message_id: int, seconds: int) -> None:
        """Delete an existing message after `seconds`."""
        delete_at = now_ts() + seconds
        row_id = await self.db.execute(
            "INSERT INTO pending_deletes (connection_id, chat_id, message_id, delete_at) VALUES (?, ?, ?, ?)",
            (conn.id, chat_id, message_id, delete_at),
        )
        self.spawn(self._delete_later(row_id, conn.id, chat_id, message_id, seconds), "vanish")

    def remember_album(self, media_group_id: str, seconds: int) -> None:
        """The other pictures of an album come as separate messages without a caption."""
        self._albums[media_group_id] = seconds
        while len(self._albums) > ALBUMS_KEPT:
            del self._albums[next(iter(self._albums))]

    def album_seconds(self, media_group_id: str) -> int | None:
        return self._albums.get(media_group_id)

    async def _delete_later(self, row_id: int, conn_id: str, chat_id: int, message_id: int, delay: float) -> None:
        await asyncio.sleep(max(0.0, delay))
        conn = await self.connections.get(conn_id)
        if conn is not None and not await self.archive.bot_delete(conn, chat_id, [message_id], "vanish"):
            who = await self.archive.contact_link(chat_id)
            await notify_owner(self.bot, self.archive.config, T.vanish_failed(who))
        await self.db.execute("DELETE FROM pending_deletes WHERE id = ?", (row_id,))

    async def resume_pending(self) -> None:
        """On startup: reschedule vanish deletions that were pending before a restart."""
        rows = await self.db.fetchall("SELECT * FROM pending_deletes")
        now = now_ts()
        for r in rows:
            self.spawn(self._delete_later(r["id"], r["connection_id"], r["chat_id"], r["message_id"],
                                          r["delete_at"] - now), "vanish")
        if rows:
            logger.info("Resumed %s pending vanish deletions", len(rows))

    async def dice(self, conn: ConnectionInfo, chat_id: int) -> None:
        sent = await self.bot.send_dice(chat_id, business_connection_id=conn.id)
        try:
            await self.archive.save(sent, conn.id, outgoing=True, via_bot=True)
        except Exception:
            logger.exception("Cannot archive dice")

    async def coin(self, conn: ConnectionInfo, chat_id: int, sides: tuple[str, str]) -> str:
        side = sides[secrets.randbelow(2)]
        await self._send(conn, chat_id, side)
        return side

    async def stop(self) -> None:
        for t in list(self._tasks):
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
