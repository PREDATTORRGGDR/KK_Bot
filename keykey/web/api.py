"""Mini App JSON API. Every /api call carries Telegram initData in X-Init-Data; only the owner passes.

GET  /api/state            everything the app shows on its main screens
POST /api/<action>         one change; body is JSON, the answer is {"ok": true, ...} or {"ok": false, "error": "..."}
"""
from __future__ import annotations

import logging
import time
from datetime import datetime
from typing import Any, Awaitable, Callable

from aiohttp import web
from aiogram.types import BufferedInputFile

from keykey import texts as T
from keykey.container import Services
from keykey.handlers.inline_commands import add_note, check_template_name, reset_contact, set_tag
from keykey.guide_texts import PAGES as GUIDE
from keykey.prefs import AR_TEXTS, FLAGS, SETTING_KEYS, apply_setting, validate_setting
from keykey.services.ar_tree import MEDIA_KINDS, TEXT_MAX, TITLE_MAX, render_menu
from keykey.services.contacts import normalize_tag
from keykey.services.export import FORMATS
from keykey.services.modes import MODES, parse_range
from keykey.services.reminders import parse_when
from keykey.services.stats import PERIODS
from keykey.tags import TAG_REGISTRY
from keykey.utils import fmt_ts, full_name, notify_owner, now_ts
from keykey.web.auth import AuthError, check_init_data

logger = logging.getLogger("keykey.web")

NOTIFY_SWITCHES = (("deleted", False), ("edited", False), ("deleted", True), ("edited", True))
TAG_LABELS = {"vip": "Вип", "quiet": "Тихо", "mute": "Мут", "ignore": "Игнор", "pass": "Пропускать"}
TAG_HINTS = {"vip": "Пуш на каждое сообщение, «не беспокоить» не действует",
             "quiet": "Без автоответа и пушей", "mute": "Его новые сообщения удаляются",
             "ignore": "Без автоответа", "pass": "«Не беспокоить» не действует"}
MEDIA_WAIT = 600  # seconds the bot waits for the owner's photo for a menu option

Handler = Callable[[Services, dict], Awaitable[dict]]
ACTIONS: dict[str, Handler] = {}


class Fail(Exception):
    """A refusal the owner sees as a toast."""


def action(name: str) -> Callable[[Handler], Handler]:
    def deco(fn: Handler) -> Handler:
        ACTIONS[name] = fn
        return fn
    return deco


# ───────── helpers ─────────

def _int(body: dict, key: str) -> int:
    try:
        return int(body[key])
    except (KeyError, TypeError, ValueError):
        raise Fail("Не хватает данных, обнови приложение") from None


def _opt_int(body: dict, key: str) -> int | None:
    return None if body.get(key) in (None, "") else _int(body, key)


def _text(body: dict, key: str, limit: int, *, required: bool = True) -> str:
    value = str(body.get(key) or "").strip()
    if required and not value:
        raise Fail("Поле не может быть пустым")
    if len(value) > limit:
        raise Fail(f"Слишком длинно: максимум {limit} символов")
    return value


def _bool(body: dict, key: str) -> bool:
    return bool(body.get(key))


async def _name(svc: Services, uid: int) -> str:
    return (await svc.contacts.get(uid)).name


def _contact_row(c: Any) -> dict:
    return {"id": c.user_id, "name": full_name(c.first_name, c.last_name) or str(c.user_id), "username": c.username}


# ───────── state ─────────

async def build_state(svc: Services) -> dict:
    p = svc.prefs
    conn = await svc.connections.active()
    mode, source = await svc.modes.effective_mode()
    reminders = []
    for r in await svc.reminders.all():
        reminders.append({"id": r.id, "due": fmt_ts(r.due_at, p.zone), "chat": await _name(svc, r.chat_id) if r.chat_id else "",
                          "text": r.text or r.quote or ""})
    blacklist = await svc.db.fetchall(
        "SELECT b.user_id, c.first_name, c.last_name, c.username FROM blacklist b "
        "LEFT JOIN contacts c ON c.user_id = b.user_id ORDER BY b.created_at DESC")
    waiting = await svc.unanswered.list()
    return {
        "status": {
            "connected": conn is not None,
            "rights": conn.rights() if conn else None,
            "mode": mode, "mode_source": source, "manual_mode": await svc.modes.manual_mode(),
            "autoreply_on": p.autoreply_on, "dnd_on": p.dnd_on,
        },
        "modes": [{"mode": m, "label": T.mode_label(m), "text": text, "enabled": enabled}
                  for m, text, enabled in await svc.modes.all_replies()],
        "cooldown_hours": await svc.modes.cooldown_hours(),
        "schedule": {"enabled": await svc.modes.schedule_enabled(), "tz": p.tz,
                     "rules": [{"id": r.id, "mode": r.mode, "start": r.start, "end": r.end}
                               for r in await svc.modes.rules()]},
        "tree": [n.as_dict() for n in await svc.tree.tree()],
        "menu": {"modes": p.ar_menu_modes, "timeout_min": p.ar_timeout_min,
                 "texts": {k: p.ar_text(k) for k in AR_TEXTS}, "defaults": AR_TEXTS,
                 "waiting_media": svc.tree.waiting[0] if svc.tree.waiting else None},
        "dnd": {"on": p.dnd_on, "text": p.dnd_text,
                "passed": [_contact_row(c) for c in await svc.contacts.tagged("pass")]},
        "templates": [{"id": t.id, "name": t.name, "text": t.text} for t in await svc.templates.all()],
        "reminders": reminders,
        "unanswered": [{"id": w.chat_id, "name": full_name(w.first_name, w.last_name) or str(w.chat_id),
                        "username": w.username, "waiting": T.waited(w.waiting),
                        "preview": T.preview_of(w.text, w.msg_type)} for w in waiting],
        "unanswered_hours": p.unanswered_hours,
        "settings": {"digest": ", ".join(p.digest_times), "cache": p.cache_days, "spam": p.max_spam,
                     "spam_delay": p.spam_delay, "tz": p.tz, "backup_auto": p.backup_auto,
                     "backup_time": p.backup_time},
        "notify": [{"event": e, "own": own, "on": p.notify(e, own)} for e, own in NOTIFY_SWITCHES],
        "flags": {k: p.flag(k) for k in FLAGS},
        "blacklist": [{"id": r["user_id"], "name": full_name(r["first_name"], r["last_name"]) or str(r["user_id"]),
                       "username": r["username"]} for r in blacklist],
        "tags": [{"tag": t, "icon": b.icon, "label": TAG_LABELS.get(t, t), "hint": TAG_HINTS.get(t, ""),
                  "needs_rights": b.needs_delete_all} for t, b in TAG_REGISTRY.items() if b.set_cmds],
    }


# ───────── modes, autoreply, schedule ─────────

@action("mode")
async def a_mode(svc: Services, body: dict) -> dict:
    mode = str(body.get("mode"))
    if mode not in MODES:
        raise Fail("Нет такого режима")
    await svc.modes.set_mode(mode)
    return {}


@action("autoreply")
async def a_autoreply(svc: Services, body: dict) -> dict:
    if "on" in body:
        await svc.prefs.set_autoreply_on(_bool(body, "on"))
    if "cooldown_hours" in body:
        try:
            hours = float(str(body["cooldown_hours"]).replace(",", "."))
        except ValueError:
            raise Fail("Период — число часов") from None
        if not 0 <= hours <= 720:
            raise Fail("Период от 0 до 720 часов")
        await svc.modes.set_cooldown_hours(hours)
    return {}


@action("reply")
async def a_reply(svc: Services, body: dict) -> dict:
    mode = str(body.get("mode"))
    if mode not in MODES or mode == "off":
        raise Fail("Нет такого режима")
    if "text" in body:
        await svc.modes.set_reply_text(mode, _text(body, "text", 4000))
    if "enabled" in body:
        await svc.modes.set_reply_enabled(mode, _bool(body, "enabled"))
    return {}


@action("schedule")
async def a_schedule(svc: Services, body: dict) -> dict:
    await svc.modes.set_schedule_enabled(_bool(body, "enabled"))
    return {}


@action("schedule_add")
async def a_schedule_add(svc: Services, body: dict) -> dict:
    mode = str(body.get("mode"))
    parsed = parse_range(f"{body.get('start', '')}-{body.get('end', '')}")
    if mode not in MODES or parsed is None:
        raise Fail("Укажи режим и время, например 00:00 и 08:00")
    await svc.modes.add_rule(mode, *parsed)
    return {}


@action("schedule_delete")
async def a_schedule_delete(svc: Services, body: dict) -> dict:
    await svc.modes.delete_rule(_int(body, "id"))
    return {}


# ───────── autoreply menu tree ─────────

def _tree_error(code: str) -> Fail:
    return Fail({"not_found": "Вариант уже удалён", "too_many": "Слишком много вариантов (максимум 300)",
                 "too_many_children": "В одном меню максимум 20 вариантов",
                 "too_deep": "Слишком глубоко: максимум 10 уровней"}.get(code, "Не получилось"))


@action("tree_add")
async def a_tree_add(svc: Services, body: dict) -> dict:
    result = await svc.tree.add(_opt_int(body, "parent_id"), _text(body, "title", TITLE_MAX),
                                _text(body, "text", TEXT_MAX, required=False))
    if isinstance(result, str):
        raise _tree_error(result)
    return {"id": result.id}


@action("tree_update")
async def a_tree_update(svc: Services, body: dict) -> dict:
    if not await svc.tree.update(_int(body, "id"), _text(body, "title", TITLE_MAX),
                                 _text(body, "text", TEXT_MAX, required=False)):
        raise _tree_error("not_found")
    return {}


@action("tree_delete")
async def a_tree_delete(svc: Services, body: dict) -> dict:
    if not await svc.tree.delete(_int(body, "id")):
        raise _tree_error("not_found")
    return {}


@action("tree_move")
async def a_tree_move(svc: Services, body: dict) -> dict:
    await svc.tree.move(_int(body, "id"), -1 if _int(body, "delta") < 0 else 1)
    return {}


@action("tree_media_wait")
async def a_tree_media_wait(svc: Services, body: dict) -> dict:
    """The next photo / video / file the owner sends to the bot becomes this option's media."""
    node = await svc.tree.get(_int(body, "id"))
    if node is None:
        raise _tree_error("not_found")
    svc.tree.waiting = (node.id, time.monotonic() + MEDIA_WAIT)
    await notify_owner(svc.bot, svc.config, T.tree_media_ask(node.title))
    return {}


@action("tree_media_clear")
async def a_tree_media_clear(svc: Services, body: dict) -> dict:
    await svc.tree.set_media(_int(body, "id"), None, None)
    return {}


@action("tree_preview")
async def a_tree_preview(svc: Services, body: dict) -> dict:
    """How the person sees the root menu (node_id empty) or a submenu."""
    node_id = _opt_int(body, "node_id")
    node = await svc.tree.get(node_id) if node_id else None
    mode = str(body.get("mode") or (await svc.modes.effective_mode())[0])
    greeting, _ = await svc.modes.get_reply(mode if mode in MODES else "work")
    options = await svc.tree.children(node.id if node else None)
    if node is not None and not options:
        hint = svc.prefs.ar_text("ar_leaf_hint").strip()
        return {"text": "\n\n".join(p for p in (node.text.strip(), hint) if p), "media": node.media_kind}
    return {"text": render_menu(node.text if node else greeting, [o.title for o in options],
                                can_go_back=node is not None, prompt=svc.prefs.ar_text("ar_prompt")),
            "media": None}


@action("menu_settings")
async def a_menu_settings(svc: Services, body: dict) -> dict:
    if "modes" in body:
        modes = [m for m in body.get("modes") or [] if m in MODES and m != "off"]
        await svc.prefs.set_ar_menu_modes(modes)
    if "timeout_min" in body:
        minutes = _int(body, "timeout_min")
        if not 1 <= minutes <= 7 * 24 * 60:
            raise Fail("Таймаут от 1 минуты до 7 дней")
        await svc.prefs.set_ar_timeout_min(minutes)
    for key, value in (body.get("texts") or {}).items():
        if key in AR_TEXTS:
            text = str(value).strip()
            if len(text) > 1000:
                raise Fail("Слишком длинный текст подсказки")
            await svc.prefs.set_ar_text(key, text)  # empty = this hint is not sent
    return {}


# ───────── «не беспокоить» ─────────

@action("dnd")
async def a_dnd(svc: Services, body: dict) -> dict:
    if "text" in body:
        await svc.prefs.set_dnd_text(_text(body, "text", T.DND_TEXT_MAX))
    if "on" in body:
        await svc.dnd.set_on(_bool(body, "on"))
    return {}


# ───────── templates, reminders ─────────

@action("template_save")
async def a_template_save(svc: Services, body: dict) -> dict:
    name, problem = check_template_name(str(body.get("name") or ""))
    if name is None:
        raise Fail(_plain(problem))
    text = _text(body, "text", T.TEMPLATE_TEXT_MAX)
    template_id = _opt_int(body, "id")
    other = await svc.templates.get(name)
    if other is not None and other.id != template_id:
        raise Fail(f"Заготовка .{name} уже есть")
    if template_id is not None:
        item = await svc.templates.by_id(template_id)
        if item is None:
            raise Fail("Заготовка уже удалена")
        if item.name != name:
            await svc.templates.rename(item.id, name)
    if not await svc.templates.save(name, text):
        raise Fail("Слишком много заготовок")
    return {}


@action("template_delete")
async def a_template_delete(svc: Services, body: dict) -> dict:
    await svc.templates.delete(_int(body, "id"))
    return {}


@action("reminder_add")
async def a_reminder_add(svc: Services, body: dict) -> dict:
    parsed = parse_when(_text(body, "text", 600), datetime.now(svc.prefs.zone))
    if parsed is None:
        raise Fail("Не понял когда. Примеры: «30м позвонить», «завтра 10:00 отчёт», «2ч»")
    due, text = parsed
    if not await svc.reminders.add(None, text, None, due):
        raise Fail("Слишком много напоминаний")
    return {"due": fmt_ts(due, svc.prefs.zone)}


@action("reminder_delete")
async def a_reminder_delete(svc: Services, body: dict) -> dict:
    await svc.reminders.delete(_int(body, "id"))
    return {}


# ───────── contacts ─────────

@action("contacts")
async def a_contacts(svc: Services, body: dict) -> dict:
    query = str(body.get("q") or "").strip()
    found = await svc.contacts.search(query, 30) if query else await svc.contacts.recent(30)
    rows = []
    for c in found:
        row = _contact_row(c)
        row["tags"] = await svc.contacts.tags_line(c.user_id)
        rows.append(row)
    return {"items": rows}


@action("contact")
async def a_contact(svc: Services, body: dict) -> dict:
    uid = _int(body, "id")
    tags = await svc.contacts.tags(uid)
    return {**await svc.contacts.profile(uid),
            "tags": sorted(tags), "labels": sorted(t for t in tags if t not in TAG_REGISTRY),
            "blocked": await svc.autoreply.is_blacklisted(uid),
            "backup_on": await svc.backup.enabled(uid), "backup_count": await svc.backup.count(uid)}


@action("note_delete")
async def a_note_delete(svc: Services, body: dict) -> dict:
    if not await svc.contacts.delete_note(_int(body, "id"), _int(body, "note_id")):
        raise Fail("Заметка уже удалена")
    return {}


@action("contact_tag")
async def a_contact_tag(svc: Services, body: dict) -> dict:
    uid, tag, on = _int(body, "id"), str(body.get("tag") or ""), _bool(body, "on")
    if tag not in TAG_REGISTRY:
        tag = normalize_tag(tag) or ""
        if not tag:
            raise Fail("Метка: буквы, цифры, _ и -, до 32 символов")
        if on:
            await svc.contacts.add_tag(uid, tag)
        else:
            await svc.contacts.remove_tag(uid, tag)
        return {}
    ok, text = await set_tag(svc, uid, tag, on)
    if not ok and on:
        raise Fail(_plain(text))
    return {}


@action("autoreply_reset")
async def a_autoreply_reset(svc: Services, body: dict) -> dict:
    """One chat (id) or everybody (no id): the next message gets the greeting and the menu again."""
    chat_id = _opt_int(body, "id")
    await svc.autoreply.reset(chat_id)
    return {"toast": "Автоответчик сброшен" if chat_id else "Автоответчик сброшен для всех"}


@action("contact_note")
async def a_contact_note(svc: Services, body: dict) -> dict:
    await add_note(svc, _int(body, "id"), _text(body, "text", 2000))
    return {}


@action("contact_reset")
async def a_contact_reset(svc: Services, body: dict) -> dict:
    await reset_contact(svc, _int(body, "id"))
    return {}


@action("contact_block")
async def a_contact_block(svc: Services, body: dict) -> dict:
    uid = _int(body, "id")
    if _bool(body, "on"):
        await svc.db.execute("INSERT OR IGNORE INTO blacklist (user_id, created_at) VALUES (?, ?)", (uid, now_ts()))
    else:
        await svc.db.execute("DELETE FROM blacklist WHERE user_id = ?", (uid,))
    return {}


@action("contact_share")
async def a_contact_share(svc: Services, body: dict) -> dict:
    hint = await svc.share.send(_int(body, "id"))
    await notify_owner(svc.bot, svc.config, hint)
    return {"toast": "Контакт в чате с ботом"}


@action("contact_backup")
async def a_contact_backup(svc: Services, body: dict) -> dict:
    uid = _int(body, "id")
    if _bool(body, "on"):
        await svc.backup.enable(uid)
    else:
        await svc.backup.disable(uid)
    return {}


@action("contact_backup_send")
async def a_contact_backup_send(svc: Services, body: dict) -> dict:
    if await svc.backup.send(_int(body, "id")) is None:
        raise Fail("В бэкапе пока ничего нет")
    return {"toast": "Бэкап в чате с ботом"}


@action("contact_export")
async def a_contact_export(svc: Services, body: dict) -> dict:
    uid, fmt = _int(body, "id"), str(body.get("fmt"))
    if fmt not in FORMATS:
        raise Fail("Нет такого формата")
    result = await svc.export.export_chat(uid, fmt)
    if result is None:
        raise Fail("В архиве нет сообщений этого чата")
    data, filename, count = result
    label = (await svc.contacts.get(uid)).label
    await svc.bot.send_document(svc.config.owner_id, BufferedInputFile(data, filename),
                                caption=T.export_caption(label, count, fmt))
    return {"toast": "Файл в чате с ботом"}


# ───────── stats, backups, guide ─────────

@action("stats")
async def a_stats(svc: Services, body: dict) -> dict:
    period = str(body.get("period"))
    period = period if period in PERIODS else "today"
    s = await svc.stats.collect(period)
    return {"period": period, "incoming": s.incoming, "outgoing": s.outgoing,
            "top": [{"name": name, "count": n} for name, n in s.top], "buckets": s.buckets,
            "deleted": s.deleted, "edited": s.edited, "autoreplies": s.autoreplies, "purged": s.purged,
            "unanswered": s.unanswered_now}


@action("backups")
async def a_backups(svc: Services, body: dict) -> dict:
    rows = await svc.backup.chats()
    return {"items": [{"id": r["chat_id"], "name": full_name(r["first_name"], r["last_name"]) or str(r["chat_id"]),
                       "count": r["n"], "on": bool(r["enabled"])} for r in rows]}


@action("guide")
async def a_guide(svc: Services, body: dict) -> dict:
    return {"pages": [{"key": k, "title": title, "summary": summary, "body": text.strip()}
                      for k, (title, summary, text) in GUIDE.items()]}


@action("search")
async def a_search(svc: Services, body: dict) -> dict:
    query = _text(body, "q", 100)
    if len(query) < 2:
        raise Fail("Хотя бы 2 буквы")
    rows = await svc.export.search(query, 30)
    return {"items": [{"chat_id": r["chat_id"], "name": full_name(r["first_name"], r["last_name"]) or str(r["chat_id"]),
                       "when": fmt_ts(r["date"], svc.prefs.zone), "text": r["text"] or "",
                       "deleted": r["deleted_at"] is not None} for r in rows]}


@action("status")
async def a_status(svc: Services, body: dict) -> dict:
    conns = await svc.connections.all()
    row = await svc.db.fetchone("SELECT COUNT(*) AS n, COUNT(DISTINCT chat_id) AS chats, MAX(date) AS last FROM messages")
    return {"connections": [{"enabled": c.is_enabled, "reply": c.can_reply, "delete": c.can_delete,
                             "delete_all": c.can_delete_all} for c in conns],
            "messages": int(row["n"] or 0), "chats": int(row["chats"] or 0),
            "last": fmt_ts(row["last"], svc.prefs.zone) if row["last"] else None,
            "cache_days": svc.prefs.cache_days}


# ───────── settings ─────────

@action("setting")
async def a_setting(svc: Services, body: dict) -> dict:
    key = str(body.get("key"))
    if key not in SETTING_KEYS:
        raise Fail("Нет такой настройки")
    value = validate_setting(key, str(body.get("value") or ""))
    if value is None:
        raise Fail(_plain(T.setting_invalid(key)))
    await apply_setting(svc.prefs, key, value)
    return {}


@action("unanswered_dismiss")
async def a_unanswered_dismiss(svc: Services, body: dict) -> dict:
    """«Отметить все» (no ids) or one chat: off the list until the person writes again."""
    ids = body.get("ids")
    if ids is not None and not (isinstance(ids, list) and all(isinstance(i, int) for i in ids)):
        raise Fail("Не хватает данных, обнови приложение")
    n = await svc.unanswered.dismiss(ids)
    return {"count": n}


@action("unanswered_hours")
async def a_unanswered_hours(svc: Services, body: dict) -> dict:
    try:
        hours = float(str(body.get("hours")).replace(",", "."))
    except ValueError:
        raise Fail("Число часов") from None
    if not 1 <= hours <= 168:
        raise Fail("От 1 до 168 часов")
    await svc.prefs.set_unanswered_hours(hours)
    return {}


@action("notify")
async def a_notify(svc: Services, body: dict) -> dict:
    event, own = str(body.get("event")), _bool(body, "own")
    if (event, own) not in NOTIFY_SWITCHES:
        raise Fail("Нет такого уведомления")
    if svc.prefs.notify(event, own) != _bool(body, "on"):
        await svc.prefs.toggle_notify(event, own)
    return {}


@action("flag")
async def a_flag(svc: Services, body: dict) -> dict:
    key = str(body.get("key"))
    if key not in FLAGS:
        raise Fail("Нет такого переключателя")
    await svc.prefs.set_flag(key, _bool(body, "on"))
    return {}


@action("db_backup_auto")
async def a_db_backup_auto(svc: Services, body: dict) -> dict:
    await svc.prefs.set_backup_auto(_bool(body, "on"))
    return {}


@action("db_backup_now")
async def a_db_backup_now(svc: Services, body: dict) -> dict:
    await svc.db_backup.run()
    return {"toast": "Копия базы в чате с ботом"}


def _plain(html_text: str) -> str:
    """Telegram HTML -> plain text for a toast."""
    import html as _html
    import re
    return _html.unescape(re.sub(r"<[^>]+>", "", html_text)).strip()


# ───────── aiohttp glue ─────────

def owner_only(svc: Services) -> Callable:
    @web.middleware
    async def middleware(request: web.Request, handler: Callable) -> web.StreamResponse:
        if not request.path.startswith("/api/"):
            return await handler(request)
        try:
            check_init_data(request.headers.get("X-Init-Data", ""), svc.config.bot_token.get_secret_value(),
                            svc.config.owner_id)
        except AuthError as exc:
            logger.warning("Mini App auth refused (%s) from %s", exc, request.headers.get("X-Real-IP") or request.remote)
            return web.json_response({"ok": False, "error": "Нет доступа"}, status=403)
        response = await handler(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    return middleware


def setup_routes(app: web.Application, svc: Services) -> None:
    async def state(request: web.Request) -> web.Response:
        return web.json_response({"ok": True, **await build_state(svc)})

    async def run(request: web.Request) -> web.Response:
        handler = ACTIONS.get(request.match_info["name"])
        if handler is None:
            return web.json_response({"ok": False, "error": "Неизвестное действие"}, status=404)
        try:
            body = await request.json()
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return web.json_response({"ok": False, "error": "Неверный запрос"}, status=400)
        try:
            result = await handler(svc, body)
        except Fail as exc:
            return web.json_response({"ok": False, "error": str(exc)})
        except Exception:
            logger.exception("Mini App action %s failed", request.match_info["name"])
            return web.json_response({"ok": False, "error": "Ошибка на сервере, подробности в логе"}, status=500)
        return web.json_response({"ok": True, **result})

    app.router.add_get("/api/state", state)
    app.router.add_post("/api/{name}", run)
