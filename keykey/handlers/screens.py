"""Chat summaries for commands: each returns (text, keyboard). Texts from texts.py; the keyboard is the
«Открыть keykey» button on the matching Mini App page (settings are changed there, not in the chat)."""
from __future__ import annotations

from aiogram.types import InlineKeyboardMarkup

from keykey import keyboards as K
from keykey import texts as T
from keykey.container import Services
from keykey.services.unanswered import Waiting
from keykey.utils import fmt_ts, full_name

Screen = tuple[str, InlineKeyboardMarkup | None]


def open_link(w: Waiting) -> str:
    return f"https://t.me/{w.username}" if w.username else f"tg://user?id={w.chat_id}"


async def home(svc: Services) -> Screen:
    connected = await svc.connections.active() is not None
    text = T.app_home(connected)
    if K.app_button() is None:
        text += "\n\n" + T.app_not_configured()
    return text, K.app()


async def dnd(svc: Services) -> Screen:
    conn = await svc.connections.active()
    passed = [c.name for c in await svc.contacts.tagged("pass")]
    text = T.dnd_screen(svc.prefs.dnd_on, svc.prefs.dnd_text, passed, conn.rights() if conn else None)
    return text, K.app("dnd")


async def guide(page: str = "") -> Screen:
    return T.guide(page), K.guide(page)


async def short_guide() -> Screen:
    return T.short_guide(), K.short_guide()


async def reminders(svc: Services) -> Screen:
    rows = []
    for r in await svc.reminders.all():
        name = (await svc.contacts.get(r.chat_id)).name if r.chat_id else ""
        rows.append((fmt_ts(r.due_at, svc.prefs.zone), name, r.text or r.quote or ""))
    return T.reminders_screen(rows), K.app("reminders")


async def templates(svc: Services) -> Screen:
    items = await svc.templates.all()
    return T.templates_screen([(t.name, t.text) for t in items]), K.app("templates")


async def template(svc: Services, template_id: int) -> Screen:
    item = await svc.templates.by_id(template_id)
    if item is None:
        return await templates(svc)
    return T.template_screen(item.name, item.text), K.app("templates")


async def reply(svc: Services) -> Screen:
    replies = await svc.modes.all_replies()
    mode, _ = await svc.modes.effective_mode()
    cooldown = await svc.modes.cooldown_hours()
    return T.reply_screen(replies, mode, cooldown, svc.prefs.autoreply_on), K.app("autoreply")


async def schedule(svc: Services) -> Screen:
    rules = await svc.modes.rules()
    enabled = await svc.modes.schedule_enabled()
    text = T.schedule_screen(enabled, svc.prefs.tz, [(r.id, r.mode, r.start, r.end) for r in rules])
    return text, K.app("autoreply")


async def card(svc: Services, uid: int) -> Screen:
    return await svc.contacts.card_text(uid), K.app(f"contact/{uid}")


async def info(svc: Services, uid: int) -> Screen:
    return await svc.contacts.info_text(uid), K.app(f"contact/{uid}")


async def backups(svc: Services) -> Screen:
    rows = await svc.backup.chats()
    items = [(full_name(r["first_name"], r["last_name"]), r["n"], bool(r["enabled"])) for r in rows[:20]]
    return T.backups_screen(items), K.app("contacts")


async def unanswered(svc: Services) -> tuple[Screen, Screen]:
    """Returns (screen with links, fallback screen with username links only)."""
    items = await svc.unanswered.list()
    hours = svc.prefs.unanswered_hours
    text = T.unanswered([(T.link(w.chat_id, w.first_name, w.last_name, w.username), w.waiting,
                          T.preview_of(w.text, w.msg_type)) for w in items], hours)
    links = [(full_name(w.first_name, w.last_name), open_link(w)) for w in items]
    safe = [(full_name(w.first_name, w.last_name), open_link(w)) for w in items if w.username]
    return (text, K.unanswered(links)), (text, K.unanswered(safe))


async def stats(svc: Services, period: str) -> Screen:
    s = await svc.stats.collect(period)
    text = T.stats(period, s.incoming, s.outgoing, s.top, s.buckets, s.deleted, s.edited, s.autoreplies, s.purged,
                   s.unanswered_now)
    return text, K.app("stats")
