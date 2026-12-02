"""Autoreply menu tree: numbered options of any depth, edited by the owner in the Mini App.

A node with children is a submenu, a node without children is an answer (text and/or media).
The root menu has no node of its own: its header is the current mode's autoreply text.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from keykey.db import Database
from keykey.utils import now_ts

MAX_NODES = 300
MAX_CHILDREN = 20
MAX_DEPTH = 10
TITLE_MAX = 100
TEXT_MAX = 4000
MEDIA_KINDS = ("photo", "video", "animation", "document", "audio", "voice", "video_note", "sticker")

_DIGITS_RE = re.compile(r"^\s*(\d{1,3})\s*[.)]?\s*$")


@dataclass(slots=True)
class Node:
    id: int
    parent_id: int | None
    position: int
    title: str
    text: str
    media_kind: str | None = None
    media_file_id: str | None = None
    children: list["Node"] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"id": self.id, "parent_id": self.parent_id, "title": self.title, "text": self.text,
                "media": self.media_kind, "children": [c.as_dict() for c in self.children]}


def parse_choice(text: str | None) -> int | None:
    """'2', ' 2. ', '2)', '2️⃣' -> 2; anything else -> None."""
    if not text:
        return None
    m = _DIGITS_RE.match(text.replace("️", "").replace("⃣", ""))
    return int(m.group(1)) if m else None


def render_menu(header: str, options: list[str], *, can_go_back: bool, prompt: str) -> str:
    """Header, numbered options, «0 - назад» below a submenu, then the prompt."""
    lines = [f"{i} - {title}" for i, title in enumerate(options, start=1)]
    if can_go_back:
        lines.append("0 - назад")
    parts = [header.strip(), "\n".join(lines), prompt.strip()]
    return "\n\n".join(p for p in parts if p)


class TreeService:
    """CRUD of ar_nodes. Small table: the whole tree is read at once."""

    def __init__(self, db: Database) -> None:
        self.db = db
        # (node id, monotonic deadline): the owner's next photo / video / file in the bot chat goes to that option
        self.waiting: tuple[int, float] | None = None

    @staticmethod
    def _node(row) -> Node:
        return Node(row["id"], row["parent_id"], row["position"], row["title"], row["text"],
                    row["media_kind"], row["media_file_id"])

    async def get(self, node_id: int) -> Node | None:
        row = await self.db.fetchone("SELECT * FROM ar_nodes WHERE id = ?", (node_id,))
        return self._node(row) if row else None

    async def children(self, parent_id: int | None) -> list[Node]:
        if parent_id is None:
            rows = await self.db.fetchall("SELECT * FROM ar_nodes WHERE parent_id IS NULL ORDER BY position, id")
        else:
            rows = await self.db.fetchall("SELECT * FROM ar_nodes WHERE parent_id = ? ORDER BY position, id",
                                          (parent_id,))
        return [self._node(r) for r in rows]

    async def tree(self) -> list[Node]:
        """Root options with their children filled in, recursively."""
        rows = await self.db.fetchall("SELECT * FROM ar_nodes ORDER BY position, id")
        nodes = {r["id"]: self._node(r) for r in rows}
        roots: list[Node] = []
        for node in nodes.values():
            parent = nodes.get(node.parent_id) if node.parent_id is not None else None
            (parent.children if parent else roots).append(node)
        return roots

    async def count(self) -> int:
        return int(await self.db.fetchval("SELECT COUNT(*) FROM ar_nodes", default=0))

    async def depth(self, node_id: int | None) -> int:
        """1 for a root option, 0 for the root itself."""
        depth = 0
        while node_id is not None:
            depth += 1
            node_id = await self.db.fetchval("SELECT parent_id FROM ar_nodes WHERE id = ?", (node_id,))
            if depth > MAX_DEPTH + 1:
                break
        return depth

    async def add(self, parent_id: int | None, title: str, text: str = "") -> Node | str:
        """New option at the end of the parent's list, or an error code."""
        if parent_id is not None and await self.get(parent_id) is None:
            return "not_found"
        if await self.count() >= MAX_NODES:
            return "too_many"
        if len(await self.children(parent_id)) >= MAX_CHILDREN:
            return "too_many_children"
        if await self.depth(parent_id) >= MAX_DEPTH:
            return "too_deep"
        position = len(await self.children(parent_id))
        node_id = await self.db.execute(
            "INSERT INTO ar_nodes (parent_id, position, title, text, created_at) VALUES (?, ?, ?, ?, ?)",
            (parent_id, position, title[:TITLE_MAX], text[:TEXT_MAX], now_ts()))
        return await self.get(node_id)  # type: ignore[return-value]

    async def update(self, node_id: int, title: str, text: str) -> bool:
        return await self.db.execute("UPDATE ar_nodes SET title = ?, text = ? WHERE id = ?",
                                     (title[:TITLE_MAX], text[:TEXT_MAX], node_id)) > 0

    async def set_media(self, node_id: int, kind: str | None, file_id: str | None) -> bool:
        return await self.db.execute("UPDATE ar_nodes SET media_kind = ?, media_file_id = ? WHERE id = ?",
                                     (kind, file_id, node_id)) > 0

    async def delete(self, node_id: int) -> bool:
        """The whole branch goes (ON DELETE CASCADE); chats inside it fall back to the root menu."""
        node = await self.get(node_id)
        if node is None:
            return False
        await self.db.execute("DELETE FROM ar_nodes WHERE id = ?", (node_id,))
        await self._renumber(node.parent_id)
        return True

    async def move(self, node_id: int, delta: int) -> bool:
        """Swap with the neighbour above (-1) or below (+1)."""
        node = await self.get(node_id)
        if node is None:
            return False
        siblings = await self.children(node.parent_id)
        index = next(i for i, s in enumerate(siblings) if s.id == node_id)
        other = index + delta
        if not 0 <= other < len(siblings):
            return False
        siblings[index], siblings[other] = siblings[other], siblings[index]
        for pos, s in enumerate(siblings):
            await self.db.execute("UPDATE ar_nodes SET position = ? WHERE id = ?", (pos, s.id))
        return True

    async def _renumber(self, parent_id: int | None) -> None:
        for pos, s in enumerate(await self.children(parent_id)):
            if s.position != pos:
                await self.db.execute("UPDATE ar_nodes SET position = ? WHERE id = ?", (pos, s.id))
