"""«.напомни»: reminders the bot sends to the owner, optionally about a chat."""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from aiogram import Bot

from keykey import texts as T
from keykey.config import Config
from keykey.db import Database
from keykey.services.archive import ArchiveService
from keykey.utils import notify_owner, now_ts

logger = logging.getLogger("keykey.reminders")

MAX_REMINDERS = 30  # the list screen and its buttons stay within Telegram limits
MIN_AHEAD, MAX_AHEAD = 60, 366 * 86400
TEXT_MAX = 500
CHECK_EVERY = 15  # seconds between delivery checks

# «30м», «2ч», «1д», also glued: «1ч30м»
_PART_RE = re.compile(
    r"(\d{1,4})\s*(?:(?P<d>дней|дня|день|дн|д|days?|d)|(?P<h>часов|часа|час|ч|hours?|h)"
    r"|(?P<m>минуты|минуту|минут|мин|м|minutes?|min|m))(?![^\W\d_])\.?\s*", re.I)
# «18:00», «завтра 10:00», «25.12 в 10:00»
_CLOCK_RE = re.compile(
    r"(?:(?P<word>сегодня|завтра|послезавтра|today|tomorrow)\s+"
    r"|(?P<day>\d{1,2})\.(?P<month>\d{1,2})(?:\.(?P<year>\d{4}))?\s+)?"
    r"(?:(?:в|at)\s+)?(?P<hour>\d{1,2}):(?P<minute>\d{2})(?!\d)\s*", re.I)
_DAY_WORDS = {"сегодня": 0, "today": 0, "завтра": 1, "tomorrow": 1, "послезавтра": 2}


def parse_when(args: str, now: datetime) -> tuple[int, str] | None:
    """'2ч перезвонить' | 'завтра 10:00 счёт' -> (unix time, text). `now` is in the owner's zone."""
    rest = re.sub(r"^(?:через|in)\s+", "", args.strip(), flags=re.I)
    seconds, pos = 0, 0
    while m := _PART_RE.match(rest, pos):
        seconds += int(m.group(1)) * (86400 if m.group("d") else 3600 if m.group("h") else 60)
        pos = m.end()
    if pos:
        if not MIN_AHEAD <= seconds <= MAX_AHEAD:
            return None
        return int(now.timestamp()) + seconds, rest[pos:].strip()

    m = _CLOCK_RE.match(rest)
    if m is None:
        return None
    word = (m.group("word") or "").lower()
    try:
        day = now.date()
        if m.group("day"):
            day = date(int(m.group("year") or now.year), int(m.group("month")), int(m.group("day")))
        elif word:
            day += timedelta(days=_DAY_WORDS[word])
        due = datetime(day.year, day.month, day.day, int(m.group("hour")), int(m.group("minute")), tzinfo=now.tzinfo)
        if due <= now:
            if m.group("day") and not m.group("year"):
                due = due.replace(year=due.year + 1)
            elif not m.group("day") and not word:
                due += timedelta(days=1)  # «18:00» already passed: tomorrow
    except ValueError:  # 31.02, 25:00
        return None
    if not 0 < (due - now).total_seconds() <= MAX_AHEAD:
        return None
    return int(due.timestamp()), rest[m.end():].strip()


@dataclass(slots=True)
class Reminder:
    id: int
    chat_id: int | None  # the person it is about
    text: str
    quote: str | None  # the message the command replied to
    due_at: int


class RemindersService:
    def __init__(self, db: Database, bot: Bot, config: Config, archive: ArchiveService) -> None:
        self.db = db
        self.bot = bot
        self.config = config
        self.archive = archive

    async def all(self) -> list[Reminder]:
        rows = await self.db.fetchall("SELECT id, chat_id, text, quote, due_at FROM reminders ORDER BY due_at, id")
        return [Reminder(r["id"], r["chat_id"], r["text"], r["quote"], r["due_at"]) for r in rows]

    async def add(self, chat_id: int | None, text: str, quote: str | None, due_at: int) -> bool:
        """False = too many are waiting already."""
        if int(await self.db.fetchval("SELECT COUNT(*) FROM reminders", default=0)) >= MAX_REMINDERS:
            return False
        await self.db.execute(
            "INSERT INTO reminders (chat_id, text, quote, due_at, created_at) VALUES (?, ?, ?, ?, ?)",
            (chat_id, text[:TEXT_MAX], quote[:TEXT_MAX] if quote else None, due_at, now_ts()))
        return True

    async def delete(self, reminder_id: int) -> bool:
        return await self.db.execute("DELETE FROM reminders WHERE id = ?", (reminder_id,)) > 0

    async def deliver_due(self) -> None:
        """Send everything that is due; an undelivered one stays and is retried on the next check."""
        for r in [r for r in await self.all() if r.due_at <= now_ts()]:
            who = await self.archive.contact_link(r.chat_id) if r.chat_id else ""
            if await notify_owner(self.bot, self.config, T.reminder(who, r.text, r.quote)) is not None:
                await self.delete(r.id)
