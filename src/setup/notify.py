"""Email notifications for budget alerts (stdlib SMTP, best-effort)."""

from __future__ import annotations

import logging
import smtplib
import ssl
from email.message import EmailMessage
from typing import Any

from flask_babel import gettext, ngettext

from setup.home_currency import home_currency
from setup.setup_stg import get_smtp_config

logger = logging.getLogger(__name__)

# Implicit-TLS SMTP port (SMTPS); every other port must upgrade via STARTTLS.
SMTPS_PORT = 465
# Keep short: the send runs inside the dashboard request.
SMTP_TIMEOUT_SECONDS = 10


class StartTLSUnavailableError(smtplib.SMTPException):
    """The server did not offer STARTTLS, so we refuse to continue in plaintext."""


def _open_secure_connection(host: str, port: int) -> smtplib.SMTP:
    """Return an SMTP connection that is TLS-encrypted with a verified certificate.

    Port 465 uses implicit TLS (SMTP_SSL). Any other port must support STARTTLS;
    if it does not, StartTLSUnavailableError is raised so credentials and alert
    contents are never sent in cleartext.
    """
    context = ssl.create_default_context()
    if port == SMTPS_PORT:
        return smtplib.SMTP_SSL(
            host, port, timeout=SMTP_TIMEOUT_SECONDS, context=context
        )

    server = smtplib.SMTP(host, port, timeout=SMTP_TIMEOUT_SECONDS)
    try:
        server.ehlo()
        if not server.has_extn("starttls"):
            raise StartTLSUnavailableError(
                f"SMTP server {host}:{port} does not offer STARTTLS; "
                "refusing to send over plaintext"
            )
        server.starttls(context=context)
        server.ehlo()
    except BaseException:
        server.close()
        raise
    return server


def _format_alert_line(alert: dict[str, Any]) -> str:
    """Render a single alert as 'Category: spent / budget CUR (pct%)'."""
    return (
        f"{alert['category']}: {alert['spent']:.2f} / {alert['budget']:.2f} "
        f"{home_currency()} ({alert['pct']:.1f}%)"
    )


def send_budget_alert_email(alerts: list[dict[str, Any]]) -> bool:
    """Send a budget-alert email if SMTP is configured.

    Returns True when an email was sent, False when email is disabled, there is
    nothing to send, or sending failed. Never raises: email problems must not
    break the dashboard.
    """
    if not alerts:
        return False

    smtp = get_smtp_config()
    if smtp is None:
        return False

    lines = "\n".join(_format_alert_line(a) for a in alerts)
    body = (
        gettext(
            "The following budget categories have crossed their alert threshold "
            "this month:"
        )
        + f"\n\n{lines}\n"
    )

    message = EmailMessage()
    message["Subject"] = ngettext(
        "Budget alert: %(num)s category over threshold",
        "Budget alert: %(num)s categories over threshold",
        len(alerts),
    )
    message["From"] = smtp["from_addr"]
    message["To"] = smtp["to_addr"]
    message.set_content(body)

    try:
        with _open_secure_connection(smtp["host"], int(smtp["port"])) as server:
            if smtp["user"]:
                server.login(smtp["user"], smtp["password"])
            server.send_message(message)
        return True
    except (OSError, smtplib.SMTPException):
        logger.exception("Failed to send budget alert email")
        return False
