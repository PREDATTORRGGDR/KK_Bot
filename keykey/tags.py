"""Tag registry: the behaviour of every special tag lives here.

A new tag = one new line in TAG_REGISTRY (chat commands .<set> / .<unset> are generated from it,
DM commands /<tag> <user> too). Tags not in the registry are plain labels (.тег / .снять).
Confirmation texts for tags live in texts.TAG_TEXTS (optional; a generic text is used otherwise).
"""
from __future__ import annotations

from dataclasses import dataclass

from keykey.db import Database


@dataclass(frozen=True, slots=True)
class TagBehavior:
    """Flags a tag switches on for a contact + its chat commands."""

    icon: str
    set_cmds: tuple[str, ...] = ()
    unset_cmds: tuple[str, ...] = ()
    no_autoreply: bool = False     # never send autoreplies
    silent: bool = False           # no pushes to the owner (archive still works)
    vip_push: bool = False         # push to owner on every incoming message
    hide_unanswered: bool = False  # excluded from /unanswered and the digest
    keep_cache: bool = False       # cache/media cleanup skips this chat
    purge: bool = False            # delete every new incoming message right after archiving
    needs_delete_all: bool = False  # requires the "delete any messages" right
    dnd_pass: bool = False         # «не беспокоить» does not apply


TAG_REGISTRY: dict[str, TagBehavior] = {
    "quiet":  TagBehavior("🤫", ("тихо", "quiet"), ("громко", "loud"),
                          no_autoreply=True, silent=True, hide_unanswered=True),
    "mute":   TagBehavior("🔇", ("мут", "mute"), ("размут", "unmute"),
                          no_autoreply=True, silent=True, hide_unanswered=True, purge=True, needs_delete_all=True),
    "vip":    TagBehavior("⭐", ("вип", "vip"), ("невип", "unvip"), vip_push=True, keep_cache=True, dnd_pass=True),
    "pass":   TagBehavior("🔓", ("пропускать", "pass"), ("непропускать", "unpass"), dnd_pass=True),
    "ignore": TagBehavior("🚫", ("игнор", "ignore"), ("неигнор", "unignore"), no_autoreply=True),
    "keep":   TagBehavior("📌", keep_cache=True),
}


def has_flag(tags: set[str], flag: str) -> bool:
    """True if any of the contact's tags enables `flag`."""
    return any(getattr(TAG_REGISTRY.get(tag), flag, False) for tag in tags)


def tags_with(flag: str) -> list[str]:
    return [name for name, b in TAG_REGISTRY.items() if getattr(b, flag)]


def tag_icon(tag: str) -> str:
    b = TAG_REGISTRY.get(tag)
    return b.icon if b else "#"


async def get_contact_tags(db: Database, user_id: int) -> set[str]:
    rows = await db.fetchall(
        "SELECT t.name FROM contact_tags ct JOIN tags t ON t.id = ct.tag_id WHERE ct.user_id = ?",
        (user_id,),
    )
    return {row["name"] for row in rows}
