"""Tests for the budget-alert email sender."""

import smtplib
import ssl
from unittest.mock import MagicMock, patch

import pytest

from setup.notify import send_budget_alert_email

_ALERT = {"category": "Food", "spent": 95.0, "budget": 100.0, "pct": 95.0}


def _cfg(port=587, user="user@example.com", password="secret"):
    return {
        "host": "smtp.example.com",
        "port": port,
        "user": user,
        "password": password,
        "from_addr": "alerts@example.com",
        "to_addr": "me@example.com",
    }


def test_send_returns_false_without_alerts():
    """No alerts means nothing to send."""
    assert send_budget_alert_email([]) is False


@patch("setup.notify.get_smtp_config", return_value=None)
def test_send_returns_false_when_smtp_disabled(mock_cfg):
    """Email is a no-op when SMTP is not configured."""
    assert send_budget_alert_email([_ALERT]) is False


@patch("setup.notify.smtplib.SMTP")
@patch("setup.notify.get_smtp_config")
def test_send_success_starttls(mock_cfg, mock_smtp_cls):
    """Port 587: STARTTLS with a verifying context, then login, then send."""
    mock_cfg.return_value = _cfg()
    server = MagicMock()
    server.has_extn.return_value = True
    mock_smtp_cls.return_value = server
    server.__enter__.return_value = server

    assert send_budget_alert_email([_ALERT]) is True
    mock_smtp_cls.assert_called_once_with("smtp.example.com", 587, timeout=10)
    server.starttls.assert_called_once()
    context = server.starttls.call_args.kwargs["context"]
    assert isinstance(context, ssl.SSLContext)
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname is True
    server.login.assert_called_once_with("user@example.com", "secret")
    server.send_message.assert_called_once()
    # login must happen only after the TLS upgrade
    names = [c[0] for c in server.method_calls]
    assert names.index("starttls") < names.index("login")


@patch("setup.notify.smtplib.SMTP")
@patch("setup.notify.smtplib.SMTP_SSL")
@patch("setup.notify.get_smtp_config")
def test_send_port_465_uses_implicit_tls(mock_cfg, mock_ssl_cls, mock_smtp_cls):
    """Port 465 connects with SMTP_SSL and a verifying context."""
    mock_cfg.return_value = _cfg(port=465)
    server = MagicMock()
    mock_ssl_cls.return_value = server
    server.__enter__.return_value = server

    assert send_budget_alert_email([_ALERT]) is True
    mock_smtp_cls.assert_not_called()
    args, kwargs = mock_ssl_cls.call_args
    assert args == ("smtp.example.com", 465)
    assert kwargs["timeout"] == 10
    assert kwargs["context"].verify_mode == ssl.CERT_REQUIRED
    server.starttls.assert_not_called()
    server.login.assert_called_once_with("user@example.com", "secret")
    server.send_message.assert_called_once()


@pytest.mark.parametrize("user", ["user@example.com", ""])
@patch("setup.notify.smtplib.SMTP")
@patch("setup.notify.get_smtp_config")
def test_send_refuses_plaintext_without_starttls(mock_cfg, mock_smtp_cls, user, caplog):
    """No STARTTLS: never log in or send in cleartext; log and return False."""
    mock_cfg.return_value = _cfg(user=user)
    server = MagicMock()
    server.has_extn.return_value = False
    mock_smtp_cls.return_value = server

    with caplog.at_level("ERROR"):
        assert send_budget_alert_email([_ALERT]) is False
    server.login.assert_not_called()
    server.send_message.assert_not_called()
    server.close.assert_called_once()
    assert "STARTTLS" in caplog.text


@patch("setup.notify.smtplib.SMTP")
@patch("setup.notify.get_smtp_config")
def test_send_tls_failure_is_swallowed(mock_cfg, mock_smtp_cls):
    """A certificate/handshake failure is logged, connection closed, no login."""
    mock_cfg.return_value = _cfg()
    server = MagicMock()
    server.has_extn.return_value = True
    server.starttls.side_effect = ssl.SSLCertVerificationError("bad cert")
    mock_smtp_cls.return_value = server

    assert send_budget_alert_email([_ALERT]) is False
    server.login.assert_not_called()
    server.close.assert_called_once()


@patch("setup.notify.smtplib.SMTP")
@patch("setup.notify.get_smtp_config")
def test_send_auth_failure_is_swallowed(mock_cfg, mock_smtp_cls):
    """SMTP auth errors are reported as False."""
    mock_cfg.return_value = _cfg()
    server = MagicMock()
    server.has_extn.return_value = True
    server.login.side_effect = smtplib.SMTPAuthenticationError(535, b"nope")
    mock_smtp_cls.return_value = server
    server.__enter__.return_value = server

    assert send_budget_alert_email([_ALERT]) is False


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
