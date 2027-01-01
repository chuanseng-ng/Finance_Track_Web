"""Money conversion helpers: the DB stores all money as integer cents.

Routes convert dollars -> cents on write with :func:`to_cents`, and cents ->
dollars on read with :func:`from_cents` / :func:`rows_money_to_dollars`, so
templates and aggregates always work in dollars.

``budget_alert_log.threshold`` is a percentage, not money, and is deliberately
excluded from :data:`MONEY_COLUMNS`.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

# Column names (across all tables) that hold money as integer cents.
MONEY_COLUMNS: frozenset[str] = frozenset(
    {"price", "price_sgd", "ori_price", "amount", "ori_amount", "monthly_amount"}
)


# Largest magnitude that fits a signed 64-bit SQLite INTEGER.
_MAX_CENTS = 2**63 - 1


def to_cents(value: float | int | str) -> int:
    """Convert a dollar amount to integer cents, rounding half-up to the cent.

    Raises ValueError for anything that is not a finite number (``"abc"``,
    ``""``, ``None``, booleans, ``NaN``, ``Infinity``) or that would overflow
    an SQLite INTEGER, so routes can map bad input to a 400.
    """
    if isinstance(value, bool) or value is None:
        raise ValueError(f"Invalid amount: {value!r}")
    try:
        amount = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        raise ValueError(f"Invalid amount: {value!r}") from None
    if not amount.is_finite():
        raise ValueError(f"Invalid amount: {value!r}")
    if amount.adjusted() > 17:  # cheap guard before materialising a huge int
        raise ValueError(f"Amount out of range: {value!r}")
    cents = int(amount.scaleb(2).to_integral_value(rounding=ROUND_HALF_UP))
    if abs(cents) > _MAX_CENTS:
        raise ValueError(f"Amount out of range: {value!r}")
    return cents


def to_positive_cents(value: float | int | str) -> int:
    """Like :func:`to_cents`, but also reject amounts that round to <= 0 cents."""
    cents = to_cents(value)
    if cents <= 0:
        raise ValueError(f"Amount must be greater than zero: {value!r}")
    return cents


def from_cents(cents: int | float | None) -> float:
    """Convert integer cents to a dollar float. ``None`` is treated as zero."""
    return float(Decimal(int(cents or 0)) / 100)


def rows_money_to_dollars(
    rows: Iterable[Sequence[Any]], columns: Sequence[str]
) -> list[list[Any]]:
    """Return rows with every MONEY_COLUMNS value converted cents -> dollars.

    Money columns are located by name via ``columns``; ``None`` values are left
    as ``None`` so legacy/empty cells stay blank rather than rendering as 0.00.
    """
    money_idx = [i for i, col in enumerate(columns) if col in MONEY_COLUMNS]
    out: list[list[Any]] = []
    for row in rows:
        new_row = list(row)
        for i in money_idx:
            if new_row[i] is not None:
                new_row[i] = from_cents(new_row[i])
        out.append(new_row)
    return out


def format_money(value: float | int | None) -> str:
    """Return a dollar amount for display: ``4626.2`` -> ``"4,626.20"``.

    The Jinja filter ``money``. Thousands are grouped so large totals read at
    a glance; ``None`` shows as ``0.00``. Only for display: values that JS or
    a form reads back (``data-*`` attributes, input values) stay plain.
    """
    return f"{value or 0:,.2f}"
