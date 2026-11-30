"""Screen renderers: each returns (text, keyboard). Texts from texts.py, keyboards from keyboards.py."""
from __future__ import annotations

from aiogram.types import InlineKeyboardMarkup

from keykey import keyboards as K
from keykey import texts as T
from keykey.container import Services
from keykey.services.unanswered import Waiting
from keykey.utils import fmt_ts, full_name

Screen = tuple[str, InlineKeyboardMarkup]

NOTIFY_SWITCHES = (("deleted", False), ("edited", False), ("deleted", True), ("edited", True))


def open_link(w: Waiting) -> str:
    return f"https://t.me/{w.username}" if w.username else f"tg://user?id={w.chat_id}"


async def start(svc: Services) -> Screen:
    connected = await svc.connections.active() is not None
    return T.start(connected), K.start(connected)


async def connect(svc: Services) -> Screen:
    return T.connect_howto(), K.connect()


async def menu(svc: Services) -> Screen:
    mode, source = await svc.modes.effective_mode()
    conn = await svc.connections.active()
    text = T.menu_card(mode, source == "schedule", svc.prefs.autoreply_on, await svc.unanswered.count(),
                       conn.rights() if conn else None, svc.prefs.dnd_on)
    return text, K.menu(svc.prefs.dnd_on)


async def dnd(svc: Services) -> Screen:
    conn = await svc.connections.active()
    passed = [c.name for c in await svc.contacts.tagged("pass")]
    text = T.dnd_screen(svc.prefs.dnd_on, svc.prefs.dnd_text, passed, conn.rights() if conn else None)
    return text, K.dnd(svc.prefs.dnd_on)


async def dnd_exceptions(svc: Services) -> Screen:
    """Everyone already let through, then the recent contacts."""
    passed = await svc.contacts.tagged("pass")
    seen = {c.user_id for c in passed}
    recent = [c for c in await svc.contacts.recent(10) if c.user_id not in seen]
    items = [(c.user_id, svc.contacts.display(c), c.user_id in seen) for c in (passed + recent)[:30]]
    return T.dnd_exceptions(), K.dnd_exceptions(items)


async def guide(page: str = "") -> Screen:
    return T.guide(page), K.guide(page)


async def short_guide() -> Screen:
    return T.short_guide(), K.short_guide()


async def reminders(svc: Services) -> Screen:
    items = await svc.reminders.all()
    rows = []
    for r in items:
        name = (await svc.contacts.get(r.chat_id)).name if r.chat_id else ""
        rows.append((fmt_ts(r.due_at, svc.prefs.zone), name, r.text or r.quote or ""))
    return T.reminders_screen(rows), K.reminders([r.id for r in items])


async def templates(svc: Services) -> Screen:
    items = await svc.templates.all()
    return (T.templates_screen([(t.name, t.text) for t in items]),
            K.templates([(t.id, t.name) for t in items]))


async def template(svc: Services, template_id: int) -> Screen:
    item = await svc.templates.by_id(template_id)
    if item is None:
        return await templates(svc)
    return T.template_screen(item.name, item.text), K.template(item.id)


async def help_main(svc: Services) -> Screen:
    return T.help_main(), K.help_main()


async def help_block(svc: Services, key: str) -> Screen:
    if key not in T.HELP_BLOCKS:
        return await help_main(svc)
    return T.help_block(key), K.only_back("help")


async def modes(svc: Services) -> Screen:
    mode, source = await svc.modes.effective_mode()
    return T.modes_screen(mode, source == "schedule", svc.prefs.autoreply_on), K.modes(mode)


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
            K.reply(replies, svc.prefs.autoreply_on, T.long_replies(replies)))


async def reply_full(svc: Services, mode: str) -> Screen:
    text, _ = await svc.modes.get_reply(mode)
    if not text:
        return await reply(svc)
    return T.reply_full(mode, text), K.reply_full(mode)


async def contacts(svc: Services) -> Screen:
    items = await svc.contacts.recent(10)
    rows = []
    for c in items:
        tags = await svc.contacts.tags_line(c.user_id)
        if await svc.backup.enabled(c.user_id):
            tags = f"💾 {tags}"
        rows.append((T.person(c.first_name, c.last_name, c.username), tags))
    return T.contacts_screen(rows), K.contacts([(c.user_id, svc.contacts.display(c)) for c in items])


async def card(svc: Services, uid: int) -> Screen:
    backup_on = await svc.backup.enabled(uid)
    markup = K.card(uid, await svc.contacts.tags(uid), backup_on, await svc.backup.count(uid) > 0)
    return await svc.contacts.card_text(uid), markup


async def info(svc: Services, uid: int) -> Screen:
    return await svc.contacts.info_text(uid), K.info(uid)


async def backups(svc: Services) -> Screen:
    rows = await svc.backup.chats()
    items = [(r["chat_id"], full_name(r["first_name"], r["last_name"]), r["n"], bool(r["enabled"])) for r in rows[:20]]
    return (T.backups_screen([(name, n, on) for _, name, n, on in items]),
            K.backups([(uid, name) for uid, name, _, _ in items]))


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
    return text, K.stats(period)


async def export_pick(svc: Services) -> Screen:
    items = await svc.contacts.recent(10)
    return T.export_pick_contact(), K.export_contacts([(c.user_id, svc.contacts.display(c)) for c in items])


async def settings(svc: Services) -> Screen:
    p = svc.prefs
    text = T.settings_screen(p.digest_times, p.unanswered_hours, p.cache_days, p.max_spam, p.spam_delay, p.tz,
                             p.backup_time if p.backup_auto else None)
    return text, K.settings(p.backup_auto)


async def notifications(svc: Services) -> Screen:
    state = [(event, own, svc.prefs.notify(event, own)) for event, own in NOTIFY_SWITCHES]
    return T.notifications_screen(), K.notifications(state)
