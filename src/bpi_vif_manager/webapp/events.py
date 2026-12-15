"""Thread-safe event bus feeding the SSE stream (Qt Signal replacement)."""

from __future__ import annotations

import asyncio
import threading
from typing import Any

# Events are plain dicts: {"type": "log"|"job"|"state"|"vifs"|"wired"|
# "capture-stats"|"scan", ...payload}
Event = dict[str, Any]

_HISTORY_LIMIT = 500


class EventBus:
    """Fan-out publisher with per-subscriber asyncio queues + log history.

    Subscribers are asyncio queues bound to the loop that created them;
    ``publish`` is thread-safe (may be called from job/poller threads) via
    ``call_soon_threadsafe``. SSE consumers therefore hold no threadpool
    threads, unlike a sync-generator stream.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subs: list[tuple[asyncio.AbstractEventLoop, asyncio.Queue[Event]]] = []
        self._history: list[Event] = []

    def subscribe(self) -> asyncio.Queue[Event]:
        """Register a subscriber; must be called from a running event loop."""
        loop = asyncio.get_running_loop()
        q: asyncio.Queue[Event] = asyncio.Queue(maxsize=1000)
        with self._lock:
            self._subs.append((loop, q))
        return q

    def unsubscribe(self, q: asyncio.Queue[Event]) -> None:
        with self._lock:
            self._subs = [(loop, sub) for loop, sub in self._subs if sub is not q]

    def history(self) -> list[Event]:
        """Log events emitted so far (for replay to new SSE clients)."""
        with self._lock:
            return list(self._history)

    def publish(self, event: Event) -> None:
        with self._lock:
            subs = list(self._subs)
            if event.get("type") == "log":
                self._history.append(event)
                if len(self._history) > _HISTORY_LIMIT:
                    del self._history[: len(self._history) - _HISTORY_LIMIT]
        for loop, q in subs:
            try:
                loop.call_soon_threadsafe(self._put, q, event)
            except RuntimeError:
                # Loop already closed: drop the subscriber with the event.
                pass

    @staticmethod
    def _put(q: asyncio.Queue[Event], event: Event) -> None:
        try:
            q.put_nowait(event)
        except asyncio.QueueFull:
            # Slow consumer: drop events rather than blocking device work.
            pass
