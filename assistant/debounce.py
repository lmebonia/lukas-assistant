import threading
from typing import Callable

from assistant.models import Msg


class Debouncer:
    def __init__(self, quiet_seconds: int, on_flush: Callable[[str, list[Msg]], None], max_burst: int = 30):
        self._quiet = quiet_seconds
        self._on_flush = on_flush
        self._max = max_burst
        self._lock = threading.Lock()
        self._bursts: dict[str, list[Msg]] = {}
        self._last: dict[str, float] = {}

    def add(self, msg: Msg, now: float) -> None:
        with self._lock:
            self._bursts.setdefault(msg.channel, []).append(msg)
            self._last[msg.channel] = now

    def tick(self, now: float) -> None:
        ready: list[tuple[str, list[Msg]]] = []
        with self._lock:
            for channel, last in list(self._last.items()):
                if now - last >= self._quiet:
                    ready.append((channel, self._bursts.pop(channel)[-self._max:]))
                    del self._last[channel]
        for channel, burst in ready:
            self._on_flush(channel, burst)
