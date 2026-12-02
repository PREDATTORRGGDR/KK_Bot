"""All user-facing texts of keykey. Edit wording here only (parse_mode=HTML).

Rules: every screen and notification starts with «<icon> <b>Title</b>», names are links,
long text is collapsed into an expandable quote. Short phrases.
Icons: 🗑 deleted · ✏️ edited · ⭐ vip · 👁 saved file · 📥 unanswered · 📊 stats · 💾 backup
       ⚙️ settings · ✅ done · ⚠️ warning · ❌ error
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Mapping, Sequence

from keykey.guide_texts import INTRO, PAGES, SHORT_GUIDE
from keykey.utils import esc, full_name, truncate

BRAND = "🔑 keykey"
QUOTE_LIMIT = 1500
COLLAPSE_CHARS = 200  # longer quotes are collapsed
COLLAPSE_LINES = 4
REPLY_BUDGET = 3700  # characters for all autoreply texts on one screen (message limit is 4096)
REPLY_FULL = 4000  # one autoreply text on its own screen


# ───────────────────────── basics ─────────────────────────

def head(icon: str, title: str) -> str:
    return f"{icon} <b>{esc(title)}</b>"


def ok(text: str) -> str:
    return f"✅ {text}"


def warn(text: str) -> str:
    return f"⚠️ {text}"


def err(text: str) -> str:
    return f"❌ {text}"


def clip(text: str | None, limit: int) -> str:
    """Escape and cut so the escaped result fits `limit` (never cuts inside an entity)."""
    size = limit
    result = esc(truncate(text, size))
    while len(result) > limit and size > 1:
        size = size * 4 // 5
        result = esc(truncate(text, size))
    return result


def expandable(body_html: str) -> str:
    return f"<blockquote expandable>{body_html}</blockquote>"


def quote(text: str | None, limit: int = QUOTE_LIMIT, strike: bool = False) -> str:
    if not text:
        return "<i>без текста</i>"
    body = clip(text, limit)
    if strike:
        body = f"<s>{body}</s>"
    if len(text) > COLLAPSE_CHARS or text.count("\n") >= COLLAPSE_LINES:
        return expandable(body)
    return f"<blockquote>{body}</blockquote>"


def full_quote(text: str, limit: int = REPLY_FULL) -> str:
    """Open (never collapsed) quote. Telegram counts characters before escaping, so cut the raw text."""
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


def link(user_id: int, first: str | None, last: str | None, username: str | None) -> str:
    """Clickable name. t.me/<username> always opens; tg://user may be refused by privacy settings."""
    href = f"https://t.me/{username}" if username else f"tg://user?id={user_id}"
    return f'<a href="{esc(href)}">{esc(full_name(first, last))}</a>'


def plain_name(first: str | None, last: str | None = None) -> str:
    return esc(full_name(first, last))


def plural(n: int, one: str, few: str, many: str) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def messages_word(n: int) -> str:
    return f"{n} {plural(n, 'сообщение', 'сообщения', 'сообщений')}"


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


def hours_chart(buckets: Sequence[int]) -> str:
    """12 two-hour buckets -> bars, empty hours skipped. '' if nothing."""
    peak = max(buckets, default=0)
    if not peak:
        return ""
    rows = [f"{i * 2:02d}–{i * 2 + 2:02d} {'█' * max(1, round(n / peak * 12)):<12} {n}"
            for i, n in enumerate(buckets) if n]
    return "<pre>" + "\n".join(rows) + "</pre>"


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
    "connect": "🔌 Как подключить", "tg_settings": "📲 Открыть настройки Telegram",
    "reply": "💬 Автоответ", "contacts": "👥 Контакты", "unanswered": "📥 Неотвеченные", "stats": "📊 Статистика",
    "reply_texts": "✏️ Тексты", "schedule": "🕒 Расписание",
    "sched_add": "➕ Добавить окно", "sched_on": "Расписание: вкл ✅", "sched_off": "Расписание: выкл ❌",
    "edit_text": "✏️ Изменить текст", "cd_minus": "−1 ч", "cd_plus": "+1 ч", "cd_24": "24 ч",
    "reply_on": "Автоответ: вкл ✅", "reply_off": "Автоответ: выкл ❌",
    "dnd": "🔕 Не беспокоить", "dnd_on": "Не беспокоить: вкл ✅", "dnd_off": "Не беспокоить: выкл ❌",
    "dnd_pass": "🔓 Исключения", "pass": "🔓 Пропускать", "share": "📇 Переслать контакт",
    "guide": "📖 Полный гайд", "guide_index": "📖 Разделы", "guide_prev": "‹ Раздел", "guide_next": "Раздел ›",
    "reminders": "⏰ Напоминания", "short_guide": "⚡ Всё одним сообщением",
    "templates": "📝 Заготовки", "tpl_add": "➕ Новая заготовка", "tpl_rename": "🔤 Название",
    "tpl_delete": "🗑 Удалить", "tpl_delete_yes": "🗑 Да, удалить",
    "search": "🔎 Поиск", "backups": "💾 Бэкапы",
    "mute": "🔇 Мут", "quiet": "🤫 Тихо", "vip": "⭐ Вип", "ignore": "🚫 Игнор",
    "note": "📝 Заметка", "reset": "🧹 Сбросить", "reset_yes": "🧹 Да, сбросить",
    "backup": "💾 Бэкап", "backup_get": "📥 Скачать бэкап", "info": "ℹ️ Инфо", "export": "📤 Экспорт",
    "card": "🪪 Карточка", "more": "Подробнее", "less": "Скрыть",
    "open": "Открыть", "refresh": "🔄 Обновить",
    "today": "Сегодня", "week": "Неделя", "month": "Месяц", "all": "Всё",
    "save": "✅ Сохранить",
    "set_notify": "🔔 Уведомления",
    "set_digest": "📥 Время дайджестов", "set_cache": "🗄 Срок архива", "set_spam": "💬 Лимит .спам",
    "set_spam_delay": "⏱ Пауза .спам",
    "set_tz": "🌍 Часовой пояс",
    "db_on": "💽 Копия базы: вкл ✅", "db_off": "💽 Копия базы: выкл ❌", "db_now": "📤 Копия базы сейчас", "un_minus": "Порог −1 ч", "un_plus": "Порог +1 ч",
    "help_media": "👁 Сохранение", "help_contacts": "🔇 Контакты", "help_fun": "🎮 Фишки",
    "help_modes": "💬 Автоответ", "help_account": "📊 Учёт",
}


# ───────────────────────── start / menu / help ─────────────────────────

def start(connected: bool) -> str:
    text = (
        f"{BRAND.split()[0]} <b>keykey</b>: твой личный менеджер\n\n"
        "Ловлю удалённые и изменённые сообщения, сохраняю одноразовые, "
        "отвечаю, пока ты занят."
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
    return f"{head('🔌', 'Как подключить')}\n\nНужен <b>Telegram Premium</b>.\n\n{CONNECT_STEPS}"


def menu_card(mode: str, by_schedule: bool, autoreply_on: bool, unanswered: int,
              rights: Mapping[str, bool] | None, dnd_on: bool = False) -> str:
    sched = " · по расписанию" if by_schedule else ""
    if rights is None:
        biz = "⚠️ Бизнес <b>не подключён</b>"
    else:
        names = {"reply": "отвечать", "delete": "удалять свои", "delete_all": "удалять любые"}
        lacking = [title for key, title in names.items() if not rights[key]]
        biz = f"⚠️ Нет прав: {', '.join(lacking)}" if lacking else "🔌 Бизнес подключён, права ✅"
    return (
        f"{head('📋', 'Меню')}\n\n"
        f"Режим: <b>{mode_label(mode)}</b>{sched}\n"
        f"Автоответ: {on_off(autoreply_on)}\n"
        f"🔕 Не беспокоить: {on_off(dnd_on)}\n"
        f"📥 Ждут ответа: <b>{unanswered}</b>\n\n"
        f"{biz}"
    )


HELP_BLOCKS: dict[str, tuple[str, str, list[tuple[str, str]], str]] = {
    # key: (icon, title, [(example, description)], footer)
    "media": ("👁", "Сохранение", [
        (".", "ответом на одноразовое фото, видео или голосовое: файл придёт тебе"),
        (".инфо", "что известно о собеседнике из вашей переписки (или .dox)"),
    ], "Отвечай точкой до того, как откроешь файл.\n"
       "🗑 Удалённые и ✏️ изменённые присылаю сам.\n"
       "💾 Бэкап чата: карточка контакта → «Бэкап», затем «Скачать бэкап»."),
    "contacts": ("🔇", "Контакты", [
        (".мут", "удалять новые сообщения человека (.размут)"),
        (".тихо", "без автоответа и уведомлений (.громко)"),
        (".вип", "уведомлять о каждом сообщении (.невип)"),
        (".игнор", "без автоответа (.неигнор)"),
        (".заметка должен 500", "заметка к контакту"),
        (".тег клиент", "свой тег (.снять клиент)"),
        (".карточка", "карточка контакта"),
        (".сброс", "убрать теги, мут и заметки"),
        (".пропускать", "«не беспокоить» на человека не действует (.непропускать)"),
        (".контакт", "прислать мне его контакт, чтобы переслать другому"),
    ], ""),
    "fun": ("🎮", "Фишки", [
        (".спам 5 привет", "N копий текста"),
        (".спам 20 2с привет", "то же с паузой 2 с"),
        (".стоп", "остановить спам или отменить .type"),
        (".печатает 10", "«печатает…» до 60 с"),
        (".type 10с уже еду", "«печатает…», потом отправит текст (1м = минута)"),
        (".love", "анимированное сердце"),
        (".исчез 30 секрет", "сообщение исчезнет через 30 с"),
        (".исчез 30", "подписью к фото или ответом на свой стикер, фото"),
        (".кубик", "бросить кубик"),
        (".монетка", "орёл или решка"),
        (".привет", "отправить свою заготовку «привет» (меню → 📝 Заготовки)"),
        (".заготовки", "прислать мне их список"),
    ], ""),
    "modes": ("💬", "Автоответ", [
        ("/mode sleep", "режим: work, sleep, busy, off"),
        ("/set_reply sleep Сплю", "текст автоответа"),
        ("/set_cooldown 24", "один ответ человеку за N часов"),
        ("/schedule add sleep 00:00-08:00", "режим по расписанию"),
        ("/dnd on", "не беспокоить (/dnd off)"),
    ], "🔕 Не беспокоить: человек получает твой текст один раз, всё следующее от него удаляется."),
    "account": ("📊", "Учёт", [
        (".напомни 2ч перезвонить", "напоминание об этом чате (в чате)"),
        ("/reminders", "список напоминаний"),
        ("/unanswered", "чаты без ответа"),
        ("/stats week", "статистика: today, week, month, all"),
        ("/search договор", "поиск по архиву"),
        ("/info @ivan", "всё о контакте"),
        ("/export @ivan html", "история чата: txt, json, html"),
        ("/backup", "список бэкапов"),
        ("/db_backup", "копия базы сейчас"),
    ], ""),
}


def help_main() -> str:
    return (f"{head('❓', 'Помощь')}\n\n"
            "Команды с точкой пиши прямо в чате с человеком: выполню и удалю.\n"
            "Команды с / пиши мне.\n\nВыбери раздел.")


def help_block(key: str) -> str:
    icon, title, cmds, footer = HELP_BLOCKS[key]
    lines = [head(icon, title), ""]
    lines += [f"<code>{esc(example)}</code> {esc(desc)}" for example, desc in cmds]
    if footer:
        lines += ["", footer]
    return "\n".join(lines)


# ───────────────────────── archive notifications ─────────────────────────

@dataclass(slots=True)
class Details:
    """What «Подробнее» adds to a notification."""

    chat_id: int
    sent: str
    changed: str  # when it was deleted / edited, '' if neither
    history: Sequence[tuple[str, str]]  # (earlier text, when it was replaced)


def _meta(d: Details, verb: str) -> str:
    changed = f" · {verb} {d.changed}" if d.changed else ""
    return f"🕓 {d.sent}{changed}\nID <code>{d.chat_id}</code>"


def _history(d: Details) -> list[str]:
    if not d.history:
        return []
    rows = [f"{when}: <s>{clip(text, 150) or '—'}</s>" for text, when in d.history[-3:]]
    return ["Ранние версии:", expandable("\n".join(rows))]


def deleted(who: str, kind: str, text: str | None, own: bool = False, limit: int = QUOTE_LIMIT,
            details: Details | None = None) -> str:
    lines = [f"{head('🗑', 'Удалено')} · {who}"]
    if details:
        lines.append(_meta(details, "удалено"))
    if own:
        lines.append("<i>твоё сообщение</i>")
    if kind != "text":
        lines.append(f"📎 {MEDIA_TITLE.get(kind, kind)}")
    if text or kind == "text":
        lines.append(quote(text, limit))
    if details:
        lines += _history(details)
    return "\n".join(lines)


def batch_text(text: str | None, kind: str) -> str:
    return truncate(text, 600) or f"[{MEDIA_TITLE.get(kind, kind)}]"


def deleted_batch(who: str, items: Sequence[tuple[str, str, bool]], expanded: bool = False) -> str:
    """items: (sent at, text, is own)."""
    rows = [(f"<i>{when}</i>\n" if expanded else "") + ("<b>Ты:</b> " if own else "• ") + clip(text, 700)
            for when, text, own in items]
    title = f"Удалено {messages_word(len(items))}"
    return f"{head('🗑', title)} · {who}\n{expandable(chr(10).join(rows))}"


def deleted_missing(who: str, count: int) -> str:
    return (f"{head('🗑', 'Удалено')} · {who}\n"
            f"{messages_word(count)} не было в архиве, текст восстановить нельзя.")


def edited(who: str, old: str | None, new: str | None, media_changed: bool, own: bool = False,
           details: Details | None = None) -> str:
    lines = [f"{head('✏️', 'Изменено')} · {who}"]
    if details:
        lines.append(_meta(details, "изменено"))
    if own:
        lines.append("<i>твоё сообщение</i>")
    if media_changed:
        lines.append("📎 медиа заменено")
    lines += [quote(old, strike=True), quote(new)]
    if details:
        lines += _history(details)
    return "\n".join(lines)


def edited_missing(who: str, new: str | None) -> str:
    return f"{head('✏️', 'Изменено')} · {who}\nПрежней версии нет в архиве.\n{quote(new)}"


def vip(who: str, text: str | None, details: Details | None = None) -> str:
    lines = [f"{head('⭐', 'Вип пишет')} · {who}"]
    if details:
        lines.append(_meta(details, ""))
    lines.append(quote(text))
    return "\n".join(lines)


def rescued(who: str, caption: str | None) -> str:
    text = f"{head('👁', 'Файл сохранён')} · {who}"
    return f"{text}\n{quote(caption, 600)}" if caption else text


def rescue_failed(who: str) -> str:
    return warn(f"Telegram не отдал файл · {who}\n"
                "Отвечай точкой до того, как откроешь. Некоторые одноразовые файлы боту не приходят совсем.")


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
    "pass":   ("Пропускаю · {name}. «Не беспокоить» на этого человека не действует",
               "Больше не пропускаю · {name}"),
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
    return err("Формат: <code>.исчез &lt;3–3600&gt; &lt;текст&gt;</code>\nПример: <code>.исчез 30 секрет</code>\n"
               "Фото: подпись <code>.исчез 30</code>. Стикер или уже отправленное: ответь на него <code>.исчез 30</code>")


def vanish_only_own() -> str:
    return err("<code>.исчез</code> удаляет только твои сообщения.")


def vanish_no_right() -> str:
    return err("Нет права удалять сообщения: не исчезнет. Выдай его в настройках Telegram Business.")


def vanish_failed(who: str) -> str:
    return warn(f"Не смог удалить исчезающее сообщение · {who}. Удали вручную.")


def dice_done(name: str) -> str:
    return ok(f"Кубик брошен · {name}")


COIN_SIDES = ("🪙 Орёл", "🪙 Решка")


def coin_done(side: str, name: str) -> str:
    return ok(f"{side} · {name}")


def unknown_cmd() -> str:
    return err("Не понял команду. Список: /help, подробно: /guide")


def no_reply_right() -> str:
    return err("Нет права отвечать от твоего имени. Выдай его в настройках Telegram Business.")


def command_left() -> str:
    return "\n⚠️ Сообщение с командой осталось в чате: нет права удалять сообщения."


def send_failed() -> str:
    return err("Telegram не принял сообщение. Подробности в логе.")


# ───────────────────────── contact card / info ─────────────────────────

def _tags_line(tags: Sequence[str], icons: Mapping[str, str]) -> str:
    return " ".join(f"{icons.get(t, '#')}{esc(t)}" for t in tags) or "нет"


def _notes_block(notes: Sequence[tuple[str, str]]) -> list[str]:
    if not notes:
        return []
    rows = [f"• {clip(text, 300)} <i>({when})</i>" for text, when in notes]
    return ["\n📝 <b>Заметки</b>", expandable("\n".join(rows))]


def card(contact: Mapping, tags: Sequence[str], notes: Sequence[tuple[str, str]], last: str, count: int,
         purged: int, backup_on: bool, saved: int, icons: Mapping[str, str]) -> str:
    uid = contact["user_id"]
    username = contact.get("username")
    ident = (f"@{esc(username)} · " if username else "") + f"ID <code>{uid}</code>"
    backup = on_off(backup_on) + (f" · {messages_word(saved)}" if saved else "")
    lines = [
        f"{head('🪪', 'Карточка')} · {link(uid, contact.get('first_name'), contact.get('last_name'), username)}",
        ident, "",
        f"🏷 Теги: {_tags_line(tags, icons)}",
        f"💬 В архиве: <b>{count}</b>" + (f" · последнее {last}" if count else ""),
        f"💾 Бэкап: {backup}",
    ]
    if purged:
        lines.append(f"🔇 Зачищено мутом: <b>{purged}</b>")
    lines += _notes_block(notes)
    return "\n".join(lines)


def info(contact: Mapping, counts: Mapping[str, int], hours: Sequence[int],
         history: Sequence[tuple[str, str, str | None]], tags: Sequence[str], notes: Sequence[tuple[str, str]],
         icons: Mapping[str, str], cache_days: int) -> str:
    uid = contact["user_id"]
    username = contact.get("username")
    premium = {None: "неизвестно", 0: "нет", 1: "да"}[contact.get("is_premium")]
    lines = [
        f"{head('ℹ️', 'Инфо')} · {link(uid, contact.get('first_name'), contact.get('last_name'), username)}", "",
        f"ID <code>{uid}</code> · {'@' + esc(username) if username else 'без username'}",
        f"⭐ Premium: {premium}",
        f"🌍 Язык приложения: {esc(contact.get('language_code') or 'неизвестно')}",
    ]
    if contact.get("phone"):
        lines.append(f"📞 Телефон: <code>{esc(contact['phone'])}</code> (из присланного контакта)")
    lines += [
        "",
        f"💬 В архиве ({cache_days} дн): от собеседника <b>{counts['theirs']}</b> · твоих <b>{counts['mine']}</b>",
        f"🗑 Удалено у собеседника: <b>{counts['deleted']}</b> · ✏️ изменено: <b>{counts['edited']}</b>",
    ]
    chart = hours_chart(hours)
    if chart:
        lines += ["\n🕓 <b>Когда пишет</b>", chart]
    if history:
        rows = [f"{when[:10]}: {esc(name)}" + (f" @{esc(nick)}" if nick else "") for when, name, nick in history]
        lines += ["\n🪪 <b>Имя и ник</b>", expandable("\n".join(rows))]
    lines += ["", f"🏷 Теги: {_tags_line(tags, icons)}"]
    lines += _notes_block(notes)
    return "\n".join(lines)


def contact_unknown() -> str:
    return err("Не нашёл контакт. Нужен user_id или @username из архива.")


# ───────────────────────── share a contact ─────────────────────────

NO_NAME = "Без имени"


def share_card(user_id: int, first: str | None, last: str | None, username: str | None) -> str:
    """The message the owner forwards: nothing but the way to reach the person."""
    target = f"https://t.me/{username}" if username else f"tg://user?id={user_id}"
    text = f'👤 <a href="{esc(target)}">{plain_name(first, last)}</a>'
    return f"{text}\nhttps://t.me/{esc(username)}" if username else text


SHARE_HINTS = {
    "phone": "Это карточка контакта с номером, который человек сам прислал в чат. Перешли её.",
    "username": "Перешли сообщение выше: по @username напишет любой.",
    "link": ("Перешли сообщение выше: написать можно, нажав на имя.\n"
             "Это ссылка по ID, Telegram не гарантирует, что она откроется у другого человека."),
    "closed": ("⚠️ У человека закрыт переход по ссылке (приватность пересылки): у другого имя, "
               "скорее всего, не нажмётся. Обойти это бот не может.\n"
               "Попроси прислать тебе свой контакт или добавь обоих в общую группу."),
    "nolink": ("⚠️ Telegram не дал сделать имя ссылкой: пересылать это бесполезно. Бот это обойти не может.\n"
               "Попроси прислать тебе свой контакт или добавь обоих в общую группу."),
}


def share_hint(kind: str) -> str:
    icon = "" if SHARE_HINTS[kind].startswith("⚠️") else "📇 "
    return icon + SHARE_HINTS[kind]


# ───────────────────────── guide ─────────────────────────

def guide(page: str) -> str:
    """The contents screen, or one page of the guide (wording lives in guide_texts)."""
    if page not in PAGES:
        return f"{head('📖', 'Гайд')}\n{INTRO}"
    icon, title, body = PAGES[page]
    number = list(PAGES).index(page) + 1
    return f"{head(icon, title)}\n{body}\n\n<i>Раздел {number} из {len(PAGES)}</i>"


def guide_button(page: str) -> str:
    icon, title, _ = PAGES[page]
    return f"{icon} {title}"


# ───────────────────────── reminders ─────────────────────────

def reminder(who: str, text: str, quoted: str | None) -> str:
    """The reminder itself. `who` is a ready link, '' for one not tied to a chat."""
    lines = [head("⏰", "Напоминание")]
    if who:
        lines.append(f"Чат: {who}")
    if text:
        lines.append(full_quote(text))
    if quoted:
        lines.append(f"К сообщению:\n{expandable(esc(quoted))}")
    return "\n".join(lines)


def reminder_set(when: str, name: str | None) -> str:
    about = f" · {esc(name)}" if name else ""
    return ok(f"Напомню {when}{about}. Список: /reminders")


def reminder_hint() -> str:
    return err("Формат: <code>.напомни &lt;когда&gt; &lt;что&gt;</code>\n"
               "Через время: <code>30м</code>, <code>2ч</code>, <code>1д</code>, <code>1ч30м</code>\n"
               "В час: <code>18:00</code>, <code>завтра 10:00</code>, <code>25.12 10:00</code>\n"
               "Пример: <code>.напомни 2ч перезвонить</code> (в личке: <code>/remind 2ч позвонить</code>)")


def reminders_full(limit: int) -> str:
    return err(f"Уже ждут {limit} напоминаний, это максимум. Удали лишние: /reminders")


def reminders_screen(items: Sequence[tuple[str, str, str]]) -> str:
    """items: (when, person or '', text)."""
    lines = [head("⏰", "Напоминания"), "",
             "В чате с человеком напиши <code>.напомни 2ч перезвонить</code>: напомню тебе в личке.", ""]
    for number, (when, name, text) in enumerate(items, start=1):
        about = f" · {clip(name, 30)}" if name else ""
        body = f": {clip(' '.join(text.split()), 40)}" if text else ""
        lines.append(f"{number}. <b>{when}</b>{about}{body}")
    if not items:
        lines.append("Пока пусто.")
    return "\n".join(lines)


# ───────────────────────── .type / .love ─────────────────────────

def duration_short(seconds: int) -> str:
    """The same notation the command takes: «5с», «1м», «1м30с»."""
    minutes, rest = divmod(seconds, 60)
    return (f"{minutes}м" if minutes else "") + (f"{rest}с" if rest or not minutes else "")


def type_hint(longest: int) -> str:
    return err("Формат: <code>.type [время] текст</code>\n"
               "Время: <code>5с</code>, <code>1м</code>, <code>1м30с</code> "
               f"(до {duration_short(longest)}); без него по длине текста\n"
               "Пример: <code>.type 10с уже еду</code>")


def type_busy() -> str:
    return err("В этом чате уже «печатаю» другое сообщение. Отменить: <code>.стоп</code>")


def type_started(seconds: int, name: str) -> str:
    return ok(f"«Печатаю» {duration_short(seconds)}, потом отправлю · {esc(name)}. Отменить: <code>.стоп</code>")


def type_cancelled(name: str, text: str) -> str:
    return warn(f"Не отправил · {esc(name)}:\n{full_quote(text, 1000)}")


def type_stopped(name: str) -> str:
    return ok(f"Остановил · {esc(name)}")


# «.love»: 9×9 canvases ('#' = heart, '.' = background), so the picture keeps a white frame on all sides
_HEART_BIG = (".........", "..##.##..", ".#######.", ".#######.", ".#######.", "..#####..", "...###...",
              "....#....", ".........")
_HEART_SMALL = (".........", ".........", "...#.#...", "..#####..", "..#####..", "...###...", "....#....",
                ".........", ".........")


def love_frames() -> list[str]:
    """The states one message goes through (plain text): two heartbeats, colours, red again."""
    def art(canvas: Sequence[str], color: str = "❤️") -> str:
        return "\n".join("".join(color if cell == "#" else "🤍" for cell in row) for row in canvas)

    beat = [art(_HEART_SMALL), art(_HEART_BIG)]
    return beat * 2 + [art(_HEART_BIG, color) for color in ("🧡", "💚", "💙", "💜")] + beat


def love_done(name: str) -> str:
    return ok(f"Отправляю сердце · {esc(name)}")


# ───────────────────────── short guide ─────────────────────────

def short_guide() -> str:
    """Every command in one message («/short_guide», «.кратко»)."""
    blocks = [f"{head('⚡', 'Все команды коротко')}"]
    for title, lines in SHORT_GUIDE:
        blocks.append(f"<b>{title}</b>\n" + "\n".join(lines))
    blocks.append("📖 Подробно: <code>.гайд</code> или /guide")
    return "\n\n".join(blocks)


# ───────────────────────── «заготовки» ─────────────────────────

TEMPLATE_TEXT_MAX = 4000


def templates_screen(items: Sequence[tuple[str, str]]) -> str:
    lines = [head("📝", "Заготовки"), "",
             "В чате с человеком напиши <code>.название</code>: бот уберёт команду и отправит текст.", ""]
    lines += [f"<code>.{esc(name)}</code> {clip(' '.join(text.split()), 40)}" for name, text in items]
    if not items:
        lines.append("Пока пусто. Нажми «➕ Новая заготовка».")
    return "\n".join(lines)


def template_screen(name: str, text: str) -> str:
    return f"{head('📝', f'.{name}')}\n{full_quote(text, TEMPLATE_TEXT_MAX)}"


def template_ask_name(problem: str = "") -> str:
    text = (f"{head('📝', 'Название заготовки')}\n\nПришли одно слово, например <code>привет</code>: "
            "в чате будешь писать <code>.привет</code>.")
    return f"{text}\n\n{problem}" if problem else text


def template_ask_text(name: str) -> str:
    return (f"{head('✏️', 'Текст заготовки')}\n\nПришли текст для <code>.{esc(name)}</code> "
            f"(до {TEMPLATE_TEXT_MAX} символов).")


def template_preview(name: str, text: str) -> str:
    return f"{head('✏️', 'Проверь текст')}\n<code>.{esc(name)}</code>\n{full_quote(text, TEMPLATE_TEXT_MAX)}\nСохранить?"


def template_rename_preview(old: str, new: str) -> str:
    return (f"{head('🔤', 'Новое название')}\n\n<code>.{esc(old)}</code> → <code>.{esc(new)}</code>\n"
            "Сохранить?")


def template_delete_confirm(name: str) -> str:
    return f"{head('🗑', 'Удалить заготовку')}\n\n<code>.{esc(name)}</code> будет удалена."


def template_saved(name: str) -> str:
    return ok(f"Сохранил. В чате напиши <code>.{esc(name)}</code>")


def template_bad_name() -> str:
    return err("Название: одно слово из букв, цифр, «_» или «-», до 32 символов.")


def template_reserved(name: str) -> str:
    return err(f"<code>.{esc(name)}</code> уже занято командой бота. Придумай другое.")


def template_exists(name: str) -> str:
    return err(f"Заготовка <code>.{esc(name)}</code> уже есть. Другое название или измени её.")


def template_limit() -> str:
    return err("Заготовок уже максимум. Удали ненужную.")


def template_no_args(name: str) -> str:
    return err(f"Заготовка отправляется одним словом: <code>.{esc(name)}</code>, без текста после него.")


def template_usage() -> str:
    return err("Формат: <code>/template привет Привет! Чем помочь?</code>")


# ───────────────────────── «не беспокоить» ─────────────────────────

def dnd_screen(on: bool, text: str, passed: Sequence[str], rights: Mapping[str, bool] | None) -> str:
    lines = [
        head("🔕", "Не беспокоить"), "",
        f"Сейчас: {on_off(on)}",
        "Человек получает текст ниже один раз, всё следующее от него удаляется (копии остаются в архиве). "
        "Если сам напишешь ему, до выключения режима его сообщения не удаляются.",
    ]
    if passed:
        lines.append(f"🔓 Пропускаю: {', '.join(passed[:10])}" + (" и другие" if len(passed) > 10 else ""))
    lines.append("Также не действует на .вип и чёрный список.")
    if rights is None:
        lines.append("\n⚠️ Бизнес не подключён: режим не работает.")
    elif not rights["reply"]:
        lines.append("\n⚠️ Нет права отвечать: режим не работает.")
    elif not rights["delete_all"]:
        lines.append("\n⚠️ Нет права удалять любые сообщения: текст отправлю, но удалять не смогу.")
    lines += ["", full_quote(text)]
    return "\n".join(lines)


def dnd_exceptions() -> str:
    return (f"{head('🔓', 'Исключения')}\n\nНажми на человека, чтобы разрешить или запретить ему писать, "
            "пока включено «не беспокоить».\nДругие люди: команда .пропускать в чате или карточка контакта.")


def dnd_ask_text() -> str:
    return f"{head('✏️', 'Текст «не беспокоить»')}\n\nПришли новый текст (до {DND_TEXT_MAX} символов)."


def dnd_preview(text: str) -> str:
    return f"{head('✏️', 'Проверь текст')}\n\n{full_quote(text)}\nСохранить?"


DND_TEXT_MAX = 1000


def dnd_set(on: bool, rights: Mapping[str, bool] | None) -> str:
    if not on:
        return ok("Не беспокоить: выкл. Сообщения больше не удаляются.")
    text = ok("Не беспокоить: вкл")
    if rights is None or not rights["reply"]:
        return f"{text}\n⚠️ Нет права отвечать: пока режим не работает."
    if not rights["delete_all"]:
        return f"{text}\n⚠️ Нет права удалять любые сообщения: текст отправлю, но удалять не смогу."
    return text


def dnd_bad() -> str:
    return err("Формат: <code>/dnd on</code>, <code>/dnd off</code> или просто <code>/dnd</code>")


def dnd_delete_failed(who: str) -> str:
    return warn(f"«Не беспокоить»: не смог удалить сообщение · {who}. "
                "Проверь право «удалять любые сообщения».")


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


def modes_screen(current: str, by_schedule: bool, autoreply_on: bool) -> str:
    sched = " · по расписанию" if by_schedule else ""
    return (f"{head('💬', 'Автоответ')}\n\nРежим: <b>{mode_label(current)}</b>{sched}\n"
            f"Автоответ: {on_off(autoreply_on)}\n\nНажми режим, чтобы включить.")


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


def reply_limits(replies: Sequence[tuple[str, str, bool]]) -> dict[str, int]:
    """How many characters of each mode's text fit on the common screen: short texts stay whole,
    long ones share what is left."""
    items = sorted(((len(text or ""), mode) for mode, text, _ in replies if mode != "off"))
    left, limits = REPLY_BUDGET, {}
    for i, (length, mode) in enumerate(items):
        limits[mode] = min(length, left // (len(items) - i))
        left -= limits[mode]
    return limits


def long_replies(replies: Sequence[tuple[str, str, bool]]) -> list[str]:
    """Modes whose text does not fit the common screen."""
    limits = reply_limits(replies)
    return [mode for mode, text, _ in replies if mode != "off" and len(text or "") > limits[mode]]


def reply_screen(replies: Sequence[tuple[str, str, bool]], current: str, cooldown: float, enabled: bool) -> str:
    limits = reply_limits(replies)
    lines = [head("✏️", "Тексты автоответа"), "",
             f"Автоответ: {on_off(enabled)} · раз в {cooldown:g} ч на человека",
             f"<i>Написал человеку сам: молчит {cooldown:g} ч после твоего сообщения.</i>", ""]
    for mode, text, on in replies:
        if mode == "off":
            continue
        mark = " 👈 сейчас" if mode == current else ""
        body = full_quote(text, limits[mode]) if text else "<i>пусто</i>"
        lines.append(f"{mode_label(mode)} {'✅' if on else '❌'}{mark}\n{body}")
    if long_replies(replies):
        lines.append("Длинный текст целиком: кнопка 👁 ниже.")
    return "\n".join(lines)


def reply_full(mode: str, text: str) -> str:
    return f"{head('✏️', 'Автоответ')} · {mode_label(mode)}\n{full_quote(text)}"


def reply_pick_mode() -> str:
    return f"{head('✏️', 'Текст автоответа')}\n\nДля какого режима?"


def reply_ask_text(mode: str) -> str:
    return f"{head('✏️', 'Текст автоответа')}\n\n{mode_label(mode)}\nПришли новый текст одним сообщением."


def reply_preview(mode: str, text: str) -> str:
    return f"{head('✏️', 'Проверь текст')}\n\n{mode_label(mode)}\n{full_quote(text)}\nСохранить?"


def reply_saved(mode: str) -> str:
    return ok(f"Текст для {mode_label(mode)} сохранён")


def reply_bad() -> str:
    return err("Формат: <code>/set_reply sleep Сплю, отвечу утром</code> (work, sleep, busy)")


def reply_toggled(mode: str, on: bool) -> str:
    return ok(f"Ответ режима {mode_label(mode)}: {on_off(on)}")


def toggle_bad() -> str:
    return err("Формат: <code>/toggle_reply sleep on</code>")


def cooldown_set(hours: float) -> str:
    return ok(f"Один автоответ человеку раз в {hours:g} ч. Столько же он молчит после твоего сообщения")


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
    lines = [head("👥", "Контакты"), ""]
    if not rows:
        lines.append("Контактов пока нет: они появятся, когда тебе напишут.")
    else:
        lines.append("Последние 10. Нажми на имя.\n")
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
    return f"{head('🧹', 'Сбросить контакт?')}\n\n{name}\nУберу все теги, мут и заметки. Архив и бэкап останутся."


# ───────────────────────── unanswered / digest ─────────────────────────

def unanswered(items: Sequence[tuple[str, int, str]], hours: float) -> str:
    """items: (name_html, waiting_seconds, preview)."""
    lines = [head("📥", "Неотвеченные"), ""]
    if not items:
        lines.append(f"Все отвечены ✅ (порог {hours:g} ч)")
        return "\n".join(lines)
    lines.append(f"Ждут дольше {hours:g} ч: <b>{len(items)}</b>\n")
    for name, wait, preview in items[:10]:
        lines.append(f"{name} · ⏳ {waited(wait)}\n<i>{clip(preview, 60)}</i>")
    if len(items) > 10:
        lines.append(f"…и ещё {len(items) - 10}")
    return "\n".join(lines)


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
             f"📨 Входящих: <b>{incoming}</b> · 📤 исходящих: <b>{outgoing}</b>",
             f"🗑 Удалённых: <b>{deleted_n}</b> · ✏️ изменённых: <b>{edited_n}</b>",
             f"💬 Автоответов: <b>{autoreplies}</b> · 🔇 мутом: <b>{purged}</b>",
             f"📥 Неотвеченных сейчас: <b>{unanswered_now}</b>"]
    if top:
        lines.append("\n👥 <b>Топ-5</b>")
        lines += [f"{i}. {esc(name)} · {n}" for i, (name, n) in enumerate(top, 1)]
    chart = hours_chart(buckets)
    if chart:
        lines += ["\n🕓 <b>По часам</b>", chart]
    return "\n".join(lines)


def stats_bad() -> str:
    return err("Формат: <code>/stats week</code> (today, week, month, all)")


# ───────────────────────── search / export ─────────────────────────

def search(query: str, rows: Sequence[tuple[str, str, str, bool]]) -> str:
    """rows: (chat_name_html, when, text, deleted)."""
    lines = [head("🔎", "Поиск по архиву"), ""]
    if not rows:
        lines.append(f"По «{esc(query)}» ничего.")
        return "\n".join(lines)
    lines.append(f"По «{esc(query)}»: {len(rows)}\n")
    for chat, when, text, gone in rows:
        mark = " 🗑" if gone else ""
        lines.append(f"{chat} · {when}{mark}\n<i>{clip(text, 120)}</i>\n")
    return "\n".join(lines).rstrip()


def search_bad() -> str:
    return err("Формат: <code>/search договор</code>")


def export_bad() -> str:
    return err("Формат: <code>/export @username html</code> (txt, json, html)")


def export_empty() -> str:
    return warn("В архиве нет сообщений этого чата.")


def export_caption(name: str, count: int, fmt: str) -> str:
    return f"{head('📤', 'Экспорт чата')}\n{name} · {messages_word(count)} · {fmt}"


def export_pick_contact() -> str:
    return f"{head('📤', 'Экспорт чата')}\n\nВыбери чат:"


def export_pick_format(name: str) -> str:
    return f"{head('📤', 'Экспорт чата')}\n\n{name}\nВыбери формат:"


def export_sent(name: str) -> str:
    return ok(f"Экспорт отправлен · {name}")


EXPORT_LABELS = {"out": "Я", "edited": "изменено", "deleted": "удалено", "purged": "зачищено мутом",
                 "media": "медиа", "history": "история правок"}


# ───────────────────────── per-chat backup ─────────────────────────

BACKUP_HTML = {"deleted": "удалено", "edited": "изменено", "not_saved": "не сохраняется"}


def backup_subtitle(count: int, part: int, total: int) -> str:
    suffix = f" · часть {part} из {total}" if total > 1 else ""
    return f"{messages_word(count)}{suffix}"


def backup_caption(name: str, count: int, part: int, total: int) -> str:
    return (f"{head('💾', 'Бэкап')} · {name}\n{backup_subtitle(count, part, total)}\n"
            "Распакуй zip и открой <code>chat.html</code>.")


def backups_screen(rows: Sequence[tuple[str, int, bool]]) -> str:
    """rows: (name, saved messages, enabled)."""
    lines = [head("💾", "Бэкапы"), ""]
    if not rows:
        lines.append("Пока ни одного. Открой карточку контакта и нажми «💾 Бэкап».")
    else:
        lines += [f"{'✅' if on else '⏸'} {esc(name)} · {messages_word(n)}" for name, n, on in rows]
    return "\n".join(lines)


def backup_empty() -> str:
    return warn("В бэкапе этого чата пока пусто.")


def backup_failed() -> str:
    return err("Бэкап не удался. Подробности в логе.")


def db_backup_caption(filename: str, part: int, total: int) -> str:
    text = f"{head('🗄', 'Копия базы')}\n<code>{esc(filename)}</code>"
    if total > 1:
        text += f"\nЧасть {part} из {total}: склей части по порядку в один .db"
    return text


def db_backup_failed() -> str:
    return err("Копия базы не удалась. Подробности в логе.")


# ───────────────────────── settings ─────────────────────────

def settings_screen(digest_times: Sequence[str], unanswered_hours: float, cache_days: int, max_spam: int,
                    spam_delay: float, tz: str, db_backup_time: str | None) -> str:
    daily = f"каждый день в {db_backup_time}" if db_backup_time else "выкл"
    return (
        f"{head('⚙️', 'Настройки')}\n\n"
        f"📥 Дайджесты: <b>{', '.join(digest_times) or 'выкл'}</b>\n"
        f"⏳ Порог неотвеченных: <b>{unanswered_hours:g} ч</b>\n"
        f"🗄 Срок архива: <b>{cache_days} дн</b> (кроме вип и keep)\n"
        f"💽 Копия базы: <b>{daily}</b>\n"
        f"💬 .спам: <b>{max_spam or 'без лимита'}</b>, пауза <b>{spam_delay:g} с</b>\n"
        f"🌍 Часовой пояс: <b>{esc(tz)}</b>"
    )


def notifications_screen() -> str:
    return f"{head('🔔', 'Уведомления')}\n\nО чём писать тебе. Нажми, чтобы переключить."


def notify_label(event: str, own: bool) -> str:
    if event == "deleted":
        return "Мои удалённые" if own else "Удалённые собеседника"
    return "Мои правки" if own else "Правки собеседника"


SETTING_PROMPTS = {
    "digest": ("📥", "Время дайджестов", "Пришли время через запятую.\nПример: <code>09:00, 21:00</code>"),
    "cache": ("🗄", "Срок архива", "Сколько дней хранить архив и медиа? От 1 до 3650.\nПример: <code>30</code>"),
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


# ───────────────────────── toasts ─────────────────────────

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


def toast_expired() -> str:
    return "Подробности уже удалены из архива"


def toast_mute(on: bool) -> str:
    return "🔇 Мут включён" if on else "Мут снят"


def toast_dnd(on: bool) -> str:
    return "Не беспокоить: вкл" if on else "Не беспокоить: выкл"


def toast_template_limit() -> str:
    return "Заготовок уже максимум"


def toast_db_backup(on: bool) -> str:
    return "💽 Копия базы раз в сутки" if on else "Копия базы выключена"


def toast_backup_on() -> str:
    return "💾 Бэкап включён, копирую архив…"


def toast_backup_off() -> str:
    return "Бэкап выключен. Сохранённое осталось"


def toast_backup_building() -> str:
    return "📦 Собираю zip…"


# ───────────────────────── Mini App ─────────────────────────

BTN["app"] = "📱 Открыть keykey"


def app_home(connected: bool) -> str:
    text = (
        f"{BRAND.split()[0]} <b>keykey</b>: твой личный менеджер\n\n"
        "Все настройки теперь в приложении: автоответ и его меню, режимы, «не беспокоить», "
        "заготовки, напоминания, контакты. Здесь я присылаю только уведомления."
    )
    if not connected:
        text += "\n\n⚠️ <b>Бизнес-аккаунт ещё не подключён</b>\n" + CONNECT_STEPS
    return text


def app_not_configured() -> str:
    return warn("Адрес приложения не задан: нужна переменная WEBAPP_URL в .env")


def in_app(what: str) -> str:
    return f"{what} теперь в приложении 👇"


def tree_media_ask(title: str) -> str:
    return (f"{head('🖼', 'Медиа для варианта')}\n«{esc(title)}»\n\n"
            "Пришли сюда фото, видео, GIF, файл, голосовое или стикер. Жду 10 минут.")


def tree_media_saved(title: str, kind: str) -> str:
    return ok(f"{MEDIA_TITLE.get(kind, kind).capitalize()} прикреплено к варианту «{esc(title)}»")


def tree_media_late() -> str:
    return warn("Вариант не ждёт медиа: открой его в приложении и нажми «Прикрепить медиа»")
