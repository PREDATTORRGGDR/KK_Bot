"""All user-facing texts of keykey. Edit wording here only (parse_mode=HTML).

Rules: header «🔑 keykey · <icon> <b>Title</b>», empty line between blocks, short phrases.
Icons: 🗑 deleted · ✏️ edited · ⭐ vip · 📥 unanswered · 📊 stats · 💾 backup · ⚙️ settings
       ✅ done · ⚠️ warning · ❌ error
"""
from __future__ import annotations

from typing import Iterable, Sequence

from keykey.utils import esc, full_name, truncate

BRAND = "🔑 keykey"
QUOTE_LIMIT = 1500


# ───────────────────────── basics ─────────────────────────

def head(icon: str, title: str) -> str:
    return f"{BRAND} · {icon} <b>{esc(title)}</b>"


def ok(text: str) -> str:
    return f"{BRAND} · ✅ {text}"


def warn(text: str) -> str:
    return f"{BRAND} · ⚠️ {text}"


def err(text: str) -> str:
    return f"{BRAND} · ❌ {text}"


def quote(text: str | None, limit: int = QUOTE_LIMIT) -> str:
    if not text:
        return "<i>без текста</i>"
    return f"<blockquote>{esc(truncate(text, limit))}</blockquote>"


def person(first: str | None, last: str | None = None, username: str | None = None,
           user_id: int | None = None) -> str:
    """'Имя (@username)' + optional <code>id</code>, escaped."""
    s = f"<b>{esc(full_name(first, last))}</b>"
    if username:
        s += f" (@{esc(username)})"
    if user_id is not None:
        s += f" · <code>{user_id}</code>"
    return s


def plain_name(first: str | None, last: str | None = None) -> str:
    return esc(full_name(first, last))


def waited(seconds: int) -> str:
    """Human duration: '3 ч 20 мин', '2 д 4 ч'."""
    minutes = max(0, seconds) // 60
    days, rem = divmod(minutes, 1440)
    hours, mins = divmod(rem, 60)
    if days:
        return f"{days} д {hours} ч"
    if hours:
        return f"{hours} ч {mins} мин"
    return f"{mins} мин"


MODE_ICON = {"work": "🟢", "sleep": "🌙", "busy": "🔴", "off": "⚪"}
MODE_TITLE = {"work": "работа", "sleep": "сон", "busy": "занят", "off": "выкл"}


def mode_label(mode: str) -> str:
    return f"{MODE_ICON.get(mode, '•')} {MODE_TITLE.get(mode, mode)}"


def on_off(flag: bool) -> str:
    return "вкл ✅" if flag else "выкл ❌"


MEDIA_TITLE = {
    "photo": "фото", "video": "видео", "animation": "GIF", "document": "файл", "audio": "аудио",
    "voice": "голосовое", "video_note": "кружок", "sticker": "стикер",
}


# ───────────────────────── buttons ─────────────────────────

BTN = {
    "menu": "📋 Меню", "help": "❓ Помощь", "settings": "⚙️ Настройки", "back": "‹ Назад",
    "connect": "🔌 Как подключить", "modes": "🌓 Режимы", "reply": "💬 Автоответ",
    "contacts": "🏷 Контакты и теги", "unanswered": "📥 Неотвеченные", "stats": "📊 Статистика",
    "backup": "💾 Бэкап и экспорт", "fun": "🎮 Фишки", "schedule": "🕒 Расписание",
    "sched_add": "➕ Добавить окно", "sched_on": "Расписание: вкл ✅", "sched_off": "Расписание: выкл ❌",
    "edit_text": "✏️ Изменить текст", "cd_minus": "−1 ч", "cd_plus": "+1 ч", "cd_24": "24 ч",
    "reply_on": "Автоответ: вкл ✅", "reply_off": "Автоответ: выкл ❌",
    "search": "🔎 Поиск по имени", "mute": "🔇 Мут", "quiet": "🤫 Тихо", "vip": "⭐ Вип", "ignore": "🚫 Игнор",
    "note": "📝 Заметка", "reset": "🧹 Сбросить", "reset_yes": "🧹 Да, сбросить",
    "open": "Открыть", "refresh": "🔄 Обновить",
    "today": "Сегодня", "week": "Неделя", "month": "Месяц", "all": "Всё",
    "backup_now": "💾 Сделать бэкап сейчас", "export": "📤 Экспорт чата",
    "backup_auto_on": "Автобэкап: вкл ✅", "backup_auto_off": "Автобэкап: выкл ❌", "backup_time": "🕓 Время автобэкапа",
    "save": "✅ Сохранить", "cancel": "‹ Отмена",
    "set_digest": "📥 Время дайджестов", "set_cache": "🗄 Хранение архива", "set_spam": "💬 Лимит .спам", "set_spam_delay": "⏱ Пауза .спам",
    "set_tz": "🌍 Часовой пояс", "un_minus": "Порог −1 ч", "un_plus": "Порог +1 ч",
    "edits_on": "Уведомления об изменениях: вкл ✅", "edits_off": "Уведомления об изменениях: выкл ❌",
    "help_contacts": "🔇 Контакты", "help_fun": "🎮 Фишки", "help_modes": "🌓 Режимы", "help_account": "📊 Учёт",
}


# ───────────────────────── start / menu / help ─────────────────────────

def start(connected: bool) -> str:
    text = (
        "🔑 <b>keykey</b>: твой личный менеджер\n\n"
        "Я слежу за твоими чатами, ловлю удалённые и изменённые сообщения, "
        "отвечаю за тебя, пока ты занят, и держу порядок в контактах."
    )
    if not connected:
        text += "\n\n⚠️ <b>Бизнес-аккаунт ещё не подключён</b>\n" + CONNECT_STEPS
    return text


CONNECT_STEPS = (
    "1. Настройки → <b>Telegram Business</b> → <b>Чат-боты</b>\n"
    "2. Введи username этого бота и выбери «Все личные чаты»\n"
    "3. Выдай права: отвечать, читать, удалять свои и <b>любые</b> сообщения"
)


def connect_howto() -> str:
    return (
        f"{head('🔌', 'Как подключить')}\n\n"
        "Нужен <b>Telegram Premium</b>.\n\n"
        f"{CONNECT_STEPS}\n\n"
        "После подключения я пришлю подтверждение с выданными правами."
    )


def menu_card(mode: str, by_schedule: bool, autoreply_on: bool, unanswered: int, archived: int,
              connected: bool, rights: dict[str, bool] | None) -> str:
    sched = " · по расписанию" if by_schedule else ""
    if connected and rights:
        r = (f"отвечать {'✅' if rights['reply'] else '❌'} · удалять свои {'✅' if rights['delete'] else '❌'} · "
             f"удалять любые {'✅' if rights['delete_all'] else '❌'}")
        biz = f"🔌 Бизнес: подключён\n🔐 Права: {r}"
    else:
        biz = "🔌 Бизнес: <b>не подключён</b>"
    return (
        f"{head('📋', 'Меню')}\n\n"
        f"🌓 Режим: <b>{mode_label(mode)}</b>{sched}\n"
        f"💬 Автоответ: {on_off(autoreply_on)}\n"
        f"📥 Неотвеченных: <b>{unanswered}</b>\n"
        f"🗄 В архиве: <b>{archived}</b> сообщений\n\n"
        f"{biz}"
    )


HELP_BLOCKS: dict[str, tuple[str, str, list[tuple[str, str, str]]]] = {
    # key: (icon, title, [(command, description, example)])
    "contacts": ("🔇", "Управление контактами", [
        (".мут / .mute", "удалять каждое новое сообщение человека (архив сохраняется)", ".мут"),
        (".размут / .unmute", "снять мут", ".размут"),
        (".тихо / .quiet", "без автоответа и пушей, архив тихо", ".тихо"),
        (".громко / .loud", "снять «тихо»", ".громко"),
        (".вип / .vip", "пуш на каждое сообщение", ".вип"),
        (".игнор / .ignore", "без автоответа, пуши остаются", ".игнор"),
        (".заметка / .note", "заметка к контакту", ".заметка должен 500"),
        (".тег / .tag", "свой тег", ".тег клиент"),
        (".снять / .untag", "убрать тег", ".снять клиент"),
        (".карточка / .card", "карточка контакта в личку", ".карточка"),
        (".сброс / .reset", "убрать все теги, мут и заметки", ".сброс"),
    ]),
    "fun": ("🎮", "Фишки", [
        (".спам / .spam", "N копий текста в чат, без лимита; пауза из настроек", ".спам 5 привет"),
        (".спам N Xс", "своя пауза между копиями (секунды)", ".спам 20 2с привет"),
        (".стоп / .stop", "остановить идущий спам в этом чате", ".стоп"),
        (".печатает / .typing", "«печатает…» N секунд (до 60)", ".печатает 10"),
        (".исчез / .vanish", "сообщение, которое удалится через N секунд", ".исчез 30 секрет"),
        (".кубик / .dice", "бросить кубик", ".кубик"),
        (".монетка / .coin", "орёл или решка", ".монетка"),
    ]),
    "modes": ("🌓", "Режимы и автоответ", [
        ("/mode", "режим: work, sleep, busy, off", "/mode sleep"),
        ("/set_reply", "текст автоответа режима", "/set_reply sleep Сплю, отвечу утром"),
        ("/set_cooldown", "один ответ человеку за N часов", "/set_cooldown 24"),
        ("/schedule", "окна автопереключения режима", "/schedule add sleep 00:00-08:00"),
    ]),
    "account": ("📊", "Учёт", [
        ("/unanswered", "чаты без ответа", "/unanswered"),
        ("/stats", "статистика: today, week, month, all", "/stats week"),
        ("/search", "поиск по архиву", "/search договор"),
        ("/export", "история чата файлом: txt, json, html", "/export @ivan html"),
        ("/backup", "база и медиа файлами", "/backup"),
    ]),
}


def help_main() -> str:
    lines = [head("❓", "Шпаргалка"), ""]
    for icon, title, cmds in HELP_BLOCKS.values():
        names = " ".join(c[0].split(" / ")[0] for c in cmds)
        lines.append(f"{icon} <b>{title}</b>\n{esc(names)}\n")
    lines.append("Команды с точкой пиши прямо в чате с человеком: я выполню и удалю их.\n"
                 "В личке со мной: <code>/mute @username</code>, <code>/card 123456</code>.\n"
                 "Подробности по блоку: кнопки ниже.")
    return "\n".join(lines)


def help_block(key: str) -> str:
    icon, title, cmds = HELP_BLOCKS[key]
    lines = [head(icon, title), ""]
    for cmd, desc, example in cmds:
        lines.append(f"<b>{esc(cmd)}</b> · {esc(desc)}\n<code>{esc(example)}</code>\n")
    return "\n".join(lines).rstrip()


def fun_screen() -> str:
    return help_block("fun") + "\n\nФишки работают только в чате с человеком, не в личке со мной."


# ───────────────────────── archive notifications ─────────────────────────

def deleted(who: str, when: str, text: str | None, kind: str | None, limit: int = QUOTE_LIMIT) -> str:
    media = f"\n📎 {MEDIA_TITLE.get(kind or '', kind)}" if kind and kind != "text" else ""
    return f"{head('🗑', 'Удалено')}\n{who} · {when}{media}\n{quote(text, limit)}"


def deleted_missing(chat: str, ids: Iterable[int]) -> str:
    return f"{head('🗑', 'Удалено')}\n{chat}\nСообщения нет в кэше ({', '.join(map(str, ids))})"


def edited(who: str, when: str, old: str | None, new: str | None, media_changed: bool) -> str:
    media = "\n📎 медиа заменено" if media_changed else ""
    return f"{head('✏️', 'Изменено')}\n{who} · {when}{media}\n\nБыло:\n{quote(old)}\nСтало:\n{quote(new)}"


def edited_missing(chat: str, message_id: int, new: str | None) -> str:
    return f"{head('✏️', 'Изменено')}\n{chat}\nСообщения нет в кэше ({message_id})\n\nСтало:\n{quote(new)}"


def vip(who: str, text: str | None) -> str:
    return f"{head('⭐', 'Вип пишет')}\n{who}\n{quote(text)}"


def media_resend_failed(kind: str) -> str:
    return warn(f"Не смог переслать {MEDIA_TITLE.get(kind, kind)}: файла нет ни на диске, ни в Telegram.")


# ───────────────────────── connection / rights ─────────────────────────

def connection(enabled: bool, reply: bool, delete: bool, delete_all: bool) -> str:
    if not enabled:
        return warn("Бизнес-аккаунт отключён. Архив и автоответ не работают.")
    return (
        f"{head('🔌', 'Бизнес-аккаунт подключён')}\n\n"
        f"Отвечать {'✅' if reply else '❌'}\nУдалять свои {'✅' if delete else '❌'}\n"
        f"Удалять любые {'✅' if delete_all else '❌'}"
    )


def rights_warning() -> str:
    return warn(
        "Нет права <b>удалять любые сообщения</b>.\n"
        "Без него не работает .мут, а команды в чате могут остаться видны.\n\n"
        "Выдай: Настройки → Telegram Business → Чат-боты → keykey."
    )


def mute_needs_rights() -> str:
    return warn("Для .мут нужно право удалять любые сообщения. Мут не включён.")


def mute_delete_failed(who: str) -> str:
    return warn(f"Не смог удалить сообщение от {who}. Проверь право «удалять любые сообщения».")


def started() -> str:
    return ok("keykey запущен")


def mode_switched(mode: str, by_schedule: bool) -> str:
    how = "по расписанию" if by_schedule else "вручную"
    return f"{head('🌓', 'Режим сменился')}\n{mode_label(mode)} · {how}"


# ───────────────────────── chat commands ─────────────────────────

TAG_TEXTS: dict[str, tuple[str, str]] = {
    # tag: (on, off). {name} = contact name
    "mute":   ("Мут включён для {name}. Новые сообщения будут удаляться", "Мут снят · {name}"),
    "quiet":  ("Тихо · {name}. Без автоответа и пушей", "Громко · {name}. Пуши и автоответ вернулись"),
    "vip":    ("Вип · {name}. Пуш на каждое сообщение", "Вип снят · {name}"),
    "ignore": ("Игнор · {name}. Без автоответа", "Игнор снят · {name}"),
}


def tag_on(tag: str, name: str) -> str:
    tpl = TAG_TEXTS.get(tag, ("Тег #{tag} · {name}", ""))[0]
    return ok(tpl.format(name=name, tag=esc(tag)))


def tag_off(tag: str, name: str) -> str:
    tpl = TAG_TEXTS.get(tag, ("", "Тег #{tag} снят · {name}"))[1]
    return ok(tpl.format(name=name, tag=esc(tag)))


def tag_absent(tag: str, name: str) -> str:
    return warn(f"У {name} нет тега #{esc(tag)}")


def tag_bad() -> str:
    return err("Тег: буквы, цифры, _ или -, до 32 символов. Пример: <code>.тег клиент</code>")


def note_added(name: str) -> str:
    return ok(f"Заметка добавлена · {name}")


def note_hint() -> str:
    return err("Нужен текст заметки. Пример: <code>.заметка должен 500</code>")


def reset_done(name: str) -> str:
    return ok(f"Сброшено · {name}. Теги, мут и заметки убраны")


def spam_done(count: int, name: str) -> str:
    return ok(f"Отправлено {count} шт. · {name}")


def spam_partial(sent: int, count: int, name: str) -> str:
    return warn(f"Отправлено {sent} из {count} · {name}. Telegram остановил отправку")


def spam_hint(max_spam: int, delay: float) -> str:
    count = f"1–{max_spam}" if max_spam else "количество"
    return err(
        f"Формат: <code>.спам &lt;{count}&gt; [пауза с] &lt;текст&gt;</code>\n"
        f"Пример: <code>.спам 5 привет</code> (пауза {delay:g} с) или <code>.спам 5 2с привет</code>\n"
        "Остановить: <code>.стоп</code>"
    )


def spam_started(count: int, delay: float, name: str) -> str:
    return ok(f"Спам запущен: {count} шт., пауза {delay:g} с · {name}\nОстановить: <code>.стоп</code> в этом чате")


def spam_stopped(sent: int, count: int, name: str) -> str:
    return ok(f"Спам остановлен: отправлено {sent} из {count} · {name}")


def spam_busy() -> str:
    return warn("В этом чате уже идёт спам. Остановить: <code>.стоп</code>")


def stop_ok(name: str) -> str:
    return ok(f"Останавливаю спам · {name}")


def stop_none(name: str) -> str:
    return warn(f"Спам не идёт · {name}")


def typing_done(seconds: int, name: str) -> str:
    return ok(f"«Печатает…» {seconds} сек · {name}")


def typing_hint() -> str:
    return err("Формат: <code>.печатает &lt;1–60&gt;</code>\nПример: <code>.печатает 10</code>")


def vanish_done(seconds: int, name: str) -> str:
    return ok(f"Исчезнет через {seconds} сек · {name}")


def vanish_hint() -> str:
    return err("Формат: <code>.исчез &lt;3–3600&gt; &lt;текст&gt;</code>\nПример: <code>.исчез 30 секрет</code>")


def dice_done(name: str) -> str:
    return ok(f"Кубик брошен · {name}")


COIN_SIDES = ("🪙 Орёл", "🪙 Решка")


def coin_done(side: str, name: str) -> str:
    return ok(f"{side} · {name}")


def unknown_cmd() -> str:
    return err("Не понял команду. Список: /help")


def no_reply_right() -> str:
    return err("Нет права отвечать от твоего имени. Выдай его в настройках Telegram Business.")


def command_left() -> str:
    return "\n⚠️ Сообщение с командой осталось в чате: нет права удалять сообщения."


def send_failed() -> str:
    return err("Telegram не принял сообщение. Подробности в логе.")


# ───────────────────────── contact card ─────────────────────────

def card(contact: dict, tags: Sequence[str], notes: Sequence[tuple[str, str]], first: str, last: str,
         count: int, purged: int, icons: dict[str, str]) -> str:
    tag_line = " ".join(f"{icons.get(t, '#')}{esc(t)}" for t in tags) or "нет"
    lines = [
        head("🪪", "Карточка контакта"), "",
        person(contact.get("first_name"), contact.get("last_name"), contact.get("username"), contact["user_id"]),
        "",
        f"🏷 Теги: {tag_line}",
        f"💬 Сообщений: <b>{count}</b>",
        f"🗓 Первое: {first}\n🕓 Последнее: {last}",
    ]
    if purged:
        lines.append(f"🔇 Зачищено мутом: <b>{purged}</b>")
    if notes:
        lines.append("\n📝 <b>Заметки</b>")
        lines += [f"• {esc(text)} <i>({when})</i>" for text, when in notes]
    return "\n".join(lines)


def contact_unknown() -> str:
    return err("Не нашёл контакт. Нужен user_id или @username из архива.")


# ───────────────────────── modes / autoreply (commands + screens) ─────────────────────────

def mode_now(mode: str, by_schedule: bool, manual: str) -> str:
    extra = f"\nВручную выбран {mode_label(manual)}, сейчас действует расписание." if by_schedule else ""
    return (f"{head('🌓', 'Режим')}\n\nСейчас: <b>{mode_label(mode)}</b>{extra}\n\n"
            "Сменить: <code>/mode sleep</code> (work, sleep, busy, off)")


def mode_set(mode: str, reply_empty: bool) -> str:
    extra = "\n⚠️ У этого режима автоответ выключен или пуст." if reply_empty and mode != "off" else ""
    return ok(f"Режим: {mode_label(mode)}{extra}")


def mode_unknown() -> str:
    return err("Нет такого режима. Есть: work, sleep, busy, off")


def modes_screen(current: str, by_schedule: bool) -> str:
    sched = "\n🕒 Сейчас действует расписание." if by_schedule else ""
    return (f"{head('🌓', 'Режимы')}\n\nАктивный: <b>{mode_label(current)}</b>{sched}\n\n"
            "Нажми режим, чтобы включить. Ручной выбор действует до начала следующего окна расписания.")


def schedule_screen(enabled: bool, tz: str, rules: Sequence[tuple[int, str, str, str]]) -> str:
    lines = [head("🕒", "Расписание"), "", f"Статус: {on_off(enabled)} · {esc(tz)}", ""]
    if rules:
        lines += [f"#{rid} · {mode_label(mode)} · {start}–{end}" for rid, mode, start, end in rules]
        lines.append("\nНажми 🗑, чтобы удалить окно.")
    else:
        lines.append("Окон нет. Пример: сон 00:00–08:00.")
    return "\n".join(lines)


def schedule_pick_mode() -> str:
    return f"{head('🕒', 'Новое окно')}\n\nШаг 1 из 3: какой режим включать?"


def schedule_pick_start(mode: str) -> str:
    return f"{head('🕒', 'Новое окно')}\n\n{mode_label(mode)}\nШаг 2 из 3: с какого часа?"


def schedule_pick_end(mode: str, start: str) -> str:
    return f"{head('🕒', 'Новое окно')}\n\n{mode_label(mode)} с {start}\nШаг 3 из 3: до какого часа?"


def schedule_added(rule_id: int, mode: str, start: str, end: str) -> str:
    return ok(f"Окно #{rule_id}: {mode_label(mode)} {start}–{end}")


def schedule_bad() -> str:
    return err("Формат: <code>/schedule add sleep 00:00-08:00</code>\n"
               "Ещё: <code>/schedule del 1</code> · <code>/schedule clear</code> · <code>/schedule on|off</code>")


def schedule_deleted(rule_id: int, found: bool) -> str:
    return ok(f"Окно #{rule_id} удалено") if found else err(f"Окна #{rule_id} нет")


def schedule_cleared() -> str:
    return ok("Расписание очищено")


def schedule_toggled(on: bool) -> str:
    return ok(f"Расписание {on_off(on)}")


def reply_screen(replies: Sequence[tuple[str, str, bool]], current: str, cooldown: float, enabled: bool) -> str:
    lines = [head("💬", "Автоответ"), "", f"Статус: {on_off(enabled)} · период {cooldown:g} ч на человека", ""]
    for mode, text, on in replies:
        if mode == "off":
            continue
        mark = " 👈 сейчас" if mode == current else ""
        lines.append(f"{mode_label(mode)} {'✅' if on else '❌'}{mark}\n{quote(text, 300) if text else '<i>пусто</i>'}")
    lines.append("Кнопка режима включает или выключает его ответ.")
    return "\n".join(lines)


def reply_pick_mode() -> str:
    return f"{head('✏️', 'Текст автоответа')}\n\nДля какого режима?"


def reply_ask_text(mode: str) -> str:
    return f"{head('✏️', 'Текст автоответа')}\n\n{mode_label(mode)}\nПришли новый текст одним сообщением."


def reply_preview(mode: str, text: str) -> str:
    return f"{head('✏️', 'Проверь текст')}\n\n{mode_label(mode)}\n{quote(text)}\nСохранить?"


def reply_saved(mode: str) -> str:
    return ok(f"Текст для {mode_label(mode)} сохранён")


def reply_bad() -> str:
    return err("Формат: <code>/set_reply sleep Сплю, отвечу утром</code> (work, sleep, busy)")


def reply_toggled(mode: str, on: bool) -> str:
    return ok(f"Ответ режима {mode_label(mode)}: {on_off(on)}")


def toggle_bad() -> str:
    return err("Формат: <code>/toggle_reply sleep on</code>")


def show_reply(replies: Sequence[tuple[str, str, bool]], current: str, cooldown: float, enabled: bool) -> str:
    return reply_screen(replies, current, cooldown, enabled)


def cooldown_set(hours: float) -> str:
    return ok(f"Один автоответ человеку раз в {hours:g} ч")


def cooldown_bad() -> str:
    return err("Формат: <code>/set_cooldown 24</code> (0–720 часов)")


# ───────────────────────── blacklist ─────────────────────────

def blocked(uid: int) -> str:
    return ok(f"<code>{uid}</code> в чёрном списке: автоответов не будет")


def unblocked(uid: int, existed: bool) -> str:
    return ok(f"<code>{uid}</code> убран из чёрного списка") if existed else warn(f"<code>{uid}</code> не был в списке")


def block_bad() -> str:
    return err("Формат: <code>/block 123456</code> или <code>/block @username</code>")


def blacklist(rows: Sequence[str]) -> str:
    if not rows:
        return ok("Чёрный список пуст")
    return f"{head('🚫', 'Чёрный список')}\n\n" + "\n".join(f"• {r}" for r in rows)


# ───────────────────────── status ─────────────────────────

def status(conns: Sequence[tuple[bool, bool, bool, bool]], mode: str, by_schedule: bool, cooldown: float,
           total: int, chats: int, last: str) -> str:
    lines = [head("⚙️", "Статус"), ""]
    if not conns:
        lines.append("🔌 Бизнес: не подключён")
    for enabled, reply, delete, delete_all in conns:
        lines.append(f"🔌 Бизнес: {'активен' if enabled else 'выключен'}\n"
                     f"🔐 отвечать {'✅' if reply else '❌'} · удалять свои {'✅' if delete else '❌'} · "
                     f"любые {'✅' if delete_all else '❌'}")
    lines += [
        "",
        f"🌓 Режим: {mode_label(mode)}{' · по расписанию' if by_schedule else ''}",
        f"⏳ Период автоответа: {cooldown:g} ч",
        f"🗄 Архив: {total} сообщений · {chats} чатов · последнее {last}",
    ]
    return "\n".join(lines)


# ───────────────────────── contacts screens ─────────────────────────

def contacts_screen(rows: Sequence[tuple[str, str]]) -> str:
    lines = [head("🏷", "Контакты и теги"), ""]
    if not rows:
        lines.append("Контактов пока нет: они появятся, когда тебе напишут.")
    else:
        lines.append("Последние 10. Нажми, чтобы открыть карточку.\n")
        lines += [f"• {name} {tags}".rstrip() for name, tags in rows]
    return "\n".join(lines)


def search_prompt() -> str:
    return f"{head('🔎', 'Поиск контакта')}\n\nПришли часть имени или @username."


def search_results(query: str, count: int) -> str:
    if not count:
        return f"{head('🔎', 'Поиск контакта')}\n\nПо «{esc(query)}» никого. Пришли другой запрос."
    return f"{head('🔎', 'Поиск контакта')}\n\nПо «{esc(query)}» найдено: {count}. Выбери:"


def note_prompt(name: str) -> str:
    return f"{head('📝', 'Заметка')}\n\n{name}\nПришли текст заметки."


def note_preview(name: str, text: str) -> str:
    return f"{head('📝', 'Проверь заметку')}\n\n{name}\n{quote(text)}\nСохранить?"


def reset_confirm(name: str) -> str:
    return f"{head('🧹', 'Сбросить контакт?')}\n\n{name}\nУберу все теги, мут и заметки. Архив останется."


# ───────────────────────── unanswered / digest ─────────────────────────

def unanswered(items: Sequence[tuple[str, int, str]], hours: float) -> str:
    """items: (name_html, waiting_seconds, preview)."""
    lines = [head("📥", "Неотвеченные"), ""]
    if not items:
        lines.append(f"Все отвечены ✅ (порог {hours:g} ч)")
        return "\n".join(lines)
    lines.append(f"Ждут ответа дольше {hours:g} ч: <b>{len(items)}</b>\n")
    for name, wait, preview in items[:15]:
        lines.append(f"{name} · ⏳ {waited(wait)}\n<i>{esc(truncate(preview, 80))}</i>\n")
    if len(items) > 15:
        lines.append(f"…и ещё {len(items) - 15}")
    return "\n".join(lines).rstrip()


def digest(morning: bool, items: Sequence[tuple[str, int]], total: int, purged: int, deleted_n: int,
           edited_n: int) -> str:
    title = "Утренний дайджест" if morning else "Вечерний дайджест"
    lines = [head("📥", title), "", f"Неотвеченных: <b>{total}</b>"]
    if items:
        lines.append("")
        lines += [f"{i}. {name} · ⏳ {waited(wait)}" for i, (name, wait) in enumerate(items[:3], 1)]
    lines += [
        "",
        f"🔇 Зачищено мутом: <b>{purged}</b>",
        f"🗑 Поймано удалённых: <b>{deleted_n}</b>",
        f"✏️ Поймано изменённых: <b>{edited_n}</b>",
    ]
    return "\n".join(lines)


def preview_of(text: str | None, kind: str | None) -> str:
    if text:
        return text
    return f"[{MEDIA_TITLE.get(kind or '', kind or 'сообщение')}]"


def unanswered_set(hours: float) -> str:
    return ok(f"Порог неотвеченных: {hours:g} ч")


def unanswered_bad() -> str:
    return err("Формат: <code>/set_unanswered 3</code> (1–168 часов)")


# ───────────────────────── stats ─────────────────────────

PERIOD_TITLE = {"today": "сегодня", "week": "неделя", "month": "месяц", "all": "всё время"}


def stats(period: str, incoming: int, outgoing: int, top: Sequence[tuple[str, int]], buckets: Sequence[int],
          deleted_n: int, edited_n: int, autoreplies: int, purged: int, unanswered_now: int) -> str:
    lines = [head("📊", f"Статистика · {PERIOD_TITLE.get(period, period)}"), "",
             f"📨 Входящих: <b>{incoming}</b>\n📤 Исходящих: <b>{outgoing}</b>", ""]
    if top:
        lines.append("👥 <b>Топ-5 собеседников</b>")
        lines += [f"{i}. {esc(name)} · {n}" for i, (name, n) in enumerate(top, 1)]
        lines.append("")
    peak = max(buckets) if buckets else 0
    if peak:
        lines.append("🕓 <b>Активность по часам</b>")
        rows = []
        for i, n in enumerate(buckets):
            bar = "█" * round(n / peak * 12) if n else ""
            rows.append(f"{i * 2:02d}–{i * 2 + 2:02d} {bar:<12} {n}")
        lines.append("<pre>" + "\n".join(rows) + "</pre>\n")
    lines += [
        f"🗑 Удалённых поймано: <b>{deleted_n}</b>",
        f"✏️ Изменённых поймано: <b>{edited_n}</b>",
        f"🔇 Зачищено мутом: <b>{purged}</b>",
        f"💬 Автоответов: <b>{autoreplies}</b>",
        f"📥 Неотвеченных сейчас: <b>{unanswered_now}</b>",
    ]
    return "\n".join(lines)


def stats_bad() -> str:
    return err("Формат: <code>/stats week</code> (today, week, month, all)")


# ───────────────────────── search / export / backup ─────────────────────────

def search(query: str, rows: Sequence[tuple[str, str, str, bool]]) -> str:
    """rows: (chat_name_html, when, text, deleted)."""
    lines = [head("🔎", "Поиск по архиву"), ""]
    if not rows:
        lines.append(f"По «{esc(query)}» ничего.")
        return "\n".join(lines)
    lines.append(f"По «{esc(query)}»: {len(rows)}\n")
    for chat, when, text, gone in rows:
        mark = " 🗑" if gone else ""
        lines.append(f"{chat} · {when}{mark}\n<i>{esc(truncate(text, 120))}</i>\n")
    return "\n".join(lines).rstrip()


def search_bad() -> str:
    return err("Формат: <code>/search договор</code>")


def export_bad() -> str:
    return err("Формат: <code>/export @username html</code> (txt, json, html)")


def export_empty() -> str:
    return warn("В архиве нет сообщений этого чата.")


def export_caption(name: str, count: int, fmt: str) -> str:
    return f"{head('📤', 'Экспорт чата')}\n{name} · {count} сообщений · {fmt}"


def export_pick_contact() -> str:
    return f"{head('📤', 'Экспорт чата')}\n\nВыбери чат:"


def export_pick_format(name: str) -> str:
    return f"{head('📤', 'Экспорт чата')}\n\n{name}\nВыбери формат:"


def export_sent(name: str) -> str:
    return ok(f"Экспорт отправлен · {name}")


EXPORT_LABELS = {"out": "Я", "edited": "изменено", "deleted": "удалено", "purged": "зачищено мутом",
                 "media": "медиа", "history": "история правок"}


def backup_screen(auto: bool, at: str, last: str) -> str:
    return (f"{head('💾', 'Бэкап и экспорт')}\n\n"
            f"Автобэкап: {on_off(auto)} · в {at}\nПоследний бэкап: {last}\n\n"
            "Бэкап: база SQLite + zip с медиа, частями до 49 МБ.")


def backup_started() -> str:
    return f"{head('💾', 'Бэкап')}\n\nСобираю базу и медиа…"


def backup_caption(name: str, part: int, total: int) -> str:
    suffix = f" · часть {part}/{total}" if total > 1 else ""
    return f"{head('💾', 'Бэкап')}\n{esc(name)}{suffix}"


def backup_done(files: int, split: bool) -> str:
    extra = "\nСклей части: <code>cat file.zip.* &gt; file.zip</code> (Windows: <code>copy /b</code>)" if split else ""
    return ok(f"Бэкап готов: {files} файлов{extra}")


def backup_failed() -> str:
    return err("Бэкап не удался. Подробности в логе.")


def backup_auto_set(on: bool) -> str:
    return ok(f"Автобэкап {on_off(on)}")


def backup_auto_bad() -> str:
    return err("Формат: <code>/backup_auto on</code> или <code>off</code>")


def backup_pick_time() -> str:
    return f"{head('🕓', 'Время автобэкапа')}\n\nВыбери час:"


def backup_time_set(hm: str) -> str:
    return ok(f"Автобэкап в {hm}")


# ───────────────────────── settings ─────────────────────────

def settings_screen(digest_times: Sequence[str], unanswered_hours: float, cache_days: int, max_spam: int,
                    spam_delay: float, tz: str, notify_edits: bool) -> str:
    return (
        f"{head('⚙️', 'Настройки')}\n\n"
        f"📥 Дайджесты: <b>{', '.join(digest_times) or 'выкл'}</b>\n"
        f"⏳ Порог неотвеченных: <b>{unanswered_hours:g} ч</b>\n"
        f"🗄 Хранение архива: <b>{cache_days} дн</b> (кроме вип и keep)\n"
        f"💬 Лимит .спам: <b>{max_spam or 'без лимита'}</b>\n"
        f"⏱ Пауза .спам: <b>{spam_delay:g} с</b>\n"
        f"🌍 Часовой пояс: <b>{esc(tz)}</b>\n"
        f"✏️ Уведомления об изменениях: {on_off(notify_edits)}"
    )


SETTING_PROMPTS = {
    "digest": ("📥", "Время дайджестов", "Пришли время через запятую.\nПример: <code>09:00, 21:00</code>"),
    "cache": ("🗄", "Хранение архива", "Сколько дней хранить архив и медиа? От 1 до 3650.\nПример: <code>30</code>"),
    "spam": ("💬", "Лимит .спам", "Максимум копий в одной команде .спам.\n<code>0</code> = без лимита.\n"
                                  "Пример: <code>0</code> или <code>100</code>"),
    "spam_delay": ("⏱", "Пауза .спам", "Пауза между копиями в секундах, от 0 до 3600.\n"
                                       "Меньше 1 с Telegram может притормаживать.\nПример: <code>0.5</code> или <code>2</code>"),
    "tz": ("🌍", "Часовой пояс", "Пришли зону IANA.\nПример: <code>Europe/Kiev</code>, <code>Europe/Warsaw</code>"),
}


def setting_prompt(key: str) -> str:
    icon, title, hint = SETTING_PROMPTS[key]
    return f"{head(icon, title)}\n\n{hint}"


def setting_preview(key: str, value: str) -> str:
    icon, title, _ = SETTING_PROMPTS[key]
    return f"{head(icon, title)}\n\nНовое значение: <b>{esc(value)}</b>\nСохранить?"


def setting_invalid(key: str) -> str:
    icon, title, hint = SETTING_PROMPTS[key]
    return f"{head(icon, title)}\n\n❌ Не подходит.\n{hint}"


def saved() -> str:
    return "✅ Сохранено"


def nothing_to_save() -> str:
    return "⚠️ Нечего сохранять"


def toast_mode(mode: str) -> str:
    return f"Режим: {MODE_TITLE.get(mode, mode)}"


def toast_need_rights() -> str:
    return "Нужно право «удалять любые сообщения»"


def toast_done() -> str:
    return "✅ Готово"


def toast_sent() -> str:
    return "✅ Отправлено"


def toast_stale() -> str:
    return "Кнопка устарела, открой /menu"


def need_connection() -> str:
    return err("Бизнес-аккаунт не подключён. /start покажет, как подключить.")
