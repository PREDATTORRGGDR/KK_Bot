"""Module 5: statistics for today / week / month / all."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from keykey.db import Database
from keykey.prefs import Prefs
from keykey.services.unanswered import UnansweredService
from keykey.utils import full_name, now_ts

PERIODS = ("today", "week", "month", "all")


@dataclass(slots=True)
class Stats:
    period: str
    incoming: int = 0
    outgoing: int = 0
    top: list[tuple[str, int]] = field(default_factory=list)
    buckets: list[int] = field(default_factory=lambda: [0] * 12)  # 2-hour buckets
    deleted: int = 0
    edited: int = 0
    autoreplies: int = 0
    purged: int = 0
    unanswered_now: int = 0


class StatsService:
    def __init__(self, db: Database, prefs: Prefs, unanswered: UnansweredService) -> None:
        self.db = db
        self.prefs = prefs
        self.unanswered = unanswered

    def since(self, period: str) -> int:
        now = now_ts()
        if period == "today":
            local = datetime.now(self.prefs.zone).replace(hour=0, minute=0, second=0, microsecond=0)
            return int(local.timestamp())
        if period == "week":
            return now - 7 * 86400
        if period == "month":
            return now - 30 * 86400
        return 0

    async def collect(self, period: str) -> Stats:
        since = self.since(period)
        s = Stats(period)
        row = await self.db.fetchone(
            "SELECT SUM(is_outgoing = 0) AS inc, SUM(is_outgoing = 1 AND via_bot = 0) AS out "
            "FROM messages WHERE date >= ?", (since,))
        s.incoming, s.outgoing = int(row["inc"] or 0), int(row["out"] or 0)
        top = await self.db.fetchall(
            "SELECT m.chat_id, COUNT(*) AS n, c.first_name, c.last_name, c.username FROM messages m "
            "LEFT JOIN contacts c ON c.user_id = m.chat_id WHERE m.date >= ? AND m.via_bot = 0 "
            "GROUP BY m.chat_id ORDER BY n DESC LIMIT 5", (since,))
        s.top = [(full_name(r["first_name"], r["last_name"]) + (f" @{r['username']}" if r["username"] else ""), r["n"])
                 for r in top]
        tz = self.prefs.zone
        async with self.db.conn.execute("SELECT date FROM messages WHERE date >= ? AND via_bot = 0", (since,)) as cur:
            async for (ts,) in cur:
                s.buckets[datetime.fromtimestamp(ts, tz).hour // 2] += 1
        events = {r["kind"]: r["n"] for r in await self.db.fetchall(
            "SELECT kind, COUNT(*) AS n FROM events WHERE created_at >= ? GROUP BY kind", (since,))}
        s.deleted = int(events.get("deleted", 0))
        s.edited = int(events.get("edited", 0))
        s.autoreplies = int(events.get("autoreply", 0))
        s.purged = int(await self.db.fetchval(
            "SELECT COUNT(*) FROM bot_deleted WHERE reason = 'mute' AND created_at >= ?", (since,), 0))
        s.unanswered_now = await self.unanswered.count()
        return s
