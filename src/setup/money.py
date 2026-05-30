"""Money conversion helpers: the DB stores all money as integer cents.

Routes convert dollars -> cents on write with :func:`to_cents`, and cents ->
dollars on read with :func:`from_cents` / :func:`rows_money_to_dollars`, so
templates and aggregates always work in dollars.

``budget_alert_log.threshold`` is a percentage, not money, and is deliberately
excluded from :data:`MONEY_COLUMNS`.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

# Column names (across all tables) that hold money as integer cents.
MONEY_COLUMNS: frozenset[str] = frozenset(
    {"price", "price_sgd", "ori_price", "amount", "ori_amount", "monthly_amount"}
)


def to_cents(value: float | int | str) -> int:
    """Convert a dollar amount to integer cents, rounding half-up to the cent."""
    return int(Decimal(str(value)).scaleb(2).to_integral_value(rounding=ROUND_HALF_UP))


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
