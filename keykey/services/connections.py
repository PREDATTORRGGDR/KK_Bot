"""Business connections: rights per connection id, owner-only, warn-once on missing rights."""
from __future__ import annotations

import logging
from dataclasses import dataclass

from aiogram import Bot
from aiogram.types import BusinessConnection

from keykey import texts as T
from keykey.config import Config
from keykey.db import Database
from keykey.utils import notify_owner, now_ts

logger = logging.getLogger("keykey.connections")


@dataclass(slots=True)
class ConnectionInfo:
    id: str
    user_id: int
    user_chat_id: int | None
    can_reply: bool
    can_delete: bool       # owner's outgoing messages (commands)
    can_delete_all: bool   # any message (needed for .мут)
    can_delete_sent: bool  # messages sent by the bot
    is_enabled: bool

    @property
    def can_delete_bot_msgs(self) -> bool:
        return self.can_delete_sent or self.can_delete_all or self.can_delete

    def rights(self) -> dict[str, bool]:
        return {"reply": self.can_reply, "delete": self.can_delete, "delete_all": self.can_delete_all}


def rights_of(bc: BusinessConnection) -> dict[str, bool]:
    """Bot API 9.0+ uses `rights`; older used `can_reply` only."""
    r = getattr(bc, "rights", None)
    if r is None:
        return {"reply": bool(getattr(bc, "can_reply", False)), "delete": False, "delete_all": False, "sent": False}
    delete_all = bool(getattr(r, "can_delete_all_messages", False))
    return {
        "reply": bool(getattr(r, "can_reply", False)),
        "delete": delete_all or bool(getattr(r, "can_delete_outgoing_messages", False)),
        "delete_all": delete_all,
        "sent": delete_all or bool(getattr(r, "can_delete_sent_messages", False)),
    }


def _from_row(r) -> ConnectionInfo:
    return ConnectionInfo(r["id"], r["user_id"], r["user_chat_id"], bool(r["can_reply"]), bool(r["can_delete"]),
                          bool(r["can_delete_all"]), bool(r["can_delete_sent"]), bool(r["is_enabled"]))


class ConnectionService:
    """Keeps business connections of the owner only."""

    def __init__(self, db: Database, bot: Bot, config: Config) -> None:
        self.db = db
        self.bot = bot
        self.config = config
        self._cache: dict[str, ConnectionInfo] = {}

    async def upsert(self, bc: BusinessConnection) -> ConnectionInfo:
        r = rights_of(bc)
        info = ConnectionInfo(bc.id, bc.user.id, bc.user_chat_id, r["reply"], r["delete"], r["delete_all"],
                              r["sent"], bool(bc.is_enabled))
        await self.db.execute(
            "INSERT INTO business_connections (id, user_id, user_chat_id, can_reply, can_delete, can_delete_all, "
            "can_delete_sent, is_enabled, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET user_id=excluded.user_id, user_chat_id=excluded.user_chat_id, "
            "can_reply=excluded.can_reply, can_delete=excluded.can_delete, can_delete_all=excluded.can_delete_all, "
            "can_delete_sent=excluded.can_delete_sent, is_enabled=excluded.is_enabled, updated_at=excluded.updated_at",
            (info.id, info.user_id, info.user_chat_id, int(info.can_reply), int(info.can_delete),
             int(info.can_delete_all), int(info.can_delete_sent), int(info.is_enabled), now_ts()),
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
                info = self._cache[connection_id] = _from_row(row)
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
        return [_from_row(r) for r in rows if r["user_id"] == self.config.owner_id]

    async def active(self) -> ConnectionInfo | None:
        """The owner's enabled connection (there is normally one)."""
        for c in await self.all():
            if c.is_enabled:
                return self._cache.setdefault(c.id, c)
        return None

    async def check_rights(self, info: ConnectionInfo) -> None:
        """Log + warn the owner once if 'delete any messages' is missing; reset when granted."""
        key = f"warned_rights:{info.id}"
        if not info.is_enabled or info.can_delete_all:
            await self.db.execute("DELETE FROM settings WHERE key = ?", (key,))
            return
        logger.warning("Connection %s has no can_delete_all_messages right: .мут will not work", info.id)
        if await self.db.get_setting(key) != "1":
            await notify_owner(self.bot, self.config, T.rights_warning())
            await self.db.set_setting(key, "1")

    async def refresh_all(self) -> None:
        """On startup: re-read rights of known connections from Telegram and check them."""
        for c in await self.all():
            try:
                bc = await self.bot.get_business_connection(business_connection_id=c.id)
            except Exception as exc:
                logger.warning("Cannot refresh business connection %s: %s", c.id, exc)
                continue
            if bc.user.id == self.config.owner_id:
                await self.check_rights(await self.upsert(bc))
