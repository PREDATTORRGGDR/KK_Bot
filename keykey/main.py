"""keykey entry point: python -m keykey.main"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import ErrorEvent

from keykey import texts as T
from keykey.config import get_config
from keykey.container import Services
from keykey.db import Database
from keykey.handlers import business, menu, owner
from keykey.services.reminders import CHECK_EVERY
from keykey.services.scheduler import Scheduler
from keykey.utils import RetryAfterMiddleware, notify_owner, setup_logging
from keykey.web.server import WebServer

logger = logging.getLogger("keykey")

ALLOWED_UPDATES = [
    "business_connection",
    "business_message",
    "edited_business_message",
    "deleted_business_messages",
    "message",
    "callback_query",
]


def mode_watcher(svc: Services):
    """Job: tell the owner when the schedule switches the mode."""
    state: dict[str, tuple[str, str] | None] = {"last": None}

    async def job() -> None:
        current = await svc.modes.effective_mode()
        last = state["last"]
        state["last"] = current
        if last is not None and last[0] != current[0] and svc.prefs.flag("notify_mode_switch"):
            await notify_owner(svc.bot, svc.config, T.mode_switched(current[0], current[1] == "schedule"))

    return job


def digest_job(svc: Services):
    async def job() -> None:
        d = await svc.unanswered.digest_data()
        morning = datetime.now(svc.prefs.zone).hour < 12
        top = [(T.person(w.first_name, w.last_name, w.username), w.waiting) for w in d["items"]]
        await notify_owner(svc.bot, svc.config,
                           T.digest(morning, top, len(d["items"]), d["purged"], d["deleted"], d["edited"]))
    return job


def db_backup_job(svc: Services):
    async def job() -> None:
        try:
            await svc.db_backup.run()
        except Exception:
            logger.exception("Database backup failed")
            await notify_owner(svc.bot, svc.config, T.db_backup_failed())

    return job


async def on_error(event: ErrorEvent) -> bool:
    """Last-resort error handler: log and keep polling."""
    logger.exception("Unhandled error in update %s", event.update.update_id, exc_info=event.exception)
    return True


def build_dispatcher(svc: Services) -> Dispatcher:
    dp = Dispatcher(svc=svc)
    dp.include_routers(business.get_router(svc.config), menu.get_router(svc.config), owner.get_router(svc.config))
    dp.errors.register(on_error)
    return dp


async def main() -> None:
    config = get_config()
    setup_logging(config)
    config.media_dir.mkdir(parents=True, exist_ok=True)
    logger.info("keykey starting (owner=%s)", config.owner_id)

    db = Database(config.db_path)
    await db.connect()

    bot = Bot(config.bot_token.get_secret_value(), default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    bot.session.middleware(RetryAfterMiddleware())

    svc = Services.build(config, db, bot)
    await svc.prefs.load()
    dp = build_dispatcher(svc)

    scheduler = Scheduler(lambda: svc.prefs.zone)
    scheduler.every("mode_watch", 60, mode_watcher(svc))
    scheduler.every("cleanup", 6 * 3600, svc.archive.cleanup)
    scheduler.every("reminders", CHECK_EVERY, svc.reminders.deliver_due)

    heartbeat = config.db_path.parent / "heartbeat"

    async def beat() -> None:  # for the Docker healthcheck
        heartbeat.touch()

    scheduler.every("heartbeat", 60, beat)

    async def digest_times() -> list[str]:
        return svc.prefs.digest_times if svc.prefs.flag("digest_on") else []

    async def db_backup_times() -> list[str]:
        return [svc.prefs.backup_time] if svc.prefs.backup_auto else []

    scheduler.daily("digest", digest_times, digest_job(svc))
    scheduler.daily("db_backup", db_backup_times, db_backup_job(svc))
    scheduler.start()

    web = WebServer(svc)
    await web.start()
    await owner.set_owner_commands(bot, config)
    await svc.fun.resume_pending()
    if svc.prefs.flag("notify_started"):
        await notify_owner(bot, config, T.started())
    await svc.connections.refresh_all()  # rights check at startup (warns once if delete-any is missing)
    try:
        await dp.start_polling(bot, allowed_updates=ALLOWED_UPDATES, handle_signals=True)
    finally:
        logger.info("keykey stopping")
        await web.stop()
        await scheduler.stop()
        await svc.fun.stop()
        await svc.backup.drain()
        await db.close()
        await bot.session.close()


def run() -> None:
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        pass


if __name__ == "__main__":
    run()
