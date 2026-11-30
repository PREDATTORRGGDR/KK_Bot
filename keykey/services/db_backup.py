"""Daily copy of the whole SQLite database, sent to the owner (the protection against a dead server)."""
from __future__ import annotations

import asyncio
import logging
import shutil
from datetime import datetime
from pathlib import Path

import aiosqlite
from aiogram import Bot
from aiogram.types import FSInputFile

from keykey import texts as T
from keykey.config import Config
from keykey.db import Database
from keykey.prefs import Prefs

logger = logging.getLogger("keykey.db_backup")

PART_SIZE = 49 * 1024 * 1024  # Bot API upload limit is 50 MB


def split_file(path: Path, size: int = PART_SIZE) -> list[Path]:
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


class DbBackupService:
    def __init__(self, db: Database, bot: Bot, config: Config, prefs: Prefs) -> None:
        self.db = db
        self.bot = bot
        self.config = config
        self.prefs = prefs
        self._lock = asyncio.Lock()

    async def run(self) -> int:
        """Copy the database and send it to the owner. Returns the number of files sent."""
        async with self._lock:
            stamp = datetime.now(self.prefs.zone).strftime("%Y%m%d_%H%M")
            tmp = self.config.backup_dir / f"tmp_db_{stamp}"
            tmp.mkdir(parents=True, exist_ok=True)
            try:
                copy = tmp / f"keykey_{stamp}.db"
                async with aiosqlite.connect(copy) as dst:
                    await self.db.conn.backup(dst)  # consistent snapshot while the bot keeps writing
                files = await asyncio.to_thread(split_file, copy)
                for i, path in enumerate(files, 1):
                    await self.bot.send_document(
                        self.config.owner_id, FSInputFile(path),
                        caption=T.db_backup_caption(path.name, i, len(files)), request_timeout=900)
                logger.info("Database backup sent: %s file(s)", len(files))
                return len(files)
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
