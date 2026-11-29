"""Module 6: chat export (txt / json / html) and archive search."""
from __future__ import annotations

import html
import json
from datetime import datetime

from keykey import texts as T
from keykey.db import Database
from keykey.prefs import Prefs
from keykey.utils import full_name

FORMATS = ("txt", "json", "html")

_HTML_HEAD = """<!doctype html><html lang="ru"><head><meta charset="utf-8">
<title>keykey · {title}</title><style>
body{{font:15px/1.45 system-ui,sans-serif;background:#f3f4f6;margin:0;padding:24px;color:#111}}
.wrap{{max-width:760px;margin:auto}} h1{{font-size:20px}}
.m{{background:#fff;border-radius:12px;padding:8px 12px;margin:6px 0;max-width:80%;box-shadow:0 1px 2px #0001}}
.out{{background:#dcf8c6;margin-left:auto}} .meta{{color:#667;font-size:12px}}
.gone{{opacity:.6;border-left:3px solid #e55}} .hist{{color:#667;font-size:12px;margin-top:4px}}
</style></head><body><div class="wrap"><h1>🔑 keykey · {title}</h1>
"""


class ExportService:
    def __init__(self, db: Database, prefs: Prefs) -> None:
        self.db = db
        self.prefs = prefs

    async def search(self, query: str, limit: int = 10) -> list:
        return await self.db.fetchall(
            "SELECT m.chat_id, m.date, m.text, m.deleted_at, c.first_name, c.last_name, c.username "
            "FROM messages m LEFT JOIN contacts c ON c.user_id = m.chat_id "
            "WHERE py_lower(m.text) LIKE ? ORDER BY m.date DESC LIMIT ?",
            (f"%{query.lower()}%", limit),
        )

    async def export_chat(self, chat_id: int, fmt: str) -> tuple[bytes, str, int] | None:
        """Returns (file bytes, filename, message count) or None if the chat is empty."""
        rows = await self.db.fetchall("SELECT * FROM messages WHERE chat_id = ? ORDER BY date, message_id", (chat_id,))
        if not rows:
            return None
        contact = await self.db.fetchone("SELECT * FROM contacts WHERE user_id = ?", (chat_id,))
        name = full_name(contact["first_name"], contact["last_name"]) if contact else str(chat_id)
        edits: dict[int, list] = {}
        for e in await self.db.fetchall(
                "SELECT * FROM message_edits WHERE chat_id = ? ORDER BY edited_at", (chat_id,)):
            edits.setdefault(e["message_id"], []).append(e)
        tz = self.prefs.zone
        when = lambda ts: datetime.fromtimestamp(ts, tz).strftime("%d.%m.%Y %H:%M")  # noqa: E731
        L = T.EXPORT_LABELS

        def flags(r) -> list[str]:
            out = []
            if r["edited_at"]:
                out.append(L["edited"])
            if r["deleted_by_bot"]:
                out.append(L["purged"] if not r["is_outgoing"] else L["deleted"])
            elif r["deleted_at"]:
                out.append(L["deleted"])
            return out

        if fmt == "json":
            data = [{
                "message_id": r["message_id"], "date": datetime.fromtimestamp(r["date"], tz).isoformat(),
                "from": "owner" if r["is_outgoing"] else "contact", "via_bot": bool(r["via_bot"]),
                "type": r["msg_type"], "text": r["text"], "media_path": r["media_path"],
                "edited_at": r["edited_at"], "deleted_at": r["deleted_at"], "deleted_by_bot": bool(r["deleted_by_bot"]),
                "edits": [{"old": e["old_text"], "new": e["new_text"], "at": e["edited_at"]}
                          for e in edits.get(r["message_id"], [])],
            } for r in rows]
            body = json.dumps({"chat_id": chat_id, "name": name, "messages": data}, ensure_ascii=False, indent=2)
        elif fmt == "html":
            parts = [_HTML_HEAD.format(title=html.escape(name))]
            for r in rows:
                cls = "m out" if r["is_outgoing"] else "m"
                if r["deleted_at"]:
                    cls += " gone"
                meta = f"{when(r['date'])} · {L['out'] if r['is_outgoing'] else html.escape(name)}"
                if flags(r):
                    meta += " · " + ", ".join(flags(r))
                text = html.escape(r["text"] or "").replace("\n", "<br>")
                if r["msg_type"] != "text":
                    text += f"<div class='meta'>📎 {html.escape(T.MEDIA_TITLE.get(r['msg_type'], r['msg_type']))}"
                    text += f" {html.escape(r['media_path'] or '')}</div>"
                hist = "".join(f"<div class='hist'>✏️ {html.escape(e['old_text'] or '')}</div>"
                               for e in edits.get(r["message_id"], []))
                parts.append(f"<div class='{cls}'><div class='meta'>{meta}</div>{text}{hist}</div>")
            parts.append("</div></body></html>")
            body = "\n".join(parts)
        else:
            lines = [f"keykey · {name} ({chat_id})", ""]
            for r in rows:
                who = L["out"] if r["is_outgoing"] else name
                extra = f" [{', '.join(flags(r))}]" if flags(r) else ""
                media = f" [{L['media']}: {r['msg_type']} {r['media_path'] or ''}]".rstrip() if r["msg_type"] != "text" else ""
                lines.append(f"[{when(r['date'])}] {who}: {r['text'] or ''}{media}{extra}")
                for e in edits.get(r["message_id"], []):
                    lines.append(f"    {L['history']}: {e['old_text'] or ''} → {e['new_text'] or ''}")
            body = "\n".join(lines)
        safe = "".join(ch for ch in name if ch.isalnum() or ch in "-_")[:40] or str(chat_id)
        return body.encode("utf-8"), f"keykey_{safe}_{chat_id}.{fmt}", len(rows)
