"""Sliding-window limiter, one per TMS key. In memory, so the app must run as one process."""
from __future__ import annotations

import asyncio
import time
from collections import deque

WINDOW = 60.5  # slightly over a minute, so network jitter cannot squeeze calls together


class Limiter:
    def __init__(self, limit: int = 28, background: int = 18, window: float = WINDOW, clock=time.monotonic, sleep=asyncio.sleep):
        self.limit, self.background, self.window = limit, background, window
        self.clock, self.sleep = clock, sleep
        self.calls: deque[float] = deque()
        self.background_calls: deque[float] = deque()
        self.paused_until = 0.0
        self.interactive_waiting = 0

    def pause(self, seconds: float) -> None:
        self.paused_until = max(self.paused_until, self.clock() + seconds)

    def _wait_needed(self, interactive: bool) -> float:
        now = self.clock()
        for q in (self.calls, self.background_calls):
            while q and now - q[0] >= self.window:
                q.popleft()
        if now < self.paused_until:
            return self.paused_until - now
        if len(self.calls) >= self.limit:
            return self.calls[0] + self.window - now
        if not interactive:
            if len(self.background_calls) >= self.background:
                return self.background_calls[0] + self.window - now
            if self.interactive_waiting:
                return 0.05
        return 0.0

    async def acquire(self, interactive: bool, deadline: float | None = None) -> bool:
        """Wait for a turn. Returns False if the deadline would pass first."""
        self.interactive_waiting += interactive
        try:
            while (wait := self._wait_needed(interactive)) > 0:
                if deadline is not None and self.clock() + wait > deadline:
                    return False
                await self.sleep(max(wait, 0.01))
            now = self.clock()
            self.calls.append(now)
            if not interactive:
                self.background_calls.append(now)
            return True
        finally:
            self.interactive_waiting -= interactive
