"""Background jobs: interval jobs and minute-precise daily jobs in owner's TZ."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Awaitable, Callable
from zoneinfo import ZoneInfo

logger = logging.getLogger("keykey.scheduler")

Job = Callable[[], Awaitable[None]]
TimesProvider = Callable[[], Awaitable[list[str]]]


class Scheduler:
    """Minimal asyncio scheduler. Job errors are logged and never stop the loop."""

    def __init__(self, tz: Callable[[], ZoneInfo]) -> None:
        self.tz = tz  # callable: the owner can change the zone at runtime
        self._interval: list[tuple[str, float, Job]] = []
        self._daily: list[tuple[str, TimesProvider, Job]] = []
        self._tasks: list[asyncio.Task[None]] = []

    def every(self, name: str, seconds: float, job: Job) -> None:
        self._interval.append((name, seconds, job))

    def daily(self, name: str, times: TimesProvider, job: Job) -> None:
        """Run `job` when local 'HH:MM' is in `await times()` (re-read each minute)."""
        self._daily.append((name, times, job))

    def start(self) -> None:
        for name, seconds, job in self._interval:
            self._tasks.append(asyncio.create_task(self._run_every(name, seconds, job), name=f"keykey:{name}"))
        if self._daily:
            self._tasks.append(asyncio.create_task(self._run_minutely(), name="keykey:daily"))

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()

    @staticmethod
    async def _safe(name: str, job: Job) -> None:
        try:
            await job()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Job %s failed", name)

    async def _run_every(self, name: str, seconds: float, job: Job) -> None:
        while True:
            await self._safe(name, job)
            await asyncio.sleep(seconds)

    async def _run_minutely(self) -> None:
        last_minute = ""
        while True:
            now = datetime.now(self.tz())
            minute = now.strftime("%H:%M")
            if minute != last_minute:
                last_minute = minute
                for name, times, job in self._daily:
                    try:
                        due = minute in await times()
                    except Exception:
                        logger.exception("Times provider of %s failed", name)
                        continue
                    if due:
                        asyncio.create_task(self._safe(name, job), name=f"keykey:{name}")
            await asyncio.sleep(60 - now.second + 0.2)
