"""In-process background job runner: bounded concurrency, no extra infrastructure.

The repository interface is the seam — swapping this for a distributed queue
later doesn't touch the API or the engine.
"""
import asyncio
import logging
from typing import Awaitable

logger = logging.getLogger("scrapify.worker")


class JobRunner:
    def __init__(self, concurrency: int = 3):
        self._semaphore = asyncio.Semaphore(concurrency)
        self._tasks: set[asyncio.Task] = set()

    def submit(self, coro: Awaitable) -> None:
        async def run():
            async with self._semaphore:
                await coro

        task = asyncio.create_task(run())
        self._tasks.add(task)
        task.add_done_callback(self._on_done)

    def _on_done(self, task: asyncio.Task) -> None:
        self._tasks.discard(task)
        if not task.cancelled() and task.exception():
            # Job coroutines record their own failures; this catches bugs in the runner path
            logger.error("Job task crashed", exc_info=task.exception())

    async def shutdown(self) -> None:
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
