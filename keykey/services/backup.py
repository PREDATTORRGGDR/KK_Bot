"""Module 6: backup of the SQLite DB + zip of ./media, sent to the owner in ≤49 MB parts."""
from __future__ import annotations

import asyncio
import logging
import shutil
import zipfile
from datetime import datetime
from pathlib import Path

import aiosqlite
from aiogram import Bot
from aiogram.types import FSInputFile

from keykey import texts as T
from keykey.config import Config
from keykey.db import Database
from keykey.prefs import Prefs
from keykey.utils import now_ts

logger = logging.getLogger("keykey.backup")

PART_SIZE = 49 * 1024 * 1024  # Bot API upload limit is 50 MB


def _zip_dir(src: Path, dest: Path) -> None:
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        if src.is_dir():
            for f in sorted(src.rglob("*")):
                if f.is_file():
                    zf.write(f, f.relative_to(src.parent).as_posix())


def _split(path: Path, size: int = PART_SIZE) -> list[Path]:
    """Split a file into .001, .002 … parts if it is bigger than `size`."""
    if path.stat().st_size <= size:
        return [path]
    parts = []
    with path.open("rb") as src:
        i = 1
        while chunk := src.read(size):
            part = path.with_name(f"{path.name}.{i:03d}")
            part.write_bytes(chunk)
            parts.append(part)
            i += 1
    path.unlink()
    return parts


class BackupService:
    def __init__(self, db: Database, bot: Bot, config: Config, prefs: Prefs) -> None:
        self.db = db
        self.bot = bot
        self.config = config
        self.prefs = prefs
        self._lock = asyncio.Lock()

    async def last_backup(self) -> int:
        return int(await self.db.get_setting("last_backup_at", "0") or 0)

    async def run(self) -> tuple[int, bool]:
        """Make a backup and send it to the owner. Returns (files sent, was split)."""
        async with self._lock:
            stamp = datetime.now(self.prefs.zone).strftime("%Y%m%d_%H%M")
            tmp = self.config.backup_dir / f"tmp_{stamp}"
            tmp.mkdir(parents=True, exist_ok=True)
            try:
                db_copy = tmp / f"keykey_{stamp}.db"
                async with aiosqlite.connect(db_copy) as dst:
                    await self.db.conn.backup(dst)
                media_zip = tmp / f"keykey_media_{stamp}.zip"
                await asyncio.to_thread(_zip_dir, self.config.media_dir, media_zip)

                files: list[Path] = []
                for f in (db_copy, media_zip):
                    files += await asyncio.to_thread(_split, f)
                split = any(f.suffix[1:].isdigit() for f in files)
                for i, f in enumerate(files, 1):
                    await self.bot.send_document(
                        self.config.owner_id, FSInputFile(f), caption=T.backup_caption(f.name, i, len(files)),
                        request_timeout=900,
                    )
                await self.db.set_setting("last_backup_at", str(now_ts()))
                logger.info("Backup sent: %s files", len(files))
                return len(files), split
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
