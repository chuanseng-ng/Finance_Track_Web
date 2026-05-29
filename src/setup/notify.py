"""Email notifications for budget alerts (stdlib SMTP, best-effort)."""

from __future__ import annotations

import logging
import smtplib
from email.message import EmailMessage
from typing import Any

from setup.setup_stg import get_smtp_config


def _format_alert_line(alert: dict[str, Any]) -> str:
    """Render a single alert as 'Category: spent / budget SGD (pct%)'."""
    return (
        f"{alert['category']}: {alert['spent']:.2f} / {alert['budget']:.2f} "
        f"SGD ({alert['pct']:.1f}%)"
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
        "The following budget categories have crossed their alert threshold "
        "this month:\n\n"
        f"{lines}\n"
    )

    message = EmailMessage()
    message["Subject"] = f"Budget alert: {len(alerts)} category over threshold"
    message["From"] = smtp["from_addr"]
    message["To"] = smtp["to_addr"]
    message.set_content(body)

    try:
        with smtplib.SMTP(smtp["host"], smtp["port"], timeout=10) as server:
            server.ehlo()
            if server.has_extn("starttls"):
                server.starttls()
                server.ehlo()
            if smtp["user"]:
                server.login(smtp["user"], smtp["password"])
            server.send_message(message)
        return True
    except (OSError, smtplib.SMTPException):
        logging.error("Failed to send budget alert email", exc_info=True)
        return False
