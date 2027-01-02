"""The home currency: what every stored total, budget and chart is counted in.

An admin chooses it once, before the first amount is saved
(``repository.system.set_home_currency``). The ``*_sgd`` columns hold home
currency amounts; their names date from when it was always SGD.
"""

from __future__ import annotations

from flask import g, has_request_context

from setup.setup_db import read_db

HOME_CURRENCY_KEY = "home_currency"
DEFAULT_HOME_CURRENCY = "SGD"


def home_currency() -> str:
    """Return the home currency code, read once per request."""
    if has_request_context() and "home_currency" in g:
        return str(g.home_currency)
    with read_db() as conn:
        row = conn.execute(
            "SELECT value FROM schema_meta WHERE key = ?", (HOME_CURRENCY_KEY,)
        ).fetchone()
    code = str(row[0]) if row else DEFAULT_HOME_CURRENCY
    if has_request_context():
        g.home_currency = code
    return code
