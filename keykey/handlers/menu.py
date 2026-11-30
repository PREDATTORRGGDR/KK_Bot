"""Owner's button interface: /start, /menu, /help, every inline button and step-by-step input.
Buttons edit the same message (edit_message_text) instead of sending new ones."""
from __future__ import annotations

import logging
from typing import Awaitable, Callable

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import BufferedInputFile, CallbackQuery, InlineKeyboardMarkup, Message

from keykey import keyboards as K
from keykey import texts as T
from keykey.config import Config
from keykey.container import Services
from keykey.handlers import screens as S
from keykey.handlers.inline_commands import add_note, check_template_name, reset_contact, set_tag
from keykey.keyboards import CB, SEP
from keykey.prefs import parse_times, valid_tz
from keykey.services.export import FORMATS
from keykey.services.modes import MODES
from keykey.services.stats import PERIODS
from keykey.utils import NO_PREVIEW, notify_owner, safe_handler

logger = logging.getLogger("keykey.menu")


class Input(StatesGroup):
    value = State()


# ───────── helpers ─────────

async def edit(cb: CallbackQuery, text: str, markup: InlineKeyboardMarkup | None) -> None:
    """Edit the panel message; ignore 'not modified'."""
    try:
        await cb.message.edit_text(text, reply_markup=markup, link_preview_options=NO_PREVIEW)
    except TelegramBadRequest as exc:
        if "not modified" not in str(exc):
            raise


async def edit_panel(svc: Services, chat_id: int, message_id: int, text: str,
                     markup: InlineKeyboardMarkup | None) -> None:
    try:
        await svc.bot.edit_message_text(text=text, chat_id=chat_id, message_id=message_id, reply_markup=markup,
                                        link_preview_options=NO_PREVIEW)
    except TelegramBadRequest as exc:
        if "not modified" not in str(exc):
            raise


async def send_screen(message: Message, screen: tuple[str, InlineKeyboardMarkup]) -> None:
    await message.answer(screen[0], reply_markup=screen[1], link_preview_options=NO_PREVIEW)


async def show_unanswered_edit(cb: CallbackQuery, svc: Services) -> None:
    full, safe = await S.unanswered(svc)
    try:
        await edit(cb, *full)
    except TelegramBadRequest as exc:  # tg://user links can be refused by the user's privacy settings
        if "BUTTON_USER" not in str(exc).upper():
            raise
        await edit(cb, *safe)


async def send_unanswered(message: Message, svc: Services) -> None:
    full, safe = await S.unanswered(svc)
    try:
        await message.answer(full[0], reply_markup=full[1])
    except TelegramBadRequest as exc:
        if "BUTTON_USER" not in str(exc).upper():
            raise
        await message.answer(safe[0], reply_markup=safe[1])


async def ask_input(cb: CallbackQuery, state: FSMContext, field: str, text: str, back_to: tuple[str, ...]) -> None:
    await state.set_state(Input.value)
    await state.update_data(field=field, panel=cb.message.message_id, back=list(back_to), pending=None)
    await edit(cb, text, K.cancel(back_to))


# ───────── callback actions ─────────

Action = Callable[[CallbackQuery, Services, list[str], FSMContext], Awaitable[str | None]]
ACTIONS: dict[str, Action] = {}


def action(name: str) -> Callable[[Action], Action]:
    def deco(fn: Action) -> Action:
        ACTIONS[name] = fn
        return fn
    return deco


@action("start")
async def a_start(cb, svc, v, state):
    await edit(cb, *await S.start(svc))


@action("connect")
async def a_connect(cb, svc, v, state):
    await edit(cb, *await S.connect(svc))


@action("menu")
async def a_menu(cb, svc, v, state):
    await edit(cb, *await S.menu(svc))


@action("help")
async def a_help(cb, svc, v, state):
    await edit(cb, *await S.help_main(svc))


@action("hb")
async def a_help_block(cb, svc, v, state):
    await edit(cb, *await S.help_block(svc, v[0]))


# «не беспокоить»

@action("dnd")
async def a_dnd(cb, svc, v, state):
    await edit(cb, *await S.dnd(svc))


@action("dnd_t")
async def a_dnd_toggle(cb, svc, v, state):
    await svc.dnd.set_on(not svc.prefs.dnd_on)
    await edit(cb, *await S.dnd(svc))
    return T.toast_dnd(svc.prefs.dnd_on)


@action("dnd_e")
async def a_dnd_edit(cb, svc, v, state):
    await ask_input(cb, state, "dnd", T.dnd_ask_text(), ("dnd",))


@action("dnd_x")
async def a_dnd_exceptions(cb, svc, v, state):
    await edit(cb, *await S.dnd_exceptions(svc))


@action("dnd_p")
async def a_dnd_pass(cb, svc, v, state):
    uid = int(v[0])
    await set_tag(svc, uid, "pass", "pass" not in await svc.contacts.tags(uid))
    await edit(cb, *await S.dnd_exceptions(svc))
    return T.toast_done()


# guide

@action("g")
async def a_guide(cb, svc, v, state):
    await edit(cb, *await S.guide(v[0] if v else ""))


@action("sg")
async def a_short_guide(cb, svc, v, state):
    await edit(cb, *await S.short_guide())


# reminders

@action("rem")
async def a_reminders(cb, svc, v, state):
    await state.clear()
    await edit(cb, *await S.reminders(svc))


@action("rem_d")
async def a_reminder_delete(cb, svc, v, state):
    await svc.reminders.delete(int(v[0]))
    await edit(cb, *await S.reminders(svc))


# «заготовки»

@action("tpl")
async def a_templates(cb, svc, v, state):
    await state.clear()
    await edit(cb, *await S.templates(svc))


@action("tpl_v")
async def a_template(cb, svc, v, state):
    await state.clear()
    await edit(cb, *await S.template(svc, int(v[0])))


@action("tpl_add")
async def a_template_add(cb, svc, v, state):
    if await svc.templates.full():
        return T.toast_template_limit()
    await ask_input(cb, state, "tpl_name", T.template_ask_name(), ("tpl",))


@action("tpl_e")
async def a_template_edit(cb, svc, v, state):
    item = await svc.templates.by_id(int(v[0]))
    if item is None:
        return T.toast_stale()
    await ask_input(cb, state, f"tpl_text{SEP}{item.name}", T.template_ask_text(item.name), ("tpl_v", v[0]))


@action("tpl_r")
async def a_template_rename(cb, svc, v, state):
    if await svc.templates.by_id(int(v[0])) is None:
        return T.toast_stale()
    await ask_input(cb, state, f"tpl_ren{SEP}{v[0]}", T.template_ask_name(), ("tpl_v", v[0]))


@action("tpl_d")
async def a_template_delete(cb, svc, v, state):
    item = await svc.templates.by_id(int(v[0]))
    if item is None:
        return T.toast_stale()
    await edit(cb, T.template_delete_confirm(item.name), K.template_delete(item.id))


@action("tpl_dy")
async def a_template_delete_yes(cb, svc, v, state):
    await svc.templates.delete(int(v[0]))
    await edit(cb, *await S.templates(svc))
    return T.toast_done()


# modes + schedule

@action("modes")
async def a_modes(cb, svc, v, state):
    await edit(cb, *await S.modes(svc))


@action("mode")
async def a_mode(cb, svc, v, state):
    if v[0] not in MODES:
        return T.toast_stale()
    await svc.modes.set_mode(v[0])
    await edit(cb, *await S.modes(svc))
    return T.toast_mode(v[0])


@action("sch")
async def a_sch(cb, svc, v, state):
    await edit(cb, *await S.schedule(svc))


@action("sch_t")
async def a_sch_toggle(cb, svc, v, state):
    await svc.modes.set_schedule_enabled(not await svc.modes.schedule_enabled())
    await edit(cb, *await S.schedule(svc))
    return T.toast_done()


@action("sch_d")
async def a_sch_del(cb, svc, v, state):
    await svc.modes.delete_rule(int(v[0]))
    await edit(cb, *await S.schedule(svc))
    return T.toast_done()


@action("sch_add")
async def a_sch_add(cb, svc, v, state):
    await edit(cb, T.schedule_pick_mode(), K.schedule_modes())


@action("sch_m")
async def a_sch_mode(cb, svc, v, state):
    await edit(cb, T.schedule_pick_start(v[0]), K.hours("sch_s", [v[0]], ("sch_add",)))


@action("sch_s")
async def a_sch_start(cb, svc, v, state):
    mode, start = v[0], f"{v[1]}:00"
    await edit(cb, T.schedule_pick_end(mode, start), K.hours("sch_e", [mode, v[1]], ("sch_m", mode)))


@action("sch_e")
async def a_sch_end(cb, svc, v, state):
    mode, start, end = v[0], f"{v[1]}:00", f"{v[2]}:00"
    if start == end or mode not in MODES:
        return T.toast_stale()
    await svc.modes.add_rule(mode, start, end)
    await edit(cb, *await S.schedule(svc))
    return T.toast_done()


# autoreply

@action("reply")
async def a_reply(cb, svc, v, state):
    await edit(cb, *await S.reply(svc))


@action("rp_t")
async def a_reply_toggle(cb, svc, v, state):
    _, enabled = await svc.modes.get_reply(v[0])
    await svc.modes.set_reply_enabled(v[0], not enabled)
    await edit(cb, *await S.reply(svc))
    return T.toast_done()


@action("rp_all")
async def a_reply_all(cb, svc, v, state):
    await svc.prefs.set_autoreply_on(not svc.prefs.autoreply_on)
    await edit(cb, *await S.reply(svc))
    return T.toast_done()


@action("cd")
async def a_cooldown(cb, svc, v, state):
    hours = await svc.modes.cooldown_hours()
    hours = 24.0 if v[0] == "24" else max(0.0, min(720.0, hours + float(v[0])))
    await svc.modes.set_cooldown_hours(hours)
    await edit(cb, *await S.reply(svc))
    return T.toast_done()


@action("rp_v")
async def a_reply_view(cb, svc, v, state):
    await edit(cb, *await S.reply_full(svc, v[0]))


@action("rp_edit")
async def a_reply_edit(cb, svc, v, state):
    await edit(cb, T.reply_pick_mode(), K.reply_modes())


@action("rp_m")
async def a_reply_mode(cb, svc, v, state):
    await ask_input(cb, state, f"reply{SEP}{v[0]}", T.reply_ask_text(v[0]), ("reply",))


# contacts

@action("contacts")
async def a_contacts(cb, svc, v, state):
    await state.clear()
    await edit(cb, *await S.contacts(svc))


@action("c_search")
async def a_search(cb, svc, v, state):
    await ask_input(cb, state, "search", T.search_prompt(), ("contacts",))


@action("ct")
async def a_card(cb, svc, v, state):
    await state.clear()
    await edit(cb, *await S.card(svc, int(v[0])))


@action("tg")
async def a_tag(cb, svc, v, state):
    uid, tag = int(v[0]), v[1]
    on = tag not in await svc.contacts.tags(uid)
    ok, _text = await set_tag(svc, uid, tag, on)
    await edit(cb, *await S.card(svc, uid))
    return T.toast_done() if ok else T.toast_need_rights()


@action("shr")
async def a_share(cb, svc, v, state):
    await cb.answer()
    try:
        hint = await svc.share.send(int(v[0]))
    except Exception:
        logger.exception("Share of %s failed", v[0])
        hint = T.send_failed()
    await notify_owner(svc.bot, svc.config, hint)
    return ""


@action("note")
async def a_note(cb, svc, v, state):
    name = (await svc.contacts.get(int(v[0]))).name
    await ask_input(cb, state, f"note{SEP}{v[0]}", T.note_prompt(name), ("ct", v[0]))


@action("rs")
async def a_reset(cb, svc, v, state):
    name = (await svc.contacts.get(int(v[0]))).name
    await edit(cb, T.reset_confirm(name), K.reset_confirm(int(v[0])))


@action("rs_y")
async def a_reset_yes(cb, svc, v, state):
    await reset_contact(svc, int(v[0]))
    await edit(cb, *await S.card(svc, int(v[0])))
    return T.toast_done()


# unanswered / stats

@action("un")
async def a_unanswered(cb, svc, v, state):
    await show_unanswered_edit(cb, svc)


@action("st")
async def a_stats(cb, svc, v, state):
    period = v[0] if v and v[0] in PERIODS else "today"
    await edit(cb, *await S.stats(svc, period))


# per-chat backup / info / export

@action("info")
async def a_info(cb, svc, v, state):
    await edit(cb, *await S.info(svc, int(v[0])))


@action("bkl")
async def a_backups(cb, svc, v, state):
    await edit(cb, *await S.backups(svc))


@action("bkt")
async def a_backup_toggle(cb, svc, v, state):
    uid = int(v[0])
    if await svc.backup.enabled(uid):
        await svc.backup.disable(uid)
        await edit(cb, *await S.card(svc, uid))
        return T.toast_backup_off()
    await cb.answer(T.toast_backup_on())  # copying the archive can take a while
    await svc.backup.enable(uid)
    await edit(cb, *await S.card(svc, uid))
    return ""


@action("bkd")
async def a_backup_download(cb, svc, v, state):
    await cb.answer(T.toast_backup_building())
    try:
        if await svc.backup.send(int(v[0])) is None:
            await notify_owner(svc.bot, svc.config, T.backup_empty())
    except Exception:
        logger.exception("Backup of %s failed", v[0])
        await notify_owner(svc.bot, svc.config, T.backup_failed())
    return ""


@action("ex")
async def a_export(cb, svc, v, state):
    await edit(cb, *await S.export_pick(svc))


@action("ex_c")
async def a_export_contact(cb, svc, v, state):
    uid = int(v[0])
    await edit(cb, T.export_pick_format((await svc.contacts.get(uid)).label), K.export_formats(uid))


@action("ex_f")
async def a_export_format(cb, svc, v, state):
    uid, fmt = int(v[0]), v[1]
    if fmt not in FORMATS:
        return T.toast_stale()
    contact = await svc.contacts.get(uid)
    result = await svc.export.export_chat(uid, fmt)
    if result is None:
        await edit(cb, T.export_empty(), K.only_back("ct", uid))
        return ""
    data, filename, count = result
    await svc.bot.send_document(svc.config.owner_id, BufferedInputFile(data, filename),
                                caption=T.export_caption(contact.label, count, fmt))
    await edit(cb, T.export_sent(contact.label), K.only_back("ct", uid))
    return T.toast_sent()


# settings

@action("settings")
async def a_settings(cb, svc, v, state):
    await state.clear()
    await edit(cb, *await S.settings(svc))


@action("set_in")
async def a_setting_input(cb, svc, v, state):
    if v[0] not in T.SETTING_PROMPTS:
        return T.toast_stale()
    await ask_input(cb, state, f"set{SEP}{v[0]}", T.setting_prompt(v[0]), ("settings",))


@action("un_h")
async def a_unanswered_hours(cb, svc, v, state):
    hours = max(1.0, min(168.0, svc.prefs.unanswered_hours + float(v[0])))
    await svc.prefs.set_unanswered_hours(hours)
    await edit(cb, *await S.settings(svc))
    return T.toast_done()


@action("dbt")
async def a_db_backup_toggle(cb, svc, v, state):
    on = not svc.prefs.backup_auto
    await svc.prefs.set_backup_auto(on)
    await edit(cb, *await S.settings(svc))
    return T.toast_db_backup(on)


@action("dbn")
async def a_db_backup_now(cb, svc, v, state):
    await cb.answer(T.toast_backup_building())
    try:
        await svc.db_backup.run()
    except Exception:
        logger.exception("Database backup failed")
        await notify_owner(svc.bot, svc.config, T.db_backup_failed())
    return ""


@action("ntf")
async def a_notifications(cb, svc, v, state):
    await edit(cb, *await S.notifications(svc))


@action("ntf_t")
async def a_notifications_toggle(cb, svc, v, state):
    event, own = v[0], v[1] == "1"
    if (event, own) not in S.NOTIFY_SWITCHES:
        return T.toast_stale()
    await svc.prefs.toggle_notify(event, own)
    await edit(cb, *await S.notifications(svc))
    return T.toast_done()


# buttons under notifications: the notification itself stays in the chat

@action("ncard")
async def a_notice_card(cb, svc, v, state):
    text, markup = await S.card(svc, int(v[0]))
    await svc.bot.send_message(svc.config.owner_id, text, reply_markup=markup, link_preview_options=NO_PREVIEW)


@action("nmute")
async def a_notice_mute(cb, svc, v, state):
    uid, notice_id, opened = int(v[0]), int(v[1]), v[2] == "1"
    on = "mute" not in await svc.contacts.tags(uid)
    ok, _text = await set_tag(svc, uid, "mute", on)
    if not ok:
        return T.toast_need_rights()
    row = await svc.notices.get(notice_id)
    markup = await svc.notices.keyboard(uid, notice_id, bool(row and row["expanded"]), opened)
    await cb.message.edit_reply_markup(reply_markup=markup)
    return T.toast_mute(on)


async def toggle_notice(cb: CallbackQuery, svc: Services, notice_id: int, opened: bool) -> str | None:
    """«Подробнее» / «Скрыть»: swap the two stored renderings inside the same message."""
    row = await svc.notices.get(notice_id)
    if row is None or not row["expanded"]:
        return T.toast_expired()
    text = row["expanded"] if opened else row["compact"]
    markup = await svc.notices.keyboard(row["chat_id"], notice_id, True, opened)
    if cb.message.text is None:  # media notification: the text lives in the caption
        await cb.message.edit_caption(caption=text, reply_markup=markup)
    else:
        await edit(cb, text, markup)
    return None


@action("nmore")
async def a_notice_more(cb, svc, v, state):
    return await toggle_notice(cb, svc, int(v[0]), True)


@action("nless")
async def a_notice_less(cb, svc, v, state):
    return await toggle_notice(cb, svc, int(v[0]), False)


@action("save")
async def a_save(cb, svc, v, state):
    data = await state.get_data()
    field, pending = data.get("field"), data.get("pending")
    await state.clear()
    if not field or pending is None:
        await edit(cb, *await S.menu(svc))
        return T.nothing_to_save()
    kind, _, arg = field.partition(SEP)
    if kind == "reply":
        await svc.modes.set_reply_text(arg, pending)
        await edit(cb, *await S.reply(svc))
    elif kind == "tpl_text":
        if not await svc.templates.save(arg, pending):
            await edit(cb, *await S.templates(svc))
            return T.toast_template_limit()
        item = await svc.templates.get(arg)
        await edit(cb, *await S.template(svc, item.id))
    elif kind == "tpl_ren":
        renamed = await svc.templates.rename(int(arg), pending)
        await edit(cb, *await S.template(svc, int(arg)))
        if not renamed:
            return T.toast_stale()
    elif kind == "dnd":
        await svc.prefs.set_dnd_text(pending)
        await edit(cb, *await S.dnd(svc))
    elif kind == "note":
        await add_note(svc, int(arg), pending)
        await edit(cb, *await S.card(svc, int(arg)))
    elif kind == "set":
        await apply_setting(svc, arg, pending)
        await edit(cb, *await S.settings(svc))
    return T.saved()


async def apply_setting(svc: Services, key: str, value: str) -> None:
    if key == "digest":
        await svc.prefs.set_digest_times(parse_times(value) or [])
    elif key == "cache":
        await svc.prefs.set_cache_days(int(value))
    elif key == "spam":
        await svc.prefs.set_max_spam(int(value))
    elif key == "spam_delay":
        await svc.prefs.set_spam_delay(float(value))
    elif key == "tz":
        await svc.prefs.set_tz(value)


def validate_setting(key: str, raw: str) -> str | None:
    """Normalized value or None if invalid."""
    raw = raw.strip()
    if key == "digest":
        times = parse_times(raw)
        return ", ".join(times) if times else None
    if key == "cache":
        return raw if raw.isdigit() and 1 <= int(raw) <= 3650 else None
    if key == "spam":
        return raw if raw.isdigit() and int(raw) <= 1_000_000 else None
    if key == "spam_delay":
        try:
            value = float(raw.replace(",", ".").rstrip("сs").strip())
        except ValueError:
            return None
        return f"{value:g}" if 0 <= value <= 3600 else None
    if key == "tz":
        return raw if valid_tz(raw) else None
    return None


# ───────── router ─────────

def get_router(config: Config) -> Router:
    router = Router(name="menu")
    router.message.filter(F.chat.type == "private", F.from_user.id == config.owner_id)
    router.callback_query.filter(F.from_user.id == config.owner_id)

    @router.message(CommandStart())
    @safe_handler
    async def cmd_start(message: Message, svc: Services, state: FSMContext) -> None:
        await state.clear()
        await send_screen(message, await S.start(svc))

    @router.message(Command("menu"))
    @safe_handler
    async def cmd_menu(message: Message, svc: Services, state: FSMContext) -> None:
        await state.clear()
        await send_screen(message, await S.menu(svc))

    @router.message(Command("help"))
    @safe_handler
    async def cmd_help(message: Message, svc: Services) -> None:
        await send_screen(message, await S.help_main(svc))

    @router.message(StateFilter(Input.value), F.text, ~F.text.startswith("/"))
    @safe_handler
    async def on_input(message: Message, svc: Services, state: FSMContext) -> None:
        data = await state.get_data()
        field: str = data.get("field", "")
        panel: int | None = data.get("panel")
        back_to = tuple(data.get("back") or ["menu"])
        raw = (message.text or "").strip()
        try:
            await message.delete()  # keep the chat clean: the panel shows the result
        except Exception:
            pass
        if panel is None:
            await state.clear()
            return
        chat_id = message.chat.id
        kind, _, arg = field.partition(SEP)

        if kind == "search":
            found = await svc.contacts.search(raw)
            markup = K.contacts([(c.user_id, svc.contacts.display(c)) for c in found], back_to="contacts",
                                backups=False)
            if found:
                await state.clear()
            await edit_panel(svc, chat_id, panel, T.search_results(raw, len(found)), markup)
            return
        if kind == "reply":
            if not raw or len(raw) > 4000:
                await edit_panel(svc, chat_id, panel, T.reply_ask_text(arg), K.cancel(back_to))
                return
            await state.update_data(pending=raw)
            await edit_panel(svc, chat_id, panel, T.reply_preview(arg, raw), K.confirm(back_to))
            return
        if kind in ("tpl_name", "tpl_ren"):
            name, problem = check_template_name(raw)
            other = await svc.templates.get(name) if name else None
            if other is not None and (kind == "tpl_name" or other.id != int(arg)):
                name, problem = None, T.template_exists(name)
            if name is None:
                await edit_panel(svc, chat_id, panel, T.template_ask_name(problem), K.cancel(back_to))
                return
            if kind == "tpl_name":  # step 2: the text
                await state.update_data(field=f"tpl_text{SEP}{name}")
                await edit_panel(svc, chat_id, panel, T.template_ask_text(name), K.cancel(back_to))
                return
            item = await svc.templates.by_id(int(arg))
            if item is None:
                await state.clear()
                return
            await state.update_data(pending=name)
            await edit_panel(svc, chat_id, panel, T.template_rename_preview(item.name, name), K.confirm(back_to))
            return
        if kind == "tpl_text":
            if not raw or len(raw) > T.TEMPLATE_TEXT_MAX:
                await edit_panel(svc, chat_id, panel, T.template_ask_text(arg), K.cancel(back_to))
                return
            await state.update_data(pending=raw)
            await edit_panel(svc, chat_id, panel, T.template_preview(arg, raw), K.confirm(back_to))
            return
        if kind == "dnd":
            if not raw or len(raw) > T.DND_TEXT_MAX:
                await edit_panel(svc, chat_id, panel, T.dnd_ask_text(), K.cancel(back_to))
                return
            await state.update_data(pending=raw)
            await edit_panel(svc, chat_id, panel, T.dnd_preview(raw), K.confirm(back_to))
            return
        if kind == "note":
            name = (await svc.contacts.get(int(arg))).name
            if not raw:
                await edit_panel(svc, chat_id, panel, T.note_prompt(name), K.cancel(back_to))
                return
            await state.update_data(pending=raw)
            await edit_panel(svc, chat_id, panel, T.note_preview(name, raw), K.confirm(back_to))
            return
        if kind == "set":
            value = validate_setting(arg, raw)
            if value is None:
                await edit_panel(svc, chat_id, panel, T.setting_invalid(arg), K.cancel(back_to))
                return
            await state.update_data(pending=value)
            await edit_panel(svc, chat_id, panel, T.setting_preview(arg, value), K.confirm(back_to))
            return
        await state.clear()

    @router.callback_query(CB.filter())
    @safe_handler
    async def on_button(cb: CallbackQuery, callback_data: CB, svc: Services, state: FSMContext) -> None:
        handler = ACTIONS.get(callback_data.a)
        values = callback_data.v.split(SEP) if callback_data.v else []
        toast: str | None = None
        try:
            if handler is None or cb.message is None:
                toast = T.toast_stale()
            else:
                keeps_input = ("save", "c_search", "rp_m", "note", "set_in", "dnd_e", "tpl_add", "tpl_e", "tpl_r",
                               "ncard", "nmute", "nmore", "nless")
                if callback_data.a not in keeps_input and await state.get_state():
                    await state.clear()  # any navigation cancels pending input
                toast = await handler(cb, svc, values, state)
        except Exception:
            logger.exception("Button %s failed", callback_data.a)
            toast = T.toast_stale()
        if toast != "":
            try:
                await cb.answer(toast or None)
            except Exception:
                pass

    @router.callback_query()
    @safe_handler
    async def on_stale(cb: CallbackQuery) -> None:
        await cb.answer(T.toast_stale())

    return router
