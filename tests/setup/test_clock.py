"""setup/clock.py: "today" in the user's time zone, not the server's."""

from datetime import date, datetime, timezone

import pytest
from flask import Flask

from setup import clock, setup_stg
from setup.config import clear_config_cache

# 2026-12-31 17:26 UTC is already 2027-01-01 01:26 in Singapore.
NEW_YEAR_UTC = datetime(2026, 12, 31, 17, 26, tzinfo=timezone.utc)
PARIS = f"{clock.COOKIE_NAME}=Europe/Paris"


@pytest.fixture
def system_clock():
    """Override the suite-wide fixture: test the real clock here."""


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.delenv(clock.ENV_TIMEZONE, raising=False)
    monkeypatch.setattr(setup_stg, "_CONFIG_PATH", tmp_path / "user_config.yaml")
    monkeypatch.setattr(clock, "_utc_now", lambda: NEW_YEAR_UTC)
    clear_config_cache()
    clock._warned.clear()
    yield tmp_path
    clear_config_cache()


def test_default_is_singapore_not_server_utc():
    assert clock.timezone_info() == {"name": "Asia/Singapore", "source": "default"}
    assert clock.today() == date(2027, 1, 1)
    assert clock.now() == datetime(2027, 1, 1, 1, 26)


def test_env_setting_wins(monkeypatch):
    monkeypatch.setenv(clock.ENV_TIMEZONE, "Europe/London")
    assert clock.timezone_info() == {"name": "Europe/London", "source": "setting"}
    assert clock.today() == date(2026, 12, 31)


def test_yaml_setting(isolated):
    (isolated / "user_config.yaml").write_text("timezone: America/New_York\n")
    assert clock.timezone_info() == {"name": "America/New_York", "source": "setting"}
    assert clock.now() == datetime(2026, 12, 31, 12, 26)


def test_browser_cookie_used_when_not_set():
    app = Flask(__name__)
    with app.test_request_context(headers={"Cookie": PARIS}):
        assert clock.timezone_info() == {"name": "Europe/Paris", "source": "browser"}
        assert clock.now() == datetime(2026, 12, 31, 18, 26)


def test_setting_beats_browser_cookie(monkeypatch):
    monkeypatch.setenv(clock.ENV_TIMEZONE, "UTC")
    app = Flask(__name__)
    with app.test_request_context(headers={"Cookie": PARIS}):
        assert clock.timezone_info()["source"] == "setting"
        assert clock.today() == date(2026, 12, 31)


@pytest.mark.parametrize("value", ["Not/AZone", "../../etc/passwd", "x" * 200, ""])
def test_bad_cookie_is_ignored(value):
    app = Flask(__name__)
    with app.test_request_context(headers={"Cookie": f"{clock.COOKIE_NAME}={value}"}):
        assert clock.timezone_info() == {"name": "Asia/Singapore", "source": "default"}


def test_bad_setting_is_logged_once_and_skipped(monkeypatch, caplog):
    monkeypatch.setenv(clock.ENV_TIMEZONE, "Mars/Olympus")
    assert clock.timezone_info()["source"] == "default"
    clock.timezone_info()
    assert [r.message for r in caplog.records].count(
        "Unknown time zone 'Mars/Olympus' (FINANCE_TIMEZONE / timezone in "
        "user_config.yaml); ignoring it"
    ) == 1


@pytest.mark.parametrize(
    ("value", "shown"),
    [("2026-12-31", "31 Dec"), (date(2027, 1, 5), "5 Jan"), ("", ""), (None, "")],
)
def test_short_date(value, shown):
    assert clock.short_date(value) == shown
