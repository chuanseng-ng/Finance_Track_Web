"""Tests for the budget-alert email sender."""

from unittest.mock import MagicMock, patch

from setup.notify import send_budget_alert_email

_ALERT = {"category": "Food", "spent": 95.0, "budget": 100.0, "pct": 95.0}


def test_send_returns_false_without_alerts():
    """No alerts means nothing to send."""
    assert send_budget_alert_email([]) is False


@patch("setup.notify.get_smtp_config", return_value=None)
def test_send_returns_false_when_smtp_disabled(mock_cfg):
    """Email is a no-op when SMTP is not configured."""
    assert send_budget_alert_email([_ALERT]) is False


@patch("setup.notify.smtplib.SMTP")
@patch("setup.notify.get_smtp_config")
def test_send_success(mock_cfg, mock_smtp_cls):
    """A configured SMTP server is contacted and the message is sent."""
    mock_cfg.return_value = {
        "host": "smtp.example.com",
        "port": 587,
        "user": "user@example.com",
        "password": "secret",
        "from_addr": "alerts@example.com",
        "to_addr": "me@example.com",
    }
    server = MagicMock()
    server.has_extn.return_value = True
    mock_smtp_cls.return_value.__enter__.return_value = server

    assert send_budget_alert_email([_ALERT]) is True
    server.starttls.assert_called_once()
    server.login.assert_called_once_with("user@example.com", "secret")
    server.send_message.assert_called_once()


@patch("setup.notify.smtplib.SMTP", side_effect=OSError("connection refused"))
@patch("setup.notify.get_smtp_config")
def test_send_swallows_errors(mock_cfg, mock_smtp_cls):
    """Send failures are logged and reported as False, never raised."""
    mock_cfg.return_value = {
        "host": "smtp.example.com",
        "port": 587,
        "user": "",
        "password": "",
        "from_addr": "alerts@example.com",
        "to_addr": "me@example.com",
    }
    assert send_budget_alert_email([_ALERT]) is False
