"""Module 7: chat tricks — .спам, .печатает, .исчез, .кубик, .монетка."""
from __future__ import annotations

import asyncio
import logging
import secrets
from typing import Any, Coroutine

from aiogram import Bot
from aiogram.exceptions import TelegramRetryAfter
from aiogram.types import Message

from keykey.db import Database
from keykey.services.archive import ArchiveService
from keykey.services.connections import ConnectionInfo, ConnectionService
from keykey.utils import now_ts

logger = logging.getLogger("keykey.fun")

SPAM_PAUSE = 0.5
TYPING_MAX = 60
TYPING_REPEAT = 4
VANISH_MIN, VANISH_MAX = 3, 3600


class FunService:
    def __init__(self, db: Database, bot: Bot, archive: ArchiveService, connections: ConnectionService) -> None:
        self.db = db
        self.bot = bot
        self.archive = archive
        self.connections = connections
        self._tasks: set[asyncio.Task[Any]] = set()

    def spawn(self, coro: Coroutine[Any, Any, Any], name: str) -> None:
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

    async def _send(self, conn: ConnectionInfo, chat_id: int, text: str) -> Message:
        sent = await self.bot.send_message(chat_id, text, business_connection_id=conn.id, parse_mode=None)
        try:
            await self.archive.save(sent, conn.id, outgoing=True, via_bot=True)
        except Exception:
            logger.exception("Cannot archive bot message")
        return sent

    async def spam(self, conn: ConnectionInfo, chat_id: int, count: int, text: str) -> int:
        """Send `count` copies; returns how many were sent."""
        sent = 0
        for i in range(count):
            for attempt in range(3):
                try:
                    await self._send(conn, chat_id, text)
                    sent += 1
                    break
                except TelegramRetryAfter as exc:  # middleware already retried; wait once more
                    await asyncio.sleep(exc.retry_after + 1)
                except Exception:
                    logger.exception("spam copy %s/%s failed", i + 1, count)
                    return sent
            else:
                return sent
            if i < count - 1:
                await asyncio.sleep(SPAM_PAUSE)
        return sent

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
        delete_at = now_ts() + seconds
        row_id = await self.db.execute(
            "INSERT INTO pending_deletes (connection_id, chat_id, message_id, delete_at) VALUES (?, ?, ?, ?)",
            (conn.id, chat_id, sent.message_id, delete_at),
        )
        self.spawn(self._delete_later(row_id, conn.id, chat_id, sent.message_id, seconds), "vanish")

    async def _delete_later(self, row_id: int, conn_id: str, chat_id: int, message_id: int, delay: float) -> None:
        await asyncio.sleep(max(0.0, delay))
        conn = await self.connections.get(conn_id)
        if conn is not None:
            await self.archive.bot_delete(conn, chat_id, [message_id], "vanish")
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
