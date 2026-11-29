"""Screen renderers: each returns (text, keyboard). Texts from texts.py, keyboards from keyboards.py."""
from __future__ import annotations

from aiogram.types import InlineKeyboardMarkup

from keykey import keyboards as K
from keykey import texts as T
from keykey.container import Services
from keykey.services.unanswered import Waiting
from keykey.utils import fmt_ts, full_name

Screen = tuple[str, InlineKeyboardMarkup]


def open_link(w: Waiting) -> str:
    return f"https://t.me/{w.username}" if w.username else f"tg://user?id={w.chat_id}"


async def start(svc: Services) -> Screen:
    connected = await svc.connections.active() is not None
    return T.start(connected), K.start(connected)


async def connect(svc: Services) -> Screen:
    return T.connect_howto(), K.only_back("start")


async def menu(svc: Services) -> Screen:
    mode, source = await svc.modes.effective_mode()
    conn = await svc.connections.active()
    archived = int(await svc.db.fetchval("SELECT COUNT(*) FROM messages", default=0))
    text = T.menu_card(mode, source == "schedule", svc.prefs.autoreply_on, await svc.unanswered.count(), archived,
                       conn is not None, conn.rights() if conn else None)
    return text, K.menu()


async def help_main(svc: Services) -> Screen:
    return T.help_main(), K.help_main()


async def help_block(svc: Services, key: str) -> Screen:
    if key not in T.HELP_BLOCKS:
        return await help_main(svc)
    return T.help_block(key), K.only_back("help")


async def fun(svc: Services) -> Screen:
    return T.fun_screen(), K.only_back("menu")


async def modes(svc: Services) -> Screen:
    mode, source = await svc.modes.effective_mode()
    return T.modes_screen(mode, source == "schedule"), K.modes(mode)


async def schedule(svc: Services) -> Screen:
    rules = await svc.modes.rules()
    enabled = await svc.modes.schedule_enabled()
    text = T.schedule_screen(enabled, svc.prefs.tz, [(r.id, r.mode, r.start, r.end) for r in rules])
    return text, K.schedule(enabled, [(r.id, f"{T.mode_label(r.mode)} {r.start}–{r.end}") for r in rules])


async def reply(svc: Services) -> Screen:
    replies = await svc.modes.all_replies()
    mode, _ = await svc.modes.effective_mode()
    cooldown = await svc.modes.cooldown_hours()
    return (T.reply_screen(replies, mode, cooldown, svc.prefs.autoreply_on),
            K.reply(replies, svc.prefs.autoreply_on))


async def contacts(svc: Services) -> Screen:
    items = await svc.contacts.recent(10)
    rows = [(T.person(c.first_name, c.last_name, c.username), await svc.contacts.tags_line(c.user_id)) for c in items]
    return T.contacts_screen(rows), K.contacts([(c.user_id, svc.contacts.display(c)) for c in items])


async def card(svc: Services, uid: int) -> Screen:
    return await svc.contacts.card_text(uid), K.card(uid, await svc.contacts.tags(uid))


async def unanswered(svc: Services) -> tuple[Screen, Screen]:
    """Returns (screen with links, fallback screen with username links only)."""
    items = await svc.unanswered.list()
    hours = svc.prefs.unanswered_hours
    text = T.unanswered([(T.person(w.first_name, w.last_name, w.username), w.waiting, T.preview_of(w.text, w.msg_type))
                         for w in items], hours)
    links = [(full_name(w.first_name, w.last_name), open_link(w)) for w in items]
    safe = [(full_name(w.first_name, w.last_name), open_link(w)) for w in items if w.username]
    return (text, K.unanswered(links)), (text, K.unanswered(safe))


async def stats(svc: Services, period: str) -> Screen:
    s = await svc.stats.collect(period)
    text = T.stats(period, s.incoming, s.outgoing, s.top, s.buckets, s.deleted, s.edited, s.autoreplies, s.purged,
                   s.unanswered_now)
    return text, K.stats(period)


async def backup(svc: Services) -> Screen:
    last = await svc.backup.last_backup()
    return (T.backup_screen(svc.prefs.backup_auto, svc.prefs.backup_time, fmt_ts(last, svc.prefs.zone)),
            K.backup(svc.prefs.backup_auto))


async def export_pick(svc: Services) -> Screen:
    items = await svc.contacts.recent(10)
    return T.export_pick_contact(), K.export_contacts([(c.user_id, svc.contacts.display(c)) for c in items])


async def settings(svc: Services) -> Screen:
    p = svc.prefs
    return (T.settings_screen(p.digest_times, p.unanswered_hours, p.cache_days, p.max_spam, p.spam_delay, p.tz,
                              p.notify_edits),
            K.settings(p.notify_edits))
