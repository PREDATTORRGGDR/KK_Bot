"""Owner preferences editable from the menu. Stored in `settings`, defaults come from .env."""
from __future__ import annotations

import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from keykey.config import Config
from keykey.db import Database

_HM_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
_KEY = "pref."
# On/off preferences the app switches directly: key -> default.
FLAGS = {
    "autoreply_answers": True,   # an autoreply to the person's last message takes the chat off «ждут ответа»
    "light_no_reply": True,      # stickers, GIFs, gifts and emoji-only messages wait for nothing
    "notify_gifts": True,        # «🎁 X дарит тебе …»
    "notify_mode_switch": False,  # «режим сменился» by the schedule
    "notify_started": False,     # «keykey запущен» after every restart
    "digest_on": True,           # morning / evening digest
}
DND_TEXT = "Я сейчас занят, не беспокой меня. Следующие сообщения будут удаляться."
# Autoreply menu: texts the owner can change in the Mini App. {n} = how many options there are.
AR_TEXTS = {
    "ar_prompt": "Напиши цифру нужного варианта.",
    "ar_invalid": "Нет такого варианта. Напиши цифру от 1 до {n} (0 - назад).",
    "ar_nondigit": "Чтобы получить ответ сразу, напиши цифру из меню. Или просто напиши, я отвечу, когда освобожусь.",
    "ar_leaf_hint": "Другая цифра - другой вариант, 0 - назад.",
}


def parse_hm(value: str) -> str | None:
    """'9:00' -> '09:00'; None if invalid."""
    m = _HM_RE.match(value.strip())
    return f"{int(m.group(1)):02d}:{m.group(2)}" if m else None


def parse_times(value: str) -> list[str] | None:
    """'09:00, 21:00' -> ['09:00', '21:00']; None if any item is invalid."""
    items = [x for x in re.split(r"[,\s;]+", value.strip()) if x]
    parsed = [parse_hm(x) for x in items]
    if not parsed or any(p is None for p in parsed) or len(parsed) > 6:
        return None
    return sorted(set(p for p in parsed if p))


def valid_tz(value: str) -> bool:
    try:
        ZoneInfo(value.strip())
        return True
    except (ZoneInfoNotFoundError, ValueError):
        return False


class Prefs:
    """In-memory cache of preferences; setters persist to DB immediately."""

    def __init__(self, db: Database, config: Config) -> None:
        self.db = db
        self.config = config
        self._v: dict[str, str] = {}

    async def load(self) -> None:
        rows = await self.db.fetchall("SELECT key, value FROM settings WHERE key LIKE 'pref.%'")
        self._v = {r["key"][len(_KEY):]: r["value"] for r in rows}

    async def _set(self, key: str, value: str) -> None:
        await self.db.set_setting(_KEY + key, value)
        self._v[key] = value

    # ---------- values ----------

    @property
    def tz(self) -> str:
        value = self._v.get("tz", self.config.tz)
        return value if valid_tz(value) else self.config.tz

    @property
    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.tz)

    @property
    def cache_days(self) -> int:
        return int(self._v.get("cache_days", self.config.cache_days))

    @property
    def max_spam(self) -> int:
        return int(self._v.get("max_spam", self.config.max_spam))

    @property
    def spam_delay(self) -> float:
        """Pause between .спам copies, seconds."""
        return float(self._v.get("spam_delay", "0.5"))

    @property
    def unanswered_hours(self) -> float:
        return float(self._v.get("unanswered_hours", "3"))

    @property
    def digest_times(self) -> list[str]:
        raw = self._v.get("digest_times", "09:00,21:00")
        return [t for t in raw.split(",") if t]

    @property
    def backup_auto(self) -> bool:
        """Send the database copy every day."""
        return self._v.get("backup_auto", "1") == "1"

    @property
    def backup_time(self) -> str:
        return self._v.get("backup_time", "04:00")

    def notify(self, event: str, own: bool) -> bool:
        """Should the owner hear about 'deleted' / 'edited' messages (the other side's or their own)?"""
        default = self.config.notify_own if own else True
        return self._v.get(self.notify_key(event, own), "1" if default else "0") == "1"

    @staticmethod
    def notify_key(event: str, own: bool) -> str:
        if own:
            return f"notify_own_{event}"
        return "notify_edits" if event == "edited" else "notify_deleted"

    @property
    def autoreply_on(self) -> bool:
        return self._v.get("autoreply_on", "1") == "1"

    @property
    def dnd_on(self) -> bool:
        return self._v.get("dnd_on", "0") == "1"

    @property
    def dnd_text(self) -> str:
        return self._v.get("dnd_text", DND_TEXT)

    def flag(self, key: str) -> bool:
        return self._v.get(key, "1" if FLAGS[key] else "0") == "1"

    @property
    def autoreply_answers(self) -> bool:
        return self.flag("autoreply_answers")

    @property
    def light_no_reply(self) -> bool:
        return self.flag("light_no_reply")

    async def set_flag(self, key: str, on: bool) -> None:
        """Simple on/off preferences listed in FLAGS."""
        if key not in FLAGS:
            raise KeyError(key)
        await self._set(key, "1" if on else "0")

    @property
    def ar_menu_modes(self) -> list[str]:
        """Modes in which the autoreply comes with the numbered menu."""
        return [m for m in self._v.get("ar_menu_modes", "work,sleep,busy").split(",") if m]

    @property
    def ar_timeout_min(self) -> int:
        """How long a chat stays in the menu after its last choice."""
        return int(self._v.get("ar_timeout_min", "120"))

    def ar_text(self, key: str) -> str:
        return self._v.get(key, AR_TEXTS[key])

    # ---------- setters ----------

    async def set_ar_menu_modes(self, modes: list[str]) -> None:
        await self._set("ar_menu_modes", ",".join(modes))

    async def set_ar_timeout_min(self, minutes: int) -> None:
        await self._set("ar_timeout_min", str(minutes))

    async def set_ar_text(self, key: str, value: str) -> None:
        if key not in AR_TEXTS:
            raise KeyError(key)
        await self._set(key, value)

    async def set_dnd_on(self, on: bool) -> None:
        """Use DndService.set_on: switching the mode also resets who was told."""
        await self._set("dnd_on", "1" if on else "0")

    async def set_dnd_text(self, text: str) -> None:
        await self._set("dnd_text", text)

    async def set_tz(self, value: str) -> None:
        await self._set("tz", value.strip())

    async def set_cache_days(self, days: int) -> None:
        await self._set("cache_days", str(days))

    async def set_max_spam(self, value: int) -> None:
        await self._set("max_spam", str(value))

    async def set_spam_delay(self, seconds: float) -> None:
        await self._set("spam_delay", f"{seconds:g}")

    async def set_unanswered_hours(self, hours: float) -> None:
        await self._set("unanswered_hours", f"{hours:g}")

    async def set_digest_times(self, times: list[str]) -> None:
        await self._set("digest_times", ",".join(times))

    async def toggle_notify(self, event: str, own: bool) -> None:
        await self._set(self.notify_key(event, own), "0" if self.notify(event, own) else "1")

    async def set_backup_auto(self, on: bool) -> None:
        await self._set("backup_auto", "1" if on else "0")

    async def set_autoreply_on(self, on: bool) -> None:
        await self._set("autoreply_on", "1" if on else "0")


# On/off preferences the app switches directly: key -> default.


SETTING_KEYS = ("digest", "cache", "spam", "spam_delay", "tz")


def validate_setting(key: str, raw: str) -> str | None:
    """Normalized value of a typed setting or None if invalid."""
    raw = str(raw).strip()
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


async def apply_setting(prefs: Prefs, key: str, value: str) -> None:
    """Store a value that passed validate_setting."""
    if key == "digest":
        await prefs.set_digest_times(parse_times(value) or [])
    elif key == "cache":
        await prefs.set_cache_days(int(value))
    elif key == "spam":
        await prefs.set_max_spam(int(value))
    elif key == "spam_delay":
        await prefs.set_spam_delay(float(value))
    elif key == "tz":
        await prefs.set_tz(value)
