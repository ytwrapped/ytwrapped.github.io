from __future__ import annotations

import threading
import time
from collections import defaultdict, deque


class SlidingLimiter:
    """Простой лимитер для одного процесса uvicorn.

    Для нескольких воркеров лимиты нужно вынести в общее хранилище; в проекте
    сознательно один процесс, поэтому памяти достаточно.
    """

    def __init__(self) -> None:
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int, window: int) -> tuple[bool, int]:
        now = time.time()
        with self._lock:
            q = self._events[key]
            cutoff = now - window
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= limit:
                retry = max(1, int(q[0] + window - now))
                return False, retry
            q.append(now)
            if not q:
                self._events.pop(key, None)
            return True, 0

    def reset(self, key: str) -> None:
        with self._lock:
            self._events.pop(key, None)

    def cleanup(self) -> None:
        now = time.time()
        with self._lock:
            for key in list(self._events):
                q = self._events[key]
                while q and q[0] <= now - 86_400:
                    q.popleft()
                if not q:
                    self._events.pop(key, None)


limiter = SlidingLimiter()


class LoginGuard:
    def __init__(self, attempts: int = 5, window: int = 600, block: int = 900) -> None:
        self.attempts = attempts
        self.window = window
        self.block = block
        self._fails: dict[str, deque[float]] = defaultdict(deque)
        self._blocked: dict[str, float] = {}
        self._lock = threading.Lock()

    def allowed(self, key: str) -> tuple[bool, int]:
        now = time.time()
        with self._lock:
            until = self._blocked.get(key, 0)
            if until > now:
                return False, int(until - now)
            q = self._fails[key]
            while q and q[0] <= now - self.window:
                q.popleft()
            return True, 0

    def fail(self, key: str) -> None:
        now = time.time()
        with self._lock:
            q = self._fails[key]
            q.append(now)
            if len(q) >= self.attempts:
                self._blocked[key] = now + self.block
                self._fails.pop(key, None)

    def success(self, key: str) -> None:
        with self._lock:
            self._fails.pop(key, None)
            self._blocked.pop(key, None)


login_guard = LoginGuard()
