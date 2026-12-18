"""Unit tests for login hardening helpers."""

import pytest

from setup.login_security import is_safe_next_url, safe_next_url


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
