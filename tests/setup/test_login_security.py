"""Unit tests for login hardening helpers."""

import threading

import pytest

from setup.login_security import LoginRateLimiter, is_safe_next_url, safe_next_url


@pytest.mark.parametrize(
    "target",
    ["/", "/expenses", "/expenses?year=2025&month=05", "/admin/dashboard#top"],
)
def test_safe_next_accepts_local_paths(target):
    """Plain same-origin paths are accepted unchanged."""
    assert is_safe_next_url(target) is True
    assert safe_next_url(target) == target


@pytest.mark.parametrize(
    "target",
    [
        None,
        "",
        "https:evil.com",
        "https://evil.com",
        "//evil.com",
        "/\\evil.com",
        "\\\\evil.com",
        "javascript:alert(1)",
        "evil.com",
        "/\t/evil.com",
        "/\n/evil.com",
    ],
)
def test_safe_next_rejects_external_or_odd_targets(target):
    """Anything that could resolve off-site falls back to the default."""
    assert is_safe_next_url(target) is False
    assert safe_next_url(target) == "/"
    assert safe_next_url(target, default="") == ""


class _FakeClock:
    """Manually advanced clock for deterministic window tests."""

    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_limiter_blocks_after_max_failures():
    """The Nth failure inside the window blocks the key."""
    limiter = LoginRateLimiter(max_failures=3, window_seconds=60, clock=_FakeClock())
    for _ in range(2):
        limiter.record_failure("1.2.3.4")
        assert limiter.is_blocked("1.2.3.4") is False
    limiter.record_failure("1.2.3.4")
    assert limiter.is_blocked("1.2.3.4") is True
    assert limiter.is_blocked("5.6.7.8") is False


def test_limiter_window_expires():
    """Failures older than the window no longer count."""
    clock = _FakeClock()
    limiter = LoginRateLimiter(max_failures=2, window_seconds=60, clock=clock)
    limiter.record_failure("ip")
    limiter.record_failure("ip")
    assert limiter.is_blocked("ip") is True
    clock.now += 61
    assert limiter.is_blocked("ip") is False


def test_limiter_reset_clears_failures():
    """A successful login resets the counter for that key."""
    limiter = LoginRateLimiter(max_failures=2, window_seconds=60, clock=_FakeClock())
    limiter.record_failure("ip")
    limiter.record_failure("ip")
    limiter.reset("ip")
    assert limiter.is_blocked("ip") is False


def test_limiter_is_thread_safe():
    """Concurrent failures are all counted."""
    limiter = LoginRateLimiter(max_failures=10_000, window_seconds=60)

    def worker():
        for _ in range(200):
            limiter.record_failure("ip")

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(limiter._failures["ip"]) == 1600  # pylint: disable=protected-access


def test_limiter_caps_tracked_keys(monkeypatch):
    """The number of tracked keys is bounded."""
    monkeypatch.setattr("setup.login_security._MAX_TRACKED_KEYS", 3)
    limiter = LoginRateLimiter(max_failures=5, window_seconds=60, clock=_FakeClock())
    for i in range(10):
        limiter.record_failure(f"ip{i}")
    assert len(limiter._failures) == 3  # pylint: disable=protected-access
    assert "ip9" in limiter._failures  # pylint: disable=protected-access
