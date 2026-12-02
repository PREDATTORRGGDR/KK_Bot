"""Module 3: autoreplies to incoming business messages with a per-chat cooldown.

With options in the autoreply tree the greeting comes with a numbered menu; a digit from the person
opens a submenu or sends that option's answer. Where each chat is in the menu lives in ar_state."""
from __future__ import annotations

import asyncio
import logging

from aiogram import Bot
from aiogram.types import Message

from keykey.config import Config
from keykey.db import Database
from keykey.prefs import Prefs
from keykey.services.ar_tree import Node, TreeService, parse_choice, render_menu
from keykey.services.archive import ArchiveService
from keykey.services.connections import ConnectionInfo
from keykey.services.modes import ModesService
from keykey.tags import get_contact_tags, has_flag
from keykey.utils import now_ts

logger = logging.getLogger("keykey.autoreply")

MAX_HINTS = 2  # «нет такого варианта» / «напиши цифру» at most this many times in a row


class AutoReplyService:
    """Decides whether to answer and sends the reply through the business connection."""

    def __init__(self, db: Database, bot: Bot, config: Config, modes: ModesService, prefs: Prefs,
                 archive: ArchiveService, tree: TreeService) -> None:
        self.db = db
        self.bot = bot
        self.config = config
        self.modes = modes
        self.prefs = prefs
        self.archive = archive
        self.tree = tree
        self._lock = asyncio.Lock()

    async def is_blacklisted(self, user_id: int) -> bool:
        return await self.db.fetchone("SELECT 1 FROM blacklist WHERE user_id = ?", (user_id,)) is not None

    async def owner_wrote(self, message: Message) -> None:
        """The owner talks to this person: the cooldown starts over from this message."""
        if message.sender_business_bot is not None or message.is_from_offline:
            return  # the bot's own sends and Telegram's automatic greetings are not the owner talking
        async with self._lock:
            await self.db.execute(
                "INSERT INTO autoreply_log (chat_id, last_sent_at) VALUES (?, ?) "
                "ON CONFLICT(chat_id) DO UPDATE SET last_sent_at = MAX(last_sent_at, excluded.last_sent_at)",
                (message.chat.id, int(message.date.timestamp())),
            )
            await self.db.execute("DELETE FROM ar_state WHERE chat_id = ?", (message.chat.id,))  # the bot steps aside

    async def reset(self, chat_id: int | None = None) -> None:
        """Forget the greeting and the menu place for one chat (all chats with None): the next message from
        the person gets the autoreply as from someone new. The owner's own later message starts the pause again."""
        async with self._lock:
            if chat_id is None:
                await self.db.execute("DELETE FROM autoreply_log")
                await self.db.execute("DELETE FROM ar_state")
            else:
                await self.db.execute("DELETE FROM autoreply_log WHERE chat_id = ?", (chat_id,))
                await self.db.execute("DELETE FROM ar_state WHERE chat_id = ?", (chat_id,))

    async def maybe_reply(self, message: Message, conn: ConnectionInfo) -> bool:
        """Send an autoreply if every rule allows it. Returns True if sent."""
        user = message.from_user
        chat_id = message.chat.id
        if user is None or user.id == self.config.owner_id or user.is_bot or message.sender_business_bot:
            return False
        if not (self.prefs.autoreply_on and conn.can_reply and conn.is_enabled):
            return False
        if await self.is_blacklisted(user.id):
            return False
        if has_flag(await get_contact_tags(self.db, chat_id), "no_autoreply"):
            return False

        mode, _source = await self.modes.effective_mode()
        if mode == "off":
            return False
        text, enabled = await self.modes.get_reply(mode)
        if not enabled or not text.strip():
            return False
        menu_on = mode in self.prefs.ar_menu_modes and bool(await self.tree.children(None))
        if menu_on and await self._menu_step(message, conn, text):
            return True

        cooldown = await self.modes.cooldown_hours() * 3600
        async with self._lock:  # check-and-set so a burst of messages gets one reply
            last = await self.db.fetchval("SELECT last_sent_at FROM autoreply_log WHERE chat_id = ?", (chat_id,))
            now = now_ts()
            if last is not None and now - int(last) < cooldown:
                return False
            await self.db.execute(
                "INSERT INTO autoreply_log (chat_id, last_sent_at) VALUES (?, ?) "
                "ON CONFLICT(chat_id) DO UPDATE SET last_sent_at = excluded.last_sent_at",
                (chat_id, now),
            )
            if menu_on:  # inside the lock: the next message of a burst already sees the menu
                await self._set_state(chat_id, None)
        body = await self._menu_text(text, None) if menu_on else text
        sent = await self._send(chat_id, conn, body)
        if sent is None:
            if last is None:
                await self.db.execute("DELETE FROM autoreply_log WHERE chat_id = ?", (chat_id,))
            else:
                await self.db.execute("UPDATE autoreply_log SET last_sent_at = ? WHERE chat_id = ?", (int(last), chat_id))
            await self.db.execute("DELETE FROM ar_state WHERE chat_id = ?", (chat_id,))
            return False
        await self.db.log_event("autoreply", chat_id, now)
        logger.info("Autoreply (%s%s) sent to %s", mode, ", menu" if menu_on else "", chat_id)
        return True

    # ---------- the numbered menu ----------

    async def _menu_text(self, greeting: str, node: Node | None) -> str:
        """Root menu (greeting on top) or a submenu (its own text on top)."""
        options = await self.tree.children(node.id if node else None)
        header = node.text if node else greeting
        return render_menu(header, [o.title for o in options], can_go_back=node is not None,
                           prompt=self.prefs.ar_text("ar_prompt"))

    async def _state(self, chat_id: int) -> tuple[bool, int | None, int]:
        """(active, node_id, misses). Inactive when missing or older than the timeout."""
        row = await self.db.fetchone("SELECT * FROM ar_state WHERE chat_id = ?", (chat_id,))
        if row is None or now_ts() - int(row["updated_at"]) > self.prefs.ar_timeout_min * 60:
            return False, None, 0
        return True, row["node_id"], int(row["misses"])

    async def _set_state(self, chat_id: int, node_id: int | None, misses: int = 0) -> None:
        await self.db.execute(
            "INSERT INTO ar_state (chat_id, node_id, misses, updated_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(chat_id) DO UPDATE SET node_id = excluded.node_id, misses = excluded.misses, "
            "updated_at = excluded.updated_at", (chat_id, node_id, misses, now_ts()))

    async def _menu_step(self, message: Message, conn: ConnectionInfo, greeting: str) -> bool:
        """A chat inside the menu: handle the digit. True = handled (answered or deliberately silent)."""
        chat_id = message.chat.id
        async with self._lock:
            active, node_id, misses = await self._state(chat_id)
        if not active:
            return False
        node = await self.tree.get(node_id) if node_id is not None else None
        options = await self.tree.children(node.id if node else None)
        while node is not None and not options:  # the owner emptied or deleted this branch meanwhile
            node = await self.tree.get(node.parent_id) if node.parent_id is not None else None
            options = await self.tree.children(node.id if node else None)
        node_id = node.id if node else None
        choice = parse_choice(message.text)

        if choice is None or choice > len(options):
            if misses >= MAX_HINTS:
                return True  # told twice already, or an answer was just sent: quiet until a valid digit
            key = "ar_nondigit" if choice is None else "ar_invalid"
            hint = self.prefs.ar_text(key).replace("{n}", str(len(options))).strip()
            if hint:  # an empty hint = stay silent: the owner reads the message himself
                await self._set_state(chat_id, node_id, misses + 1)
                await self._send(chat_id, conn, hint)
            return True

        if choice == 0:  # «назад»; from the root it shows the root menu again
            target = await self.tree.get(node.parent_id) if node and node.parent_id is not None else None
            await self._set_state(chat_id, target.id if target else None)
            await self._send(chat_id, conn, await self._menu_text(greeting, target))
            return True

        picked = options[choice - 1]
        if await self.tree.children(picked.id):  # a submenu
            await self._set_state(chat_id, picked.id)
            await self._send(chat_id, conn, await self._menu_text(greeting, picked))
        else:  # an answer: stay in this menu so another digit works too, but text after it is for the owner
            await self._set_state(chat_id, node_id, misses=MAX_HINTS)  # e.g. the username the answer asked for
            await self._send_answer(chat_id, conn, picked)
        await self.db.log_event("ar_choice", chat_id, now_ts())
        logger.info("Autoreply menu: %s picked option %s", chat_id, picked.id)
        return True

    async def _send_answer(self, chat_id: int, conn: ConnectionInfo, node: Node) -> None:
        hint = self.prefs.ar_text("ar_leaf_hint").strip()
        body = "\n\n".join(p for p in (node.text.strip(), hint) if p)
        if node.media_kind and node.media_file_id:
            caption_ok = node.media_kind not in ("video_note", "sticker") and len(body) <= 1024
            sent = await self._send_media(chat_id, conn, node, body if caption_ok else None)
            if sent is not None and caption_ok:
                return
        if body:
            await self._send(chat_id, conn, body)

    async def _send_media(self, chat_id: int, conn: ConnectionInfo, node: Node, caption: str | None) -> Message | None:
        method = getattr(self.bot, f"send_{node.media_kind}")
        kwargs: dict = {"business_connection_id": conn.id}
        if caption is not None:
            kwargs.update(caption=caption, parse_mode=None)
        try:
            sent = await method(chat_id, node.media_file_id, **kwargs)
        except Exception:
            logger.exception("Autoreply media (%s) to %s failed", node.media_kind, chat_id)
            return None
        await self._archive(sent, conn)
        return sent

    async def _send(self, chat_id: int, conn: ConnectionInfo, text: str) -> Message | None:
        try:
            sent = await self.bot.send_message(chat_id, text, business_connection_id=conn.id, parse_mode=None)
        except Exception:
            logger.exception("Autoreply to %s failed", chat_id)
            return None
        await self._archive(sent, conn)
        return sent

    async def _archive(self, sent: Message, conn: ConnectionInfo) -> None:
        try:
            await self.archive.save(sent, conn.id, outgoing=True, via_bot=True)
        except Exception:
            logger.exception("Cannot archive autoreply")
