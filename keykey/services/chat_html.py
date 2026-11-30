"""Backup viewer: chat.html that reads like a Telegram chat, packed into zip files.

Page layout, CSS and message rendering are adapted from the web viewer of tg-logging-bot
(MIT, (c) 2026 manch1915), turned into an offline file. See THIRD_PARTY_NOTICES.md.
"""
from __future__ import annotations

import json
import zipfile
from datetime import datetime
from html import escape
from pathlib import Path
from typing import Any, Sequence
from zoneinfo import ZoneInfo

from keykey import texts as T

PART_LIMIT = 48 * 1024 * 1024  # Bot API upload limit is 50 MB

STYLE = """
* { box-sizing: border-box; }
html, body { margin: 0; background: #e6ebee;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; }
body { color: #1c1e21; }
.topbar { position: sticky; top: 0; z-index: 10; background: #fff; border-bottom: 1px solid #d8dee3;
  padding: 10px 16px; }
.topbar .title { font-weight: 600; font-size: 16px; }
.topbar .sub { color: #8b98a3; font-size: 13px; }
.wrap { max-width: 720px; margin: 0 auto; min-height: 100vh; background: #e6ebee; }
.messages { padding: 14px 10px 24px; display: flex; flex-direction: column; gap: 3px; }
.date-sep { align-self: center; background: #ffffffcc; color: #6b7680; font-size: 12px; padding: 4px 12px;
  border-radius: 12px; margin: 10px 0; }
.row { display: flex; }
.row.out { justify-content: flex-end; }
.bubble { max-width: 78%; padding: 7px 10px 6px; border-radius: 12px; font-size: 14.5px; line-height: 1.35;
  box-shadow: 0 1px 1px rgba(0,0,0,.05); white-space: pre-wrap; overflow-wrap: anywhere; }
.in .bubble { background: #fff; border-bottom-left-radius: 3px; }
.out .bubble { background: #d6ecff; border-bottom-right-radius: 3px; }
.bubble.sticker { background: transparent; box-shadow: none; }
.bubble.is-deleted { border: 1px solid #f3c6c6; }
.time { display: block; text-align: right; font-size: 11px; color: #8b98a3; margin-top: 2px; }
.muted { color: #8b98a3; }
.photo { display: block; max-width: 100%; max-height: 420px; border-radius: 8px; margin: 2px 0; }
.stick { display: block; width: 180px; max-width: 100%; }
.badge { display: inline-block; font-size: 11px; font-weight: 600; padding: 2px 7px; border-radius: 8px;
  margin: 0 4px 4px 0; }
.badge.deleted { background: #fde2e2; color: #c0392b; }
.badge.edited { background: #fff3cd; color: #8a6400; }
.prev { color: #9aa3ab; text-decoration: line-through; font-size: 13px; margin-bottom: 2px; }
@media (prefers-color-scheme: dark) {
  html, body, .wrap { background: #0e1621; } body { color: #e9eef2; }
  .topbar { background: #17212b; border-color: #101820; }
  .in .bubble { background: #182533; } .out .bubble { background: #2b5278; }
  .bubble.sticker { background: transparent; } .date-sep { background: #182533cc; }
}
"""


def _media(row: dict[str, Any]) -> str:
    kind, name = row["msg_type"], row["file"]
    if name:
        src = escape(f"media/{name}")
        if kind == "sticker":
            if name.endswith(".webm"):
                return f"<video class='stick' src='{src}' autoplay loop muted playsinline></video>"
            return f"<img class='stick' src='{src}' alt='' loading='lazy'>"
        return f"<a href='{src}' target='_blank'><img class='photo' src='{src}' alt='' loading='lazy'></a>"
    if kind in T.MEDIA_TITLE:
        return f"<div class='muted'>📎 {escape(T.MEDIA_TITLE[kind])} · {escape(T.BACKUP_HTML['not_saved'])}</div>"
    return ""


def _message(row: dict[str, Any], tz: ZoneInfo) -> str:
    side = "out" if row["is_outgoing"] else "in"
    blocks: list[str] = []
    if row["gone"]:
        blocks.append(f"<span class='badge deleted'>🗑 {T.BACKUP_HTML['deleted']}</span>")
    if row["edited_at"]:
        blocks.append(f"<span class='badge edited'>✏️ {T.BACKUP_HTML['edited']}</span>")
    blocks += [f"<div class='prev'>{escape(old)}</div>" for old, _ in json.loads(row["history"] or "[]") if old]
    media = _media(row)
    blocks.append(media)
    text = row["text"]
    if text and not (row["msg_type"] == "sticker" and row["file"]):  # a sticker's text is just its emoji
        blocks.append(f"<div>{escape(text)}</div>")
    if not text and not media:
        blocks.append("<span class='muted'>—</span>")
    classes = "bubble"
    if row["msg_type"] == "sticker" and row["file"]:
        classes += " sticker"
    if row["gone"]:
        classes += " is-deleted"
    clock = datetime.fromtimestamp(row["date"], tz).strftime("%H:%M")
    return f"<div class='row {side}'><div class='{classes}'>{''.join(blocks)}<span class='time'>{clock}</span></div></div>"


def render(rows: Sequence[dict[str, Any]], title: str, subtitle: str, tz: ZoneInfo) -> str:
    parts: list[str] = []
    last_day = ""
    for row in rows:
        day = datetime.fromtimestamp(row["date"], tz).strftime("%d.%m.%Y")
        if day != last_day:
            parts.append(f"<div class='date-sep'>{day}</div>")
            last_day = day
        parts.append(_message(row, tz))
    return (
        "<!doctype html><html lang='ru'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        f"<title>{escape(title)}</title><style>{STYLE}</style></head><body><div class='wrap'>"
        f"<div class='topbar'><div class='title'>{escape(title)}</div><div class='sub'>{escape(subtitle)}</div></div>"
        f"<div class='messages'>{''.join(parts)}</div></div></body></html>"
    )


def _split(rows: Sequence[dict[str, Any]], media_dir: Path, limit: int) -> list[list[tuple[dict, Path | None]]]:
    """Group messages into parts whose files + page stay under `limit` bytes."""
    parts: list[list[tuple[dict, Path | None]]] = [[]]
    size = 0
    for row in rows:
        path = media_dir / row["file"] if row["file"] else None
        if path is not None and not path.is_file():
            path, row = None, {**row, "file": None}
        weight = 400 + len(((row["text"] or "") + (row["history"] or "")).encode()) * 2
        weight += path.stat().st_size if path else 0
        if parts[-1] and size + weight > limit:
            parts.append([])
            size = 0
        parts[-1].append((row, path))
        size += weight
    return parts


def build_zips(rows: Sequence[dict[str, Any]], media_dir: Path, out_dir: Path, stem: str, title: str, tz: ZoneInfo,
               limit: int = PART_LIMIT) -> list[Path]:
    """Self-contained zip files (chat.html + media/). Big chats become several independent parts."""
    out_dir.mkdir(parents=True, exist_ok=True)
    parts = _split(rows, media_dir, limit)
    result: list[Path] = []
    for i, part in enumerate(parts, 1):
        suffix = f"_part{i}" if len(parts) > 1 else ""
        dest = out_dir / f"{stem}{suffix}.zip"
        subtitle = T.backup_subtitle(len(part), i, len(parts))
        with zipfile.ZipFile(dest, "w") as zf:
            zf.writestr("chat.html", render([r for r, _ in part], title, subtitle, tz),
                        compress_type=zipfile.ZIP_DEFLATED)
            for _, path in part:
                if path is not None:  # jpg / webp are already compressed
                    zf.write(path, f"media/{path.name}", compress_type=zipfile.ZIP_STORED)
        result.append(dest)
    return result
