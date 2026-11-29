"""Business connections: storage of rights (can_reply / can_delete) per connection id."""
from __future__ import annotations

import logging
from dataclasses import dataclass

from aiogram import Bot
from aiogram.types import BusinessConnection

from keykey.config import Config
from keykey.db import Database
from keykey.utils import now_ts

logger = logging.getLogger("keykey.connections")


@dataclass(slots=True)
class ConnectionInfo:
    id: str
    user_id: int
    user_chat_id: int | None
    can_reply: bool
    can_delete: bool
    is_enabled: bool


def rights_of(bc: BusinessConnection) -> tuple[bool, bool]:
    """(can_reply, can_delete). Bot API 9.0+ uses `rights`; older used `can_reply`."""
    rights = getattr(bc, "rights", None)
    if rights is not None:
        can_delete = bool(getattr(rights, "can_delete_all_messages", False)
                          or getattr(rights, "can_delete_outgoing_messages", False))
        return bool(getattr(rights, "can_reply", False)), can_delete
    return bool(getattr(bc, "can_reply", False)), False


class ConnectionService:
    """Keeps business connections of the owner only."""

    def __init__(self, db: Database, bot: Bot, config: Config) -> None:
        self.db = db
        self.bot = bot
        self.config = config
        self._cache: dict[str, ConnectionInfo] = {}

    async def upsert(self, bc: BusinessConnection) -> ConnectionInfo:
        can_reply, can_delete = rights_of(bc)
        info = ConnectionInfo(bc.id, bc.user.id, bc.user_chat_id, can_reply, can_delete, bool(bc.is_enabled))
        await self.db.execute(
            "INSERT INTO business_connections (id, user_id, user_chat_id, can_reply, can_delete, is_enabled, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET user_id=excluded.user_id, "
            "user_chat_id=excluded.user_chat_id, can_reply=excluded.can_reply, can_delete=excluded.can_delete, "
            "is_enabled=excluded.is_enabled, updated_at=excluded.updated_at",
            (info.id, info.user_id, info.user_chat_id, int(can_reply), int(can_delete), int(info.is_enabled), now_ts()),
        )
        self._cache[info.id] = info
        return info

    async def get(self, connection_id: str | None) -> ConnectionInfo | None:
        """Connection of the owner, or None (unknown / foreign / API error)."""
        if not connection_id:
            return None
        info = self._cache.get(connection_id)
        if info is None:
            row = await self.db.fetchone("SELECT * FROM business_connections WHERE id = ?", (connection_id,))
            if row is not None:
                info = ConnectionInfo(row["id"], row["user_id"], row["user_chat_id"], bool(row["can_reply"]),
                                      bool(row["can_delete"]), bool(row["is_enabled"]))
                self._cache[connection_id] = info
        if info is None:
            try:
                bc = await self.bot.get_business_connection(business_connection_id=connection_id)
            except Exception:
                logger.exception("Cannot fetch business connection %s", connection_id)
                return None
            if bc.user.id != self.config.owner_id:
                logger.warning("Business connection %s belongs to foreign user %s: ignored", connection_id, bc.user.id)
                return None
            info = await self.upsert(bc)
        return info if info.user_id == self.config.owner_id else None

    async def all(self) -> list[ConnectionInfo]:
        rows = await self.db.fetchall("SELECT * FROM business_connections ORDER BY updated_at DESC")
        return [ConnectionInfo(r["id"], r["user_id"], r["user_chat_id"], bool(r["can_reply"]),
                               bool(r["can_delete"]), bool(r["is_enabled"])) for r in rows]
