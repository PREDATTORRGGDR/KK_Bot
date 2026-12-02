"""Module 2 + 7: dot-commands the owner writes right inside a client chat.

The bot sees them as business messages from the owner, executes, deletes the command message
(if allowed) and confirms in the owner's DM. Tag commands are generated from tags.TAG_REGISTRY.
"""
from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime
from typing import Awaitable, Callable

from aiogram.types import InlineKeyboardMarkup, Message

from keykey import texts as T
from keykey.container import Services
from keykey import keyboards as K
from keykey.services.connections import ConnectionInfo
from keykey.services.contacts import normalize_tag
from keykey.services.fun import SPAM_DELAY_MAX, TYPE_MAX, TYPING_MAX, VANISH_MAX, VANISH_MIN
from keykey.services.media import ONE_TIME_KINDS, extract_media, is_one_time, message_text, message_type
from keykey.services.reminders import MAX_REMINDERS, parse_when
from keykey.services.templates import Template, normalize_name
from keykey.tags import TAG_REGISTRY
from keykey.utils import esc, fmt_ts, notify_owner

logger = logging.getLogger("keykey.inline")

_CMD_RE = re.compile(r"^\.([^\s.]+)(?:\s+(.*))?$", re.S)
_WORD_RE = re.compile(r"^[a-zа-яё_]+$")

# word -> action name. Tag words come from the registry.
ACTIONS: dict[str, str] = {
    "заметка": "note", "note": "note",
    "тег": "tag", "tag": "tag",
    "снять": "untag", "untag": "untag",
    "карточка": "card", "card": "card",
    "инфо": "info", "info": "info", "dox": "info", "докс": "info",
    "сброс": "reset", "reset": "reset",
    "контакт": "share", "contact": "share",
    "заготовки": "templates", "шаблоны": "templates", "templates": "templates",
    "гайд": "guide", "guide": "guide",
    "спам": "spam", "spam": "spam",
    "стоп": "stop", "stop": "stop",
    "печатает": "typing", "typing": "typing",
    "type": "type", "напиши": "type",
    "love": "love", "люблю": "love",
    "напомни": "remind", "remind": "remind",
    "напоминания": "reminders", "reminders": "reminders",
    "кратко": "short_guide", "short": "short_guide", "short_guide": "short_guide",
    "исчез": "vanish", "vanish": "vanish",
    "кубик": "dice", "dice": "dice",
    "автоответ": "autoreply_reset", "ао": "autoreply_reset", "autoreply": "autoreply_reset",
    "монетка": "coin", "coin": "coin",
}
TAG_WORDS: dict[str, tuple[str, bool]] = {}
for _tag, _b in TAG_REGISTRY.items():
    TAG_WORDS.update({w: (_tag, True) for w in _b.set_cmds})
    TAG_WORDS.update({w: (_tag, False) for w in _b.unset_cmds})

TYPE_NOTICE_FROM = 15  # longer «.type» waits are confirmed in the owner's DM, with the way to cancel

# Actions that send something into the chat (need can_reply).
SENDING = {"spam", "typing", "love", "vanish", "dice", "coin"}


# ───────── shared contact actions (chat, DM commands, menu buttons) ─────────

async def set_tag(svc: Services, user_id: int, tag: str, on: bool) -> tuple[bool, str]:
    """Turn a tag on/off. Returns (success, owner text)."""
    name = (await svc.contacts.get(user_id)).name
    behavior = TAG_REGISTRY.get(tag)
    if on:
        if behavior and behavior.needs_delete_all:
            conn = await svc.connections.active()
            if conn is None or not conn.can_delete_all:
                return False, T.mute_needs_rights()
        await svc.contacts.add_tag(user_id, tag)
        return True, T.tag_on(tag, name)
    if not await svc.contacts.remove_tag(user_id, tag):
        return False, T.tag_absent(tag, name)
    return True, T.tag_off(tag, name)


async def reset_contact(svc: Services, user_id: int) -> str:
    await svc.contacts.reset(user_id)
    return T.reset_done((await svc.contacts.get(user_id)).name)


async def add_note(svc: Services, user_id: int, text: str) -> str:
    if not text.strip():
        return T.note_hint()
    await svc.contacts.add_note(user_id, text)
    return T.note_added((await svc.contacts.get(user_id)).name)


async def add_reminder(svc: Services, chat_id: int | None, args: str, replied: Message | None) -> str:
    """«.напомни 2ч перезвонить» (about a chat) and «/remind» (not tied to one)."""
    parsed = parse_when(args, datetime.now(svc.prefs.zone))
    if parsed is None:
        return T.reminder_hint()
    due, text = parsed
    quoted = None
    if replied is not None:
        quoted = message_text(replied) or T.MEDIA_TITLE.get(message_type(replied, extract_media(replied)))
    if not await svc.reminders.add(chat_id, text, quoted, due):
        return T.reminders_full(MAX_REMINDERS)
    name = (await svc.contacts.get(chat_id)).name if chat_id else None
    return T.reminder_set(fmt_ts(due, svc.prefs.zone), name)


def check_template_name(raw: str) -> tuple[str | None, str]:
    """(name, '') or (None, why it cannot be used). Built-in commands keep their words."""
    name = normalize_name(raw)
    if name is None:
        return None, T.template_bad_name()
    if name in ACTIONS or name in TAG_WORDS:
        return None, T.template_reserved(name)
    return name, ""


# ───────── chat command execution ─────────

Reply = str | tuple[str, InlineKeyboardMarkup]
Handler = Callable[[Services, ConnectionInfo, int, str], Awaitable[Reply]]


async def _note(svc: Services, conn: ConnectionInfo, chat_id: int, args: str) -> str:
    return await add_note(svc, chat_id, args)


async def _tag(svc: Services, conn: ConnectionInfo, chat_id: int, args: str) -> str:
    tag = normalize_tag(args)
    if tag is None:
        return T.tag_bad()
    return (await set_tag(svc, chat_id, tag, True))[1]


async def _untag(svc: Services, conn: ConnectionInfo, chat_id: int, args: str) -> str:
    tag = normalize_tag(args)
    if tag is None:
        return T.tag_bad()
    return (await set_tag(svc, chat_id, tag, False))[1]


async def _card(svc: Services, conn: ConnectionInfo, chat_id: int, args: str) -> Reply:
    name = (await svc.contacts.get(chat_id)).name
    return T.open_in_app(f"🪪 Карточка · {esc(name)}"), K.app(f"contact/{chat_id}")


async def _info(svc: Services, conn: ConnectionInfo, chat_id: int, args: str) -> Reply:
    name = (await svc.contacts.get(chat_id)).name
    return T.open_in_app(f"ℹ️ Всё о человеке · {esc(name)}"), K.app(f"contact/{chat_id}")


async def _reset(svc: Services, conn: ConnectionInfo, chat_id: int, args: str) -> str:
    return await reset_contact(svc, chat_id)


async def _autoreply_reset(svc: Services, conn: ConnectionInfo, chat_id: int, args: str) -> str:
    await svc.autoreply.reset(chat_id)
    return T.autoreply_reset_done((await svc.contacts.get(chat_id)).name)


async def _share(svc: Services, conn: ConnectionInfo, chat_id: int, args: str) -> str:
    return await svc.share.send(chat_id)


async def _templates(svc: Services, conn: ConnectionInfo, chat_id: int, args: str) -> Reply:
    return T.open_in_app("📝 Заготовки"), K.app("templates")


async def _guide(svc: Services, conn: ConnectionInfo, chat_id: int, args: str) -> Reply:
    return T.open_in_app("📖 Гайд"), K.app("guide")


_PAUSE_RE = re.compile(r"^(\d+(?:[.,]\d+)?)\s*(?:с|сек|s|sec)\s+(.+)$", re.S | re.I)


def parse_spam(args: str, limit: int, default_delay: float) -> tuple[int, float, str] | None:
    """'5 привет' | '5 2с привет' -> (count, delay, text). limit 0 = no limit."""
    parts = args.split(maxsplit=1)
    if len(parts) < 2 or not parts[0].isdigit():
        return None
    count, rest, delay = int(parts[0]), parts[1].strip(), default_delay
    if count < 1 or (limit and count > limit):
        return None
    m = _PAUSE_RE.match(rest)
    if m:
        delay = float(m.group(1).replace(",", "."))
        rest = m.group(2).strip()
        if delay > SPAM_DELAY_MAX:
            return None
    return (count, delay, rest) if rest else None


async def _spam(svc: Services, conn: ConnectionInfo, chat_id: int, args: str) -> str:
    parsed = parse_spam(args, svc.prefs.max_spam, svc.prefs.spam_delay)
    if parsed is None:
        return T.spam_hint(svc.prefs.max_spam, svc.prefs.spam_delay)
    if svc.fun.spam_running(chat_id):
        return T.spam_busy()
    count, delay, text = parsed
    name = (await svc.contacts.get(chat_id)).name

    async def done(sent: int, total: int, stopped: bool) -> None:
        if stopped:
            msg = T.spam_stopped(sent, total, name)
        elif sent == total:
            msg = T.spam_done(sent, name)
        else:
            msg = T.spam_partial(sent, total, name)
        await notify_owner(svc.bot, svc.config, msg)

    svc.fun.start_spam(conn, chat_id, count, text, delay, done)
    return T.spam_started(count, delay, name)


async def _stop(svc: Services, conn: ConnectionInfo, chat_id: int, args: str) -> str:
    name = (await svc.contacts.get(chat_id)).name
    typed = svc.fun.stop_typed(chat_id)
    if svc.fun.stop_spam(chat_id):
        return T.stop_ok(name)
    return T.type_stopped(name) if typed else T.stop_none(name)


async def _typing(svc: Services, conn: ConnectionInfo, chat_id: int, args: str) -> str:
    if not args.strip().isdigit() or not 1 <= int(args) <= TYPING_MAX:
        return T.typing_hint()
    seconds = int(args)
    await svc.fun.typing(conn, chat_id, seconds)
    return T.typing_done(seconds, (await svc.contacts.get(chat_id)).name)


async def _vanish(svc: Services, conn: ConnectionInfo, chat_id: int, args: str) -> str:
    parts = args.split(maxsplit=1)
    if len(parts) < 2 or not parts[0].isdigit() or not VANISH_MIN <= int(parts[0]) <= VANISH_MAX or not parts[1].strip():
        return T.vanish_hint()
    seconds = int(parts[0])
    await svc.fun.vanish(conn, chat_id, seconds, parts[1])
    return T.vanish_done(seconds, (await svc.contacts.get(chat_id)).name)


async def vanish_message(svc: Services, conn: ConnectionInfo, target: Message, seconds: int) -> str:
    """«.исчез N» for a message that already exists (photo, sticker, anything of the owner's)."""
    if target.from_user is None or target.from_user.id != svc.config.owner_id:
        return T.vanish_only_own()
    if not VANISH_MIN <= seconds <= VANISH_MAX:
        return T.vanish_hint()
    if not conn.can_delete:
        return T.vanish_no_right()
    await svc.fun.schedule_delete(conn, target.chat.id, target.message_id, seconds)
    return T.vanish_done(seconds, (await svc.contacts.get(target.chat.id)).name)


_VANISH_CAPTION_RE = re.compile(r"^\.(?:исчез|vanish)(?:\s+(\d+))?(?=\s|$)", re.I)


async def vanish_media(message: Message, conn: ConnectionInfo, svc: Services) -> None:
    """Owner's photo / video / file sent with the caption «.исчез N» (and the rest of its album)."""
    if message.sender_business_bot is not None:
        return
    group = message.media_group_id
    m = _VANISH_CAPTION_RE.match(message.caption or "")
    if m is None:
        seconds = svc.fun.album_seconds(group) if group else None
        if seconds is not None:
            await svc.fun.schedule_delete(conn, message.chat.id, message.message_id, seconds)
        return
    seconds = int(m.group(1) or 0)
    if group and conn.can_delete and VANISH_MIN <= seconds <= VANISH_MAX:
        svc.fun.remember_album(group, seconds)
    await notify_owner(svc.bot, svc.config, await vanish_message(svc, conn, message, seconds))


# «.type 5с текст», «.type 1м30с текст»; the unit is glued to the number, so «5 минут и буду» stays text
_TYPE_TIME_RE = re.compile(
    r"^(?=\d)(?:(\d{1,4})(?:мин|м|min|m)(?![^\W\d_]))?(?:(\d{1,4})(?:сек|с|sec|s)(?![^\W\d_]))?(?:\s+|$)", re.I)


def parse_type(args: str) -> tuple[int | None, str] | None:
    """-> (seconds or None for automatic, text); None = nothing to send or the time is out of range."""
    seconds, text = None, args.strip()
    m = _TYPE_TIME_RE.match(text)
    if m and (m.group(1) or m.group(2)):
        seconds = int(m.group(1) or 0) * 60 + int(m.group(2) or 0)
        text = text[m.end():].strip()
        if not 1 <= seconds <= TYPE_MAX:
            return None
    return (seconds, text) if text else None


async def type_and_send(message: Message, conn: ConnectionInfo, svc: Services, args: str,
                        deleting: asyncio.Task[bool] | None) -> None:
    """«.type»: «печатает…», then the text goes out as the owner's own message."""
    chat_id = message.chat.id
    parsed = parse_type(args)
    problems = []
    if parsed is None:
        problems.append(T.type_hint(TYPE_MAX))
    elif not conn.can_reply:
        problems.append(T.no_reply_right())
    else:
        seconds, text = parsed
        name = (await svc.contacts.get(chat_id)).name
        reply = message.reply_to_message
        await owner_talks(svc, message)  # from this moment the owner is answering

        async def send() -> None:
            try:
                await svc.templates.send(conn, chat_id, text, reply.message_id if reply else None)
            except Exception:
                logger.exception(".type into %s failed", chat_id)
                await notify_owner(svc.bot, svc.config, T.type_cancelled(name, text))

        async def cancelled() -> None:
            await notify_owner(svc.bot, svc.config, T.type_cancelled(name, text))

        if svc.fun.type_running(chat_id):
            problems.append(T.type_busy())
        else:
            svc.fun.start_typed(conn, chat_id, seconds or svc.fun.type_seconds(text), send, cancelled)
            if seconds and seconds >= TYPE_NOTICE_FROM:
                problems.append(T.type_started(seconds, name))
    if deleting is None or not await deleting:
        problems.append(T.command_left().strip())
    if problems:
        await notify_owner(svc.bot, svc.config, "\n".join(problems))


async def _love(svc: Services, conn: ConnectionInfo, chat_id: int, args: str) -> str:
    await svc.fun.love(conn, chat_id, T.love_frames())
    return T.love_done((await svc.contacts.get(chat_id)).name)


async def _reminders(svc: Services, conn: ConnectionInfo, chat_id: int, args: str) -> Reply:
    return T.open_in_app("⏰ Напоминания"), K.app("reminders")


async def _short_guide(svc: Services, conn: ConnectionInfo, chat_id: int, args: str) -> Reply:
    return T.open_in_app("📋 Все команды в чате"), K.app("guide/chat_all")


async def _dice(svc: Services, conn: ConnectionInfo, chat_id: int, args: str) -> str:
    await svc.fun.dice(conn, chat_id)
    return T.dice_done((await svc.contacts.get(chat_id)).name)


async def _coin(svc: Services, conn: ConnectionInfo, chat_id: int, args: str) -> str:
    side = await svc.fun.coin(conn, chat_id, T.COIN_SIDES)
    return T.coin_done(side, (await svc.contacts.get(chat_id)).name)


HANDLERS: dict[str, Handler] = {
    "note": _note, "tag": _tag, "untag": _untag, "card": _card, "info": _info, "reset": _reset, "share": _share,
    "templates": _templates, "guide": _guide, "short_guide": _short_guide, "love": _love, "reminders": _reminders,
    "spam": _spam, "stop": _stop, "typing": _typing, "vanish": _vanish, "dice": _dice, "coin": _coin,
    "autoreply_reset": _autoreply_reset,
}


async def handle_chat_command(message: Message, conn: ConnectionInfo, svc: Services) -> bool:
    """Process an owner's '.command' in a business chat. Returns True if the text looked like a command."""
    if message.sender_business_bot is not None:
        return False  # our own sends (e.g. .спам copies) are never commands
    text = (message.text or "").strip()
    m = _CMD_RE.match(text)
    if not m:
        return False
    word, args = m.group(1).lower(), (m.group(2) or "").strip()
    chat_id = message.chat.id
    template = None
    if word not in TAG_WORDS and word not in ACTIONS:
        template = await svc.templates.get(word)
        if template is None:
            if not _WORD_RE.match(word):
                return False  # '.5', '.ok)' etc.: ordinary text
            await notify_owner(svc.bot, svc.config, T.unknown_cmd())
            return True
        if args:
            await notify_owner(svc.bot, svc.config, T.template_no_args(word))
            return True

    deleting = await delete_command(message, conn, svc)
    if template is not None:
        await send_template(message, conn, svc, template, deleting)
        return True
    if ACTIONS.get(word) == "type":
        await type_and_send(message, conn, svc, args, deleting)
        return True
    if ACTIONS.get(word) in ("share", "remind"):  # the command may be the first thing seen in this chat
        await svc.archive.upsert_contact(message.chat, int(message.date.timestamp()))

    if word in TAG_WORDS:
        tag, on = TAG_WORDS[word]
        reply = (await set_tag(svc, chat_id, tag, on))[1]
    elif ACTIONS[word] == "vanish" and message.reply_to_message is not None and args.isdigit():
        reply = await vanish_message(svc, conn, message.reply_to_message, int(args))
    else:
        action = ACTIONS[word]
        if action in SENDING and not conn.can_reply:
            reply = T.no_reply_right()
        else:
            try:
                if action == "remind":  # needs the message the command replied to
                    reply = await add_reminder(svc, chat_id, args, message.reply_to_message)
                else:
                    reply = await HANDLERS[action](svc, conn, chat_id, args)
            except Exception:
                logger.exception("Chat command .%s failed", word)
                reply = T.send_failed()

    markup = None
    if isinstance(reply, tuple):
        reply, markup = reply
    if deleting is None or not await deleting:
        reply += T.command_left()
    await notify_owner(svc.bot, svc.config, reply, reply_markup=markup)
    return True


async def owner_talks(svc: Services, message: Message) -> None:
    """The owner wrote to this person: no autoreply for the cooldown, no «не беспокоить» deleting."""
    await svc.autoreply.owner_wrote(message)
    await svc.dnd.owner_wrote(message)


async def send_template(message: Message, conn: ConnectionInfo, svc: Services, template: Template,
                        deleting: asyncio.Task[bool] | None) -> None:
    """«.название»: send the saved text (as a reply if the command was one). Silent unless something failed."""
    problems = []
    if not conn.can_reply:
        problems.append(T.no_reply_right())
    else:
        reply = message.reply_to_message
        try:
            await svc.templates.send(conn, message.chat.id, template.text, reply.message_id if reply else None)
            await owner_talks(svc, message)  # the owner is answering this person
        except Exception:
            logger.exception("Template .%s failed", template.name)
            problems.append(T.send_failed())
    if deleting is None or not await deleting:
        problems.append(T.command_left().strip())
    if problems:
        await notify_owner(svc.bot, svc.config, "\n".join(problems))


async def delete_command(message: Message, conn: ConnectionInfo, svc: Services) -> asyncio.Task[bool] | None:
    """Delete the command message FIRST: mark it (ms, local DB), send the delete request, and only
    then let the action run in parallel, so the command disappears as fast as Telegram allows."""
    if not conn.can_delete:
        return None
    chat_id, ids = message.chat.id, [message.message_id]
    ts = await svc.archive.mark_bot_deleted(chat_id, ids, "command")
    deleting = asyncio.create_task(svc.archive.delete_marked(conn, chat_id, ids, ts))
    await asyncio.sleep(0)  # let the delete request leave before the action starts
    return deleting


# ───────── one-time media: «.» as a reply ─────────

def is_rescue_dot(message: Message) -> bool:
    """A lone «.» replying to something that is not plain content (media, or an emptied one-time file)."""
    reply = message.reply_to_message
    if message.sender_business_bot is not None or reply is None or (message.text or "").strip() != ".":
        return False
    return not (reply.text or reply.contact or reply.location or reply.venue or reply.poll or reply.dice)


async def handle_rescue(message: Message, conn: ConnectionInfo, svc: Services) -> None:
    deleting = await delete_command(message, conn, svc)
    try:
        sent = await svc.archive.rescue(message.reply_to_message, conn.id, manual=True)
    except Exception:
        logger.exception("Rescue in chat %s failed", message.chat.id)
        sent = False
    problems = []
    if not sent:
        problems.append(T.rescue_failed(await svc.archive.contact_link(message.chat.id)))
    if deleting is None or not await deleting:
        problems.append(T.command_left().strip())
    if problems:
        await notify_owner(svc.bot, svc.config, "\n".join(problems))


async def auto_rescue(message: Message, conn: ConnectionInfo, svc: Services) -> None:
    """Any other reply of the owner to the contact's one-time / protected media saves it once, silently."""
    original = message.reply_to_message
    if original is None or message.sender_business_bot is not None:
        return
    if original.from_user is None or original.from_user.id == svc.config.owner_id:
        return
    media = extract_media(original)
    if media is None or media.kind not in ONE_TIME_KINDS:
        return
    if not (is_one_time(original) or original.has_protected_content):
        return
    try:
        await svc.archive.rescue(original, conn.id, manual=False)
    except Exception:
        logger.exception("Auto rescue in chat %s failed", message.chat.id)
