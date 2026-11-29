"""keykey entry point: python -m keykey.main"""
from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import ErrorEvent

from keykey.config import Config, get_config
from keykey.db import Database
from keykey.handlers import business, owner
from keykey.services.archive import ArchiveService
from keykey.services.autoreply import AutoReplyService
from keykey.services.connections import ConnectionService
from keykey.services.modes import ModesService
from keykey.services.scheduler import Scheduler
from keykey.utils import RetryAfterMiddleware, notify_owner, setup_logging

logger = logging.getLogger("keykey")

ALLOWED_UPDATES = [
    "business_connection",
    "business_message",
    "edited_business_message",
    "deleted_business_messages",
    "message",
    "callback_query",
]


def mode_watcher(bot: Bot, config: Config, modes: ModesService):
    """Job: tell the owner when the schedule switches the mode."""
    state: dict[str, tuple[str, str] | None] = {"last": None}

    async def job() -> None:
        current = await modes.effective_mode()
        last = state["last"]
        state["last"] = current
        if last is not None and last[0] != current[0]:
            how = "по расписанию" if current[1] == "schedule" else "(ручной режим)"
            await notify_owner(bot, config, f"🕒 режим автоответчика: <b>{current[0]}</b> {how}")

    return job


async def on_error(event: ErrorEvent) -> bool:
    """Last-resort error handler: log and keep polling."""
    logger.exception("Unhandled error in update %s", event.update.update_id, exc_info=event.exception)
    return True


async def main() -> None:
    config = get_config()
    setup_logging(config)
    config.media_dir.mkdir(parents=True, exist_ok=True)
    logger.info("keykey starting (owner=%s, tz=%s)", config.owner_id, config.tz)

    db = Database(config.db_path)
    await db.connect()

    bot = Bot(config.bot_token.get_secret_value(), default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    bot.session.middleware(RetryAfterMiddleware())

    modes = ModesService(db, config)
    connections = ConnectionService(db, bot, config)
    archive = ArchiveService(db, bot, config)
    autoreply = AutoReplyService(db, bot, config, modes)

    dp = Dispatcher(db=db, config=config, modes=modes, connections=connections, archive=archive, autoreply=autoreply)
    dp.include_routers(business.get_router(config), owner.get_router(config))
    dp.errors.register(on_error)

    scheduler = Scheduler(config.zone)
    scheduler.every("mode_watch", 60, mode_watcher(bot, config, modes))
    scheduler.start()

    await owner.set_owner_commands(bot, config)
    await notify_owner(bot, config, "запущен ✅")
    try:
        await dp.start_polling(bot, allowed_updates=ALLOWED_UPDATES, handle_signals=True)
    finally:
        logger.info("keykey stopping")
        await scheduler.stop()
        await db.close()
        await bot.session.close()


def run() -> None:
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        pass


if __name__ == "__main__":
    run()
