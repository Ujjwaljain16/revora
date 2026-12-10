"""Per-thread single-flight coordination within a worker process.

Note: Process-local locks serialize concurrent requests inside one worker process only.
They supplement — never replace — the server-side deterministic Idempotency-Key.
We intentionally do NOT cache final TicketOutput responses across requests, because
mock-tools state may be reset via /admin/reset while the agent process stays running.
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from typing import AsyncIterator


class SingleFlightCoordinator:
    """Serializes concurrent processing for the same (dealership, thread_id)."""

    def __init__(self) -> None:
        self._locks: dict[tuple[str, str], asyncio.Lock] = {}
        self._guard = asyncio.Lock()
        self._users: dict[tuple[str, str], int] = {}

    @asynccontextmanager
    async def acquire(self, dealership: str, thread_id: str) -> AsyncIterator[None]:
        key = (dealership.strip(), thread_id.strip())
        async with self._guard:
            lock = self._locks.get(key)
            if lock is None:
                lock = asyncio.Lock()
                self._locks[key] = lock
            self._users[key] = self._users.get(key, 0) + 1
        acquired = False
        try:
            await lock.acquire()
            acquired = True
            yield
        finally:
            if acquired:
                lock.release()
            async with self._guard:
                self._users[key] -= 1
                if self._users[key] == 0:
                    self._users.pop(key)
                    self._locks.pop(key)
