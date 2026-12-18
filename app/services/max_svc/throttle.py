"""Глобальный и per-chat троттлинг MAX Bot API (~25–30 rps, ≤2 msg/s на чат)."""
from __future__ import annotations

import asyncio
import time
from collections import defaultdict


class MaxThrottle:
    def __init__(self, *, global_rps: float = 28.0, per_chat_rps: float = 2.0):
        self._global_interval = 1.0 / max(global_rps, 1.0)
        self._chat_interval = 1.0 / max(per_chat_rps, 0.1)
        self._lock = asyncio.Lock()
        self._next_global = 0.0
        self._next_chat: dict[int, float] = defaultdict(float)

    async def acquire(self, chat_id: int | None = None) -> None:
        async with self._lock:
            now = time.monotonic()
            wait_until = self._next_global
            if chat_id is not None:
                wait_until = max(wait_until, self._next_chat[chat_id])
            delay = wait_until - now
            if delay > 0:
                await asyncio.sleep(delay)
                now = time.monotonic()
            self._next_global = now + self._global_interval
            if chat_id is not None:
                self._next_chat[chat_id] = now + self._chat_interval
