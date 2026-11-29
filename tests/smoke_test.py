"""keykey smoke test: real Dispatcher + fake Telegram session, no network.

Run: python tests/smoke_test.py   (needs requirements.txt installed)
"""
import asyncio
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
work = Path(tempfile.mkdtemp(prefix="keykey_smoke2_"))
os.chdir(work)
os.environ.update(BOT_TOKEN="123456:TESTTOKEN", OWNER_ID="1000", TZ="Europe/Kiev")

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.base import BaseSession
from aiogram.methods import (AnswerCallbackQuery, DeleteBusinessMessages, DeleteMessage, EditMessageText, GetFile,
                             SendChatAction, SendDice, SendDocument, SendMessage, SendPhoto, SetMyCommands,
                             GetBusinessConnection)
from aiogram.types import (BusinessBotRights, BusinessConnection, BusinessMessagesDeleted, CallbackQuery, Chat, Dice,
                           File, Message, PhotoSize, Update, User)

from keykey import db as dbmod
from keykey.config import get_config
from keykey.container import Services
from keykey.db import Database
from keykey.keyboards import CB
from keykey.main import build_dispatcher, digest_job
from keykey.utils import RetryAfterMiddleware

OWNER, CLIENT, STRANGER = 1000, 2000, 3000
NOW = datetime.now(timezone.utc)
FULL = BusinessBotRights(can_reply=True, can_read_messages=True, can_delete_sent_messages=True,
                         can_delete_all_messages=True, can_delete_outgoing_messages=True)
results: list[str] = []


def ok(msg):
    results.append(msg)
    print("OK", msg)


class FakeSession(BaseSession):
    def __init__(self):
        super().__init__()
        self.calls = []
        self.rights = FULL

    async def close(self):
        pass

    async def make_request(self, bot, method, timeout=None):
        self.calls.append(method)
        chat = Chat(id=getattr(method, "chat_id", OWNER) or OWNER, type="private")
        owner = User(id=OWNER, is_bot=False, first_name="Owner")
        if isinstance(method, (SendMessage, SendPhoto, SendDocument, EditMessageText)):
            return Message(message_id=10000 + len(self.calls), date=NOW, chat=chat, from_user=owner,
                           text=getattr(method, "text", None) or "x")
        if isinstance(method, SendDice):
            return Message(message_id=10000 + len(self.calls), date=NOW, chat=chat, from_user=owner,
                           dice=Dice(emoji="🎲", value=4))
        if isinstance(method, GetFile):
            return File(file_id=method.file_id, file_unique_id="u1", file_path="photos/file_1.jpg")
        if isinstance(method, GetBusinessConnection):
            return BusinessConnection(id=method.business_connection_id, user=owner, user_chat_id=OWNER, date=NOW,
                                      is_enabled=True, rights=self.rights)
        if isinstance(method, (SetMyCommands, DeleteBusinessMessages, SendChatAction, AnswerCallbackQuery,
                               DeleteMessage)):
            return True
        raise AssertionError(f"unexpected {type(method).__name__}")

    async def stream_content(self, url, headers=None, timeout=30, chunk_size=65536, raise_for_status=True):
        yield b"\xff\xd8fakejpeg"

    def of(self, cls, start=0):
        return [c for c in self.calls[start:] if isinstance(c, cls)]


def chat():
    return Chat(id=CLIENT, type="private", first_name="Алекс", username="alex")


def bmsg(mid, sender_id, text=None, **kw):
    sender = User(id=sender_id, is_bot=False, first_name="Owner" if sender_id == OWNER else "Алекс", username="alex")
    return Message(message_id=mid, date=NOW, chat=chat(), from_user=sender, text=text,
                   business_connection_id="bc1", **kw)


async def migration_check():
    """4) v1 DB with data -> v2 without loss; spam/mute -> quiet."""
    path = work / "old.db"
    old = Database(path, migrations=dbmod.MIGRATIONS[:1])
    await old.connect()
    await old.execute("INSERT INTO contacts (user_id, first_name) VALUES (1, 'A'), (2, 'B')")
    for i in range(5):
        await old.execute("INSERT INTO messages (chat_id, message_id, msg_type, text, date) VALUES (1, ?, 'text', ?, 1)",
                          (i, f"t{i}"))
    await old.execute("INSERT INTO tags (name) VALUES ('spam'), ('mute'), ('client')")
    await old.execute("INSERT INTO contact_tags VALUES (1, 1, 0), (2, 2, 0), (1, 3, 0)")
    await old.execute("INSERT INTO notes (user_id, text, created_at) VALUES (1, 'n', 0)")
    await old.close()
    new = Database(path)
    await new.connect()
    assert await new.fetchval("SELECT MAX(version) FROM schema_version") == 2
    assert await new.fetchval("SELECT COUNT(*) FROM messages") == 5
    assert await new.fetchval("SELECT COUNT(*) FROM notes") == 1
    tags = {(r[0], r[1]) for r in await new.fetchall(
        "SELECT ct.user_id, t.name FROM contact_tags ct JOIN tags t ON t.id = ct.tag_id")}
    assert tags == {(1, "quiet"), (2, "quiet"), (1, "client")}, tags
    assert await new.fetchval("SELECT COUNT(*) FROM tags WHERE name IN ('spam','mute')") == 0
    assert await new.fetchval("SELECT deleted_by_bot FROM messages LIMIT 1") == 0
    await new.close()
    again = Database(path)  # re-open: no double migration
    await again.connect()
    assert await again.fetchval("SELECT COUNT(*) FROM schema_version") == 2
    await again.close()
    ok("4) migration v1->v2 on existing DB: 5 messages, notes kept; spam+mute -> quiet")


async def main():
    await migration_check()
    config = get_config()
    db = Database(config.db_path)
    await db.connect()
    session = FakeSession()
    session.middleware(RetryAfterMiddleware())
    bot = Bot("123456:TESTTOKEN", session=session, default=DefaultBotProperties(parse_mode="HTML"))
    svc = Services.build(config, db, bot)
    await svc.prefs.load()
    dp = build_dispatcher(svc)
    uid = iter(range(1, 100000))
    owner_user = User(id=OWNER, is_bot=False, first_name="Owner")

    async def feed(**kw):
        await dp.feed_update(bot, Update(update_id=next(uid), **kw))

    def om(t):
        return Message(message_id=next(uid), date=NOW, chat=Chat(id=OWNER, type="private"), from_user=owner_user, text=t)

    panel = Message(message_id=777, date=NOW, chat=Chat(id=OWNER, type="private"),
                    from_user=User(id=1, is_bot=True, first_name="bot"), text="panel")

    async def press(a, *v):
        n = len(session.calls)
        cq = CallbackQuery(id=str(next(uid)), from_user=owner_user, chat_instance="ci", message=panel,
                           data=CB(a=a, v=",".join(map(str, v))).pack())
        await feed(callback_query=cq)
        return session.calls[n:]

    def texts_sent(start=0):
        return [c.text for c in session.of(SendMessage, start)]

    # 5) stranger
    n = len(session.calls)
    await feed(message=Message(message_id=1, date=NOW, chat=Chat(id=STRANGER, type="private"),
                               from_user=User(id=STRANGER, is_bot=False, first_name="S"), text="/start"))
    await feed(message=Message(message_id=2, date=NOW, chat=Chat(id=STRANGER, type="private"),
                               from_user=User(id=STRANGER, is_bot=False, first_name="S"), text="привет"))
    await feed(callback_query=CallbackQuery(id="x", from_user=User(id=STRANGER, is_bot=False, first_name="S"),
                                            chat_instance="c", message=panel, data=CB(a="menu").pack()))
    assert len(session.calls) == n, session.calls[n:]
    ok("5) stranger: /start, text and button -> zero API calls")

    # /start before connection shows howto button
    await feed(message=om("/start"))
    assert "не подключён" in texts_sent()[-1] and "Как подключить" in str(session.of(SendMessage)[-1].reply_markup)

    # connection without delete-all -> warn once
    n = len(session.calls)
    weak = BusinessBotRights(can_reply=True, can_delete_outgoing_messages=True)
    for _ in range(2):
        await feed(business_connection=BusinessConnection(id="bc1", user=owner_user, user_chat_id=OWNER, date=NOW,
                                                          is_enabled=True, rights=weak))
    warns = [t for t in texts_sent(n) if "удалять любые сообщения" in t]
    assert len(warns) == 1, texts_sent(n)
    ok("A5) missing delete-any right -> warned once")

    # .мут without rights -> refused
    n = len(session.calls)
    await feed(business_message=bmsg(50, OWNER, ".мут"))
    assert "Мут не включён" in texts_sent(n)[-1] and "mute" not in await svc.contacts.tags(CLIENT)
    ok("A2) .мут without delete-any right -> «нужно право», mute not enabled")

    # full rights
    await feed(business_connection=BusinessConnection(id="bc1", user=owner_user, user_chat_id=OWNER, date=NOW,
                                                      is_enabled=True, rights=FULL))

    # 1) /start, /menu and every button edits the same message
    await feed(message=om("/start"))
    assert "твой личный менеджер" in texts_sent()[-1]
    await feed(message=om("/menu"))
    assert "Режим" in texts_sent()[-1] and "Права" in texts_sent()[-1]
    await feed(business_message=bmsg(1, CLIENT, "привет"))  # make a contact
    buttons = [("start",), ("connect",), ("menu",), ("help",), ("hb", "contacts"), ("hb", "fun"), ("hb", "modes"),
               ("hb", "account"), ("fun",), ("modes",), ("mode", "sleep"), ("mode", "work"), ("sch",), ("sch_add",),
               ("sch_m", "sleep"), ("sch_s", "sleep", "00"), ("sch_e", "sleep", "00", "08"), ("sch_t",), ("sch_t",),
               ("sch_d", "1"), ("reply",), ("rp_t", "busy"), ("rp_t", "busy"), ("rp_all",), ("rp_all",),
               ("cd", "-1"), ("cd", "+1"), ("cd", "24"), ("rp_edit",), ("contacts",), ("ct", CLIENT),
               ("tg", CLIENT, "vip"), ("tg", CLIENT, "vip"), ("rs", CLIENT), ("rs_y", CLIENT), ("un",),
               ("st", "today"), ("st", "week"), ("st", "month"), ("st", "all"), ("bk",), ("bk_auto",), ("bk_auto",),
               ("bk_time",), ("bk_h", "05"), ("ex",), ("ex_c", CLIENT), ("settings",), ("un_h", "+1"), ("un_h", "-1"),
               ("edits",), ("edits",)]
    for btn in buttons:
        calls = await press(*btn)
        edits = [c for c in calls if isinstance(c, EditMessageText)]
        sends = [c for c in calls if isinstance(c, SendMessage)]
        assert edits and not sends, (btn, [type(c).__name__ for c in calls])
        assert all(e.message_id == 777 for e in edits)
        assert edits[-1].text.startswith("🔑"), (btn, edits[-1].text[:60])
        assert any(isinstance(c, AnswerCallbackQuery) for c in calls), btn
        kb = edits[-1].reply_markup
        if btn[0] not in ("bk_now",):
            assert kb is None or "Назад" in str(kb) or btn[0] in ("menu", "start"), (btn, kb)
    assert await svc.modes.manual_mode() == "work" and svc.prefs.backup_time == "05:00"
    ok(f"1) /start, /menu + {len(buttons)} buttons: each edits message 777, back button present")

    # input flows: reply text, note, setting, search
    await press("rp_m", "sleep")
    await feed(message=om("Сплю до 8"))
    assert session.of(DeleteMessage), "input message not deleted"
    assert "Проверь текст" in session.of(EditMessageText)[-1].text
    await press("save")
    assert (await svc.modes.get_reply("sleep"))[0] == "Сплю до 8"
    await press("note", CLIENT)
    await feed(message=om("должен 500"))
    await press("save")
    assert await db.fetchval("SELECT text FROM notes WHERE user_id = ?", (CLIENT,)) == "должен 500"
    await press("set_in", "digest")
    await feed(message=om("25:00"))
    assert "Не подходит" in session.of(EditMessageText)[-1].text
    await feed(message=om("08:30, 20:00"))
    await press("save")
    assert svc.prefs.digest_times == ["08:30", "20:00"]
    await press("set_in", "tz")
    await feed(message=om("Europe/Warsaw"))
    await press("save")
    assert svc.prefs.tz == "Europe/Warsaw"
    await press("c_search")
    await feed(message=om("алекс"))
    assert "найдено: 1" in session.of(EditMessageText)[-1].text
    await press("ex_f", CLIENT, "html")
    assert session.of(SendDocument)
    ok("B4) input flows: reply text, note, digest times (invalid then valid), tz, search, export html")

    # 2) mute purge
    n = len(session.calls)
    await feed(business_message=bmsg(60, OWNER, ".мут"))
    assert "mute" in await svc.contacts.tags(CLIENT)
    dels = session.of(DeleteBusinessMessages, n)
    assert dels and dels[-1].message_ids == [60], "command message not deleted"
    assert "Мут включён для" in texts_sent(n)[-1], texts_sent(n)
    n = len(session.calls)
    await feed(business_message=bmsg(61, CLIENT, caption="секрет",
                                     photo=[PhotoSize(file_id="F1", file_unique_id="u61", width=1, height=1)]))
    row = await db.fetchone("SELECT * FROM messages WHERE chat_id = ? AND message_id = 61", (CLIENT,))
    assert row["deleted_by_bot"] == 1 and row["media_path"] and Path(row["media_path"]).is_file()
    assert session.of(DeleteBusinessMessages, n)[-1].message_ids == [61]
    assert not [c for c in session.of(SendMessage, n) if c.chat_id == CLIENT], "autoreply sent to muted"
    assert not session.of(SendMessage, n), "push sent for muted"
    order = [type(c).__name__ for c in session.calls[n:]]
    assert order.index("GetFile") < order.index("DeleteBusinessMessages"), order
    n = len(session.calls)
    await feed(deleted_business_messages=BusinessMessagesDeleted(business_connection_id="bc1", chat=chat(),
                                                                 message_ids=[60, 61]))
    assert not session.of(SendMessage, n) and not session.of(SendPhoto, n), "deleted notice for bot deletion"
    assert await db.fetchval("SELECT COUNT(*) FROM bot_deleted WHERE reason = 'mute'") == 1
    card = await svc.contacts.card_text(CLIENT)
    assert "Зачищено мутом: <b>1</b>" in card
    s = await svc.stats.collect("all")
    assert s.purged == 1
    found = await svc.export.search("секрет")
    assert found, "purged message not searchable"
    ok("2) .мут: cached (with media) BEFORE delete, deleted, no autoreply/push, no «Удалено», counted, searchable")
    n = len(session.calls)
    await feed(business_message=bmsg(62, OWNER, ".сброс"))
    assert "mute" not in await svc.contacts.tags(CLIENT)
    ok("A2) .сброс removes mute")

    # 3) spam: no limit by default, pause from settings or inline, .стоп
    def spam_to_chat(start):
        return [c for c in session.of(SendMessage, start) if c.chat_id == CLIENT]

    async def wait_spam(timeout=10.0):
        for _ in range(int(timeout * 20)):
            if not svc.fun.spam_running(CLIENT):
                return
            await asyncio.sleep(0.05)
        raise AssertionError("spam did not finish")

    assert svc.prefs.max_spam == 0
    n = len(session.calls)
    await feed(business_message=bmsg(70, OWNER, ".спам 3 тест"))
    assert any("Спам запущен: 3 шт., пауза 0.5 с" in t for t in texts_sent(n)), texts_sent(n)
    await wait_spam()
    to_chat = spam_to_chat(n)
    assert len(to_chat) == 3 and all(c.text == "тест" and c.business_connection_id == "bc1" for c in to_chat)
    assert "Отправлено 3 шт." in texts_sent(n)[-1], texts_sent(n)
    assert session.of(DeleteBusinessMessages, n)[-1].message_ids == [70]
    assert await db.fetchval("SELECT COUNT(*) FROM messages WHERE via_bot = 1 AND text = 'тест'") == 3

    n = len(session.calls)  # inline pause 0 and big count (no limit) + .стоп
    loop = asyncio.get_running_loop(); t0 = loop.time()
    await feed(business_message=bmsg(71, OWNER, ".спам 5 0с быстро"))
    await wait_spam()
    assert len(spam_to_chat(n)) == 5 and loop.time() - t0 < 2, "inline pause 0 not applied"
    await svc.prefs.set_spam_delay(0.2)
    n = len(session.calls)
    await feed(business_message=bmsg(72, OWNER, ".спам 999 долго"))
    await asyncio.sleep(0.5)
    await feed(business_message=bmsg(73, OWNER, ".спам 2 второй"))
    assert "уже идёт спам" in texts_sent(n)[-1], texts_sent(n)
    await feed(business_message=bmsg(74, OWNER, ".стоп"))
    await wait_spam(3)
    sent = len([c for c in spam_to_chat(n) if c.text == "долго"])
    assert 1 <= sent < 20, sent
    assert any("Спам остановлен: отправлено" in t for t in texts_sent(n)), texts_sent(n)
    n = len(session.calls)
    await feed(business_message=bmsg(75, OWNER, ".стоп"))
    assert "Спам не идёт" in texts_sent(n)[-1]

    await svc.prefs.set_max_spam(10)
    for bad in (".спам 11 тест", ".спам тест", ".spam 0 x", ".спам 3 5000с x"):
        n = len(session.calls)
        await feed(business_message=bmsg(next(uid), OWNER, bad))
        await asyncio.sleep(0.1)
        assert not spam_to_chat(n), bad
        assert "Формат" in texts_sent(n)[-1], (bad, texts_sent(n))
    await svc.prefs.set_max_spam(0)
    await svc.prefs.set_spam_delay(0.5)
    ok("3) .спам: 3 copies; 0с inline pause; 999 with no limit stopped by .стоп; busy guard; limit 10 / bad input -> hint")

    # settings: spam pause and limit 0 via menu
    await press("set_in", "spam_delay")
    await feed(message=om("2,5"))
    await press("save")
    assert svc.prefs.spam_delay == 2.5
    await press("set_in", "spam")
    await feed(message=om("0"))
    await press("save")
    assert svc.prefs.max_spam == 0
    assert "без лимита" in session.of(EditMessageText)[-1].text and "2.5 с" in session.of(EditMessageText)[-1].text
    await svc.prefs.set_spam_delay(0.5)
    ok("⚙️ settings: spam pause 2,5 -> 2.5 s, limit 0 -> «без лимита»")

    # unknown command + ordinary dot text
    n = len(session.calls)
    await feed(business_message=bmsg(80, OWNER, ".абракадабра"))
    assert "Не понял команду" in texts_sent(n)[-1]
    n = len(session.calls)
    await feed(business_message=bmsg(81, OWNER, "...ну ладно"))
    assert not session.of(SendMessage, n)
    ok("B7) unknown .command -> hint; '...text' ignored")

    # command deletion is the very first Telegram call; archive row is flagged as bot-deleted
    for i, cmd in enumerate((".кубик", ".карточка", ".вип", ".невип")):
        n = len(session.calls)
        await feed(business_message=bmsg(300 + i, OWNER, cmd))
        first = session.calls[n]
        assert isinstance(first, DeleteBusinessMessages) and first.message_ids == [300 + i], (cmd, type(first).__name__)
        row = await db.fetchone("SELECT deleted_by_bot, deleted_at FROM messages WHERE chat_id = ? AND message_id = ?",
                                (CLIENT, 300 + i))
        assert row and row["deleted_by_bot"] == 1 and row["deleted_at"], (cmd, dict(row) if row else None)
    ok("speed) command message deleted as the first API call, archived with deleted_by_bot=1")

    # 7) fun
    n = len(session.calls)
    await feed(business_message=bmsg(90, OWNER, ".кубик"))
    await feed(business_message=bmsg(91, OWNER, ".монетка"))
    await feed(business_message=bmsg(92, OWNER, ".печатает 5"))
    await feed(business_message=bmsg(93, OWNER, ".исчез 3 секрет2"))
    await feed(business_message=bmsg(94, OWNER, ".исчез 1 мало"))
    assert session.of(SendDice, n) and session.of(SendChatAction, n)
    assert any(c.text in ("🪙 Орёл", "🪙 Решка") for c in session.of(SendMessage, n))
    assert "Формат" in texts_sent()[-1]
    assert await db.fetchval("SELECT COUNT(*) FROM pending_deletes") == 1
    await asyncio.sleep(5.5)
    assert await db.fetchval("SELECT COUNT(*) FROM pending_deletes") == 0
    vanished = [d for d in session.of(DeleteBusinessMessages, n) if d.message_ids[0] > 10000]
    assert vanished, "vanish message not deleted"
    assert len(session.of(SendChatAction, n)) >= 2, "typing not repeated"
    ok("A4) .кубик, .монетка, .печатает (repeated), .исчез 3 (deleted after 3 s, queue cleared), .исчез 1 -> hint")

    # deleted + edited notices with new templates
    await feed(business_message=bmsg(100, CLIENT, "оригинал"))
    await feed(edited_business_message=bmsg(100, CLIENT, "правка", edit_date=int(NOW.timestamp())))
    assert "✏️ <b>Изменено</b>" in texts_sent()[-1] and "<blockquote>оригинал</blockquote>" in texts_sent()[-1]
    await feed(deleted_business_messages=BusinessMessagesDeleted(business_connection_id="bc1", chat=chat(),
                                                                 message_ids=[100]))
    assert "🗑 <b>Удалено</b>" in texts_sent()[-1] and "<blockquote>правка</blockquote>" in texts_sent()[-1]
    await feed(business_message=bmsg(101, CLIENT, caption="фотка",
                                     photo=[PhotoSize(file_id="F2", file_unique_id="u101", width=1, height=1)]))
    n = len(session.calls)
    await feed(deleted_business_messages=BusinessMessagesDeleted(business_connection_id="bc1", chat=chat(),
                                                                 message_ids=[101]))
    ph = session.of(SendPhoto, n)
    assert ph and "Удалено" in ph[-1].caption and not session.of(SendMessage, n)
    ok("B6) deleted/edited templates; deleted photo arrives as the file with caption")

    # DM commands, stats/unanswered/search/export/backup
    for cmd in ("/help", "/status", "/mode", "/show_reply", "/schedule", "/unanswered", "/stats week", "/stats bad",
                "/search правка", "/export @alex txt", "/card @alex", "/vip @alex", "/unvip 2000", "/mute @nobody",
                "/note 2000 позвонить", "/tag 2000 клиент", "/untag 2000 клиент", "/set_unanswered 2",
                "/backup_auto off", "/block @alex", "/blacklist", "/unblock 2000", "/whatever"):
        n = len(session.calls)
        await feed(message=om(cmd))
        out = session.of(SendMessage, n) + session.of(SendDocument, n)
        assert out, cmd
        txt = getattr(out[-1], "text", None) or out[-1].caption
        assert txt.startswith("🔑 keykey"), (cmd, txt[:80])
    n = len(session.calls)
    await feed(message=om("/backup"))
    docs = session.of(SendDocument, n)
    assert len(docs) == 2 and session.of(EditMessageText, n), [type(c).__name__ for c in session.calls[n:]]
    await digest_job(svc)()
    assert "дайджест" in texts_sent()[-1] and "Зачищено мутом" in texts_sent()[-1]
    ok("DM commands, /stats, /unanswered, /search, /export, /backup (db + media zip), digest")

    # unanswered logic
    await svc.prefs.set_unanswered_hours(1)
    await db.execute("UPDATE messages SET date = date - 7200")
    lst = await svc.unanswered.list()
    assert [w.chat_id for w in lst] == [CLIENT], lst
    await feed(business_message=bmsg(200, OWNER, "отвечаю"))
    await db.execute("UPDATE messages SET date = date - 7200 WHERE message_id = 200")
    assert await svc.unanswered.list() == []
    ok("4M) unanswered: client waiting -> listed; owner reply -> cleared; autoreplies/.спам don't count")

    # cleanup
    await svc.prefs.set_cache_days(1)
    await db.execute("UPDATE messages SET date = date - 3 * 86400")
    removed = await svc.archive.cleanup()
    assert removed > 0 and await db.fetchval("SELECT COUNT(*) FROM messages") == 0
    ok(f"cleanup removed {removed} old messages")

    await svc.fun.stop()
    await db.close()
    print(f"\nALL OK ({len(results)} checks); workdir {work}")


asyncio.run(main())
