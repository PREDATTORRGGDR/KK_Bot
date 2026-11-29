"""Owner's private chat with the bot: settings and control commands. Everyone else is ignored."""
from __future__ import annotations

import logging

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import BotCommand, BotCommandScopeChat, Message

from keykey.config import Config
from keykey.db import Database
from keykey.services.connections import ConnectionService
from keykey.services.modes import MODES, ModesService, parse_range
from keykey.utils import esc, fmt_ts, now_ts, reply_owner, safe_handler, user_label, yes_no

logger = logging.getLogger("keykey.owner")

MODE_TITLES = {"work": "работа", "sleep": "сон", "busy": "занят", "off": "выключен"}

HELP = """<b>Автоответчик</b>
/mode [work|sleep|busy|off] — текущий режим / сменить
/set_reply &lt;режим&gt; &lt;текст&gt; — текст автоответа
/toggle_reply &lt;режим&gt; on|off — вкл/выкл ответ режима
/show_reply — тексты всех режимов
/set_cooldown &lt;часы&gt; — один ответ человеку за период (сейчас {cooldown} ч)
/schedule — расписание режимов:
  /schedule add sleep 00:00-08:00
  /schedule del &lt;id&gt; · /schedule clear · /schedule on|off

<b>Чёрный список</b> (без автоответа)
/block &lt;user_id|@username&gt; · /unblock &lt;…&gt; · /blacklist

<b>Прочее</b>
/status — подключение, права, режим, архив
/help — эта справка"""

BOT_COMMANDS = [
    ("status", "подключение и права"),
    ("mode", "режим автоответчика"),
    ("show_reply", "тексты автоответов"),
    ("set_reply", "задать текст автоответа"),
    ("toggle_reply", "вкл/выкл ответ режима"),
    ("set_cooldown", "период между ответами"),
    ("schedule", "расписание режимов"),
    ("block", "в чёрный список"),
    ("unblock", "убрать из чёрного списка"),
    ("blacklist", "чёрный список"),
    ("help", "справка"),
]


async def set_owner_commands(bot: Bot, config: Config) -> None:
    """Command menu visible only in the owner's chat."""
    try:
        await bot.set_my_commands(
            [BotCommand(command=c, description=d) for c, d in BOT_COMMANDS],
            scope=BotCommandScopeChat(chat_id=config.owner_id),
        )
    except Exception:
        logger.exception("set_my_commands failed")


async def resolve_user(db: Database, arg: str) -> int | None:
    """'123456' or '@username' (from the archive) -> user id."""
    arg = arg.strip()
    if arg.lstrip("-").isdigit():
        return int(arg)
    if arg.startswith("@") and len(arg) > 1:
        return await db.fetchval("SELECT user_id FROM contacts WHERE username = ? COLLATE NOCASE", (arg[1:],))
    return None


def mode_name(mode: str) -> str:
    return f"<b>{mode}</b> ({MODE_TITLES.get(mode, mode)})"


def get_router(config: Config) -> Router:
    router = Router(name="owner")
    router.message.filter(F.chat.type == "private", F.from_user.id == config.owner_id)
    router.callback_query.filter(F.from_user.id == config.owner_id)

    @router.message(CommandStart())
    @safe_handler
    async def cmd_start(message: Message, connections: ConnectionService, modes: ModesService) -> None:
        conns = [c for c in await connections.all() if c.is_enabled]
        mode, source = await modes.effective_mode()
        link = "подключён ✅" if conns else "не подключён ❌ (Настройки → Telegram Business → Чат-боты)"
        await reply_owner(
            message,
            "привет! Я keykey — твой личный менеджер-бот.\n"
            "Архивирую переписку, ловлю удалённые и изменённые сообщения, отвечаю, пока тебя нет.\n\n"
            f"Business: {link}\nРежим: {mode_name(mode)}{' по расписанию' if source == 'schedule' else ''}\n\n"
            "Справка: /help",
        )

    @router.message(Command("help"))
    @safe_handler
    async def cmd_help(message: Message, modes: ModesService) -> None:
        await reply_owner(message, "\n" + HELP.format(cooldown=f"{await modes.cooldown_hours():g}"))

    @router.message(Command("status"))
    @safe_handler
    async def cmd_status(message: Message, db: Database, connections: ConnectionService, modes: ModesService) -> None:
        tz = config.zone
        lines = ["📊 статус"]
        conns = await connections.all()
        if not conns:
            lines.append("Business: нет подключений")
        for c in conns:
            lines.append(
                f"Business {'активно' if c.is_enabled else 'выключено'}: отвечать {yes_no(c.can_reply)} · "
                f"удалять {yes_no(c.can_delete)}"
            )
        mode, source = await modes.effective_mode()
        lines.append(f"Режим: {mode_name(mode)} ({'расписание' if source == 'schedule' else 'вручную'})")
        lines.append(f"Период автоответа: {await modes.cooldown_hours():g} ч")
        total = await db.fetchval("SELECT COUNT(*) FROM messages", default=0)
        chats = await db.fetchval("SELECT COUNT(DISTINCT chat_id) FROM messages", default=0)
        last = await db.fetchval("SELECT MAX(date) FROM messages")
        lines.append(f"Архив: {total} сообщений в {chats} чатах, последнее {fmt_ts(last, tz)}")
        await reply_owner(message, "\n".join(lines))

    # ---------- modes ----------

    @router.message(Command("mode"))
    @safe_handler
    async def cmd_mode(message: Message, command: CommandObject, modes: ModesService) -> None:
        arg = (command.args or "").strip().lower()
        if not arg:
            mode, source = await modes.effective_mode()
            manual = await modes.manual_mode()
            extra = f"\nВручную выбран: {mode_name(manual)}, но сейчас действует расписание." if source == "schedule" else ""
            await reply_owner(message, f"режим: {mode_name(mode)}{extra}\nДоступно: {', '.join(MODES)}\nПример: /mode sleep")
            return
        if arg not in MODES:
            await reply_owner(message, f"нет режима «{esc(arg)}». Доступно: {', '.join(MODES)}")
            return
        await modes.set_mode(arg)
        text, enabled = await modes.get_reply(arg)
        warn = "" if arg == "off" or (enabled and text) else "\n⚠️ У этого режима ответ выключен или пуст."
        await reply_owner(message, f"режим: {mode_name(arg)}. Действует до начала следующего окна расписания.{warn}")

    @router.message(Command("set_reply"))
    @safe_handler
    async def cmd_set_reply(message: Message, command: CommandObject, modes: ModesService) -> None:
        parts = (command.args or "").split(maxsplit=1)
        if len(parts) < 2 or parts[0].lower() not in MODES or parts[0].lower() == "off":
            await reply_owner(message, "формат: /set_reply &lt;work|sleep|busy&gt; &lt;текст&gt;")
            return
        mode, text = parts[0].lower(), parts[1].strip()
        await modes.set_reply_text(mode, text)
        await reply_owner(message, f"текст для {mode_name(mode)} сохранён:\n<blockquote>{esc(text)}</blockquote>")

    @router.message(Command("toggle_reply"))
    @safe_handler
    async def cmd_toggle_reply(message: Message, command: CommandObject, modes: ModesService) -> None:
        parts = (command.args or "").lower().split()
        if len(parts) != 2 or parts[0] not in MODES or parts[1] not in ("on", "off"):
            await reply_owner(message, "формат: /toggle_reply &lt;режим&gt; on|off")
            return
        await modes.set_reply_enabled(parts[0], parts[1] == "on")
        await reply_owner(message, f"ответ режима {mode_name(parts[0])}: {'включён ✅' if parts[1] == 'on' else 'выключен ❌'}")

    @router.message(Command("show_reply"))
    @safe_handler
    async def cmd_show_reply(message: Message, modes: ModesService) -> None:
        current, _ = await modes.effective_mode()
        lines = ["тексты автоответов:"]
        for mode, text, enabled in await modes.all_replies():
            mark = "👉 " if mode == current else ""
            body = f"<blockquote>{esc(text)}</blockquote>" if text else " <i>(пусто)</i>"
            lines.append(f"\n{mark}{mode_name(mode)} {yes_no(enabled)}{body}")
        lines.append(f"\nПериод: {await modes.cooldown_hours():g} ч на человека")
        await reply_owner(message, "\n".join(lines))

    @router.message(Command("set_cooldown"))
    @safe_handler
    async def cmd_set_cooldown(message: Message, command: CommandObject, modes: ModesService) -> None:
        try:
            hours = float((command.args or "").replace(",", ".").strip())
            if not 0 <= hours <= 24 * 30:
                raise ValueError
        except ValueError:
            await reply_owner(message, "формат: /set_cooldown &lt;часы&gt;, от 0 до 720. Пример: /set_cooldown 24")
            return
        await modes.set_cooldown_hours(hours)
        await reply_owner(message, f"автоответ одному человеку не чаще раза в {hours:g} ч")

    @router.message(Command("schedule"))
    @safe_handler
    async def cmd_schedule(message: Message, command: CommandObject, modes: ModesService) -> None:
        args = (command.args or "").split()
        sub = args[0].lower() if args else ""
        if sub == "add":
            rng = parse_range(" ".join(args[2:])) if len(args) >= 3 else None
            if len(args) < 3 or args[1].lower() not in MODES or rng is None:
                await reply_owner(message, "формат: /schedule add &lt;режим&gt; ЧЧ:ММ-ЧЧ:ММ\nПример: /schedule add sleep 00:00-08:00")
                return
            rule_id = await modes.add_rule(args[1].lower(), *rng)
            await reply_owner(message, f"правило #{rule_id}: {mode_name(args[1].lower())} {rng[0]}–{rng[1]}")
            return
        if sub == "del" and len(args) == 2 and args[1].isdigit():
            ok = await modes.delete_rule(int(args[1]))
            await reply_owner(message, f"правило #{args[1]} {'удалено' if ok else 'не найдено'}")
            return
        if sub == "clear":
            await modes.clear_rules()
            await reply_owner(message, "расписание очищено")
            return
        if sub in ("on", "off"):
            await modes.set_schedule_enabled(sub == "on")
            await reply_owner(message, f"расписание {'включено ✅' if sub == 'on' else 'выключено ❌'}")
            return
        rules = await modes.rules()
        enabled = await modes.schedule_enabled()
        lines = [f"расписание {'включено ✅' if enabled else 'выключено ❌'} ({esc(config.tz)})"]
        lines += [f"#{r.id}: {mode_name(r.mode)} {r.start}–{r.end}" for r in rules] or ["правил нет"]
        lines.append(
            "\n/schedule add sleep 00:00-08:00 — добавить\n/schedule del &lt;id&gt; · /schedule clear · /schedule on|off\n"
            "Ручной /mode действует до начала следующего окна."
        )
        await reply_owner(message, "\n".join(lines))

    # ---------- blacklist ----------

    @router.message(Command("block"))
    @safe_handler
    async def cmd_block(message: Message, command: CommandObject, db: Database) -> None:
        user_id = await resolve_user(db, command.args or "")
        if user_id is None:
            await reply_owner(message, "формат: /block &lt;user_id|@username&gt; (username ищется в архиве)")
            return
        await db.execute("INSERT OR IGNORE INTO blacklist (user_id, created_at) VALUES (?, ?)", (user_id, now_ts()))
        await reply_owner(message, f"<code>{user_id}</code> в чёрном списке: автоответов не будет")

    @router.message(Command("unblock"))
    @safe_handler
    async def cmd_unblock(message: Message, command: CommandObject, db: Database) -> None:
        user_id = await resolve_user(db, command.args or "")
        if user_id is None:
            await reply_owner(message, "формат: /unblock &lt;user_id|@username&gt;")
            return
        ok = await db.execute("DELETE FROM blacklist WHERE user_id = ?", (user_id,))
        await reply_owner(message, f"<code>{user_id}</code> {'убран из чёрного списка' if ok else 'не был в списке'}")

    @router.message(Command("blacklist"))
    @safe_handler
    async def cmd_blacklist(message: Message, db: Database) -> None:
        rows = await db.fetchall(
            "SELECT b.user_id, c.first_name, c.last_name, c.username FROM blacklist b "
            "LEFT JOIN contacts c ON c.user_id = b.user_id ORDER BY b.created_at DESC"
        )
        if not rows:
            await reply_owner(message, "чёрный список пуст")
            return
        lines = ["чёрный список:"] + [
            "• " + user_label(r["user_id"], r["first_name"], r["last_name"], r["username"]) for r in rows
        ]
        await reply_owner(message, "\n".join(lines))

    return router
