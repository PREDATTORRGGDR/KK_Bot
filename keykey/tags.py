"""Tag registry: the behaviour of every special tag lives here.

A new tag = one new line in TAG_REGISTRY. Tags not in the registry are plain labels.
"""
from __future__ import annotations

from dataclasses import dataclass

from keykey.db import Database


@dataclass(frozen=True, slots=True)
class TagBehavior:
    """Flags a tag switches on for a contact."""

    description: str
    no_autoreply: bool = False     # never send autoreplies
    silent: bool = False           # no pushes to the owner (archive still works)
    vip_push: bool = False         # push to owner on every incoming message
    hide_unanswered: bool = False  # excluded from /unanswered
    hide_digest: bool = False      # excluded from the unanswered digest
    keep_cache: bool = False       # cache/media cleanup skips this chat


TAG_REGISTRY: dict[str, TagBehavior] = {
    "spam":   TagBehavior("спам: без автоответа и уведомлений, архив тихо",
                          no_autoreply=True, silent=True, hide_unanswered=True, hide_digest=True),
    "mute":   TagBehavior("без пушей; виден в дайджесте и статистике", silent=True, hide_unanswered=True),
    "vip":    TagBehavior("мгновенный пуш на каждое сообщение", vip_push=True, keep_cache=True),
    "ignore": TagBehavior("без автоответа, уведомления работают", no_autoreply=True),
    "keep":   TagBehavior("не удалять кэш и медиа при автоочистке", keep_cache=True),
}


def has_flag(tags: set[str], flag: str) -> bool:
    """True if any of the contact's tags enables `flag`."""
    return any(getattr(TAG_REGISTRY.get(tag), flag, False) for tag in tags)


async def get_contact_tags(db: Database, user_id: int) -> set[str]:
    rows = await db.fetchall(
        "SELECT t.name FROM contact_tags ct JOIN tags t ON t.id = ct.tag_id WHERE ct.user_id = ?",
        (user_id,),
    )
    return {row["name"] for row in rows}
