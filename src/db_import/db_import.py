"""Import expenses and recurring payments from the legacy Excel workbooks.

A workbook holds one sheet per month plus, from 2024, a ``Recurring`` sheet.
Each month sheet starts with a category summary block; the expense table sits
below the first row whose column B is blank. That header row can also hold
other tables beside the expense table (a daily-total ``Date`` / ``Total
Spending`` table, and in the 2020-2023 layout a "Recurring Payments" table
with its own ``Category`` .. ``Remarks`` columns), so columns are located by
the *first* occurrence of each header name and every table is read by
position.

The import runs in two steps: ``parse_workbook`` reads every row into plain
records without touching the database, then ``update_database_from_excel``
checks them (a blank Price is an error the caller must resolve, see
``BlankPriceError``) and writes them in one transaction.
"""

from __future__ import annotations

import os
import re
from collections import Counter
from collections.abc import Mapping
from contextlib import closing
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from typing import IO, Any

import pandas as pd

from repository.common import LIVE
from repository.salary import day_before, end_before_next
from repository.system import record_import
from setup.home_currency import home_currency
from setup.migrations import sync_categories
from setup.money import to_cents
from setup.setup_db import get_db

# A Remarks cell such as "316.97 RMB" or "-20 USD" records the original
# foreign-currency amount of a row whose Price is in the home currency.
_FX_REMARK = re.compile(r"^\s*-?(\d+(?:\.\d+)?)\s+([A-Za-z]{3})\b")
# Non-ISO codes used in the workbooks, mapped to the ISO code the
# exchange-rate API and the currency subtotals use.
_CURRENCY_ALIASES = {"RMB": "CNY", "NTD": "TWD"}
# A "-" start month (no known start) falls back to this year when the
# workbook's own year cannot be told from its dates.
_FALLBACK_START_YEAR = 2023
_SKIPPED_SHEETS = ("summary", "template")
_SIDE_COLUMNS = ("Category", "Item", "Location", "Price", "Remarks")

# (year, month, sheet, Excel row, cells) of one side-table row.
_SideRow = tuple[int, int, str, int, dict[str, Any]]


def month_name_to_int(month_name: str) -> int | None:
    """Convert a month name ('Jan', 'Sept', 'September') to 1-12, else None."""
    if not isinstance(month_name, str) or len(month_name.strip()) < 3:
        return None
    name = month_name.strip().lower()
    try:
        month = datetime.strptime(name[:3], "%b").month
    except ValueError:
        return None
    # Accept only real spellings: "Sept"/"September" yes, "Marx" no.
    full = datetime(2000, month, 1).strftime("%B").lower()
    if not (full.startswith(name) or name == "sept"):
        return None
    return month


def merge_start_date(row: Any, default_year: int | None = None) -> str | None:
    """Merge 'Start Month' and 'Start Year' into a YYYY-MM-01 start date.

    A "-" month means no known start: the row counts from January of
    *default_year* (the workbook's year), or of 2023 when that is unknown.
    """
    try:
        if _is_dash(row["Start Month"]):
            return f"{default_year or _FALLBACK_START_YEAR}-01-01"
        month_int = month_name_to_int(row["Start Month"])
        if month_int is None:
            return None
        year: Any = default_year if _is_dash(row["Start Year"]) else row["Start Year"]
        return f"{int(year)}-{month_int:02d}-01"
    except (ValueError, TypeError, KeyError):
        return None


def merge_end_date(row: Any) -> str | None:
    """Merge 'End Month' and 'End Year' into 'End Date'; return '' when no end date."""
    try:
        if _is_dash(row["End Month"]):
            return ""
        month_int = month_name_to_int(row["End Month"])
        if month_int is None:
            return None
        return f"{int(row['End Year'])}-{month_int:02d}-01"
    except (ValueError, TypeError, KeyError):
        return None


def to_iso_date(value: Any) -> str | None:
    """Normalise an Excel date cell (Timestamp, datetime or text) to YYYY-MM-DD.

    Returns None for blank or unparseable cells.
    """
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.strftime("%Y-%m-%d")
    try:
        if pd.isna(value):
            return None
        parsed = pd.Timestamp(str(value).strip())
    except (ValueError, TypeError):
        return None
    if pd.isna(parsed):
        return None
    return str(parsed.strftime("%Y-%m-%d"))


def parse_fx_remark(remark: Any) -> tuple[float, str] | None:
    """Return (amount, ISO currency) from a remark like '316.97 RMB', else None."""
    if _blank(remark):
        return None
    match = _FX_REMARK.match(str(remark))
    if not match:
        return None
    code = match.group(2).upper()
    return float(match.group(1)), _CURRENCY_ALIASES.get(code, code)


ExcelSource = str | os.PathLike[str] | IO[bytes]
# (sheet name, Excel row number) -> home-currency price entered by the user.
PriceOverrides = Mapping[tuple[str, int], float | int | str]


@dataclass(frozen=True)
class ExpenseRecord:
    """One row of a month sheet's expense table."""

    sheet: str
    row: int  # Excel row number (1-based), for error messages
    date: str | None
    category: Any
    item: Any
    location: Any
    price: float | None  # home currency, as entered (sign kept); None when blank
    raw_price: Any
    remarks: Any


@dataclass(frozen=True)
class RecurringRecord:
    """One recurring payment: a Recurring-sheet row or a side-table run."""

    sheet: str
    row: int
    category: Any
    item: Any
    location: Any
    price: float | None  # monthly home-currency amount; None when blank
    raw_price: Any
    start_date: str | None
    end_date: str | None  # '' = open-ended
    remarks: Any


@dataclass(frozen=True)
class BlankPrice:
    """A row whose Price cell is blank or not a number."""

    sheet: str
    row: int
    kind: str  # "expense" or "recurring"
    date: str | None
    category: str
    item: str
    location: str
    value: str  # the cell's text ('' when blank)


@dataclass
class ParsedWorkbook:
    """Every importable row of a workbook."""

    expenses: list[ExpenseRecord] = field(default_factory=list)
    recurring: list[RecurringRecord] = field(default_factory=list)

    @property
    def blank_prices(self) -> list[BlankPrice]:
        """Rows that cannot be imported until their price is filled in."""
        found = [
            _blank_price("expense", e, e.date) for e in self.expenses if e.price is None
        ]
        found += [
            _blank_price("recurring", r, r.start_date)
            for r in self.recurring
            if r.price is None
        ]
        return found


def _blank_price(
    kind: str, record: ExpenseRecord | RecurringRecord, when: str | None
) -> BlankPrice:
    return BlankPrice(
        sheet=record.sheet,
        row=record.row,
        kind=kind,
        date=when,
        category=_text(record.category),
        item=_text(record.item),
        location=_text(record.location),
        value=_text(record.raw_price),
    )


class BlankPriceError(ValueError):
    """Raised when rows have a blank or non-numeric Price; nothing is imported."""

    def __init__(self, rows: list[BlankPrice]) -> None:
        self.rows = rows
        super().__init__(f"{len(rows)} row(s) have no price")


def parse_workbook(source: ExcelSource) -> ParsedWorkbook:
    """Read every importable row of *source* without touching the database."""
    with pd.ExcelFile(source, engine="openpyxl") as excel_data:
        return _parse(excel_data)


def find_blank_prices(source: ExcelSource) -> list[BlankPrice]:
    """Return the rows of *source* whose Price is blank or not a number."""
    return parse_workbook(source).blank_prices


def _row_count(cursor: Any) -> int:
    count: int = cursor.execute(
        "SELECT (SELECT COUNT(*) FROM expenses) + (SELECT COUNT(*) FROM salary)"
        " + (SELECT COUNT(*) FROM recurring_expenses)"
    ).fetchone()[0]
    return count


def update_database_from_excel(
    source: ExcelSource, price_overrides: PriceOverrides | None = None
) -> int:
    """
    Update the database with data from an Excel workbook; return rows added.

    Rows with a blank or non-numeric Price raise ``BlankPriceError`` before
    anything is written, unless *price_overrides* supplies a home-currency price for
    each of them, keyed by (sheet name, Excel row number).

    The whole import runs in one transaction: any error rolls back every row
    inserted so far and is re-raised.

    Dedupe rules (only live rows count, so a deleted row is imported again):
    - expenses: date, category, item, location and home-currency price. A workbook that
      lists the same purchase n times imports it n times; importing the
      workbook again adds nothing.
    - recurring: category, item, location, monthly home-currency price and currency.
      A row whose months an existing row already covers is skipped; an
      existing bounded row that ends on or after the month before the new row
      starts is extended instead of adding a second row. This merges the
      month-by-month runs of the 2020-2023 side tables and the open-ended
      rows each later workbook lists again. A new price for the same payment
      ends the open-ended row an earlier import stored, the month before.
    - a recurring row with a positive Price is income and becomes a salary
      period; a new salary closes the one before it, as in the app.

    Args:
        source: An uploaded file object (preferred) or a path to the workbook.
        price_overrides: home-currency prices for rows whose Price cell is blank.
    """
    book = _apply_overrides(parse_workbook(source), price_overrides or {})
    if blanks := book.blank_prices:
        raise BlankPriceError(blanks)

    with closing(get_db()) as conn:
        try:
            cursor = conn.cursor()
            before = _row_count(cursor)
            _import_recurring(cursor, book.recurring)
            _import_expenses(cursor, book.expenses)
            # The categories the workbook uses join the category list.
            sync_categories(cursor)
            record_import(cursor)
            added = _row_count(cursor) - before
            conn.commit()
            return added
        except Exception:
            conn.rollback()
            raise


# --- parsing ---------------------------------------------------------------


def _parse(excel_data: pd.ExcelFile) -> ParsedWorkbook:
    book = ParsedWorkbook()
    recurring_sheets: list[str] = []
    side_rows: list[_SideRow] = []
    sheet_years: Counter[int] = Counter()
    for sheet_name in excel_data.sheet_names:
        if not isinstance(sheet_name, str):
            continue
        lowered = sheet_name.lower()
        if "recurring" in lowered:
            recurring_sheets.append(sheet_name)
        elif not any(skip in lowered for skip in _SKIPPED_SHEETS):
            frame = pd.read_excel(excel_data, sheet_name=sheet_name, header=None)
            expenses, side = _parse_month(frame, sheet_name)
            book.expenses += expenses
            side_rows += side
            sheet_years.update(_date_years(frame))

    # The expense dates tell the workbook's year; a workbook with no expenses
    # yet (a new year) falls back to the dates of its daily-total table.
    year = _workbook_year(book.expenses) or (
        int(sheet_years.most_common(1)[0][0]) if sheet_years else None
    )
    for sheet_name in recurring_sheets:
        frame = pd.read_excel(excel_data, sheet_name=sheet_name, header=None)
        book.recurring += _parse_recurring_sheet(frame, sheet_name, year)
    book.recurring += _side_runs(side_rows)
    return book


def _parse_month(
    frame: pd.DataFrame, sheet: str
) -> tuple[list[ExpenseRecord], list[_SideRow]]:
    """Read a month sheet's expense table and its recurring side table."""
    header_idx = _month_header_index(frame)
    if header_idx is None:
        return [], []
    columns = _first_columns(frame.iloc[header_idx])
    side = _side_columns(frame.iloc[header_idx], columns["Price"])

    expenses: list[ExpenseRecord] = []
    side_cells: list[tuple[int, dict[str, Any]]] = []
    for idx in range(header_idx + 1, len(frame)):
        cells = frame.iloc[idx]
        values = {name: _cell(cells, col) for name, col in columns.items()}
        if any(
            not _blank(values.get(k)) for k in ("Category", "Item", "Location", "Price")
        ):
            expenses.append(
                ExpenseRecord(
                    sheet=sheet,
                    row=idx + 1,
                    date=to_iso_date(values.get("Date")),
                    category=_clean(values.get("Category")),
                    item=_clean(values.get("Item")),
                    location=_clean(values.get("Location")),
                    price=_number(values.get("Price")),
                    raw_price=values.get("Price"),
                    remarks=_clean(values.get("Remarks")),
                )
            )
        if side:
            row = {name: _cell(cells, col) for name, col in side.items()}
            if any(not _blank(row.get(k)) for k in ("Category", "Item", "Price")):
                side_cells.append((idx + 1, row))

    month = _sheet_month(frame, sheet, expenses) if side_cells else None
    if month is None:
        return expenses, []
    year, month_num = month
    return expenses, [(year, month_num, sheet, row, cells) for row, cells in side_cells]


def _month_header_index(frame: pd.DataFrame) -> int | None:
    """Index of the expense table's header row, below the summary block."""
    if frame.shape[1] < 2:
        return None
    start = 0
    for idx in range(len(frame)):
        if _blank(frame.iat[idx, 1]):
            start = idx + 1
            break
    for idx in range(start, len(frame)):
        names = {_text(v) for v in frame.iloc[idx]}
        if "Price" in names and ("Date" in names or "Category" in names):
            return idx
    return None


def _first_columns(header: pd.Series) -> dict[str, int]:
    """Map each header name to the position of its first occurrence."""
    columns: dict[str, int] = {}
    for pos, value in enumerate(header):
        name = _text(value)
        if name and name not in columns:
            columns[name] = pos
    return columns


def _side_columns(header: pd.Series, main_price: int) -> dict[str, int]:
    """Columns of a 2020-2023 'Recurring Payments' table right of the main one."""
    found: dict[str, int] = {}
    for pos in range(main_price + 1, len(header)):
        name = _text(header.iloc[pos])
        if name in _SIDE_COLUMNS and name not in found:
            if name == "Category" or "Category" in found:
                found[name] = pos
    return found if {"Category", "Item", "Price"} <= found.keys() else {}


def _sheet_month(
    frame: pd.DataFrame, sheet: str, expenses: list[ExpenseRecord]
) -> tuple[int, int] | None:
    """(year, month) a month sheet covers: from its dates, else its name."""
    months = Counter(e.date[:7] for e in expenses if e.date)
    if months:
        year_month = months.most_common(1)[0][0]
        return int(year_month[:4]), int(year_month[5:7])
    label = _text(frame.iat[0, 2]) if frame.shape[1] > 2 else ""
    month = month_name_to_int(label) or month_name_to_int(sheet)
    return None if month is None else (_FALLBACK_START_YEAR, month)


def _date_years(frame: pd.DataFrame) -> Counter[int]:
    """Years of every date cell in a sheet (the daily-total table included)."""
    return Counter(
        value.year
        for column in frame.columns
        for value in frame[column]
        if isinstance(value, (datetime, date))
    )


def _workbook_year(expenses: list[ExpenseRecord]) -> int | None:
    years = Counter(e.date[:4] for e in expenses if e.date)
    return int(years.most_common(1)[0][0]) if years else None


def _recurring_header_index(frame: pd.DataFrame) -> int | None:
    for idx in range(len(frame)):
        names = {_text(v) for v in frame.iloc[idx]}
        if "Category" in names and any(n.startswith("Price") for n in names):
            # Tolerate a repeated header row (pandas-written workbooks).
            nxt = idx + 1
            if nxt < len(frame) and "Category" in {_text(v) for v in frame.iloc[nxt]}:
                return nxt
            return idx
    return None


def _parse_recurring_sheet(
    frame: pd.DataFrame, sheet: str, year: int | None
) -> list[RecurringRecord]:
    """Read the Recurring sheet (2024+): one row per payment."""
    header_idx = _recurring_header_index(frame)
    if header_idx is None:
        return []
    columns = _first_columns(frame.iloc[header_idx])
    # "Price" (2024-2025) or "Price (Month)" (2026+): the monthly home-currency amount.
    price_col = next(col for name, col in columns.items() if name.startswith("Price"))

    records = []
    for idx in range(header_idx + 1, len(frame)):
        cells = frame.iloc[idx]
        values = {name: _cell(cells, col) for name, col in columns.items()}
        if all(_blank(values.get(k)) for k in ("Category", "Item", "Location")):
            continue
        price = _cell(cells, price_col)
        records.append(
            RecurringRecord(
                sheet=sheet,
                row=idx + 1,
                category=_clean(values.get("Category")),
                item=_clean(values.get("Item")),
                location=_clean(values.get("Location")),
                price=_number(price),
                raw_price=price,
                start_date=merge_start_date(values, year),
                end_date=merge_end_date(values),
                remarks=_clean(values.get("Remarks")),
            )
        )
    return records


def _side_runs(rows: list[_SideRow]) -> list[RecurringRecord]:
    """Merge side-table rows into one record per run of consecutive months."""
    runs: dict[tuple[Any, ...], list[_SideRow]] = {}
    blanks: list[RecurringRecord] = []
    for entry in sorted(rows, key=lambda r: (r[0], r[1], r[3])):
        year, month, sheet, row, cells = entry
        price = _number(cells.get("Price"))
        if price is None:
            # Kept apart so the user can fill it in; a one-month run.
            day = f"{year}-{month:02d}-01"
            blanks.append(_side_record(sheet, row, cells, None, day, day))
            continue
        key = (
            _clean(cells.get("Category")),
            _clean(cells.get("Item")),
            _clean(cells.get("Location")),
            to_cents(abs(price)),
            parse_fx_remark(cells.get("Remarks")),
        )
        runs.setdefault(key, []).append(entry)

    records: list[RecurringRecord] = []
    for entries in runs.values():
        run: list[_SideRow] = []
        for entry in entries:
            if run and _month_index(entry) - _month_index(run[-1]) > 1:
                records.append(_run_record(run))
                run = []
            if not run or _month_index(entry) != _month_index(run[-1]):
                run.append(entry)
        records.append(_run_record(run))
    return records + blanks


def _month_index(entry: _SideRow) -> int:
    return entry[0] * 12 + entry[1]


def _run_record(run: list[_SideRow]) -> RecurringRecord:
    first, last = run[0], run[-1]
    start = f"{first[0]}-{first[1]:02d}-01"
    end = f"{last[0]}-{last[1]:02d}-01"
    price = _number(first[4].get("Price"))
    return _side_record(first[2], first[3], first[4], price, start, end)


def _side_record(
    sheet: str,
    row: int,
    cells: dict[str, Any],
    price: float | None,
    start: str,
    end: str,
) -> RecurringRecord:
    return RecurringRecord(
        sheet=sheet,
        row=row,
        category=_clean(cells.get("Category")),
        item=_clean(cells.get("Item")),
        location=_clean(cells.get("Location")),
        price=price,
        raw_price=cells.get("Price"),
        start_date=start,
        end_date=end,
        remarks=_clean(cells.get("Remarks")),
    )


def _apply_overrides(book: ParsedWorkbook, overrides: PriceOverrides) -> ParsedWorkbook:
    """Fill blank prices from *overrides*; a price already in the sheet wins.

    A typed price is an amount spent, so it is stored as spending (negative,
    as in the sheets): a filled-in recurring row never becomes salary.
    """
    if not overrides:
        return book

    def fill(sheet: str, row: int, current: float | None) -> float | None:
        if current is not None or (sheet, row) not in overrides:
            return current
        return -abs(to_cents(overrides[(sheet, row)])) / 100

    return ParsedWorkbook(
        expenses=[
            replace(e, price=fill(e.sheet, e.row, e.price)) for e in book.expenses
        ],
        recurring=[
            replace(r, price=fill(r.sheet, r.row, r.price)) for r in book.recurring
        ],
    )


# --- writing ---------------------------------------------------------------


def _ori_amount(sgd_cents: int, remarks: Any) -> tuple[int, str]:
    """(original amount in cents, currency): from an FX remark, else home."""
    fx = parse_fx_remark(remarks)
    return (to_cents(fx[0]), fx[1]) if fx else (sgd_cents, home_currency())


def _import_expenses(cursor: Any, expenses: list[ExpenseRecord]) -> None:
    """Insert expenses, keeping as many copies of a row as the workbook has."""
    wanted: Counter[tuple[Any, ...]] = Counter()
    original: dict[tuple[Any, ...], tuple[int, str]] = {}
    for record in expenses:
        assert record.price is not None  # checked by the caller
        price_sgd = to_cents(abs(record.price))
        key = (record.date, record.category, record.item, record.location, price_sgd)
        wanted[key] += 1
        original.setdefault(key, _ori_amount(price_sgd, record.remarks))

    for key, count in wanted.items():
        iso_date, category, item, location, price_sgd = key
        # substr() also matches legacy rows stored as 'YYYY-MM-DD HH:MM:SS'.
        cursor.execute(
            "SELECT COUNT(*) FROM expenses WHERE"
            " category IS ? AND item IS ? AND location IS ?"
            " AND substr(date, 1, 10) IS ? AND price_sgd = ?"
            f" AND {LIVE}",
            (category, item, location, iso_date, price_sgd),
        )
        ori_price, currency = original[key]
        for _ in range(count - cursor.fetchone()[0]):
            cursor.execute(
                "INSERT INTO expenses"
                " (date, category, item, location,"
                " price, currency, price_sgd)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (iso_date, category, item, location, ori_price, currency, price_sgd),
            )


def _previous_month(day: str) -> str:
    year, month = int(day[:4]), int(day[5:7])
    year, month = (year - 1, 12) if month == 1 else (year, month - 1)
    return f"{year}-{month:02d}-01"


def _import_recurring(cursor: Any, recurring: list[RecurringRecord]) -> None:
    """Insert recurring payments in date order; positive ones are salary.

    A positive Price in a Recurring sheet or side table is income (the
    workbooks list "Monthly Salary" there), so it becomes a ``salary`` row;
    every other row is a recurring expense.
    """
    touched: set[int] = set()
    for record in sorted(recurring, key=lambda r: (r.start_date or "", r.row)):
        assert record.price is not None  # checked by the caller
        start, end = record.start_date, record.end_date
        if start is None or end is None or (end and end < start):
            raise ValueError(
                f"Sheet {record.sheet!r} row {record.row}: unreadable start or"
                " end month."
            )
        monthly_sgd = to_cents(abs(record.price))
        monthly_ori, currency = _ori_amount(monthly_sgd, record.remarks)
        if record.price > 0:
            _import_salary(cursor, start, end, monthly_sgd, monthly_ori, currency)
        else:
            _import_recurring_expense(
                cursor,
                record,
                (start, end),
                (monthly_sgd, monthly_ori, currency),
                touched,
            )


def _import_recurring_expense(
    cursor: Any,
    record: RecurringRecord,
    span: tuple[str, str],
    amounts: tuple[int, int, str],
    touched: set[int],
) -> None:
    """Insert, extend or skip one recurring expense (see the dedupe rules).

    ``price_sgd`` is the monthly home-currency amount and ``ori_price`` the monthly
    amount in its own currency, the same as rows added in the app. *touched*
    collects the ids this import wrote, so a price change only ever ends a row
    an earlier import stored.
    """
    start, end = span
    monthly_sgd, monthly_ori, currency = amounts
    cursor.execute(
        "SELECT id, start_date, end_date, price_sgd, currency"
        " FROM recurring_expenses WHERE"
        " category IS ? AND item IS ? AND location IS ?"
        f" AND {LIVE} ORDER BY start_date",
        (record.category, record.item, record.location),
    )
    rows = cursor.fetchall()
    for row_id, old_start, old_end, old_sgd, old_currency in rows:
        if (old_sgd, old_currency) != (monthly_sgd, currency) or old_start > start:
            continue
        if old_end == "" or (end and old_end >= end):
            return  # its months are already covered
        if old_end >= _previous_month(start):
            cursor.execute(
                "UPDATE recurring_expenses SET end_date = ? WHERE id = ?",
                (end, row_id),
            )
            touched.add(row_id)
            return

    # A new price for the same payment ends the old open-ended row the month
    # before (a later workbook lists the payment again at its new price).
    for row_id, old_start, old_end, _, _ in rows:
        if old_end == "" and old_start < start and row_id not in touched:
            cursor.execute(
                "UPDATE recurring_expenses SET end_date = ? WHERE id = ?",
                (_previous_month(start), row_id),
            )

    cursor.execute(
        "INSERT INTO recurring_expenses"
        " (start_date, end_date, category, item, location,"
        " ori_price, currency, price_sgd)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            start,
            end,
            record.category,
            record.item,
            record.location,
            monthly_ori,
            currency,
            monthly_sgd,
        ),
    )
    touched.add(cursor.lastrowid)


def _month_end(day: str) -> str:
    """Last day of the month of a YYYY-MM-01 date."""
    year, month = int(day[:4]), int(day[5:7])
    nxt = date(year + month // 12, month % 12 + 1, 1)
    return date.fromordinal(nxt.toordinal() - 1).isoformat()


def _import_salary(
    cursor: Any, start: str, end: str, amount: int, ori_amount: int, currency: str
) -> None:
    """Add a salary period, one salary at a time as in the app.

    Salary rows end on a real day: a bounded period ends on the last day of
    its end month, and a new salary closes the one before it the day before.
    """
    # An older workbook imported after a newer one must not run into the
    # salaries already recorded after it.
    end_day = end_before_next(cursor, start, _month_end(end) if end else "")
    previous_day = day_before(start)
    cursor.execute(
        "SELECT id, start_date, end_date FROM salary"
        " WHERE amount = ? AND currency IS ? ORDER BY start_date",
        (amount, currency),
    )
    for row_id, old_start, old_end in cursor.fetchall():
        if old_start > start:
            continue
        if old_end == "" or (end_day and old_end >= end_day):
            return  # already recorded
        if old_end >= previous_day:
            cursor.execute(
                "UPDATE salary SET end_date = ? WHERE id = ?", (end_day, row_id)
            )
            return
    cursor.execute(
        "UPDATE salary SET end_date = ?"
        " WHERE start_date < ? AND (end_date = '' OR end_date >= ?)",
        (previous_day, start, start),
    )
    cursor.execute(
        "INSERT INTO salary (start_date, end_date, amount, ori_amount, currency)"
        " VALUES (?, ?, ?, ?, ?)",
        (start, end_day, amount, ori_amount, currency),
    )


# --- cell helpers ----------------------------------------------------------


def _cell(cells: pd.Series, col: int | None) -> Any:
    if col is None or col >= len(cells):
        return None
    value = cells.iloc[col]
    return None if _blank(value) else value


def _blank(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def _is_dash(value: Any) -> bool:
    return isinstance(value, str) and value.strip() == "-"


def _text(value: Any) -> str:
    return "" if _blank(value) else str(value).strip()


def _clean(value: Any) -> Any:
    """Strip text cells; keep other values; blank becomes None."""
    if _blank(value):
        return None
    return value.strip() if isinstance(value, str) else value


def _number(value: Any) -> float | None:
    """The cell as a float, or None when blank or not a number."""
    if _blank(value) or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).strip().replace(",", ""))
    except ValueError:
        return None
