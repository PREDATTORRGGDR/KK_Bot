"""Owner's slash commands in the private chat with the bot. Everyone else gets silence."""
from __future__ import annotations

import logging

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import BotCommand, BotCommandScopeChat, BufferedInputFile, Message

from keykey import keyboards as K
from keykey import texts as T
from keykey.config import Config
from keykey.container import Services
from keykey.handlers import screens as S
from keykey.handlers.inline_commands import add_note, add_reminder, check_template_name, reset_contact, set_tag
from keykey.handlers.menu import send_screen, send_unanswered
from keykey.services.contacts import normalize_tag
from keykey.services.export import FORMATS
from keykey.services.modes import MODES, parse_range
from keykey.services.stats import PERIODS
from keykey.tags import TAG_REGISTRY
from keykey.utils import fmt_ts, now_ts, reply_owner, safe_handler

logger = logging.getLogger("keykey.owner")

BACK_TO_MENU = K.only_back("menu")

BOT_COMMANDS = [
    ("menu", "главное меню"), ("help", "шпаргалка"), ("guide", "гайд по всем функциям"), ("short_guide", "все команды одним сообщением"),
    ("status", "подключение и права"),
    ("remind", "напомнить мне"), ("reminders", "мои напоминания"), ("dnd", "не беспокоить"), ("contact", "переслать контакт"), ("templates", "заготовки текстов"),
    ("mode", "режим автоответчика"), ("show_reply", "тексты автоответов"), ("set_reply", "текст автоответа"),
    ("set_cooldown", "период автоответа"), ("schedule", "расписание режимов"),
    ("unanswered", "неотвеченные чаты"), ("set_unanswered", "порог неотвеченных"),
    ("stats", "статистика"), ("search", "поиск по архиву"), ("export", "экспорт чата"),
    ("backup", "бэкапы чатов"), ("db_backup", "копия базы сейчас"), ("info", "всё о контакте"),
    ("card", "карточка контакта"), ("mute", "мут контакта"), ("block", "в чёрный список"),
]

# DM versions of tag commands: /mute @user, /unmute 123 … generated from the registry (latin words).
DM_TAG_COMMANDS: dict[str, tuple[str, bool]] = {}
for _tag, _b in TAG_REGISTRY.items():
    DM_TAG_COMMANDS.update({w: (_tag, True) for w in _b.set_cmds if w.isascii()})
    DM_TAG_COMMANDS.update({w: (_tag, False) for w in _b.unset_cmds if w.isascii()})


async def set_owner_commands(bot: Bot, config: Config) -> None:
    """Command menu visible only in the owner's chat."""
    try:
        await bot.set_my_commands([BotCommand(command=c, description=d) for c, d in BOT_COMMANDS],
                                  scope=BotCommandScopeChat(chat_id=config.owner_id))
    except Exception:
        logger.exception("set_my_commands failed")


def get_router(config: Config) -> Router:
    router = Router(name="owner")
    router.message.filter(F.chat.type == "private", F.from_user.id == config.owner_id)

    async def target(svc: Services, args: str) -> tuple[int | None, str]:
        """First arg -> user id, rest -> remaining text."""
        parts = args.split(maxsplit=1)
        if not parts:
            return None, ""
        return await svc.contacts.resolve(parts[0]), (parts[1] if len(parts) > 1 else "")

    @router.message(Command("status"))
    @safe_handler
    async def cmd_status(message: Message, svc: Services) -> None:
        conns = [(c.is_enabled, c.can_reply, c.can_delete, c.can_delete_all) for c in await svc.connections.all()]
        mode, source = await svc.modes.effective_mode()
        total = await svc.db.fetchval("SELECT COUNT(*) FROM messages", default=0)
        chats = await svc.db.fetchval("SELECT COUNT(DISTINCT chat_id) FROM messages", default=0)
        last = fmt_ts(await svc.db.fetchval("SELECT MAX(date) FROM messages"), svc.prefs.zone)
        await reply_owner(message, T.status(conns, mode, source == "schedule", await svc.modes.cooldown_hours(),
                                            total, chats, last), reply_markup=BACK_TO_MENU)

    # ---------- «не беспокоить» / share a contact ----------

    @router.message(Command("dnd"))
    @safe_handler
    async def cmd_dnd(message: Message, command: CommandObject, svc: Services) -> None:
        arg = (command.args or "").strip().lower()
        if not arg:
            await send_screen(message, await S.dnd(svc))
            return
        if arg not in ("on", "off", "вкл", "выкл"):
            await reply_owner(message, T.dnd_bad())
            return
        await svc.dnd.set_on(arg in ("on", "вкл"))
        conn = await svc.connections.active()
        await reply_owner(message, T.dnd_set(svc.prefs.dnd_on, conn.rights() if conn else None))

    @router.message(Command("contact"))
    @safe_handler
    async def cmd_contact(message: Message, command: CommandObject, svc: Services) -> None:
        uid, _ = await target(svc, command.args or "")
        if uid is None:
            await reply_owner(message, T.contact_unknown())
            return
        try:
            hint = await svc.share.send(uid)
        except Exception:
            logger.exception("Share of %s failed", uid)
            hint = T.send_failed()
        await reply_owner(message, hint)

    # ---------- reminders ----------

    @router.message(Command("remind"))
    @safe_handler
    async def cmd_remind(message: Message, command: CommandObject, svc: Services) -> None:
        await reply_owner(message, await add_reminder(svc, None, command.args or "", message.reply_to_message))

    @router.message(Command("reminders"))
    @safe_handler
    async def cmd_reminders(message: Message, svc: Services) -> None:
        await send_screen(message, await S.reminders(svc))

    # ---------- guide ----------

    @router.message(Command("short_guide"))
    @safe_handler
    async def cmd_short_guide(message: Message) -> None:
        await send_screen(message, await S.short_guide())

    @router.message(Command("guide"))
    @safe_handler
    async def cmd_guide(message: Message) -> None:
        await send_screen(message, await S.guide())

    # ---------- «заготовки» ----------

    @router.message(Command("templates"))
    @safe_handler
    async def cmd_templates(message: Message, svc: Services) -> None:
        await send_screen(message, await S.templates(svc))

    @router.message(Command("template"))
    @safe_handler
    async def cmd_template(message: Message, command: CommandObject, svc: Services) -> None:
        parts = (command.args or "").split(maxsplit=1)  # the text keeps its line breaks
        if not parts:
            await send_screen(message, await S.templates(svc))
            return
        name, problem = check_template_name(parts[0])
        if name is None:
            await reply_owner(message, problem)
            return
        if len(parts) < 2:
            item = await svc.templates.get(name)
            if item is None:
                await reply_owner(message, T.template_usage())
            else:
                await send_screen(message, await S.template(svc, item.id))
            return
        text = parts[1].strip()
        if len(text) > T.TEMPLATE_TEXT_MAX:
            await reply_owner(message, T.template_usage())
        elif await svc.templates.save(name, text):
            await reply_owner(message, T.template_saved(name))
        else:
            await reply_owner(message, T.template_limit())

    # ---------- modes / autoreply ----------

    @router.message(Command("mode"))
    @safe_handler
    async def cmd_mode(message: Message, command: CommandObject, svc: Services) -> None:
        arg = (command.args or "").strip().lower()
        if not arg:
            mode, source = await svc.modes.effective_mode()
            await reply_owner(message, T.mode_now(mode, source == "schedule", await svc.modes.manual_mode()),
                              reply_markup=BACK_TO_MENU)
            return
        if arg not in MODES:
            await reply_owner(message, T.mode_unknown())
            return
        await svc.modes.set_mode(arg)
        text, enabled = await svc.modes.get_reply(arg)
        await reply_owner(message, T.mode_set(arg, not (enabled and text)))

    @router.message(Command("set_reply"))
    @safe_handler
    async def cmd_set_reply(message: Message, command: CommandObject, svc: Services) -> None:
        parts = (command.args or "").split(maxsplit=1)
        if len(parts) < 2 or parts[0].lower() not in MODES or parts[0].lower() == "off":
            await reply_owner(message, T.reply_bad())
            return
        await svc.modes.set_reply_text(parts[0].lower(), parts[1].strip())
        await reply_owner(message, T.reply_saved(parts[0].lower()))

    @router.message(Command("toggle_reply"))
    @safe_handler
    async def cmd_toggle_reply(message: Message, command: CommandObject, svc: Services) -> None:
        parts = (command.args or "").lower().split()
        if len(parts) != 2 or parts[0] not in MODES or parts[1] not in ("on", "off"):
            await reply_owner(message, T.toggle_bad())
            return
        await svc.modes.set_reply_enabled(parts[0], parts[1] == "on")
        await reply_owner(message, T.reply_toggled(parts[0], parts[1] == "on"))

    @router.message(Command("show_reply"))
    @safe_handler
    async def cmd_show_reply(message: Message, svc: Services) -> None:
        await send_screen(message, await S.reply(svc))

    @router.message(Command("set_cooldown"))
    @safe_handler
    async def cmd_set_cooldown(message: Message, command: CommandObject, svc: Services) -> None:
        try:
            hours = float((command.args or "").replace(",", ".").strip())
            if not 0 <= hours <= 720:
                raise ValueError
        except ValueError:
            await reply_owner(message, T.cooldown_bad())
            return
        await svc.modes.set_cooldown_hours(hours)
        await reply_owner(message, T.cooldown_set(hours))

    @router.message(Command("schedule"))
    @safe_handler
    async def cmd_schedule(message: Message, command: CommandObject, svc: Services) -> None:
        args = (command.args or "").split()
        sub = args[0].lower() if args else ""
        if sub == "add":
            rng = parse_range(" ".join(args[2:])) if len(args) >= 3 else None
            if rng is None or args[1].lower() not in MODES:
                await reply_owner(message, T.schedule_bad())
                return
            rule_id = await svc.modes.add_rule(args[1].lower(), *rng)
            await reply_owner(message, T.schedule_added(rule_id, args[1].lower(), *rng))
        elif sub == "del" and len(args) == 2 and args[1].isdigit():
            await reply_owner(message, T.schedule_deleted(int(args[1]), await svc.modes.delete_rule(int(args[1]))))
        elif sub == "clear":
            await svc.modes.clear_rules()
            await reply_owner(message, T.schedule_cleared())
        elif sub in ("on", "off"):
            await svc.modes.set_schedule_enabled(sub == "on")
            await reply_owner(message, T.schedule_toggled(sub == "on"))
        elif sub:
            await reply_owner(message, T.schedule_bad())
        else:
            await send_screen(message, await S.schedule(svc))

    # ---------- blacklist ----------

    @router.message(Command("block"))
    @safe_handler
    async def cmd_block(message: Message, command: CommandObject, svc: Services) -> None:
        uid, _ = await target(svc, command.args or "")
        if uid is None:
            await reply_owner(message, T.block_bad())
            return
        await svc.db.execute("INSERT OR IGNORE INTO blacklist (user_id, created_at) VALUES (?, ?)", (uid, now_ts()))
        await reply_owner(message, T.blocked(uid))

    @router.message(Command("unblock"))
    @safe_handler
    async def cmd_unblock(message: Message, command: CommandObject, svc: Services) -> None:
        uid, _ = await target(svc, command.args or "")
        if uid is None:
            await reply_owner(message, T.block_bad())
            return
        existed = await svc.db.execute("DELETE FROM blacklist WHERE user_id = ?", (uid,)) > 0
        await reply_owner(message, T.unblocked(uid, existed))

    @router.message(Command("blacklist"))
    @safe_handler
    async def cmd_blacklist(message: Message, svc: Services) -> None:
        rows = await svc.db.fetchall(
            "SELECT b.user_id, c.first_name, c.last_name, c.username FROM blacklist b "
            "LEFT JOIN contacts c ON c.user_id = b.user_id ORDER BY b.created_at DESC")
        await reply_owner(message, T.blacklist(
            [T.person(r["first_name"], r["last_name"], r["username"], r["user_id"]) for r in rows]),
            reply_markup=BACK_TO_MENU)

    # ---------- contacts (DM versions of chat commands) ----------

    @router.message(Command(*DM_TAG_COMMANDS.keys()))
    @safe_handler
    async def cmd_dm_tag(message: Message, command: CommandObject, svc: Services) -> None:
        uid, _ = await target(svc, command.args or "")
        if uid is None:
            await reply_owner(message, T.contact_unknown())
            return
        tag, on = DM_TAG_COMMANDS[command.command.lower()]
        await reply_owner(message, (await set_tag(svc, uid, tag, on))[1])

    @router.message(Command("tag", "untag"))
    @safe_handler
    async def cmd_dm_custom_tag(message: Message, command: CommandObject, svc: Services) -> None:
        uid, rest = await target(svc, command.args or "")
        if uid is None:
            await reply_owner(message, T.contact_unknown())
            return
        tag = normalize_tag(rest)
        if tag is None:
            await reply_owner(message, T.tag_bad())
            return
        await reply_owner(message, (await set_tag(svc, uid, tag, command.command.lower() == "tag"))[1])

    @router.message(Command("note"))
    @safe_handler
    async def cmd_note(message: Message, command: CommandObject, svc: Services) -> None:
        uid, rest = await target(svc, command.args or "")
        if uid is None:
            await reply_owner(message, T.contact_unknown())
            return
        await reply_owner(message, await add_note(svc, uid, rest))

    @router.message(Command("card"))
    @safe_handler
    async def cmd_card(message: Message, command: CommandObject, svc: Services) -> None:
        uid, _ = await target(svc, command.args or "")
        if uid is None:
            await reply_owner(message, T.contact_unknown())
            return
        await send_screen(message, await S.card(svc, uid))

    @router.message(Command("info", "dox"))
    @safe_handler
    async def cmd_info(message: Message, command: CommandObject, svc: Services) -> None:
        uid, _ = await target(svc, command.args or "")
        if uid is None:
            await reply_owner(message, T.contact_unknown())
            return
        await send_screen(message, await S.info(svc, uid))

    @router.message(Command("reset"))
    @safe_handler
    async def cmd_reset(message: Message, command: CommandObject, svc: Services) -> None:
        uid, _ = await target(svc, command.args or "")
        if uid is None:
            await reply_owner(message, T.contact_unknown())
            return
        await reply_owner(message, await reset_contact(svc, uid))

    # ---------- unanswered / stats / search ----------

    @router.message(Command("unanswered"))
    @safe_handler
    async def cmd_unanswered(message: Message, svc: Services) -> None:
        await send_unanswered(message, svc)

    @router.message(Command("set_unanswered"))
    @safe_handler
    async def cmd_set_unanswered(message: Message, command: CommandObject, svc: Services) -> None:
        try:
            hours = float((command.args or "").replace(",", ".").strip())
            if not 1 <= hours <= 168:
                raise ValueError
        except ValueError:
            await reply_owner(message, T.unanswered_bad())
            return
        await svc.prefs.set_unanswered_hours(hours)
        await reply_owner(message, T.unanswered_set(hours))

    @router.message(Command("stats"))
    @safe_handler
    async def cmd_stats(message: Message, command: CommandObject, svc: Services) -> None:
        period = (command.args or "today").strip().lower()
        if period not in PERIODS:
            await reply_owner(message, T.stats_bad())
            return
        await send_screen(message, await S.stats(svc, period))

    @router.message(Command("search"))
    @safe_handler
    async def cmd_search(message: Message, command: CommandObject, svc: Services) -> None:
        query = (command.args or "").strip()
        if not query:
            await reply_owner(message, T.search_bad())
            return
        tz = svc.prefs.zone
        rows = await svc.export.search(query)
        await reply_owner(message, T.search(query, [
            (T.person(r["first_name"], r["last_name"], r["username"]), fmt_ts(r["date"], tz), r["text"] or "",
             bool(r["deleted_at"])) for r in rows]), reply_markup=BACK_TO_MENU)

    # ---------- export / backup ----------

    @router.message(Command("export"))
    @safe_handler
    async def cmd_export(message: Message, command: CommandObject, svc: Services) -> None:
        args = (command.args or "").split()
        if not args:
            await send_screen(message, await S.export_pick(svc))
            return
        uid = await svc.contacts.resolve(args[0])
        fmt = args[1].lower() if len(args) > 1 else "html"
        if uid is None or fmt not in FORMATS:
            await reply_owner(message, T.export_bad())
            return
        result = await svc.export.export_chat(uid, fmt)
        if result is None:
            await reply_owner(message, T.export_empty())
            return
        data, filename, count = result
        label = (await svc.contacts.get(uid)).label
        await message.answer_document(BufferedInputFile(data, filename), caption=T.export_caption(label, count, fmt))

    @router.message(Command("backup"))
    @safe_handler
    async def cmd_backup(message: Message, svc: Services) -> None:
        await send_screen(message, await S.backups(svc))

    @router.message(Command("db_backup"))
    @safe_handler
    async def cmd_db_backup(message: Message, svc: Services) -> None:
        try:
            await svc.db_backup.run()
        except Exception:
            logger.exception("Database backup failed")
            await reply_owner(message, T.db_backup_failed())

    @router.message(F.text.startswith("/"))
    @safe_handler
    async def cmd_unknown(message: Message) -> None:
        await reply_owner(message, T.unknown_cmd())

    return router
