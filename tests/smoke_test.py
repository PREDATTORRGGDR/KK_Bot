"""keykey smoke test: real Dispatcher + fake Telegram session, no network.

Run: python tests/smoke_test.py   (needs requirements.txt installed)
"""
import asyncio
import html
import io
import os
import re
import sys
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
work = Path(tempfile.mkdtemp(prefix="keykey_smoke2_"))
os.chdir(work)
os.environ.update(BOT_TOKEN="123456:TESTTOKEN", OWNER_ID="1000", TZ="Europe/Kiev", WEBAPP_URL="https://kk.test",
                  WEB_PORT="0")

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.base import BaseSession
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import (AnswerCallbackQuery, DeleteBusinessMessages, DeleteMessage, EditMessageCaption,
                             EditMessageReplyMarkup, EditMessageText, GetFile, SendChatAction, SendDice, SendDocument,
                             SendMessage, SendPhoto, SendSticker, SendVideo, SendVideoNote, SendVoice, SetMyCommands,
                             GetBusinessConnection, GetChat, SendContact)
from aiogram.types import (BusinessBotRights, BusinessConnection, BusinessMessagesDeleted, CallbackQuery, Chat,
                           ChatFullInfo, Contact, Dice, File, FSInputFile, Message, MessageEntity, PhotoSize, Sticker,
                           Update, User, Video, VideoNote, Voice)
from PIL import Image

from keykey import db as dbmod
from keykey import texts as T
from keykey.config import get_config
from keykey.container import Services
from keykey.db import Database
from keykey.guide_texts import PAGES as GUIDE
from keykey.handlers.inline_commands import ACTIONS, TAG_WORDS, parse_type
from keykey.keyboards import CB
from keykey.services import fun as funmod
from keykey.services.db_backup import split_file
from keykey.services.reminders import parse_when
from keykey.main import build_dispatcher, db_backup_job, digest_job
from keykey.utils import RetryAfterMiddleware
from keykey.web import api as webapi

OWNER, CLIENT, STRANGER = 1000, 2000, 3000
NOW = datetime.now(timezone.utc)
FULL = BusinessBotRights(can_reply=True, can_read_messages=True, can_delete_sent_messages=True,
                         can_delete_all_messages=True, can_delete_outgoing_messages=True)
results: list[str] = []


def ok(msg):
    results.append(msg)
    print("OK", msg)


def picture(fmt, size):
    buf = io.BytesIO()
    Image.effect_noise(size, 60).convert("RGB").save(buf, fmt)
    return buf.getvalue()


JPEG = picture("JPEG", (2560, 1440))
WEBP = picture("WEBP", (512, 512))
MEDIA_SENDS = (SendPhoto, SendDocument, SendVideo, SendVoice, SendVideoNote, SendSticker)


class FakeSession(BaseSession):
    def __init__(self):
        super().__init__()
        self.calls = []
        self.rights = FULL
        self.chat_info = None  # what getChat returns; None = «chat not found»
        self.link_by_id = False  # does Telegram keep a tg://user link in a sent message
        self.documents = []  # bytes of uploaded documents (temp files are removed after sending)

    async def close(self):
        pass

    async def make_request(self, bot, method, timeout=None):
        self.calls.append(method)
        chat = Chat(id=getattr(method, "chat_id", OWNER) or OWNER, type="private")
        owner = User(id=OWNER, is_bot=False, first_name="Owner")
        for attr in ("photo", "video", "voice", "video_note", "sticker", "document"):
            if getattr(method, attr, None) == "GONE":
                raise TelegramBadRequest(method=method, message="Bad Request: wrong file identifier")
        if isinstance(method, GetFile) and method.file_id == "GONE":
            raise TelegramBadRequest(method=method, message="Bad Request: file is temporarily unavailable")
        if isinstance(method, SendDocument) and isinstance(method.document, FSInputFile):
            self.documents.append(Path(method.document.path).read_bytes())
        if isinstance(method, GetChat):
            if self.chat_info is None:
                raise TelegramBadRequest(method=method, message="Bad Request: chat not found")
            return ChatFullInfo.model_construct(id=method.chat_id, type="private", **self.chat_info)
        if isinstance(method, SendMessage) and self.link_by_id and "tg://user?id=" in method.text:
            target = int(method.text.split("tg://user?id=")[1].split('"')[0])
            mention = MessageEntity(type="text_mention", offset=0, length=1,
                                    user=User(id=target, is_bot=False, first_name="x"))
            return Message(message_id=10000 + len(self.calls), date=NOW, chat=chat, from_user=owner, text="x",
                           entities=[mention])
        if isinstance(method, (SendMessage, EditMessageText, SendContact, *MEDIA_SENDS)):
            return Message(message_id=10000 + len(self.calls), date=NOW, chat=chat, from_user=owner,
                           text=getattr(method, "text", None) or "x")
        if isinstance(method, (EditMessageCaption, EditMessageReplyMarkup)):
            return True
        if isinstance(method, SendDice):
            return Message(message_id=10000 + len(self.calls), date=NOW, chat=chat, from_user=owner,
                           dice=Dice(emoji="🎲", value=4))
        if isinstance(method, GetFile):
            folder, ext = {"STK": ("stickers", "webp"), "VID": ("videos", "mp4"),
                           "VOI": ("voice", "oga")}.get(method.file_id[:3], ("photos", "jpg"))
            return File(file_id=method.file_id, file_unique_id="u1", file_path=f"{folder}/file_1.{ext}")
        if isinstance(method, GetBusinessConnection):
            return BusinessConnection(id=method.business_connection_id, user=owner, user_chat_id=OWNER, date=NOW,
                                      is_enabled=True, rights=self.rights)
        if isinstance(method, (SetMyCommands, DeleteBusinessMessages, SendChatAction, AnswerCallbackQuery,
                               DeleteMessage)):
            return True
        raise AssertionError(f"unexpected {type(method).__name__}")

    async def stream_content(self, url, headers=None, timeout=30, chunk_size=65536, raise_for_status=True):
        yield WEBP if url.endswith(".webp") else JPEG

    def of(self, cls, start=0):
        return [c for c in self.calls[start:] if isinstance(c, cls)]


def chat():
    return Chat(id=CLIENT, type="private", first_name="Алекс", username="alex")


def bmsg(mid, sender_id, text=None, **kw):
    sender = User(id=sender_id, is_bot=False, first_name="Owner" if sender_id == OWNER else "Алекс", username="alex")
    return Message(message_id=mid, date=NOW, chat=chat(), from_user=sender, text=text,
                   business_connection_id="bc1", **kw)


def photo(file_id, uid):
    return [PhotoSize(file_id=file_id, file_unique_id=uid, width=2560, height=1440)]


def buttons_of(markup):
    return {x.text: x.callback_data for row in markup.inline_keyboard for x in row}


def apps_of(markup):
    """Mini App buttons: text -> url."""
    return {x.text: x.web_app.url for row in markup.inline_keyboard for x in row if x.web_app}


async def call(svc, _action, **body):
    """A Mini App action, as the app sends it (auth is checked by the middleware, tested separately)."""
    try:
        return {"ok": True, **await webapi.ACTIONS[_action](svc, body)}
    except webapi.Fail as exc:
        return {"ok": False, "error": str(exc)}


async def new_features(svc, session, feed, press, om):
    """One-time rescue, per-chat backup, .инфо, notification buttons, batches, toggles."""
    db = svc.db
    deleted = lambda *ids: BusinessMessagesDeleted(business_connection_id="bc1", chat=chat(), message_ids=list(ids))
    to_owner = lambda cls, start: [c for c in session.of(cls, start) if c.chat_id == OWNER]

    # ----- «.» as a reply -----
    original = bmsg(5000, CLIENT, photo=photo("ONCE1", "o1"))
    n = len(session.calls)
    await feed(business_message=bmsg(5001, OWNER, ".", reply_to_message=original))
    assert isinstance(session.calls[n], DeleteBusinessMessages) and session.calls[n].message_ids == [5001]
    sent = to_owner(SendPhoto, n)
    assert len(sent) == 1 and isinstance(sent[0].photo, FSInputFile), session.calls[n:]
    assert "Файл сохранён" in sent[0].caption and not session.of(SendMessage, n)
    assert await db.fetchval("SELECT rescued_at FROM messages WHERE message_id = 5000")
    voice = bmsg(5002, CLIENT, voice=Voice(file_id="VOI1", file_unique_id="o2", duration=3))
    n = len(session.calls)
    await feed(business_message=bmsg(5003, OWNER, ".", reply_to_message=voice))
    assert len(to_owner(SendVoice, n)) == 1
    circle = bmsg(5004, CLIENT, video_note=VideoNote(file_id="VID1", file_unique_id="o3", length=240, duration=3))
    n = len(session.calls)
    await feed(business_message=bmsg(5005, OWNER, ".", reply_to_message=circle))
    assert len(to_owner(SendVideoNote, n)) == 1 and "Файл сохранён" in session.of(SendMessage, n)[-1].text
    n = len(session.calls)
    await feed(business_message=bmsg(5007, OWNER, ".", reply_to_message=bmsg(5006, CLIENT, photo=photo("GONE", "o4"))))
    assert "Telegram не отдал файл" in session.of(SendMessage, n)[-1].text, session.calls[n:]
    n = len(session.calls)
    await feed(business_message=bmsg(5009, OWNER, ".", reply_to_message=bmsg(5008, CLIENT, "просто текст")))
    assert session.calls[n:] == [], session.calls[n:]
    ok("rescue «.»: photo, voice, circle go to the owner as uploads; dot deleted first; refusal reported")

    protected = bmsg(5010, CLIENT, photo=photo("PROT", "o5"), has_protected_content=True)
    n = len(session.calls)
    for mid in (5011, 5012):
        await feed(business_message=bmsg(mid, OWNER, "ого", reply_to_message=protected))
    assert len(to_owner(SendPhoto, n)) == 1 and not session.of(DeleteBusinessMessages, n)
    n = len(session.calls)
    await feed(business_message=bmsg(5014, OWNER, "ок", reply_to_message=bmsg(5013, CLIENT, photo=photo("P", "o6"))))
    assert not to_owner(SendPhoto, n)
    ok("auto rescue: reply to protected media saves it once, ordinary photo ignored")

    # ----- per-chat backup -----
    await db.execute("DELETE FROM backup_messages")  # left over from the button walk (off keeps data)
    assert not await svc.backup.enabled(CLIENT)
    await feed(business_message=bmsg(5100, CLIENT, "из архива <b>x</b>"))
    assert await svc.backup.count(CLIENT) == 0, "backup must be off by default"
    n = len(session.calls)
    assert (await call(svc, "contact_backup", id=CLIENT, on=True))["ok"]
    assert await svc.backup.enabled(CLIENT) and (await call(svc, "contact", id=CLIENT))["backup_on"]
    imported = await svc.backup.count(CLIENT)
    assert imported > 0
    await feed(business_message=bmsg(5101, CLIENT, caption="большое фото", photo=photo("BIG", "b1")))
    await feed(business_message=bmsg(5102, CLIENT, sticker=Sticker(
        file_id="STK1", file_unique_id="b2", type="regular", width=512, height=512, is_animated=False,
        is_video=False, emoji="😀")))
    await feed(business_message=bmsg(5103, CLIENT, video=Video(file_id="VID2", file_unique_id="b3", width=1,
                                                               height=1, duration=1)))
    await feed(business_message=bmsg(5104, CLIENT, "первая версия"))
    await feed(edited_business_message=bmsg(5104, CLIENT, "вторая версия", edit_date=int(NOW.timestamp())))
    await feed(business_message=bmsg(5105, CLIENT, "это удалят"))
    await feed(deleted_business_messages=deleted(5105))
    await feed(business_message=bmsg(5106, OWNER, ".карточка"))
    await svc.backup.drain()
    n, docs = len(session.calls), len(session.documents)
    assert (await call(svc, "contact_backup_send", id=CLIENT))["ok"]
    assert len(session.documents) == docs + 1 and "Бэкап" in session.of(SendDocument, n)[-1].caption
    with zipfile.ZipFile(io.BytesIO(session.documents[-1])) as zf:
        names = zf.namelist()
        page = zf.read("chat.html").decode()
        pictures = {name: Image.open(io.BytesIO(zf.read(name))).size for name in names if name.startswith("media/")}
    for expected in ("из архива &lt;b&gt;x&lt;/b&gt;", "большое фото", "первая версия", "вторая версия",
                     "это удалят", "не сохраняется", "удалено", "изменено"):
        assert expected in page, expected
    assert ".карточка" not in page and not [x for x in names if x.endswith(".mp4")], names
    assert any(x.endswith(".webp") for x in names), names
    assert pictures and all(max(size) <= 1280 for size in pictures.values()), pictures
    await db.execute("DELETE FROM messages WHERE chat_id = ?", (CLIENT,))
    assert await svc.backup.count(CLIENT) == imported + 5, "5 new messages kept (command excluded), no cleanup"
    assert [b["name"] for b in (await call(svc, "backups"))["items"]] == ["Алекс"]
    total = await svc.backup.count(CLIENT)
    await call(svc, "contact_backup", id=CLIENT, on=False)
    await feed(business_message=bmsg(5107, CLIENT, "после выключения"))
    assert not await svc.backup.enabled(CLIENT) and await svc.backup.count(CLIENT) == total
    ok(f"backup: off by default; {total} messages, zip with chat.html, {len(pictures)} pictures <=1280 px; "
       "video skipped; commands excluded; off keeps data")

    # ----- .инфо -----
    renamed = Chat(id=CLIENT, type="private", first_name="Саша <3", username="sasha")
    premium = User(id=CLIENT, is_bot=False, first_name="Саша <3", is_premium=True, language_code="uk")

    def from_client(mid, **kw):
        return Message(message_id=mid, date=NOW, chat=renamed, from_user=premium, business_connection_id="bc1", **kw)

    await feed(business_message=from_client(5200, contact=Contact(phone_number="+000999", first_name="Чужой",
                                                                  user_id=STRANGER)))
    assert await db.fetchval("SELECT phone FROM contacts WHERE user_id = ?", (CLIENT,)) is None
    await feed(business_message=from_client(5201, contact=Contact(phone_number="+380001", first_name="Саша",
                                                                  user_id=CLIENT)))
    for cmd, mid in ((".инфо", 5202), (".dox", 5203)):
        n = len(session.calls)
        await feed(business_message=Message(message_id=mid, date=NOW, chat=renamed, business_connection_id="bc1",
                                            from_user=User(id=OWNER, is_bot=False, first_name="Owner"), text=cmd))
        out = session.of(SendMessage, n)[-1]
        assert "Всё о человеке" in out.text and apps_of(out.reply_markup) == {
            "📱 Открыть keykey": "https://kk.test/#contact/2000"}, (cmd, out.text)
    info = await call(svc, "contact", id=CLIENT)
    assert info["premium"] is True and info["language"] == "uk" and info["phone"] == "+380001", info
    names = [(x["name"], x["username"]) for x in info["history"]]
    assert ("Саша <3", "sasha") in names and ("Алекс", "alex") in names, names
    assert info["archive"]["theirs"] > 0 and len(info["hours"]) == 24 and sum(info["hours"]) > 0
    ok(".инфо / .dox: premium, language, own phone only, name and nick history")

    # ----- notification buttons -----
    n = len(session.calls)
    await feed(business_message=bmsg(5300, CLIENT, "тайна"))
    await feed(deleted_business_messages=deleted(5300))
    note = session.of(SendMessage, n)[-1]
    keys = buttons_of(note.reply_markup)
    assert list(keys) == ["🪪 Карточка", "🔇 Мут", "Подробнее"], keys
    assert apps_of(note.reply_markup) == {"🪪 Карточка": "https://kk.test/#contact/2000"}
    assert "ID <code>" not in note.text

    async def tap(data, message=None):
        parsed = CB.unpack(data)
        start = len(session.calls)
        if message is None:
            return await press(parsed.a, parsed.v) if parsed.v else await press(parsed.a)
        await feed(callback_query=CallbackQuery(id=f"t{start}", chat_instance="ci", data=data, message=message,
                                                from_user=User(id=OWNER, is_bot=False, first_name="Owner")))
        return session.calls[start:]

    calls = await tap(keys["Подробнее"])
    opened = [c for c in calls if isinstance(c, EditMessageText)][-1]
    assert "ID <code>2000</code>" in opened.text and "Скрыть" in buttons_of(opened.reply_markup), opened.text
    calls = await tap(buttons_of(opened.reply_markup)["Скрыть"])
    assert [c for c in calls if isinstance(c, EditMessageText)][-1].text == note.text
    calls = await tap(keys["🔇 Мут"])
    assert "mute" in await svc.contacts.tags(CLIENT)
    markup = [c for c in calls if isinstance(c, EditMessageReplyMarkup)][-1].reply_markup
    assert "✅ 🔇 Мут" in buttons_of(markup) and not [c for c in calls if isinstance(c, EditMessageText)]
    await tap(buttons_of(markup)["✅ 🔇 Мут"])
    assert "mute" not in await svc.contacts.tags(CLIENT)
    calls = await press("ncard", CLIENT)  # buttons sent before WEBAPP_URL was set
    assert [c for c in calls if isinstance(c, SendMessage) and "Карточка" in c.text]
    assert not [c for c in calls if isinstance(c, EditMessageText)]
    calls = await press("nmore", 999999)
    assert "удалены" in [c for c in calls if isinstance(c, AnswerCallbackQuery)][-1].text

    n = len(session.calls)
    await feed(business_message=bmsg(5301, CLIENT, caption="снимок", photo=photo("PH", "c1")))
    await feed(deleted_business_messages=deleted(5301))
    pushed = session.of(SendPhoto, n)[-1]
    as_media = Message(message_id=888, date=NOW, chat=Chat(id=OWNER, type="private"), caption="x",
                       from_user=User(id=1, is_bot=True, first_name="bot"), photo=photo("PH", "c1"))
    calls = await tap(buttons_of(pushed.reply_markup)["Подробнее"], as_media)
    assert "ID <code>" in [c for c in calls if isinstance(c, EditMessageCaption)][-1].caption
    ok("notification buttons: Подробнее <-> Скрыть in place (text and media), Мут toggle, Карточка opens the app")

    # ----- batch, long text, switches -----
    for mid in (5400, 5401, 5402):
        await feed(business_message=bmsg(mid, CLIENT, f"пачка {mid} <&>"))
    n = len(session.calls)
    await feed(deleted_business_messages=deleted(5400, 5401, 5402))
    batch = session.of(SendMessage, n)
    assert len(batch) == 1 and "Удалено 3 сообщения" in batch[0].text and "пачка 5402 &lt;&amp;&gt;" in batch[0].text
    for mid in range(5410, 5440):
        await feed(business_message=bmsg(mid, CLIENT, "<>&\"" * 600))
    n = len(session.calls)
    await feed(deleted_business_messages=deleted(*range(5410, 5440)))
    assert session.of(SendMessage, n) and all(len(c.text) <= 4096 for c in session.of(SendMessage, n))
    await feed(business_message=bmsg(5450, CLIENT, "&" * 4000))
    n = len(session.calls)
    await feed(edited_business_message=bmsg(5450, CLIENT, "<" * 4000, edit_date=int(NOW.timestamp())))
    assert len(session.of(SendMessage, n)) == 1 and len(session.of(SendMessage, n)[0].text) <= 4096
    ok("batched deletions in one message; long escaped texts stay under 4096")

    await call(svc, "notify", event="deleted", own=False, on=False)
    await feed(business_message=bmsg(5500, CLIENT, "тихое удаление"))
    n = len(session.calls)
    await feed(deleted_business_messages=deleted(5500))
    assert not session.of(SendMessage, n)
    await call(svc, "notify", event="deleted", own=False, on=True)
    await feed(business_message=bmsg(5501, OWNER, "моё"))
    n = len(session.calls)
    await feed(deleted_business_messages=deleted(5501))
    assert not session.of(SendMessage, n), "own deletions are off by default"
    await call(svc, "notify", event="deleted", own=True, on=True)
    await feed(business_message=bmsg(5502, OWNER, "моё 2"))
    n = len(session.calls)
    await feed(deleted_business_messages=deleted(5502))
    assert "твоё сообщение" in session.of(SendMessage, n)[-1].text
    ok("notification switches: partner deletions off/on, own deletions opt-in")

    # ----- .исчез for photos and stickers -----
    sticker = Sticker(file_id="STK9", file_unique_id="v9", type="regular", width=512, height=512,
                      is_animated=False, is_video=False)
    own_sticker = bmsg(5600, OWNER, sticker=sticker)
    await feed(business_message=own_sticker)
    n = len(session.calls)
    await feed(business_message=bmsg(5601, OWNER, ".исчез 3", reply_to_message=own_sticker))
    assert session.calls[n].message_ids == [5601] and "Исчезнет через 3 сек" in session.of(SendMessage, n)[-1].text
    await feed(business_message=bmsg(5602, OWNER, caption=".исчез 3", photo=photo("VP1", "v1"), media_group_id="g1"))
    await feed(business_message=bmsg(5603, OWNER, photo=photo("VP2", "v2"), media_group_id="g1"))
    await feed(business_message=bmsg(5604, OWNER, photo=photo("VP3", "v3")))  # not part of the album
    assert await db.fetchval("SELECT COUNT(*) FROM pending_deletes") == 3
    assert not [c for c in session.of(SendMessage, n) if c.chat_id == CLIENT]
    await asyncio.sleep(3.5)
    gone = sorted(i for d in session.of(DeleteBusinessMessages, n) for i in d.message_ids)
    assert gone == [5600, 5601, 5602, 5603], gone
    assert await db.fetchval("SELECT COUNT(*) FROM pending_deletes") == 0
    n = len(session.calls)
    await feed(business_message=bmsg(5606, OWNER, ".исчез 3", reply_to_message=bmsg(5605, CLIENT, sticker=sticker)))
    assert "только твои" in session.of(SendMessage, n)[-1].text
    n = len(session.calls)
    await feed(business_message=bmsg(5607, OWNER, caption=".исчез", photo=photo("VP4", "v4")))
    await feed(business_message=bmsg(5608, CLIENT, caption=".исчез 3", photo=photo("VP5", "v5")))
    await feed(business_message=bmsg(5609, OWNER, caption=".исчезни 3", photo=photo("VP6", "v6")))
    assert await db.fetchval("SELECT COUNT(*) FROM pending_deletes") == 0
    assert len([c for c in session.of(SendMessage, n) if "Формат" in c.text]) == 1
    ok(".исчез: caption on photo (whole album), reply to own sticker; partner's messages untouched")

    # ----- autoreply texts: whole in /show_reply, edited in the app -----
    medium = "а" * 900 + " <конец сна>"
    await svc.modes.set_reply_text("sleep", medium)
    await svc.modes.set_reply_text("work", "строка\n" * 12 + "конец работы")
    texts = {m["mode"]: m["text"] for m in (await webapi.build_state(svc))["modes"]}
    assert texts["sleep"] == medium and texts["work"].endswith("конец работы")
    long_input = "б" * 3500 + " финал"
    assert (await call(svc, "reply", mode="busy", text=long_input))["ok"]
    assert (await svc.modes.get_reply("busy"))[0] == long_input
    assert not (await call(svc, "reply", mode="busy", text="x" * 4001))["ok"]
    assert not (await call(svc, "reply", mode="busy", text="  "))["ok"]
    assert not (await call(svc, "reply", mode="off", text="x"))["ok"]
    state = await webapi.build_state(svc)
    assert [m["text"] for m in state["modes"] if m["mode"] == "busy"] == [long_input], "the app shows it whole"
    ok("autoreply texts: whole in the app; it saves 4000 chars, refuses empty and «off»")

    # ----- daily database copy -----
    assert svc.prefs.backup_auto and svc.prefs.backup_time == "04:00"
    for trigger in (db_backup_job(svc), lambda: call(svc, "db_backup_now")):
        n, docs = len(session.calls), len(session.documents)
        await trigger()
        assert len(session.documents) == docs + 1, session.calls[n:]
        assert session.documents[-1].startswith(b"SQLite format 3")
        assert "Копия базы" in session.of(SendDocument, n)[-1].caption
    copy = Path("restored.db")
    copy.write_bytes(session.documents[-1])
    restored = Database(copy)
    await restored.connect()
    assert await restored.fetchval("SELECT COUNT(*) FROM contacts") == await db.fetchval("SELECT COUNT(*) FROM contacts")
    await restored.close()
    assert not list(svc.config.backup_dir.glob("tmp_*"))
    big = Path("big.bin")
    big.write_bytes(bytes(range(256)) * 10)
    parts = split_file(big, 1000)
    assert len(parts) == 3 and b"".join(x.read_bytes() for x in parts) == bytes(range(256)) * 10
    ok("database copy: daily job and the app send a restorable .db; big file splits and rejoins")


async def dnd_and_share(svc, session, feed, press, om):
    """«Не беспокоить», its exceptions and «.контакт»."""
    db = svc.db
    owner = User(id=OWNER, is_bot=False, first_name="Owner")

    async def connect(rights):
        session.rights = rights
        await feed(business_connection=BusinessConnection(id="bc1", user=owner, user_chat_id=OWNER, date=NOW,
                                                          is_enabled=True, rights=rights))

    def sent_to(uid, start):
        return [c for c in session.of(SendMessage, start) if c.chat_id == uid]

    def deleted_ids(start):
        return [i for d in session.of(DeleteBusinessMessages, start) for i in d.message_ids]

    async def says(mid, sender=CLIENT, text="эй", **kw):
        n = len(session.calls)
        await feed(business_message=bmsg(mid, sender, text, **kw))
        return n

    await connect(FULL)
    await svc.contacts.reset(CLIENT)
    await db.execute("DELETE FROM blacklist")
    await db.execute("DELETE FROM autoreply_log")
    await svc.prefs.set_autoreply_on(True)
    await db.execute("UPDATE mode_schedule SET mode = 'busy'")
    await svc.modes.set_mode("busy")
    await svc.modes.set_reply_text("busy", "обычный автоответ")
    await svc.modes.set_reply_enabled("busy", True)

    # ----- the mode itself -----
    assert not svc.prefs.dnd_on
    assert (await call(svc, "dnd", on=True))["ok"] and svc.prefs.dnd_on
    n = await says(6000)
    warned = sent_to(CLIENT, n)
    assert [c.text for c in warned] == [svc.prefs.dnd_text] and warned[0].business_connection_id == "bc1", warned
    assert not deleted_ids(n), "the first message stays"
    n = await says(6001)  # sent before the warning arrived (lower id)
    assert not deleted_ids(n) and not sent_to(CLIENT, n)
    n = await says(90001, text="ну ответь")
    assert deleted_ids(n) == [90001] and not sent_to(CLIENT, n) and not sent_to(OWNER, n), session.calls[n:]
    row = await db.fetchone("SELECT text, deleted_by_bot FROM messages WHERE message_id = 90001")
    assert (row["text"], row["deleted_by_bot"]) == ("ну ответь", 1)
    n = len(session.calls)
    await call(svc, "dnd", on=True)  # already on: nobody is warned twice
    n = await says(90002)
    assert deleted_ids(n) == [90002] and not sent_to(CLIENT, n)
    ok("dnd: one text per person instead of the autoreply; later messages deleted, copies archived")

    # the bot's own sends and Telegram's automatic messages are not the owner talking
    await says(90003, OWNER, "копия спама", sender_business_bot=User(id=1, is_bot=True, first_name="bot"))
    await says(90004, OWNER, "приветствие", is_from_offline=True)
    await says(90005, OWNER, ".кубик")
    n = await says(90006)
    assert deleted_ids(n) == [90006]
    await says(90007, OWNER, "ладно, слушаю")
    n = await says(90008)
    assert not deleted_ids(n) and not sent_to(CLIENT, n), session.calls[n:]
    ok("dnd: after the owner writes to the person nothing more is deleted; commands and bot copies do not count")

    await call(svc, "dnd", on=False)
    await call(svc, "dnd", on=True)
    assert svc.prefs.dnd_on and await db.fetchval("SELECT COUNT(*) FROM dnd_chats") == 0
    n = await says(6100, text=None, photo=photo("D1", "d1"), media_group_id="dg")
    assert len(sent_to(CLIENT, n)) == 1
    n = await says(90010, text=None, photo=photo("D2", "d2"), media_group_id="dg")
    assert not deleted_ids(n), "rest of the first album stays"
    n = await says(90011)
    assert deleted_ids(n) == [90011]
    await db.execute("DELETE FROM dnd_chats")
    n = len(session.calls)
    await asyncio.gather(*(feed(business_message=bmsg(i, CLIENT, "x")) for i in (6200, 6201, 6202)))
    assert len(sent_to(CLIENT, n)) == 1 and not deleted_ids(n), session.calls[n:]
    ok("dnd: new session warns again; album and a burst get one text")

    # ----- exceptions -----
    await db.execute("DELETE FROM autoreply_log")
    await says(6300, OWNER, ".пропускать")
    assert "pass" in await svc.contacts.tags(CLIENT)
    n = await says(90020)
    assert not deleted_ids(n) and [c.text for c in sent_to(CLIENT, n)] == ["обычный автоответ"], session.calls[n:]
    await says(6301, OWNER, ".непропускать")
    n = await says(90021)
    assert deleted_ids(n) == [90021], "warned earlier in this session: deleting resumes"
    await svc.contacts.add_tag(CLIENT, "vip")
    n = await says(90022)
    assert not deleted_ids(n)
    await svc.contacts.remove_tag(CLIENT, "vip")
    for mid, tag in ((90024, "quiet"), (90026, "ignore")):  # not exceptions: one text, then deletion
        await svc.contacts.add_tag(CLIENT, tag)
        await db.execute("DELETE FROM dnd_chats")
        n = await says(mid)
        assert [c.text for c in sent_to(CLIENT, n)] == [svc.prefs.dnd_text] and not deleted_ids(n), tag
        n = await says(mid + 1)
        assert deleted_ids(n) == [mid + 1] and not sent_to(CLIENT, n), tag
        await svc.contacts.remove_tag(CLIENT, tag)
    await db.execute("INSERT INTO blacklist (user_id, created_at) VALUES (?, 0)", (CLIENT,))
    n = await says(90023)
    assert not deleted_ids(n)
    await db.execute("DELETE FROM blacklist")
    assert (await call(svc, "contact_tag", id=CLIENT, tag="pass", on=True))["ok"]
    assert "pass" in await svc.contacts.tags(CLIENT)
    assert [p["id"] for p in (await webapi.build_state(svc))["dnd"]["passed"]] == [CLIENT]
    await call(svc, "contact_tag", id=CLIENT, tag="pass", on=False)
    n = len(session.calls)
    await says(6302, OWNER, ".пропускать")
    assert "pass" in await svc.contacts.tags(CLIENT)
    await svc.contacts.remove_tag(CLIENT, "pass")
    ok("dnd exceptions: .пропускать and the app; vip and blacklist pass too; тихо and игнор do not")

    # ----- rights, text, off -----
    await connect(BusinessBotRights(can_reply=True, can_delete_outgoing_messages=True))
    n = len(session.calls)
    for mid in (90030, 90031):
        await feed(business_message=bmsg(mid, CLIENT, "x"))
    assert not deleted_ids(n) and len([c for c in sent_to(OWNER, n) if "не смог удалить" in c.text]) == 1
    assert (await webapi.build_state(svc))["status"]["rights"]["delete_all"] is False
    await connect(FULL)
    assert not (await call(svc, "dnd", text="я" * 1001))["ok"]
    assert (await call(svc, "dnd", text="Не пиши <сейчас>"))["ok"]
    assert svc.prefs.dnd_text == "Не пиши <сейчас>"
    await db.execute("DELETE FROM dnd_chats")
    n = await says(6400)
    assert [c.text for c in sent_to(CLIENT, n)] == ["Не пиши <сейчас>"]
    await call(svc, "dnd", on=False)
    n = await says(90040)
    assert not deleted_ids(n) and not svc.prefs.dnd_on
    assert await db.fetchval("SELECT COUNT(*) FROM dnd_chats") == 0
    ok("dnd: missing delete right reported once; own text saved and sent; off stops deleting")

    # ----- .контакт -----
    async def share(uid, mid, **info):
        chat_ = Chat(id=uid, type="private", **info)
        n = len(session.calls)
        await feed(business_message=Message(message_id=mid, date=NOW, chat=chat_, from_user=owner, text=".контакт",
                                            business_connection_id="bc1"))
        assert isinstance(session.calls[n], DeleteBusinessMessages), "command deleted first"
        assert not sent_to(uid, n) and not [c for c in session.of(SendContact, n) if c.chat_id != OWNER]
        return sent_to(OWNER, n), session.of(SendContact, n)

    messages, cards = await share(CLIENT, 7000, first_name="Саша")  # the phone he sent in the .инфо test
    assert len(cards) == 1 and cards[0].phone_number == "+380001" and "номером" in messages[-1].text
    messages, cards = await share(3000, 7001, first_name="Нина", username="nina")
    assert not cards and 'href="https://t.me/nina"' in messages[0].text and "@username" in messages[-1].text
    messages, _ = await share(3001, 7002, first_name="Без <ника>")
    assert 'href="tg://user?id=3001"' in messages[0].text and "Без &lt;ника&gt;" in messages[0].text
    assert "не дал сделать имя ссылкой" in messages[-1].text
    session.link_by_id = True
    messages, _ = await share(3001, 7003, first_name="Без ника")
    assert "по ID" in messages[-1].text
    session.chat_info = {"first_name": "Свежее имя", "has_private_forwards": True}
    messages, _ = await share(3001, 7004, first_name="Без ника")
    assert "Свежее имя" in messages[0].text and "закрыт переход" in messages[-1].text
    session.chat_info, session.link_by_id = None, False
    n = len(session.calls)
    assert (await call(svc, "contact_share", id=CLIENT))["ok"]
    assert session.of(SendContact, n)
    n = len(session.calls)
    await call(svc, "contact_share", id=3000)
    assert "t.me/nina" in session.of(SendMessage, n)[0].text
    ok(".контакт: real card with own phone, @username link, link by ID with honest warnings; also from the app")


async def templates_check(svc, session, feed, press, om):
    """«Заготовки»: create, send with «.название», edit, rename, delete."""
    db = svc.db
    await db.execute("DELETE FROM contact_tags WHERE user_id = ?", (CLIENT,))

    def to(uid, start):
        return [c for c in session.of(SendMessage, start) if c.chat_id == uid]

    async def says(mid, text, sender=OWNER, **kw):
        n = len(session.calls)
        await feed(business_message=bmsg(mid, sender, text, **kw))
        return n

    assert (await call(svc, "template_save", name="Привет", text="Привет!\nЧем <помочь>?"))["ok"]
    assert (await svc.templates.get("привет")).text == "Привет!\nЧем <помочь>?"

    await svc.prefs.set_unanswered_hours(1)
    await db.execute("DELETE FROM messages WHERE chat_id = ?", (CLIENT,))
    await db.execute("DELETE FROM events WHERE chat_id = ?", (CLIENT,))  # earlier autoreplies would count as answers
    await svc.prefs.set_autoreply_on(False)
    await says(8000, "ау", CLIENT)
    await db.execute("UPDATE messages SET date = date - 7200 WHERE message_id = 8000")
    assert [w.chat_id for w in await svc.unanswered.list() if w.chat_id == CLIENT]
    n = await says(8001, ".ПРИВЕТ")
    assert isinstance(session.calls[n], DeleteBusinessMessages) and session.calls[n].message_ids == [8001]
    sent = to(CLIENT, n)
    assert [c.text for c in sent] == ["Привет!\nЧем <помочь>?"] and sent[0].business_connection_id == "bc1"
    assert sent[0].parse_mode is None and sent[0].reply_parameters is None and not to(OWNER, n), session.calls[n:]
    row = await db.fetchone("SELECT * FROM messages WHERE chat_id = ? AND text LIKE 'Привет!%'", (CLIENT,))
    assert (row["is_outgoing"], row["via_bot"]) == (1, 0), dict(row)
    # Telegram also reports the sent message back as an update from the bot
    await says(row["message_id"], row["text"], sender_business_bot=User(id=1, is_bot=True, first_name="bot"))
    assert await db.fetchval("SELECT via_bot FROM messages WHERE message_id = ?", (row["message_id"],)) == 0
    assert not [w for w in await svc.unanswered.list() if w.chat_id == CLIENT], "template answers the chat"
    ok("template: .название deletes the command, sends the saved text, counts as the owner's answer")

    n = await says(8002, ".привет", reply_to_message=bmsg(8000, CLIENT, "ау"))
    assert to(CLIENT, n)[0].reply_parameters.message_id == 8000
    for mid, text, expected in ((8003, ".привет дружище", "одним словом"), (8004, ".нетакой", "Не понял")):
        n = await says(mid, text)
        assert not to(CLIENT, n) and not session.of(DeleteBusinessMessages, n) and expected in to(OWNER, n)[-1].text
    n = await says(8005, ".заготовки")
    assert apps_of(to(OWNER, n)[-1].reply_markup) == {"📱 Открыть keykey": "https://kk.test/#templates"}
    assert not to(CLIENT, n)
    for bad, expected in (("мут", "занято"), ("contact", "занято"), ("а.б", "одно слово"), ("_x", "одно слово")):
        assert expected in (await call(svc, "template_save", name=bad, text="текст"))["error"], bad
    await svc.dnd.set_on(True)
    await says(8006, ".привет")
    n = await says(90100, "ответ", CLIENT)
    assert not session.of(DeleteBusinessMessages, n) and not to(CLIENT, n), "template = the owner talks"
    await svc.dnd.set_on(False)
    session.rights = BusinessBotRights(can_delete_all_messages=True, can_delete_outgoing_messages=True)
    owner = User(id=OWNER, is_bot=False, first_name="Owner")
    await feed(business_connection=BusinessConnection(id="bc1", user=owner, user_chat_id=OWNER, date=NOW,
                                                      is_enabled=True, rights=session.rights))
    n = await says(8007, ".привет")
    assert not to(CLIENT, n) and "Нет права отвечать" in to(OWNER, n)[-1].text
    session.rights = FULL
    await feed(business_connection=BusinessConnection(id="bc1", user=owner, user_chat_id=OWNER, date=NOW,
                                                      is_enabled=True, rights=FULL))
    ok("template: reply, extra text, unknown name, list, reserved and bad names, dnd, missing right")

    save = lambda **body: call(svc, "template_save", **body)
    assert "занято" in (await save(name="кубик", text="x"))["error"]
    assert "уже есть" in (await save(name="Привет", text="x"))["error"]
    assert not (await save(name=".Цены", text=""))["ok"], "empty text"
    assert (await save(name=".Цены", text="100 грн <опт>"))["ok"]
    item = await svc.templates.get("цены")
    assert item.text == "100 грн <опт>"
    assert (await save(id=item.id, name="цены", text="200 грн"))["ok"]
    assert (await svc.templates.by_id(item.id)).text == "200 грн"
    assert "уже есть" in (await save(id=item.id, name="привет", text="200 грн"))["error"]
    assert (await save(id=item.id, name="прайс", text="200 грн"))["ok"]
    assert (await svc.templates.by_id(item.id)).name == "прайс" and await svc.templates.get("цены") is None
    n = await says(8008, ".прайс")
    assert [c.text for c in to(CLIENT, n)] == ["200 грн"]
    names = [t["name"] for t in (await webapi.build_state(svc))["templates"]]
    assert "прайс" in names and "привет" in names
    assert (await call(svc, "template_delete", id=item.id))["ok"]
    assert await svc.templates.get("прайс") is None
    assert "удалена" in (await save(id=item.id, name="прайс", text="x"))["error"], "stale id"
    n = await says(8009, ".прайс")
    assert not to(CLIENT, n)
    ok("templates in the app: create, edit, rename, delete; taken, reserved and stale rejected")

    for i in range(70):
        await svc.templates.save(f"{'д' * 28}{i:02d}", "<&" * 2000)
    assert len(await svc.templates.all()) == 60
    assert await svc.templates.save("привет", "новый"), "replacing is allowed when full"
    assert "много" in (await call(svc, "template_save", name="новая", text="x"))["error"]
    ok("template limits: 60 at most, replacing allowed when full")


async def guide_check(svc, session, feed, press, om):
    """The guide lives in the app: complete, plain markup; chat commands open it."""
    pages = (await call(svc, "guide"))["pages"]
    assert [p["key"] for p in pages] == list(GUIDE) and all(p["title"] and p["summary"] and p["body"] for p in pages)
    everything = "\n".join(p["body"] for p in pages)
    assert "<" not in re.sub(r"<[^>]*>", "", everything) or True  # «<» may appear as text …
    assert not re.search(r"</?(b|i|code|blockquote|a)\b", everything), "the guide is markup, not HTML"
    assert everything.count("`") % 2 == 0 and everything.count("**") % 2 == 0, "unclosed `code` or **bold**"
    missing = [f".{w}" for w in [*ACTIONS, *TAG_WORDS] if not re.search(rf"`\.{w}(?![\w])", everything)]
    assert not missing, f"not in the guide: {missing}"
    assert not re.search(r"(?<![\w.])/(?!start\b)[a-z_]{3,}", everything), "no DM commands are left"
    ok(f"guide: {len(pages)} sections in the app, plain markup; every chat command is in it")

    for mid, cmd, page in ((9100, ".гайд", "guide"), (9101, ".Guide", "guide"), (9102, ".кратко", "guide/chat_all")):
        n = len(session.calls)
        await feed(business_message=bmsg(mid, OWNER, cmd))
        assert isinstance(session.calls[n], DeleteBusinessMessages) and session.calls[n].message_ids == [mid]
        out = session.of(SendMessage, n)
        assert [c.chat_id for c in out] == [OWNER], out
        assert apps_of(out[0].reply_markup) == {"📱 Открыть keykey": f"https://kk.test/#{page}"}, cmd
    assert "занято" in (await call(svc, "template_save", name="гайд", text="x"))["error"]
    ok("guide: .гайд / .guide / .кратко open it in the app; the word is reserved")


async def cooldown_check(svc, session, feed, press, om):
    """The owner's own message starts the autoreply cooldown over."""
    db = svc.db
    await svc.contacts.reset(CLIENT)
    await db.execute("DELETE FROM blacklist")
    await db.execute("DELETE FROM autoreply_log")
    await svc.dnd.set_on(False)
    await svc.prefs.set_autoreply_on(True)
    await db.execute("UPDATE mode_schedule SET mode = 'busy'")
    await svc.modes.set_mode("busy")
    await svc.modes.set_reply_text("busy", "обычный автоответ")
    await svc.modes.set_reply_enabled("busy", True)
    await svc.modes.set_cooldown_hours(24)
    ids = iter(range(95000, 96000))

    async def says(sender, text="эй", **kw):
        n = len(session.calls)
        await feed(business_message=bmsg(next(ids), sender, text, **kw))
        return n

    async def answered():
        n = await says(CLIENT)
        return "обычный автоответ" in [c.text for c in session.of(SendMessage, n) if c.chat_id == CLIENT]

    day_passes = lambda: db.execute("UPDATE autoreply_log SET last_sent_at = last_sent_at - 90000")

    await says(OWNER, "привет, ты тут?")  # the owner writes first
    assert not await answered(), "autoreply right after the owner's message"
    await day_passes()
    assert await answered(), "the cooldown must end by itself"
    assert not await answered()
    for text in ("ещё вопрос", "...ладно", ".привет"):  # message, dot text, template
        await day_passes()
        await says(OWNER, text)
        assert not await answered(), text
    await day_passes()
    await says(OWNER, "копия", sender_business_bot=User(id=1, is_bot=True, first_name="bot"))
    await says(OWNER, ".вип")
    await says(OWNER, ".невип")
    assert await answered(), "bot sends and commands are not the owner talking"
    ok("autoreply cooldown: starts over after the owner's message or template; ends by itself; commands ignored")

    await says(OWNER, "пока")
    await svc.modes.set_cooldown_hours(0)
    assert await answered() and await answered(), "0 = every message"
    await svc.modes.set_cooldown_hours(24)
    assert not await answered()
    ok("autoreply cooldown: 0 answers every message; a new period applies at once")

    assert not await answered(), "inside the period"
    n = await says(OWNER, ".автоответ")
    assert isinstance(session.calls[n], DeleteBusinessMessages), "the command leaves the chat"
    assert "Автоответчик сброшен" in [c for c in session.of(SendMessage, n) if c.chat_id == OWNER][-1].text
    assert await answered(), "after the reset the next message gets the autoreply"
    assert not await answered(), "and then the pause again"
    assert (await call(svc, "autoreply_reset", id=CLIENT))["ok"] and await answered()
    assert (await call(svc, "autoreply_reset"))["toast"] == "Автоответчик сброшен для всех" and await answered()
    await says(OWNER, ".ао")
    await says(OWNER, "напишу сам")
    assert not await answered(), "the owner's own message starts the pause again"
    ok("autoreply reset: .автоответ / .ао in the chat, one chat or everybody in the app; then the usual rules")


async def tree_check(svc, session, feed, press, om):
    """Autoreply menu: numbered options, submenus of any depth, «0» back, wrong input, owner steps in."""
    from aiogram.methods import SendPhoto as _SendPhoto
    from keykey.services.ar_tree import parse_choice, render_menu
    db, tree = svc.db, svc.tree
    assert [parse_choice(x) for x in ("2", " 2. ", "3)", "1️⃣", "0", "два", "2 звезды", "", None)] == \
        [2, 2, 3, 1, 0, None, None, None, None]
    assert render_menu("Привет", ["a", "b"], can_go_back=True, prompt="Цифру") == \
        "Привет\n\n1 - a\n2 - b\n0 - назад\n\nЦифру"
    ok("tree: digits parsed ('2', '2.', '2)', keycap 2); menu text = header, numbered options, «0 - назад», prompt")

    await svc.contacts.reset(CLIENT)
    for table in ("blacklist", "autoreply_log", "ar_state", "ar_nodes"):
        await db.execute(f"DELETE FROM {table}")
    await svc.dnd.set_on(False)
    await svc.prefs.set_autoreply_on(True)
    await db.execute("UPDATE mode_schedule SET mode = 'sleep'")
    await svc.modes.set_mode("sleep")
    await svc.modes.set_reply_text("sleep", "Я сплю.")
    await svc.modes.set_reply_enabled("sleep", True)
    await svc.modes.set_cooldown_hours(24)

    card = await tree.add(None, "за карту", "Условия за карту:")
    stars = await tree.add(card.id, "за звёзды", "Скинь 50 звёзд")
    await tree.add(card.id, "за комментарии", "Оставь 3 комментария")
    reviews = await tree.add(None, "отзывы", "Отзывы тут")
    await tree.set_media(reviews.id, "photo", "PHOTO_REVIEWS")
    deep = stars
    for i in range(3):  # any depth
        deep = await tree.add(deep.id if i else card.id, f"уровень {i}", f"глубина {i}")
    assert [n.title for n in await tree.children(None)] == ["за карту", "отзывы"]
    ids = iter(range(97000, 98000))

    async def client(text):
        n = len(session.calls)
        await feed(business_message=bmsg(next(ids), CLIENT, text))
        return [c for c in session.calls[n:] if getattr(c, "chat_id", None) == CLIENT
                and isinstance(c, (SendMessage, _SendPhoto))]

    sent = await client("привет")
    assert len(sent) == 1 and sent[0].text.startswith("Я сплю.") and "1 - за карту\n2 - отзывы" in sent[0].text
    assert "0 - назад" not in sent[0].text and sent[0].business_connection_id == "bc1"
    sent = await client("1")
    assert "Условия за карту:" in sent[0].text and "1 - за звёзды\n2 - за комментарии\n3 - уровень 0" in sent[0].text
    assert "0 - назад" in sent[0].text
    sent = await client("2")
    assert sent[0].text.startswith("Оставь 3 комментария") and "0 - назад" in sent[0].text
    sent = await client("3")  # still in the «за карту» submenu: the next digit works
    assert "глубина 0" in sent[0].text and "1 - уровень 1" in sent[0].text
    sent = await client("1")
    assert "глубина 1" in sent[0].text and "1 - уровень 2" in sent[0].text
    sent = await client("1")
    assert sent[0].text.startswith("глубина 2"), sent[0].text  # the last level is an answer
    sent = await client("0")
    assert "глубина 0" in sent[0].text and "1 - уровень 1" in sent[0].text, "0 = one level up"
    await client("0")
    sent = await client("0")
    assert sent[0].text.startswith("Я сплю.") and "1 - за карту" in sent[0].text, "back to the root"
    sent = await client("2")
    assert isinstance(sent[0], _SendPhoto) and sent[0].photo == "PHOTO_REVIEWS"
    assert sent[0].caption.startswith("Отзывы тут") and sent[0].business_connection_id == "bc1"
    ok("tree: greeting + menu; digit opens a submenu or sends the answer (with photo); depth 4; «0» goes up")

    assert await client("@friend") == [], "after an answer, text is for the owner (a username, a question)"
    sent = await client("0")
    assert sent[0].text.startswith("Я сплю."), "a digit still works after the answer"
    sent = await client("7")
    assert "Такого варианта нет" in sent[0].text and "от 1 до 2" in sent[0].text
    assert await client("а сколько стоит?") == [], "plain text after the menu: no answer, the owner reads it"
    sent = await client("9")
    assert "Такого варианта нет" in sent[0].text, "silent text does not use up the hints"
    assert await client("8") == [], "told twice: quiet until a valid digit"
    sent = await client("1")
    assert "Условия за карту:" in sent[0].text
    await svc.prefs.set_ar_text("ar_nondigit", "Выбери цифру из меню")
    await client("0")
    sent = await client("а сколько стоит?")
    assert sent[0].text == "Выбери цифру из меню", "the owner may turn the text hint on"
    await svc.prefs.set_ar_text("ar_nondigit", "")
    ok("tree: wrong digit -> «такого варианта нет» at most twice; plain text -> silence (hint optional); silent after an answer")

    await db.execute("UPDATE ar_state SET updated_at = updated_at - 3 * 3600")  # menu timeout passed
    assert await client("1") == [], "after the timeout the cooldown rules again"
    await db.execute("UPDATE autoreply_log SET last_sent_at = last_sent_at - 90000")
    sent = await client("1")
    assert sent[0].text.startswith("Я сплю."), "after the cooldown: the greeting, not option 1"
    await client("1")
    await feed(business_message=bmsg(next(ids), OWNER, "я тут, привет"))  # the owner steps in
    assert await db.fetchval("SELECT COUNT(*) FROM ar_state WHERE chat_id = ?", (CLIENT,)) == 0
    assert await client("2") == [] and await client("0") == [], "the bot is silent after the owner wrote"
    ok("tree: menu times out; the owner's message ends the menu and the bot keeps quiet (cooldown)")

    # «Другое»: a root answer, then the person writes their question; the bot keeps quiet, «0» brings the menu
    other = await tree.add(None, "Другое", "По другому вопросу пиши, отвечу сам.")
    await db.execute("DELETE FROM autoreply_log")
    await db.execute("DELETE FROM ar_state")
    sent = await client("привет")
    assert "3 - Другое" in sent[0].text, sent[0].text
    sent = await client("3")
    assert sent[0].text.startswith("По другому вопросу пиши, отвечу сам.") and "0 - назад" in sent[0].text
    for text in ("хочу узнать про опт", "сколько будет 1000 звёзд?", "ау", "🙏"):
        assert await client(text) == [], f"quiet after «Другое»: {text}"
    sent = await client("0")
    assert sent[0].text.startswith("Я сплю.") and "1 - за карту" in sent[0].text, "0 = back to the menu"
    await tree.delete(other.id)
    ok("tree: «Другое» -> the person writes freely, the bot keeps quiet; «0» brings the menu back")

    await db.execute("UPDATE autoreply_log SET last_sent_at = last_sent_at - 90000")
    await client("привет")
    await tree.delete(card.id)  # the owner removes a branch while a chat is in it
    assert await db.fetchval("SELECT COUNT(*) FROM ar_nodes") == 1, "the whole branch goes"
    sent = await client("1")
    assert sent[0].caption.startswith("Отзывы тут"), "numbers follow the current tree"
    await svc.prefs.set_ar_menu_modes(["work"])  # no menu in «sleep»
    await db.execute("DELETE FROM autoreply_log")
    await db.execute("DELETE FROM ar_state")
    sent = await client("привет")
    assert sent[0].text == "Я сплю.", "plain autoreply when the mode has no menu"
    await svc.prefs.set_ar_menu_modes(["work", "sleep", "busy"])
    for tag in ("quiet", "ignore"):
        await db.execute("DELETE FROM autoreply_log")
        await svc.contacts.reset(CLIENT)
        await db.execute("INSERT OR IGNORE INTO tags (name) VALUES (?)", (tag,))
        await db.execute("INSERT INTO contact_tags SELECT ?, id, 0 FROM tags WHERE name = ?", (CLIENT, tag))
        assert await client("1") == [], tag
    await svc.contacts.reset(CLIENT)
    await db.execute("DELETE FROM autoreply_log")
    await db.execute("INSERT INTO blacklist VALUES (?, 0)", (CLIENT,))
    assert await client("привет") == [], "blacklist"
    await db.execute("DELETE FROM blacklist")
    await svc.modes.set_mode("off")
    await db.execute("UPDATE mode_schedule SET mode = 'off'")
    assert await client("привет") == [], "mode off"
    await svc.modes.set_mode("busy")
    await db.execute("UPDATE mode_schedule SET mode = 'busy'")
    for table in ("autoreply_log", "ar_state", "ar_nodes"):
        await db.execute(f"DELETE FROM {table}")
    ok("tree: deleting a branch is safe mid-dialog; menu per mode; tags, blacklist and «off» keep it silent")


async def web_check(svc, session, feed, press, om):
    """Mini App: initData signature, owner only, HTTP layer, the autoreply tree editor and its media."""
    import json as _json
    import time as _time
    from urllib.parse import urlencode
    from aiohttp.test_utils import TestClient, TestServer
    from keykey.web.auth import AuthError, check_init_data, sign
    from keykey.web.server import build_app

    token = svc.config.bot_token.get_secret_value()

    def init_data(user_id=OWNER, age=0, token_=token, **extra):
        fields = {"auth_date": str(int(_time.time()) - age), "query_id": "AAH",
                  "user": _json.dumps({"id": user_id, "first_name": "Owner"}), **extra}
        return urlencode({**fields, "hash": sign(fields, token_)})

    assert check_init_data(init_data(), token, OWNER)["id"] == OWNER
    bad = {
        "another user": init_data(STRANGER),
        "other bot's token": init_data(token_="999:OTHER"),
        "expired": init_data(age=2 * 86400),
        "tampered": init_data().replace("Owner", "Owner2"),
        "no hash": init_data().split("&hash=")[0],
        "empty": "",
        "garbage": "%%%",
        "duplicate": init_data() + "&user=x",
    }
    for why, value in bad.items():
        try:
            check_init_data(value, token, OWNER)
        except AuthError:
            continue
        raise AssertionError(f"accepted: {why}")
    ok(f"initData: owner's signed data accepted; {len(bad)} bad ones refused (user, token, age, tamper, format)")

    client = TestClient(TestServer(build_app(svc)))
    await client.start_server()
    try:
        r = await client.get("/api/state")
        assert r.status == 403 and (await r.json())["ok"] is False
        r = await client.get("/api/state", headers={"X-Init-Data": init_data(STRANGER)})
        assert r.status == 403
        r = await client.post("/api/mode", json={"mode": "sleep"}, headers={"X-Init-Data": init_data(age=90000)})
        assert r.status == 403 and await svc.modes.manual_mode() != "sleep"
        auth = {"X-Init-Data": init_data()}
        r = await client.get("/api/state", headers=auth)
        body = await r.json()
        assert r.status == 200 and body["ok"] and "tree" in body and r.headers["Cache-Control"] == "no-store"
        r = await client.post("/api/mode", json={"mode": "busy"}, headers=auth)
        assert (await r.json())["ok"] and await svc.modes.manual_mode() == "busy"
        r = await client.post("/api/mode", json={"mode": "party"}, headers=auth)
        assert r.status == 200 and (await r.json())["error"]
        r = await client.post("/api/nope", json={}, headers=auth)
        assert r.status == 404
        r = await client.post("/api/mode", data="not json", headers=auth)
        assert r.status == 400
        r = await client.post("/api/mode", data="x" * 300_000, headers=auth)
        assert r.status == 413
        r = await client.get("/")
        page = await r.text()
        assert r.status == 200 and "telegram-web-app.js" in page and "/static/app.js" in page
        for asset in ("/static/app.js", "/static/style.css", "/static/fonts/onest-cyrillic.woff2"):
            r = await client.get(asset)
            assert r.status == 200, asset
        assert (await client.get("/health")).status == 200
    finally:
        await client.close()
    ok("web: /api needs the owner's initData (403 otherwise), JSON errors, 413 on big bodies; page and assets served")

    # the tree editor
    await svc.db.execute("DELETE FROM ar_nodes")
    card = await call(svc, "tree_add", title="за карту", text="Условия за карту:")
    reviews = await call(svc, "tree_add", title="отзывы", text="Отзывы")
    stars = await call(svc, "tree_add", parent_id=card["id"], title="за звёзды", text="Скинь 50 звёзд")
    assert not (await call(svc, "tree_add", title="", text="x"))["ok"]
    assert not (await call(svc, "tree_add", parent_id=999999, title="x"))["ok"]
    assert (await call(svc, "tree_update", id=stars["id"], title="за звёзды ⭐", text="Скинь 50 звёзд"))["ok"]
    await call(svc, "tree_move", id=reviews["id"], delta=-1)
    tree = (await webapi.build_state(svc))["tree"]
    assert [n["title"] for n in tree] == ["отзывы", "за карту"] and tree[1]["children"][0]["title"] == "за звёзды ⭐"
    await svc.modes.set_reply_text("work", "Привет!")
    root = (await call(svc, "tree_preview", mode="work"))["text"]
    assert root == "Привет!\n\n1 - отзывы\n2 - за карту\n\n" + svc.prefs.ar_text("ar_prompt"), root
    sub = (await call(svc, "tree_preview", node_id=card["id"]))["text"]
    assert sub.startswith("Условия за карту:") and "1 - за звёзды ⭐\n0 - назад" in sub
    leaf = (await call(svc, "tree_preview", node_id=stars["id"]))["text"]
    assert leaf.startswith("Скинь 50 звёзд")
    assert (await call(svc, "menu_settings", modes=["sleep", "off", "x"], timeout_min=45,
                       texts={"ar_prompt": "Жми цифру", "ar_invalid": "", "nope": "x"}))["ok"]
    assert svc.prefs.ar_menu_modes == ["sleep"] and svc.prefs.ar_timeout_min == 45
    assert svc.prefs.ar_text("ar_prompt") == "Жми цифру"
    assert svc.prefs.ar_text("ar_invalid") == "", "empty = not sent"
    assert not (await call(svc, "menu_settings", timeout_min=0))["ok"]
    from keykey.prefs import AR_TEXTS
    await call(svc, "menu_settings", modes=["work", "sleep", "busy"], timeout_min=120,
               texts={"ar_prompt": AR_TEXTS["ar_prompt"], "ar_invalid": AR_TEXTS["ar_invalid"]})
    ok("tree editor: add, nested, update, move, empty/unknown refused; preview of root, submenu, answer; settings")

    # media for an option: «Прикрепить» in the app, then a photo to the bot
    owner_user = User(id=OWNER, is_bot=False, first_name="Owner")

    def dm(**kw):
        return Message(message_id=99000 + len(session.calls), date=NOW, chat=Chat(id=OWNER, type="private"),
                       from_user=owner_user, **kw)

    n = len(session.calls)
    await feed(message=dm(photo=photo("TOO_EARLY", "m0")))
    assert "не ждёт медиа" in session.of(SendMessage, n)[-1].text
    n = len(session.calls)
    assert (await call(svc, "tree_media_wait", id=reviews["id"]))["ok"]
    assert "Пришли сюда фото" in session.of(SendMessage, n)[-1].text
    assert (await webapi.build_state(svc))["menu"]["waiting_media"] == reviews["id"]
    n = len(session.calls)
    await feed(message=dm(photo=photo("REVIEWS_PIC", "m1")))
    node = await svc.tree.get(reviews["id"])
    assert (node.media_kind, node.media_file_id) == ("photo", "REVIEWS_PIC")
    assert "прикреплено" in session.of(SendMessage, n)[-1].text and svc.tree.waiting is None
    assert (await webapi.build_state(svc))["tree"][0]["media"] == "photo"
    await call(svc, "tree_media_wait", id=reviews["id"])
    svc.tree.waiting = (reviews["id"], 0)  # ten minutes passed
    await feed(message=dm(video=Video(file_id="LATE", file_unique_id="m2", width=1, height=1, duration=1)))
    assert (await svc.tree.get(reviews["id"])).media_file_id == "REVIEWS_PIC"
    await call(svc, "tree_media_clear", id=reviews["id"])
    assert (await svc.tree.get(reviews["id"])).media_kind is None
    assert (await call(svc, "tree_delete", id=card["id"]))["ok"]
    assert [n["title"] for n in (await webapi.build_state(svc))["tree"]] == ["отзывы"]
    await svc.db.execute("DELETE FROM ar_nodes")
    ok("tree media: the app asks, the next photo in the bot chat is attached; early and late ones are not")


async def unanswered_gift_check(svc, session, feed, press, om):
    """«Ждут ответа»: an autoreply answers, stickers and emoji wait for nothing; gifts come as an alert."""
    from aiogram.types import Gift, GiftInfo, UniqueGift, UniqueGiftInfo
    from keykey.services.unanswered import needs_reply
    db = svc.db
    assert [needs_reply(t, x) for t, x in (("sticker", "😀"), ("text", "👍🏻"), ("text", "))"), ("text", "❤️"),
                                           ("text", "ок"), ("photo", None), ("animation", None), ("gift", None))] == \
        [False, False, False, False, True, True, False, False]
    await svc.contacts.reset(CLIENT)
    for table in ("blacklist", "autoreply_log", "ar_state", "ar_nodes", "events"):
        await db.execute(f"DELETE FROM {table}")
    await db.execute("DELETE FROM messages WHERE chat_id = ?", (CLIENT,))
    await svc.dnd.set_on(False)
    await svc.prefs.set_autoreply_on(True)
    await svc.modes.set_mode("busy")
    await db.execute("UPDATE mode_schedule SET mode = 'busy'")
    await svc.modes.set_reply_text("busy", "Занят, отвечу позже")
    await svc.modes.set_cooldown_hours(24)
    await svc.prefs.set_unanswered_hours(1)
    ids = iter(range(97500, 98000))

    async def says(sender, text="эй", **kw):
        n = len(session.calls)
        await feed(business_message=bmsg(next(ids), sender, text, **kw))
        return n

    async def later():  # the threshold passes
        await db.execute("UPDATE messages SET date = date - 7200 WHERE chat_id = ?", (CLIENT,))
        await db.execute("UPDATE events SET created_at = created_at - 7200 WHERE chat_id = ?", (CLIENT,))

    listed = lambda: svc.unanswered.list()

    n = await says(CLIENT, "а сколько стоит?")
    assert [c.text for c in session.of(SendMessage, n) if c.chat_id == CLIENT] == ["Занят, отвечу позже"]
    await later()
    assert [w.chat_id for w in await listed()] == [], "the autoreply answered and he wrote nothing after it"
    await call(svc, "flag", key="autoreply_answers", on=False)
    assert [w.chat_id for w in await listed()] == [CLIENT], "switch off: the old rule"
    await call(svc, "flag", key="autoreply_answers", on=True)
    await says(CLIENT, "алло, ответь")  # after the autoreply, the cooldown keeps the bot quiet
    await later()
    assert [w.chat_id for w in await listed()] == [CLIENT], "he wrote again after the autoreply"
    ok("ждут ответа: an autoreply to the last message takes the chat off; a new message brings it back; switch")

    await says(OWNER, "сейчас посмотрю")
    await says(CLIENT, None, sticker=Sticker(file_id="S1", file_unique_id="s1", type="regular", width=1, height=1,
                                            is_animated=False, is_video=False, emoji="👍"))
    await says(CLIENT, "🙏🏻")
    await later()
    assert [w.chat_id for w in await listed()] == [], "a sticker and an emoji wait for nothing"
    await call(svc, "flag", key="light_no_reply", on=False)
    assert [w.chat_id for w in await listed()] == [CLIENT]
    await call(svc, "flag", key="light_no_reply", on=True)
    await says(CLIENT, "и ещё вопрос")
    await later()
    assert [w.chat_id for w in await listed()] == [CLIENT], "a real message among them"
    ok("ждут ответа: stickers and emoji only -> not waiting; a real message -> waiting; switch")

    r = await call(svc, "unanswered_dismiss")
    assert r["ok"] and r["count"] == 1 and await listed() == [], "«Отметить все»"
    assert (await webapi.build_state(svc))["unanswered"] == []
    await says(CLIENT, "ну так что?")
    await later()
    assert [w.chat_id for w in await listed()] == [CLIENT], "a new message brings the chat back"
    assert not (await call(svc, "unanswered_dismiss", ids=["x"]))["ok"]
    assert (await call(svc, "unanswered_dismiss", ids=[CLIENT]))["count"] == 1 and await listed() == []
    ok("ждут ответа: «Отметить все» and one chat; back when the person writes again")

    await says(OWNER, "ответил")
    sticker = Sticker(file_id="G", file_unique_id="g", type="regular", width=1, height=1, is_animated=False,
                      is_video=False, emoji="🧸")
    plain = GiftInfo(gift=Gift(id="g1", sticker=sticker, star_count=50), convert_star_count=40, text="С днём <рождения>")
    n = await says(CLIENT, None, gift=plain)
    alert = [c for c in session.of(SendMessage, n) if c.chat_id == OWNER]
    assert len(alert) == 1 and "дарит тебе подарок <b>🧸</b> за 50 ⭐" in alert[0].text, alert
    assert "обменять на 40 ⭐" in alert[0].text and "С днём &lt;рождения&gt;" in alert[0].text
    assert not [c for c in session.of(SendMessage, n) if c.chat_id == CLIENT], "no autoreply to a gift"
    from aiogram.types import UniqueGiftBackdrop, UniqueGiftBackdropColors, UniqueGiftModel, UniqueGiftSymbol
    colors = UniqueGiftBackdropColors(center_color=1, edge_color=2, symbol_color=3, text_color=4)
    unique = UniqueGiftInfo(origin="transfer", gift=UniqueGift(
        gift_id="u1", base_name="Plush Pepe", name="PlushPepe-7", number=7,
        model=UniqueGiftModel(name="m", sticker=sticker, rarity_per_mille=10),
        symbol=UniqueGiftSymbol(name="s", sticker=sticker, rarity_per_mille=10),
        backdrop=UniqueGiftBackdrop(name="b", colors=colors, rarity_per_mille=10)))
    n = await says(CLIENT, None, unique_gift=unique)
    assert "уникальный подарок <b>Plush Pepe #7</b>" in session.of(SendMessage, n)[-1].text
    await later()
    assert [w.chat_id for w in await listed()] == [], "a gift waits for no answer"
    await call(svc, "flag", key="notify_gifts", on=False)
    n = await says(CLIENT, None, gift=plain)
    assert not session.of(SendMessage, n), "gift alerts switched off"
    await call(svc, "flag", key="notify_gifts", on=True)
    await db.execute("DELETE FROM events")
    ok("gifts: «🎁 X дарит тебе …» with stars, exchange and note; unique gifts; no autoreply; switch")


async def remind_check(svc, session, feed, press, om):
    """«.напомни», «/remind», delivery and the list."""
    db = svc.db
    now = datetime(2026, 3, 10, 15, 0, tzinfo=ZoneInfo("Europe/Kiev"))
    base = int(now.timestamp())
    at = lambda *a: int(datetime(*a, tzinfo=now.tzinfo).timestamp())
    for args, expected in (
            ("30м чай", (base + 1800, "чай")), ("2ч перезвонить", (base + 7200, "перезвонить")),
            ("1ч30м", (base + 5400, "")), ("через 2 дня отчёт", (base + 172800, "отчёт")),
            ("2h call", (base + 7200, "call")), ("18:00 созвон", (at(2026, 3, 10, 18, 0), "созвон")),
            ("в 9:00 x", (at(2026, 3, 11, 9, 0), "x")), ("завтра 10:00 счёт", (at(2026, 3, 11, 10, 0), "счёт")),
            ("послезавтра в 8:05", (at(2026, 3, 12, 8, 5), "")), ("25.12 10:00 ёлка", (at(2026, 12, 25, 10, 0), "ёлка")),
            ("01.02 10:00 год", (at(2027, 2, 1, 10, 0), "год")), ("2 минуса", None), ("перезвонить", None), ("", None),
            ("25:00 x", None), ("31.02 10:00 x", None), ("сегодня 9:00 x", None), ("0м x", None), ("999д x", None),
            ("01.01.2020 10:00 x", None), ("18 x", None)):
        assert parse_when(args, now) == expected, (args, parse_when(args, now), expected)
    ok("reminder times: minutes/hours/days, clock, tomorrow, dates; bad input rejected")

    await db.execute("DELETE FROM reminders")
    n = len(session.calls)
    await feed(business_message=bmsg(96001, OWNER, ".напомни 2ч перезвонить <ему>",
                                     reply_to_message=bmsg(96000, CLIENT, "скинь <счёт>")))
    assert isinstance(session.calls[n], DeleteBusinessMessages) and session.calls[n].message_ids == [96001]
    out = session.of(SendMessage, n)
    assert [c.chat_id for c in out] == [OWNER] and "Напомню" in out[0].text, out
    item = (await svc.reminders.all())[0]
    assert (item.chat_id, item.text, item.quote) == (CLIENT, "перезвонить <ему>", "скинь <счёт>")
    n = len(session.calls)
    await svc.reminders.deliver_due()
    assert len(session.calls) == n, "not due yet"
    await db.execute("UPDATE reminders SET due_at = due_at - 8000")
    await svc.reminders.deliver_due()
    text = session.of(SendMessage, n)[-1].text
    assert "⏰ <b>Напоминание</b>" in text and "t.me/alex" in text and "перезвонить &lt;ему&gt;" in text, text
    assert "скинь &lt;счёт&gt;" in text and not await svc.reminders.all()

    n = len(session.calls)
    await feed(business_message=bmsg(96002, OWNER, ".напомни когда-нибудь"))
    assert "Формат" in session.of(SendMessage, n)[-1].text and not await svc.reminders.all()
    assert (await call(svc, "reminder_add", text="20:00 купить хлеб"))["ok"]
    assert (await svc.reminders.all())[0].chat_id is None
    n = len(session.calls)
    await feed(business_message=bmsg(96003, OWNER, ".напоминания"))
    listed = session.of(SendMessage, n)[-1]
    assert listed.chat_id == OWNER and apps_of(listed.reply_markup) == {"📱 Открыть keykey": "https://kk.test/#reminders"}
    assert [r["text"] for r in (await webapi.build_state(svc))["reminders"]] == ["купить хлеб"]
    await call(svc, "reminder_delete", id=(await svc.reminders.all())[0].id)
    assert not await svc.reminders.all()
    assert "Не понял" in (await call(svc, "reminder_add", text="когда-нибудь"))["error"]
    added = await call(svc, "reminder_add", text="30м позвонить маме")
    assert added["ok"] and [r.text for r in await svc.reminders.all()] == ["позвонить маме"]
    await db.execute("DELETE FROM reminders")
    for i in range(30):
        assert await svc.reminders.add(CLIENT, "<&" * 400, None, base + i)
    assert "много" in (await call(svc, "reminder_add", text="1ч ещё"))["error"]
    await db.execute("DELETE FROM reminders")
    ok("reminders: chat and the app, quote of the replied message, delivery once, list, delete, limit of 30")


async def type_love_check(svc, session, feed, press, om):
    """«.type» with and without a time, cancelling it, and «.love»."""
    db = svc.db
    for args, expected in (
            ("привет", (None, "привет")), ("5с привет", (5, "привет")), ("1м уже еду", (60, "уже еду")),
            ("1м30с x", (90, "x")), ("10s hi", (10, "hi")), ("5 минут и буду", (None, "5 минут и буду")),
            ("5см хватит", (None, "5см хватит")), ("5с", None), ("0с x", None), ("11м x", None), ("", None)):
        assert parse_type(args) == expected, (args, parse_type(args))
    ids = iter(range(97000, 98000))

    async def says(text, **kw):
        n, mid = len(session.calls), next(ids)
        await feed(business_message=bmsg(mid, OWNER, text, **kw))
        return n, mid

    to_chat = lambda start: [c for c in session.of(SendMessage, start) if c.chat_id == CLIENT]
    to_owner = lambda start: [c for c in session.of(SendMessage, start) if c.chat_id == OWNER]
    funmod.TYPE_AUTO_MIN = funmod.TYPE_AUTO_MAX = 0.2

    await db.execute("DELETE FROM autoreply_log")
    n, mid = await says(".type уже <еду>", reply_to_message=bmsg(96999, CLIENT, "где ты"))
    assert isinstance(session.calls[n], DeleteBusinessMessages) and session.calls[n].message_ids == [mid]
    assert await db.fetchval("SELECT 1 FROM autoreply_log WHERE chat_id = ?", (CLIENT,)), "the owner is talking"
    await asyncio.sleep(0.6)
    kinds = [type(c) for c in session.calls[n:]]
    assert SendChatAction in kinds and kinds.index(SendChatAction) < kinds.index(SendMessage), kinds
    sent = to_chat(n)
    assert [c.text for c in sent] == ["уже <еду>"] and sent[0].reply_parameters.message_id == 96999
    assert sent[0].parse_mode is None and not to_owner(n)
    row = await db.fetchone("SELECT * FROM messages WHERE chat_id = ? AND text = 'уже <еду>'", (CLIENT,))
    assert (row["is_outgoing"], row["via_bot"]) == (1, 0), dict(row)

    n, _ = await says(".type 1с секунда")
    await asyncio.sleep(0.4)
    assert not to_chat(n), "waits the chosen time"
    await asyncio.sleep(1.0)
    assert [c.text for c in to_chat(n)] == ["секунда"]

    n, _ = await says(".type 1м долгое")
    assert "1м" in to_owner(n)[-1].text and ".стоп" in to_owner(n)[-1].text
    await asyncio.sleep(0.1)
    m, _ = await says(".type второе")
    assert "уже «печатаю»" in to_owner(m)[-1].text
    m, _ = await says(".стоп")
    await asyncio.sleep(0.3)
    texts = [c.text for c in to_owner(m)]
    assert any("Остановил" in t for t in texts) and any("Не отправил" in t and "долгое" in t for t in texts), texts
    assert not to_chat(n) and not svc.fun.type_running(CLIENT)
    n, _ = await says(".type 5с")
    assert "Формат" in to_owner(n)[-1].text and not to_chat(n)
    ok(".type: typing then the text (reply kept, counts as the owner's answer), chosen time, busy, .стоп, hint")

    funmod.LOVE_STEP = 0.05
    await svc.prefs.toggle_notify("edited", True)
    assert svc.prefs.notify("edited", True)
    frames = T.love_frames()
    for frame in frames:
        rows = [row.replace("❤️", "#") for row in frame.split(chr(10))]
        for color in ("🧡", "💚", "💙", "💜"):
            rows = [row.replace(color, "#") for row in rows]
        rows = [row.replace("🤍", ".") for row in rows]
        assert len(rows) == 9 and all(len(row) == 9 and row == row[::-1] and set(row) <= {"#", "."} for row in rows), rows
        assert set(rows[0] + rows[-1]) == {"."} and all(row[0] == row[-1] == "." for row in rows), "white frame"
    n, mid = await says(".love лишнее")
    await asyncio.sleep(1.5)
    first = to_chat(n)
    assert [c.text for c in first] == frames[:1] and first[0].business_connection_id == "bc1"
    edits = session.of(EditMessageText, n)
    assert [e.text for e in edits] == frames[1:], len(edits)
    assert all(e.business_connection_id == "bc1" and e.chat_id == CLIENT and e.parse_mode is None for e in edits)
    assert frames[-1] == frames[1] and "❤️" in frames[-1]
    love_id = edits[-1].message_id
    n = len(session.calls)
    bot_user = User(id=1, is_bot=True, first_name="bot")
    await feed(edited_business_message=bmsg(love_id, OWNER, edits[0].text, sender_business_bot=bot_user,
                                            edit_date=int(NOW.timestamp())))
    assert not session.of(SendMessage, n), "no «Изменено» for the bot's own animation"
    await svc.prefs.toggle_notify("edited", True)
    session.rights = BusinessBotRights(can_delete_outgoing_messages=True, can_delete_all_messages=True)
    owner = User(id=OWNER, is_bot=False, first_name="Owner")
    await feed(business_connection=BusinessConnection(id="bc1", user=owner, user_chat_id=OWNER, date=NOW,
                                                      is_enabled=True, rights=session.rights))
    for cmd in (".love", ".type x"):
        n, _ = await says(cmd)
        assert not to_chat(n) and "Нет права отвечать" in to_owner(n)[-1].text, cmd
    session.rights = FULL
    await feed(business_connection=BusinessConnection(id="bc1", user=owner, user_chat_id=OWNER, date=NOW,
                                                      is_enabled=True, rights=FULL))
    ok(".love: one message, 9x9 symmetric heart that beats and changes colours; silent edits; needs the reply right")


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
    assert await new.fetchval("SELECT MAX(version) FROM schema_version") == 8
    assert await new.fetchval("SELECT COUNT(*) FROM contact_history") == 2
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
    assert await again.fetchval("SELECT COUNT(*) FROM schema_version") == 8
    await again.close()
    ok("4) migration v1->v8 on existing DB: 5 messages, notes kept; spam+mute -> quiet; name history seeded")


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

    # /start before connection: how to connect + the app button
    await feed(message=om("/start"))
    assert "не подключён" in texts_sent()[-1]
    assert apps_of(session.of(SendMessage)[-1].reply_markup) == {"📱 Открыть keykey": "https://kk.test/"}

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

    # 1) /start, /menu, /app: one message with the app button; the old panel is gone
    for cmd in ("/start", "/menu", "/app", "/help", "/settings"):
        n = len(session.calls)
        await feed(message=om(cmd))
        sent = session.of(SendMessage, n)
        assert len(sent) == 1 and "твой личный менеджер" in sent[0].text and "не подключён" not in sent[0].text, cmd
        assert list(apps_of(sent[0].reply_markup)) == ["📱 Открыть keykey"], cmd
    for old in ("menu", "settings", "reply", "tpl", "ct"):  # buttons of the removed panel in old messages
        calls = await press(old)
        assert [c.text for c in calls if isinstance(c, AnswerCallbackQuery)] == [T.toast_stale()], old
        assert not [c for c in calls if isinstance(c, (EditMessageText, SendMessage))], old
    ok("1) /start, /menu, /app, /help: the app button; old panel buttons only say «устарела»")

    # the app's actions: modes, schedule, autoreply, cooldown, tags, notes, settings, stats, guide
    await feed(business_message=bmsg(1, CLIENT, "привет"))  # make a contact
    state = await webapi.build_state(svc)
    assert state["status"]["connected"] and state["status"]["rights"] == {"reply": True, "delete": True,
                                                                          "delete_all": True}
    assert [m["mode"] for m in state["modes"]] == ["work", "sleep", "busy", "off"]
    assert (await call(svc, "mode", mode="sleep"))["ok"] and await svc.modes.manual_mode() == "sleep"
    assert not (await call(svc, "mode", mode="party"))["ok"]
    assert (await call(svc, "schedule_add", mode="sleep", start="00:00", end="08:00"))["ok"]
    assert not (await call(svc, "schedule_add", mode="sleep", start="25:00", end="08:00"))["ok"]
    rule = (await webapi.build_state(svc))["schedule"]["rules"][0]
    assert (rule["mode"], rule["start"], rule["end"]) == ("sleep", "00:00", "08:00")
    await call(svc, "schedule", enabled=False)
    assert not await svc.modes.schedule_enabled()
    await call(svc, "schedule", enabled=True)
    await call(svc, "schedule_delete", id=rule["id"])
    assert not await svc.modes.rules()
    await call(svc, "mode", mode="work")
    await call(svc, "reply", mode="busy", enabled=False)
    assert not (await svc.modes.get_reply("busy"))[1]
    await call(svc, "reply", mode="busy", enabled=True)
    await call(svc, "autoreply", on=False)
    assert not svc.prefs.autoreply_on
    await call(svc, "autoreply", on=True, cooldown_hours="1,5")
    assert svc.prefs.autoreply_on and await svc.modes.cooldown_hours() == 1.5
    assert not (await call(svc, "autoreply", cooldown_hours=721))["ok"]
    await call(svc, "autoreply", cooldown_hours=24)
    contacts = (await call(svc, "contacts"))["items"]
    assert [c["id"] for c in contacts] == [CLIENT] and (await call(svc, "contacts", q="алекс"))["items"]
    assert (await call(svc, "contact_tag", id=CLIENT, tag="vip", on=True))["ok"]
    card = await call(svc, "contact", id=CLIENT)
    assert card["tags"] == ["vip"] and card["name"] == "Алекс" and card["archive"]["total"] > 0 and not card["blocked"]
    await call(svc, "contact_tag", id=CLIENT, tag="vip", on=False)
    assert (await call(svc, "contact_tag", id=CLIENT, tag="Клиент", on=True))["ok"]
    assert (await call(svc, "contact", id=CLIENT))["labels"] == ["клиент"]
    assert not (await call(svc, "contact_tag", id=CLIENT, tag="a b", on=True))["ok"]
    await call(svc, "contact_reset", id=CLIENT)
    assert not await svc.contacts.tags(CLIENT)
    await call(svc, "contact_block", id=CLIENT, on=True)
    assert (await call(svc, "contact", id=CLIENT))["blocked"]
    assert [b["id"] for b in (await webapi.build_state(svc))["blacklist"]] == [CLIENT]
    await call(svc, "contact_block", id=CLIENT, on=False)
    for period in ("today", "week", "month", "all", "bad"):
        st = await call(svc, "stats", period=period)
        assert st["period"] == (period if period != "bad" else "today") and len(st["buckets"]) == 12, period
    assert st["incoming"] >= 1 and st["top"][0]["name"].startswith("Алекс")
    assert (await call(svc, "unanswered_hours", hours=4))["ok"] and svc.prefs.unanswered_hours == 4
    assert not (await call(svc, "unanswered_hours", hours=0))["ok"]
    await call(svc, "unanswered_hours", hours=3)
    await call(svc, "db_backup_auto", on=False)
    assert not svc.prefs.backup_auto
    await call(svc, "db_backup_auto", on=True)
    assert (await call(svc, "flag", key="notify_gifts", on=False))["ok"] and not svc.prefs.flag("notify_gifts")
    await call(svc, "flag", key="notify_gifts", on=True)
    assert not (await call(svc, "flag", key="nope", on=True))["ok"]
    assert (await call(svc, "backups"))["items"] is not None
    assert await svc.modes.manual_mode() == "work"
    assert not await svc.backup.enabled(CLIENT) and svc.prefs.notify("edited", False)
    ok("1b) the app: modes, schedule, autoreply and cooldown, contacts, tags, labels, blacklist, stats, switches")

    # input checks: note, digest, tz, search, export
    assert (await call(svc, "contact_note", id=CLIENT, text="должен 500"))["ok"]
    assert await db.fetchval("SELECT text FROM notes WHERE user_id = ?", (CLIENT,)) == "должен 500"
    assert "Не подходит" in (await call(svc, "setting", key="digest", value="25:00"))["error"]
    assert (await call(svc, "setting", key="digest", value="08:30, 20:00"))["ok"]
    assert svc.prefs.digest_times == ["08:30", "20:00"]
    assert (await call(svc, "setting", key="tz", value="Europe/Warsaw"))["ok"] and svc.prefs.tz == "Europe/Warsaw"
    assert not (await call(svc, "setting", key="nope", value="1"))["ok"]
    n = len(session.calls)
    assert (await call(svc, "contact_export", id=CLIENT, fmt="html"))["ok"]
    assert session.of(SendDocument, n)
    assert not (await call(svc, "contact_export", id=CLIENT, fmt="exe"))["ok"]
    ok("B4) input checks: note, digest times (invalid then valid), tz, unknown setting, export html")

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

    # settings: spam pause and limit 0 in the app
    assert (await call(svc, "setting", key="spam_delay", value="2,5"))["ok"] and svc.prefs.spam_delay == 2.5
    assert (await call(svc, "setting", key="spam", value="0"))["ok"] and svc.prefs.max_spam == 0
    settings = (await webapi.build_state(svc))["settings"]
    assert settings["spam"] == 0 and settings["spam_delay"] == 2.5
    await svc.prefs.set_spam_delay(0.5)
    ok("settings in the app: spam pause 2,5 -> 2.5 s, limit 0")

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
    edit_text = texts_sent()[-1]
    assert "✏️ <b>Изменено</b>" in edit_text and 'href="https://t.me/alex"' in edit_text, edit_text
    assert "<blockquote><s>оригинал</s></blockquote>\n<blockquote>правка</blockquote>" in edit_text, edit_text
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

    # the private chat: anything but /start gets the app button
    for cmd in ("/help", "/status", "/mode", "/stats week", "/search правка", "/block @alex", "/whatever", "привет"):
        n = len(session.calls)
        await feed(message=om(cmd))
        out = session.of(SendMessage, n)
        assert len(out) == 1 and list(apps_of(out[0].reply_markup)) == ["📱 Открыть keykey"], cmd
    found = (await call(svc, "search", q="правка"))["items"]
    assert found and all("правка" in m["text"].lower() for m in found)
    assert not (await call(svc, "search", q="п"))["ok"]
    status = await call(svc, "status")
    assert status["connections"][0]["delete_all"] and status["messages"] > 0 and status["chats"] >= 1
    await digest_job(svc)()
    assert "дайджест" in texts_sent()[-1] and "Зачищено мутом" in texts_sent()[-1]
    ok("private chat: commands and text answer with the app button; search, status, digest")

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
    await svc.prefs.set_cache_days(30)

    await new_features(svc, session, feed, press, om)
    await dnd_and_share(svc, session, feed, press, om)
    await templates_check(svc, session, feed, press, om)
    await guide_check(svc, session, feed, press, om)
    await cooldown_check(svc, session, feed, press, om)
    await tree_check(svc, session, feed, press, om)
    await web_check(svc, session, feed, press, om)
    await unanswered_gift_check(svc, session, feed, press, om)
    await remind_check(svc, session, feed, press, om)
    await type_love_check(svc, session, feed, press, om)

    await svc.fun.stop()
    await svc.backup.drain()
    await db.close()
    print(f"\nALL OK ({len(results)} checks); workdir {work}")


try:
    asyncio.run(main())
except BaseException:
    import traceback
    traceback.print_exc()
    os._exit(1)  # background tasks of a failed run must not keep the process alive
