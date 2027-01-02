"""One-off expenses. An expense belongs to the year of its ``date``.

All reads return dollars; all writes take dollars. Reads see live rows only
(``deleted_at IS NULL``); :func:`delete_expense` soft-deletes. The single edit path,
:func:`edit_expense`, is shared by the expense list (``/expense/<id>/edit``)
and the admin grid (``/admin/edit_table``) and enforces one column whitelist,
:data:`EDITABLE_COLUMNS`.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Mapping
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from flask_babel import gettext

from repository import categories as category_repo
from repository.common import (
    LIVE,
    Money,
    check_text_length,
    deleted_stamp,
    live_where,
    year_of,
)
from repository.errors import ConversionFailed, InvalidEdit, RecordNotFound
from setup import setup_stg
from setup.money import from_cents, rows_money_to_dollars, to_cents, to_positive_cents
from setup.setup_db import (
    database_exists,
    get_db,
    month_filter,
    read_db,
    validate_year,
)

# Stored columns in INSERT/UPDATE order (``id`` excluded).
COLUMNS = ("date", "category", "item", "location", "price", "currency", "price_sgd")

# The one whitelist of client-editable columns. price_sgd is derived
# (re-converted whenever price or currency changes) and id is the key.
EDITABLE_COLUMNS: frozenset[str] = frozenset(
    {"date", "category", "item", "location", "price", "currency"}
)
_DERIVED_COLUMNS: frozenset[str] = frozenset({"price_sgd"})
_TEXT_COLUMNS = ("category", "item", "location")

# Columns returned by list reads (the stored columns, not deleted_at).
SELECT_COLUMNS = ("id", *COLUMNS)
_SELECT = ", ".join(SELECT_COLUMNS)

# Id lookups are scoped to the year the client listed the row under.
_IN_YEAR = "strftime('%Y', date) = ?"

# Converts (amount in dollars, currency) to home-currency dollars, or None on failure.
Converter = Callable[[float, str], float | None]


@dataclass
class MonthSummary:
    """One month's one-off expense aggregates (dollars)."""

    total_sgd: float = 0.0
    # (currency, original-currency total, home-currency total)
    by_currency: list[tuple[str, float, float]] = field(default_factory=list)
    # (category, home-currency total), largest first
    by_category: list[tuple[str, float]] = field(default_factory=list)
    # (category, currency, original-currency total, home-currency total)
    by_category_currency: list[tuple[str, str, float, float]] = field(
        default_factory=list
    )


@dataclass(frozen=True)
class EditResult:
    """An edited expense's id and year; ``moved`` when its year changed."""

    id: int
    year: int
    moved: bool


# --- reads --------------------------------------------------------------


def filtered_expenses(
    year: int,
    month: str | None = None,
    category: str | None = None,
    q: str | None = None,
) -> tuple[list[list[Any]], list[str]]:
    """Return (rows, columns) for ``year`` with optional filters, newest first
    (by date, then the most recently added).

    ``q`` matches item or location (LIKE, wildcards escaped). Read-only: with
    no database yet this returns no rows and creates nothing.
    """
    if month:
        cond, value = month_filter(year, month)
        conditions = [cond]
        params: list[str] = [value]
    else:
        conditions = ["strftime('%Y', date) = ?"]
        params = [str(year)]
    conditions.append(LIVE)
    if category:
        conditions.append("category = ?")
        params.append(category)
    if q:
        escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        like_val = f"%{escaped}%"
        conditions.append("(item LIKE ? ESCAPE '\\' OR location LIKE ? ESCAPE '\\')")
        params.extend([like_val, like_val])
    where = " AND ".join(conditions)
    with read_db() as conn:
        cursor = conn.execute(
            f"SELECT {_SELECT} FROM expenses WHERE {where} ORDER BY date DESC, id DESC",
            params,
        )
        columns = [desc[0] for desc in cursor.description]
        rows = rows_money_to_dollars(cursor.fetchall(), columns)
    return rows, columns


def expenses_between(
    year: int, start_date: str, end_date: str
) -> tuple[list[list[Any]], list[str]]:
    """Return (rows, columns) of ``year``'s expenses dated in [start, end]."""
    with read_db() as conn:
        cursor = conn.execute(
            f"SELECT {_SELECT} FROM expenses "
            f"WHERE {live_where('date BETWEEN ? AND ?', _IN_YEAR)} ORDER BY id",
            (start_date, end_date, str(year)),
        )
        columns = [desc[0] for desc in cursor.description]
        rows = rows_money_to_dollars(cursor.fetchall(), columns)
    return rows, columns


def categories(year: int) -> list[str]:
    """Return the distinct categories used by ``year``'s expenses, sorted."""
    with read_db() as conn:
        return [
            r[0]
            for r in conn.execute(
                "SELECT DISTINCT category FROM expenses "
                f"WHERE {live_where(_IN_YEAR)} ORDER BY category",
                (str(year),),
            )
        ]


def month_summary(year: int, month: int | str) -> MonthSummary:
    """Aggregate one month's expenses (filtered on year *and* month)."""
    cond, key = _live_month(year, month)
    with read_db() as conn:
        total = conn.execute(
            f"SELECT SUM(price_sgd) FROM expenses WHERE {cond}", (key,)
        ).fetchone()[0]
        by_currency = conn.execute(
            "SELECT currency, SUM(price), SUM(price_sgd) FROM expenses "
            f"WHERE {cond} GROUP BY currency",
            (key,),
        ).fetchall()
        by_cat_cur = conn.execute(
            "SELECT category, currency, SUM(price), SUM(price_sgd) FROM expenses "
            f"WHERE {cond} GROUP BY category, currency",
            (key,),
        ).fetchall()
        by_category = _category_totals(conn, cond, key)
    return MonthSummary(
        total_sgd=from_cents(total),
        by_currency=[
            (cur, from_cents(osum), from_cents(ssum)) for cur, osum, ssum in by_currency
        ],
        by_category=by_category,
        by_category_currency=[
            (cat, cur, from_cents(osum), from_cents(ssum))
            for cat, cur, osum, ssum in by_cat_cur
        ],
    )


def category_totals(year: int, month: int | str) -> list[tuple[str, float]]:
    """Return (category, home-currency total) for one month, largest first."""
    cond, key = _live_month(year, month)
    with read_db() as conn:
        return _category_totals(conn, cond, key)


def _category_totals(
    conn: sqlite3.Connection, cond: str, key: str
) -> list[tuple[str, float]]:
    rows = conn.execute(
        f"SELECT category, SUM(price_sgd) FROM expenses WHERE {cond} "
        "GROUP BY category ORDER BY SUM(price_sgd) DESC",
        (key,),
    ).fetchall()
    return [(cat, from_cents(ssum)) for cat, ssum in rows]


def daily_totals(year: int, month: int | str) -> list[tuple[int, float]]:
    """Return (day of month, home-currency total) for each day with spending."""
    cond, key = _live_month(year, month)
    with read_db() as conn:
        rows = conn.execute(
            "SELECT strftime('%d', date) AS day, SUM(price_sgd) "
            f"FROM expenses WHERE {cond} GROUP BY day",
            (key,),
        ).fetchall()
    return [(int(day), from_cents(total)) for day, total in rows]


def monthly_totals(year: int) -> list[tuple[int, float]]:
    """Return (month number, home-currency total) for each month with spending."""
    with read_db() as conn:
        rows = conn.execute(
            "SELECT strftime('%m', date) AS month, SUM(price_sgd) "
            f"FROM expenses WHERE {live_where(_IN_YEAR)} GROUP BY month",
            (str(year),),
        ).fetchall()
    return [(int(month), from_cents(total)) for month, total in rows]


def range_daily_totals(start_date: str, end_date: str) -> list[tuple[str, float]]:
    """Return (date, home-currency total) per day in [start, end] (read-only)."""
    with read_db() as conn:
        rows = conn.execute(
            "SELECT date, SUM(price_sgd) FROM expenses "
            f"WHERE {live_where('date BETWEEN ? AND ?')} GROUP BY date ORDER BY date",
            (start_date, end_date),
        ).fetchall()
    return [(day, from_cents(cents)) for day, cents in rows]


# --- writes -------------------------------------------------------------


def add_expense(
    date: str,
    category: str,
    item: str,
    location: str,
    price: Money,
    currency: str,
    price_sgd: Money,
) -> EditResult:
    """Insert an expense; return its id and year (the year of ``date``)."""
    year = year_of(date)
    values = (
        date,
        category,
        item,
        location,
        to_cents(price),
        currency,
        to_cents(price_sgd),
    )
    with closing(get_db()) as conn:
        new_id = _insert(conn, values)
        conn.commit()
    return EditResult(id=new_id, year=year, moved=False)


def delete_expense(year: int, expense_id: int) -> bool:
    """Soft-delete ``year``'s expense ``expense_id`` (set ``deleted_at``).

    Returns False if there is no such live row. Undo with
    :func:`repository.trash.restore`.
    """
    if not database_exists():
        return False
    with closing(get_db()) as conn:
        cursor = conn.execute(
            f"UPDATE expenses SET deleted_at = ? WHERE id = ? AND "
            f"{live_where(_IN_YEAR)}",
            (deleted_stamp(), expense_id, str(year)),
        )
        if cursor.rowcount == 0:
            return False
        conn.commit()
    return True


def parse_edit_fields(data: Mapping[str, Any]) -> dict[str, Any]:
    """Return the requested edits as {column: value}, validating column names.

    Accepts either ``{"fields": {...}}`` (one atomic edit of several columns)
    or the single-field ``{"column": ..., "value": ...}`` form. Raises
    InvalidEdit for an empty edit or a column outside :data:`EDITABLE_COLUMNS`.
    """
    fields = data.get("fields")
    if fields is None:
        fields = {data.get("column"): data.get("value")}
    if not isinstance(fields, dict) or not fields:
        raise InvalidEdit(gettext("Nothing to edit."))
    for column in fields:
        if column in _DERIVED_COLUMNS:
            raise InvalidEdit(
                gettext(
                    "price_sgd is derived from price and currency and cannot be edited."
                )
            )
        if column not in EDITABLE_COLUMNS:
            raise InvalidEdit(gettext("Invalid column name."))
    return dict(fields)


def edit_expense(
    year: int,
    expense_id: int,
    fields: Mapping[str, Any],
    convert: Converter | None = None,
) -> EditResult:
    """Apply ``fields`` to ``year``'s expense ``expense_id``, keeping it consistent.

    - Only :data:`EDITABLE_COLUMNS` may change; text is stripped, a changed
      category must be listed (:func:`repository.categories.canonical`), the date is
      normalised to YYYY-MM-DD, price must be > 0, currency must be ISO 4217.
    - Changing price or currency re-runs conversion (``convert``, default
      :func:`setup.setup_stg.to_sgd`) and updates price_sgd with them.
    - Changing the date into another year is a plain UPDATE: the id stays,
      and the result's ``year``/``moved`` tell the client where it now lists.

    Raises RecordNotFound, InvalidEdit or ConversionFailed.
    """
    fields = parse_edit_fields({"fields": dict(fields)})
    if not database_exists():
        raise RecordNotFound(expense_id)
    with closing(get_db()) as conn:
        row = conn.execute(
            f"SELECT {', '.join(COLUMNS)} FROM expenses "
            f"WHERE id = ? AND {live_where(_IN_YEAR)}",
            (expense_id, str(year)),
        ).fetchone()
    if row is None:
        raise RecordNotFound(expense_id)
    current = dict(zip(COLUMNS, row))

    new = dict(current)
    for column in _TEXT_COLUMNS:
        if column in fields:
            new[column] = str(fields[column] or "").strip()
    # Length is checked only on a change, so an old long value can stay.
    check_text_length(
        **{
            c: new[c]
            for c in ("item", "location")
            if new[c] != str(current[c] or "").strip()
        }
    )
    if new["category"] != str(current["category"] or "").strip():
        # A changed category must be a listed one (stored spelling); an
        # unchanged one is kept as it is.
        new["category"] = category_repo.canonical(new["category"])
    target_year = year
    if "date" in fields:
        new_date = _parse_date(fields["date"])
        new["date"] = new_date.strftime("%Y-%m-%d")
        target_year = _parse_year(new_date.year)
    if "currency" in fields:
        currency = str(fields["currency"] or "").strip()
        if not setup_stg.is_supported_currency(currency):
            raise InvalidEdit(
                gettext("Unsupported currency code: %(code)s", code=currency)
            )
        new["currency"] = currency
    if "price" in fields:
        new["price"] = _parse_price(fields["price"])

    if new["price"] != current["price"] or new["currency"] != current["currency"]:
        converter = convert if convert is not None else setup_stg.to_sgd
        price_sgd = converter(from_cents(new["price"]), new["currency"])
        if price_sgd is None:
            raise ConversionFailed(new["currency"])
        new["price_sgd"] = to_cents(price_sgd)

    values = tuple(new[c] for c in COLUMNS)
    with closing(get_db()) as conn:
        cursor = conn.execute(
            f"UPDATE expenses SET {', '.join(f'{c} = ?' for c in COLUMNS)} "
            f"WHERE id = ? AND {LIVE}",
            (*values, expense_id),
        )
        if cursor.rowcount == 0:  # deleted since it was read
            raise RecordNotFound(expense_id)
        conn.commit()
    return EditResult(id=expense_id, year=target_year, moved=target_year != year)


def _live_month(year: int, month: int | str) -> tuple[str, str]:
    """:func:`setup.setup_db.month_filter` plus the soft-delete filter."""
    cond, key = month_filter(year, month)
    return live_where(cond), key


def _insert(conn: sqlite3.Connection, values: tuple[Any, ...]) -> int:
    cursor = conn.execute(
        f"INSERT INTO expenses ({', '.join(COLUMNS)}) "
        f"VALUES ({', '.join('?' for _ in COLUMNS)})",
        values,
    )
    assert cursor.lastrowid is not None
    return cursor.lastrowid


def _parse_date(value: Any) -> datetime:
    try:
        return datetime.strptime(str(value), "%Y-%m-%d")
    except (TypeError, ValueError):
        raise InvalidEdit(gettext("Invalid date; expected YYYY-MM-DD.")) from None


def _parse_year(value: Any) -> int:
    try:
        return validate_year(value)
    except ValueError as exc:
        raise InvalidEdit(str(exc)) from None


def _parse_price(value: Any) -> int:
    try:
        return to_positive_cents(value)
    except ValueError:
        raise InvalidEdit(
            gettext("Price must be a number greater than zero.")
        ) from None
