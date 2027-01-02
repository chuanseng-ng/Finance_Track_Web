"""Login hardening helpers: safe redirect targets and a per-IP failure limiter.

Kept dependency-free on purpose: the limiter is a small in-process sliding
window, which is enough for a single-process personal app. It does not share
state across worker processes.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from urllib.parse import urlparse

from flask import current_app, request

logger = logging.getLogger(__name__)

# Failed logins allowed per IP inside the window before further attempts get 429.
MAX_FAILURES = 5
WINDOW_SECONDS = 300.0
# Upper bound on tracked IPs, so a flood of spoofed sources cannot grow memory.
_MAX_TRACKED_KEYS = 10_000

_EXTENSION_KEY = "login_rate_limiter"
_CREATE_LOCK = threading.Lock()


def is_safe_next_url(target: str | None) -> bool:
    """Return True if *target* is a same-origin, path-only redirect target.

    Accepted: a single leading ``/`` whose second character is not ``/`` or
    ``\\``, no scheme, no netloc, and no control characters (browsers strip
    tabs/newlines, which would turn ``/\\t/evil.com`` into ``//evil.com``).
    """
    if not target or not target.startswith("/"):
        return False
    if len(target) > 1 and target[1] in ("/", "\\"):
        return False
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in target):
        return False
    parsed = urlparse(target)
    return not parsed.scheme and not parsed.netloc


def current_path() -> str:
    """The current request's path and query string, as a ``next`` target."""
    from flask import request

    return request.full_path.rstrip("?")


def safe_next_url(target: str | None, default: str = "/") -> str:
    """Return *target* if it is a safe local path, otherwise *default*."""
    return target if target is not None and is_safe_next_url(target) else default


class LoginRateLimiter:
    """Thread-safe sliding-window counter of failed logins per client key."""

    def __init__(
        self,
        max_failures: int = MAX_FAILURES,
        window_seconds: float = WINDOW_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.max_failures = max_failures
        self.window_seconds = window_seconds
        self._clock = clock
        self._failures: dict[str, deque[tuple[float, str]]] = {}
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> deque[tuple[float, str]] | None:
        """Drop expired timestamps for *key*; caller must hold the lock."""
        stamps = self._failures.get(key)
        if stamps is None:
            return None
        cutoff = now - self.window_seconds
        while stamps and stamps[0][0] <= cutoff:
            stamps.popleft()
        if not stamps:
            del self._failures[key]
            return None
        return stamps

    def is_blocked(self, key: str) -> bool:
        """Return True if *key* has reached the failure limit in the window."""
        with self._lock:
            stamps = self._prune(key, self._clock())
            return stamps is not None and len(stamps) >= self.max_failures

    def record_failure(self, key: str, username: str = "") -> None:
        """Record one failed attempt by *key* to log in as *username*, and log it.

        The log line names the client address, so repeated guessing (and,
        behind a reverse proxy, whether the real client IP is seen) shows up
        in the container log.
        """
        with self._lock:
            now = self._clock()
            if key not in self._failures and len(self._failures) >= _MAX_TRACKED_KEYS:
                for stale in list(self._failures):
                    self._prune(stale, now)
                if len(self._failures) >= _MAX_TRACKED_KEYS:
                    # Still full of live entries: evict the oldest-inserted key.
                    del self._failures[next(iter(self._failures))]
            stamps = self._prune(key, now) or deque()
            stamps.append((now, username.strip().casefold()))
            self._failures[key] = stamps
            count = len(stamps)
        if count >= self.max_failures:
            logger.warning(
                "Failed login from %s (%d in %d min): further attempts are "
                "refused with 429 until the window passes.",
                key,
                count,
                round(self.window_seconds / 60),
            )
        else:
            logger.warning(
                "Failed login from %s (%d of %d allowed in %d min).",
                key,
                count,
                self.max_failures,
                round(self.window_seconds / 60),
            )

    def reset(self, key: str, username: str = "") -> None:
        """Forget *key*'s failures for *username* (after a successful login).

        Its failures for other names stay, so signing in to one's own account
        does not buy more guesses at someone else's password.
        """
        name = username.strip().casefold()
        with self._lock:
            kept = deque(s for s in self._failures.pop(key, ()) if s[1] != name)
            if kept:
                self._failures[key] = kept


def get_login_limiter() -> LoginRateLimiter:
    """Return the limiter for the current app, creating it on first use.

    Stored per-app in ``app.extensions`` so each ``create_app()`` (and each
    test) starts with a clean slate. Both login views share it.
    """
    with _CREATE_LOCK:
        limiter = current_app.extensions.get(_EXTENSION_KEY)
        if not isinstance(limiter, LoginRateLimiter):
            limiter = LoginRateLimiter()
            current_app.extensions[_EXTENSION_KEY] = limiter
        return limiter


def client_key() -> str:
    """Return the rate-limit key for the current request (the client IP)."""
    return request.remote_addr or "unknown"
