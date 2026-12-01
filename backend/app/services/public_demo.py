"""Narrow routing and abuse limits for the public fictional Vercel demo."""

from collections import defaultdict, deque
import re
import time


PUBLIC_GET_PATHS = frozenset({
    "/api/health",
    "/api/users",
    "/api/dashboard",
    "/api/labs",
    "/api/computers",
    "/api/faults",
    "/api/repairs",
    "/api/knowledge-base",
    "/api/diagnostics",
    "/api/exam-profiles",
    "/api/voice/status",
    "/api/analytics",
})

PUBLIC_POST_PATHS = frozenset({
    "/api/voice/interpret",
    "/api/solutions/search",
    "/api/exam-readiness/check",
})

_PUBLIC_DYNAMIC_GET = tuple(re.compile(pattern) for pattern in (
    r"/api/labs/[1-9][0-9]*",
    r"/api/computers/[1-9][0-9]*",
    r"/api/computers/[1-9][0-9]*/history",
    r"/api/computers/[1-9][0-9]*/diagnostics",
    r"/api/computers/[1-9][0-9]*/qr-code",
    r"/api/faults/[1-9][0-9]*",
    r"/api/repairs/[1-9][0-9]*",
    r"/api/knowledge-base/[1-9][0-9]*",
    r"/api/diagnostics/[1-9][0-9]*",
    r"/api/exam-profiles/[1-9][0-9]*",
))

PUBLIC_QUERY_MAX_BYTES = 16 * 1024
PUBLIC_QUERY_RATE = 30
PUBLIC_QUERY_WINDOW_SECONDS = 60


def public_demo_route_allowed(method: str, path: str) -> bool:
    """Allow only public fictional reads and the three read-only query POSTs."""
    if method == "GET":
        return path in PUBLIC_GET_PATHS or any(pattern.fullmatch(path) for pattern in _PUBLIC_DYNAMIC_GET)
    return method == "POST" and path in PUBLIC_POST_PATHS


class PublicQueryRateLimiter:
    """Small per-process query limiter; endpoint schemas separately bound payloads."""

    def __init__(self) -> None:
        self._calls: dict[tuple[str, str], deque[float]] = defaultdict(deque)

    def check(self, client: str, path: str, *, now: float | None = None) -> tuple[bool, int]:
        current = time.monotonic() if now is None else now
        key = (client, path)
        calls = self._calls[key]
        cutoff = current - PUBLIC_QUERY_WINDOW_SECONDS
        while calls and calls[0] <= cutoff:
            calls.popleft()
        if len(calls) >= PUBLIC_QUERY_RATE:
            retry_after = max(1, int(calls[0] + PUBLIC_QUERY_WINDOW_SECONDS - current))
            return False, retry_after
        calls.append(current)
        if len(self._calls) > 1024:
            for old_key in [key for key, entries in self._calls.items() if not entries or entries[-1] <= cutoff]:
                self._calls.pop(old_key, None)
        return True, 0
