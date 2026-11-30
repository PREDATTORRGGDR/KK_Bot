"""Inline keyboards. Labels come from texts.BTN; callback data is CB(a=action, v=value)."""
from __future__ import annotations

from typing import Sequence

from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from keykey import texts as T
from keykey.services.export import FORMATS
from keykey.services.modes import MODES
from keykey.services.stats import PERIODS

SEP = ","  # separator inside CB.v (':' is reserved by CallbackData)


class CB(CallbackData, prefix="k"):
    a: str
    v: str = ""


def b(text: str, a: str, *v: object) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=CB(a=a, v=SEP.join(map(str, v))).pack())


def url(text: str, link: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, url=link)


def back(a: str = "menu", *v: object) -> InlineKeyboardButton:
    return b(T.BTN["back"], a, *v)


def kb(*rows: Sequence[InlineKeyboardButton]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[list(r) for r in rows if r])


def chunk(items: Sequence[InlineKeyboardButton], n: int) -> list[list[InlineKeyboardButton]]:
    return [list(items[i:i + n]) for i in range(0, len(items), n)]


# ───────── screens ─────────

def start(connected: bool) -> InlineKeyboardMarkup:
    rows = [[b(T.BTN["menu"], "menu"), b(T.BTN["help"], "help")]]
    if not connected:
        rows.append([b(T.BTN["connect"], "connect")])
    return kb(*rows)


def connect() -> InlineKeyboardMarkup:
    return kb([url(T.BTN["tg_settings"], "tg://settings")], [back("start")])


def menu(dnd_on: bool = False) -> InlineKeyboardMarkup:
    B = T.BTN
    return kb(
        [b(B["dnd_on"] if dnd_on else B["dnd"], "dnd")],
        [b(B["templates"], "tpl"), b(B["reminders"], "rem")],
        [b(B["reply"], "modes"), b(B["contacts"], "contacts")],
        [b(B["unanswered"], "un"), b(B["stats"], "st", "today")],
        [b(B["settings"], "settings"), b(B["help"], "help")],
    )


def only_back(a: str = "menu", *v: object) -> InlineKeyboardMarkup:
    return kb([back(a, *v)])


def help_main() -> InlineKeyboardMarkup:
    B = T.BTN
    return kb(
        [b(B["guide"], "g"), b(B["short_guide"], "sg")],
        [b(B["help_media"], "hb", "media"), b(B["help_contacts"], "hb", "contacts")],
        [b(B["help_fun"], "hb", "fun"), b(B["help_modes"], "hb", "modes")],
        [b(B["help_account"], "hb", "account")],
        [back("menu")],
    )


def modes(current: str) -> InlineKeyboardMarkup:
    mode_btns = [b(("✅ " if m == current else "") + T.mode_label(m), "mode", m) for m in MODES]
    return kb(*chunk(mode_btns, 2), [b(T.BTN["reply_texts"], "reply"), b(T.BTN["schedule"], "sch")], [back("menu")])


def schedule(enabled: bool, rule_ids: Sequence[tuple[int, str]]) -> InlineKeyboardMarkup:
    rows = [[b(f"🗑 {label}", "sch_d", rid)] for rid, label in rule_ids]
    rows.append([b(T.BTN["sched_add"], "sch_add")])
    rows.append([b(T.BTN["sched_on"] if enabled else T.BTN["sched_off"], "sch_t")])
    rows.append([back("modes")])
    return kb(*rows)


def schedule_modes() -> InlineKeyboardMarkup:
    return kb(*chunk([b(T.mode_label(m), "sch_m", m) for m in MODES], 2), [back("sch")])


def hours(a: str, prefix: Sequence[object], back_to: tuple[str, ...]) -> InlineKeyboardMarkup:
    btns = [b(f"{h:02d}:00", a, *prefix, f"{h:02d}") for h in range(24)]
    return kb(*chunk(btns, 6), [back(*back_to)])


def reply(replies: Sequence[tuple[str, str, bool]], enabled: bool,
          long: Sequence[str] = ()) -> InlineKeyboardMarkup:
    B = T.BTN
    toggles = [b(f"{T.mode_label(m)} {'✅' if on else '❌'}", "rp_t", m) for m, _, on in replies if m != "off"]
    return kb(
        toggles,
        [b(f"👁 {T.mode_label(m)}", "rp_v", m) for m in long],
        [b(B["edit_text"], "rp_edit")],
        [b(B["cd_minus"], "cd", "-1"), b(B["cd_plus"], "cd", "+1"), b(B["cd_24"], "cd", "24")],
        [b(B["reply_on"] if enabled else B["reply_off"], "rp_all")],
        [back("modes")],
    )


def dnd(on: bool) -> InlineKeyboardMarkup:
    B = T.BTN
    return kb([b(B["dnd_on"] if on else B["dnd_off"], "dnd_t")], [b(B["edit_text"], "dnd_e")],
              [b(B["dnd_pass"], "dnd_x")], [back("menu")])


def dnd_exceptions(items: Sequence[tuple[int, str, bool]]) -> InlineKeyboardMarkup:
    """items: (user id, label, passed)."""
    return kb(*[[b(f"{'🔓 ' if passed else ''}{label}"[:60], "dnd_p", uid)] for uid, label, passed in items],
              [back("dnd")])


def reminders(ids: Sequence[int]) -> InlineKeyboardMarkup:
    """One delete button per line of the list, same numbers."""
    buttons = [b(f"🗑 {number}", "rem_d", rid) for number, rid in enumerate(ids, start=1)]
    return kb(*chunk(buttons, 5), [back("menu")])


def short_guide() -> InlineKeyboardMarkup:
    return kb([b(T.BTN["guide"], "g")], [back("menu")])


def guide(page: str) -> InlineKeyboardMarkup:
    B = T.BTN
    keys = list(T.PAGES)
    if page not in keys:
        return kb(*chunk([b(T.guide_button(k), "g", k) for k in keys], 2), [b(T.BTN["short_guide"], "sg")],
                  [back("menu")])
    i = keys.index(page)
    turn = []
    if i > 0:
        turn.append(b(B["guide_prev"], "g", keys[i - 1]))
    if i < len(keys) - 1:
        turn.append(b(B["guide_next"], "g", keys[i + 1]))
    return kb(turn, [b(B["guide_index"], "g")], [back("menu")])


def templates(items: Sequence[tuple[int, str]]) -> InlineKeyboardMarkup:
    buttons = [b(f".{name}"[:60], "tpl_v", tid) for tid, name in items]
    return kb(*chunk(buttons, 2), [b(T.BTN["tpl_add"], "tpl_add")], [back("menu")])


def template(template_id: int) -> InlineKeyboardMarkup:
    B = T.BTN
    return kb([b(B["edit_text"], "tpl_e", template_id)],
              [b(B["tpl_rename"], "tpl_r", template_id), b(B["tpl_delete"], "tpl_d", template_id)],
              [back("tpl")])


def template_delete(template_id: int) -> InlineKeyboardMarkup:
    return kb([b(T.BTN["tpl_delete_yes"], "tpl_dy", template_id), back("tpl_v", template_id)])


def reply_full(mode: str) -> InlineKeyboardMarkup:
    return kb([b(T.BTN["edit_text"], "rp_m", mode)], [back("reply")])


def reply_modes() -> InlineKeyboardMarkup:
    return kb([b(T.mode_label(m), "rp_m", m) for m in MODES if m != "off"], [back("reply")])


def confirm(back_to: tuple[str, ...]) -> InlineKeyboardMarkup:
    return kb([b(T.BTN["save"], "save"), back(*back_to)])


def cancel(back_to: tuple[str, ...]) -> InlineKeyboardMarkup:
    return only_back(*back_to)


def contacts(items: Sequence[tuple[int, str]], back_to: str = "menu", backups: bool = True) -> InlineKeyboardMarkup:
    rows = [[b(label[:60], "ct", uid)] for uid, label in items]
    tools = [b(T.BTN["search"], "c_search")]
    if backups:
        tools.append(b(T.BTN["backups"], "bkl"))
    rows.append(tools)
    rows.append([back(back_to)])
    return kb(*rows)


def card(uid: int, tags: set[str], backup_on: bool, has_backup: bool) -> InlineKeyboardMarkup:
    B = T.BTN

    def t(tag: str) -> InlineKeyboardButton:
        return b(("✅ " if tag in tags else "") + B[tag], "tg", uid, tag)

    backup_row = [b(("✅ " if backup_on else "") + B["backup"], "bkt", uid)]
    if has_backup:
        backup_row.append(b(B["backup_get"], "bkd", uid))
    return kb(
        [t("mute"), t("quiet")],
        [t("vip"), t("ignore")],
        [t("pass"), b(B["share"], "shr", uid)],
        backup_row,
        [b(B["info"], "info", uid), b(B["export"], "ex_c", uid)],
        [b(B["note"], "note", uid), b(B["reset"], "rs", uid)],
        [back("contacts")],
    )


def info(uid: int) -> InlineKeyboardMarkup:
    return only_back("ct", uid)


def backups(items: Sequence[tuple[int, str]]) -> InlineKeyboardMarkup:
    return kb(*[[b(label[:60], "ct", uid)] for uid, label in items], [back("contacts")])


def reset_confirm(uid: int) -> InlineKeyboardMarkup:
    return kb([b(T.BTN["reset_yes"], "rs_y", uid), back("ct", uid)])


def notice(uid: int, notice_id: int, muted: bool, expandable: bool, opened: bool) -> InlineKeyboardMarkup:
    """Buttons under a notification. 'n*' actions never replace the notification with another screen."""
    B = T.BTN
    row = [b(B["card"], "ncard", uid),
           b(("✅ " if muted else "") + B["mute"], "nmute", uid, notice_id, int(opened))]
    if expandable:
        row.append(b(B["less"], "nless", notice_id) if opened else b(B["more"], "nmore", notice_id))
    return kb(row)


def unanswered(items: Sequence[tuple[str, str]]) -> InlineKeyboardMarkup:
    """items: (button label, link)."""
    rows = [[url(f"{T.BTN['open']} · {label}"[:60], link)] for label, link in items[:10]]
    rows.append([b(T.BTN["refresh"], "un"), back("menu")])
    return kb(*rows)


def stats(current: str) -> InlineKeyboardMarkup:
    return kb([b(("• " if p == current else "") + T.BTN[p], "st", p) for p in PERIODS], [back("menu")])


def export_contacts(items: Sequence[tuple[int, str]]) -> InlineKeyboardMarkup:
    return kb(*[[b(label[:60], "ex_c", uid)] for uid, label in items], [back("menu")])


def export_formats(uid: int) -> InlineKeyboardMarkup:
    return kb([b(f.upper(), "ex_f", uid, f) for f in FORMATS], [back("ct", uid)])


def settings(db_backup_on: bool) -> InlineKeyboardMarkup:
    B = T.BTN
    return kb(
        [b(B["set_notify"], "ntf")],
        [b(B["set_digest"], "set_in", "digest"), b(B["set_cache"], "set_in", "cache")],
        [b(B["set_spam"], "set_in", "spam"), b(B["set_spam_delay"], "set_in", "spam_delay")],
        [b(B["set_tz"], "set_in", "tz")],
        [b(B["un_minus"], "un_h", "-1"), b(B["un_plus"], "un_h", "+1")],
        [b(B["db_on"] if db_backup_on else B["db_off"], "dbt")],
        [b(B["db_now"], "dbn")],
        [back("menu")],
    )


def notifications(state: Sequence[tuple[str, bool, bool]]) -> InlineKeyboardMarkup:
    """state: (event, own, enabled)."""
    btns = [b(f"{'✅' if on else '❌'} {T.notify_label(event, own)}", "ntf_t", event, int(own))
            for event, own, on in state]
    return kb(*[[x] for x in btns], [back("settings")])
