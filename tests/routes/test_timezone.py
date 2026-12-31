"""The app's "today" follows the user's time zone, not the server's UTC clock."""

from datetime import datetime, timezone

import pytest

from setup import clock

# New Year's Eve 17:26 UTC: already 1 January 2027 in Singapore.
NEW_YEAR_UTC = datetime(2026, 12, 31, 17, 26, tzinfo=timezone.utc)


@pytest.fixture
def system_clock(monkeypatch):
    """Override the suite-wide fixture: the server clock reads UTC New Year's Eve."""
    monkeypatch.delenv(clock.ENV_TIMEZONE, raising=False)
    monkeypatch.setattr(clock, "_utc_now", lambda: NEW_YEAR_UTC)


def test_dashboard_shows_january_in_singapore(logged_in_client):
    html = logged_in_client.get("/").get_data(as_text=True)
    assert "January 2027" in html
    assert "December 2026" not in html


def test_january_is_not_a_future_month(logged_in_client):
    assert logged_in_client.get("/?month=2027-01").status_code == 200


def test_browser_time_zone_cookie(logged_in_client):
    logged_in_client.set_cookie(clock.COOKIE_NAME, "Europe/London")
    html = logged_in_client.get("/").get_data(as_text=True)
    assert "December 2026" in html


def test_admin_dashboard_names_the_zone(admin_client):
    html = admin_client.get("/admin/dashboard").get_data(as_text=True)
    assert "Asia/Singapore" in html
    assert "(default)" in html
