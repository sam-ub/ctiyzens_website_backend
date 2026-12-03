"""
In-memory limits for the public endpoints that call the language model.

Each visitor (by client IP) gets a budget per hour, and the whole explorer has
a ceiling per hour as a cost backstop. In memory and per process: enough for
one API instance; a restart forgets the counts, which only errs generous.
"""

from __future__ import annotations

import time
from collections import defaultdict, deque

from fastapi import Request, status

from app.core.exceptions import AppError

WINDOW_S = 3600.0


class TooManyRequestsError(AppError):
    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    detail = "Too many questions for now. Try again in a little while."


class Limiter:
    def __init__(self, per_visitor: int, overall: int, clock=time.monotonic):
        self.per_visitor = per_visitor
        self.overall = overall
        self.clock = clock
        self._visitors: dict[str, deque[float]] = defaultdict(deque)
        self._all: deque[float] = deque()

    def _trim(self, hits: deque[float], now: float) -> None:
        while hits and now - hits[0] > WINDOW_S:
            hits.popleft()

    def hit(self, visitor: str) -> None:
        now = self.clock()
        mine = self._visitors[visitor]
        self._trim(mine, now)
        self._trim(self._all, now)
        if len(mine) >= self.per_visitor or len(self._all) >= self.overall:
            raise TooManyRequestsError()
        mine.append(now)
        self._all.append(now)
        if len(self._visitors) > 10_000:  # forget idle visitors
            for key in [k for k, v in self._visitors.items() if not v]:
                del self._visitors[key]


def visitor_of(request: Request) -> str:
    """The client's IP. Behind the website's proxy and the load balancer the
    first X-Forwarded-For entry is the visitor."""
    forwarded = request.headers.get("x-forwarded-for", "")
    first = forwarded.split(",")[0].strip()
    if first:
        return first[:64]
    return request.client.host if request.client else "unknown"


chat_limiter = Limiter(per_visitor=30, overall=600)
insight_limiter = Limiter(per_visitor=30, overall=400)
