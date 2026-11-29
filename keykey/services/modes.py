"""Module 3: autoreply modes (work/sleep/busy/off) and optional time-of-day schedule."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from keykey.config import Config
from keykey.db import Database
from keykey.prefs import Prefs
from keykey.utils import now_ts

MODES: tuple[str, ...] = ("work", "sleep", "busy", "off")
_RANGE_RE = re.compile(r"^(\d{1,2}):(\d{2})\s*[-–—]\s*(\d{1,2}):(\d{2})$")


@dataclass(slots=True)
class ScheduleRule:
    id: int
    mode: str
    start: str  # "HH:MM"
    end: str    # "HH:MM"


def parse_range(text: str) -> tuple[str, str] | None:
    """'00:00-08:00' -> ('00:00', '08:00'); None if invalid."""
    m = _RANGE_RE.match(text.strip())
    if not m:
        return None
    h1, m1, h2, m2 = (int(x) for x in m.groups())
    if not (0 <= h1 <= 23 and 0 <= h2 <= 23 and 0 <= m1 <= 59 and 0 <= m2 <= 59):
        return None
    start, end = f"{h1:02d}:{m1:02d}", f"{h2:02d}:{m2:02d}"
    return (start, end) if start != end else None


def window_start(rule: ScheduleRule, now: datetime) -> datetime | None:
    """Start of the rule's window containing `now`, or None. Windows may cross midnight."""
    sh, sm = map(int, rule.start.split(":"))
    eh, em = map(int, rule.end.split(":"))
    start = now.replace(hour=sh, minute=sm, second=0, microsecond=0)
    end = now.replace(hour=eh, minute=em, second=0, microsecond=0)
    if start < end:
        return start if start <= now < end else None
    if now >= start:          # e.g. 23:00-07:00 and now is 23:30
        return start
    if now < end:             # e.g. 23:00-07:00 and now is 05:00
        return start - timedelta(days=1)
    return None


class ModesService:
    """Current mode, reply texts and schedule. The latest change wins:
    /mode overrides an active window until the next window starts."""

    def __init__(self, db: Database, config: Config, prefs: Prefs) -> None:
        self.db = db
        self.config = config
        self.prefs = prefs

    async def manual_mode(self) -> str:
        return await self.db.get_setting("mode", "off") or "off"

    async def set_mode(self, mode: str) -> None:
        await self.db.set_setting("mode", mode)
        await self.db.set_setting("mode_set_at", str(now_ts()))

    async def get_reply(self, mode: str) -> tuple[str, bool]:
        row = await self.db.fetchone("SELECT text, enabled FROM autoreply_modes WHERE mode = ?", (mode,))
        return (row["text"], bool(row["enabled"])) if row else ("", False)

    async def all_replies(self) -> list[tuple[str, str, bool]]:
        rows = await self.db.fetchall("SELECT mode, text, enabled FROM autoreply_modes")
        order = {m: i for i, m in enumerate(MODES)}
        return sorted(((r["mode"], r["text"], bool(r["enabled"])) for r in rows), key=lambda x: order.get(x[0], 99))

    async def set_reply_text(self, mode: str, text: str) -> None:
        await self.db.execute(
            "INSERT INTO autoreply_modes (mode, text, enabled) VALUES (?, ?, 1) "
            "ON CONFLICT(mode) DO UPDATE SET text = excluded.text",
            (mode, text),
        )

    async def set_reply_enabled(self, mode: str, enabled: bool) -> None:
        await self.db.execute("UPDATE autoreply_modes SET enabled = ? WHERE mode = ?", (int(enabled), mode))

    async def cooldown_hours(self) -> float:
        return float(await self.db.get_setting("cooldown_hours", "24") or 24)

    async def set_cooldown_hours(self, hours: float) -> None:
        await self.db.set_setting("cooldown_hours", str(hours))

    # ---------- schedule ----------

    async def schedule_enabled(self) -> bool:
        return (await self.db.get_setting("schedule_enabled", "1")) == "1"

    async def set_schedule_enabled(self, enabled: bool) -> None:
        await self.db.set_setting("schedule_enabled", "1" if enabled else "0")

    async def rules(self) -> list[ScheduleRule]:
        rows = await self.db.fetchall("SELECT * FROM mode_schedule ORDER BY start_hm")
        return [ScheduleRule(r["id"], r["mode"], r["start_hm"], r["end_hm"]) for r in rows]

    async def add_rule(self, mode: str, start: str, end: str) -> int:
        return await self.db.execute(
            "INSERT INTO mode_schedule (mode, start_hm, end_hm) VALUES (?, ?, ?)", (mode, start, end)
        )

    async def delete_rule(self, rule_id: int) -> bool:
        return await self.db.execute("DELETE FROM mode_schedule WHERE id = ?", (rule_id,)) > 0

    async def clear_rules(self) -> None:
        await self.db.execute("DELETE FROM mode_schedule")

    async def effective_mode(self, now: datetime | None = None) -> tuple[str, str]:
        """(mode, source) where source is 'manual' or 'schedule'."""
        manual = await self.manual_mode()
        if not await self.schedule_enabled():
            return manual, "manual"
        now = now or datetime.now(self.prefs.zone)
        set_at = int(await self.db.get_setting("mode_set_at", "0") or 0)
        best: tuple[datetime, ScheduleRule] | None = None
        for rule in await self.rules():
            start = window_start(rule, now)
            if start is not None and (best is None or start > best[0]):
                best = (start, rule)
        if best and best[0].timestamp() > set_at:
            return best[1].mode, "schedule"
        return manual, "manual"
