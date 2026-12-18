"""Login hardening helpers: safe post-login redirect targets."""

from __future__ import annotations

from urllib.parse import urlparse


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


def safe_next_url(target: str | None, default: str = "/") -> str:
    """Return *target* if it is a safe local path, otherwise *default*."""
    return target if target is not None and is_safe_next_url(target) else default
