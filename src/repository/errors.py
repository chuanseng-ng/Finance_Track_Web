"""Exceptions raised by repository functions; routes map them to HTTP codes."""

from __future__ import annotations

from flask_babel import gettext


class RecordNotFound(LookupError):
    """The row does not exist, or is not in the given year (404)."""


class InvalidEdit(ValueError):
    """The requested change is invalid; the message is safe to show (400)."""


class ConversionFailed(RuntimeError):
    """Currency conversion to the home currency failed (502)."""

    def __init__(self, currency: str) -> None:
        super().__init__(
            gettext(
                "Currency conversion failed for '%(code)s'. "
                "Check the currency code or try again later.",
                code=currency,
            )
        )
        self.currency = currency
