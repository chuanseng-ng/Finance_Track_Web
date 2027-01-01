"""Importer tests against the real workbook layouts (synthetic data).

Month sheets open with a category summary block. The 2020-2023 layout puts
a "Recurring Payments" table beside the expense table; every layout has a
daily-total table with a second ``Date`` column. From 2024 a Recurring sheet
lists the recurring payments instead.
"""

import io
from datetime import datetime

import openpyxl
import pytest

from db_import.db_import import (
    BlankPriceError,
    find_blank_prices,
    month_name_to_int,
    parse_fx_remark,
    update_database_from_excel,
)
from setup.setup_db import get_db

MAIN = [None, "Date", "Category", "Item", "Location", "Price", "Remarks"]


def _book(sheets):
    """Workbook bytes from {sheet name: list of rows}."""
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for row in rows:
            ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def _summary_2024(month):
    """The 2024+ summary block: rows 1-8, expense header on row 9."""
    return [
        [None, "Month", month, "Grand Total", -1],
        [None, "Category", "Food", "Groceries", "Transportation"],
        [None, "Routine", 1, 2, 3],
        [None, 1, 1, 1, 1],
        [None, 2, 2, 2, 2],
        [None, "Current", 1, 1, 1],
        [None, "Total", 1, 1, 1],
        [],
    ]


def _month_2024(month, rows, days=()):
    """A 2024+ month sheet; *days* fill the daily-total table (col P, Q)."""
    header = MAIN + [None] * 8 + ["Date", "Total Spending"]
    body = []
    for i in range(max(len(rows), len(days))):
        main = list(rows[i]) if i < len(rows) else [None] * 6
        line = [None, *main] + [None] * 8
        if i < len(days):
            line += [days[i], -1]
        body.append(line)
    return _summary_2024(month) + [header] + body


def _month_2020(month, rows, side):
    """A 2020-2023 month sheet with the Recurring Payments side table."""
    head = [
        [None, "Month", month, "Grand Total", -1],
        [None, "Category", "Food", "Groceries"],
        [None, "Total", 1, 2],
        [None, None, None, None, None, None, None, None, "Recurring Payments"],
        MAIN
        + [None, "Category", "Item", "Location", "Price", "Remarks"]
        + [None, None, "Date", "Total Spending"],
    ]
    body = []
    for i in range(max(len(rows), len(side))):
        main = list(rows[i]) if i < len(rows) else [None] * 6
        extra = list(side[i]) if i < len(side) else [None] * 5
        body.append([None, *main, None, *extra])
    return head + body


def _recurring(price_header, rows):
    header = [
        None,
        "Category",
        "Item",
        "Location",
        price_header,
        "Start Month",
        "Start Month (Num)",
        "Start Year",
        "End Month",
        "End Month (Num)",
        "End Year",
        "Remarks",
    ]
    return [[], header] + [[None, *r] for r in rows]


def _open(category, item, price, month, year, remarks=None):
    """A Recurring-sheet row starting *month* *year* with no end."""
    return [category, item, item, price, month, None, year, "-", None, "-", remarks]


def _rows(sql, params=()):
    conn = get_db()
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def _day(y, m, d):
    return datetime(y, m, d)


def _lunch(day):
    return [day, "Food", "Lunch", "Hawker", -4, None]


def test_month_names_and_fx_remarks():
    assert month_name_to_int("Sept") == 9
    assert month_name_to_int("September") == 9
    assert month_name_to_int("june") == 6
    assert month_name_to_int("Marx") is None
    assert parse_fx_remark("316.97 RMB") == (316.97, "CNY")
    assert parse_fx_remark("8505 NTD") == (8505.0, "TWD")
    assert parse_fx_remark("-20 usd") == (20.0, "USD")
    assert parse_fx_remark("Claimed") is None


def test_2024_layout_with_daily_totals(tmp_db_dir):
    """The repeated Date header (daily totals) does not break the import."""
    shoes = [_day(2024, 3, 1), "Shopping", "Shoes", "Taobao", -63.4, "316.97 RMB"]
    book = _book(
        {
            "Template": _month_2024("Month", [[None, "Food", "x", "y", -1, None]]),
            "Summary": [[None, "Month", "Total"], [None, _day(2024, 3, 1), -5]],
            "March": _month_2024(
                "March",
                [shoes, [_day(2024, 3, 2), "Food", "Lunch", "Hawker", -5.5, None]],
                days=[_day(2024, 3, d) for d in range(1, 32)],
            ),
        }
    )
    update_database_from_excel(book)
    assert _rows(
        "SELECT date, item, price, currency, price_sgd FROM expenses ORDER BY id"
    ) == [
        ("2024-03-01", "Shoes", 31697, "CNY", 6340),
        ("2024-03-02", "Lunch", 550, "SGD", 550),
    ]


def test_2020_side_table_becomes_recurring_and_salary(tmp_db_dir):
    """Side-table rows merge into one recurring row per run of months."""
    mobile = ["Telecommunication", "Mobile plan", "Telco", -20, None]
    salary = ["Work", "Bonded Monthly Salary", "Employer", 3000, None]
    insurance = ["Personal", "Insurance", "Insurer", -50, None]
    book = _book(
        {
            "January": _month_2020(
                "January", [_lunch(_day(2021, 1, 3))], [mobile, insurance, salary]
            ),
            "Feburary": _month_2020(
                "February", [_lunch(_day(2021, 2, 3))], [mobile, salary]
            ),
        }
    )
    update_database_from_excel(book)
    assert _rows(
        "SELECT item, start_date, end_date, ori_price, price_sgd"
        " FROM recurring_expenses ORDER BY item"
    ) == [
        ("Insurance", "2021-01-01", "2021-01-01", 5000, 5000),
        ("Mobile plan", "2021-01-01", "2021-02-01", 2000, 2000),
    ]
    assert _rows("SELECT start_date, end_date, amount FROM salary") == [
        ("2021-01-01", "2021-02-28", 300000)
    ]
    assert len(_rows("SELECT id FROM expenses")) == 2


def test_side_runs_continue_across_workbooks(tmp_db_dir):
    """December's run and the next workbook's January run become one row."""
    side = [["Telecommunication", "Mobile plan", "Telco", -20, None]]
    dec = _month_2020("December", [_lunch(_day(2021, 12, 1))], side)
    jan = _month_2020("January", [_lunch(_day(2022, 1, 1))], side)
    update_database_from_excel(_book({"December": dec}))
    update_database_from_excel(_book({"January": jan}))
    assert _rows("SELECT start_date, end_date, ori_price FROM recurring_expenses") == [
        ("2021-12-01", "2022-01-01", 2000)
    ]


def test_recurring_sheet_price_month_and_sept(tmp_db_dir):
    """2026+ 'Price (Month)' header and 4-letter 'Sept' start months."""
    book = _book(
        {
            "Recurring": _recurring(
                "Price (Month)",
                [
                    _open("Others", "Streaming", -10.66, "Sept", 2026),
                    _open("Personal", "Insurance", -30, "-", "-", "42110 JPY"),
                ],
            ),
            # No expenses yet: the year comes from the daily-total dates.
            "January": _month_2024("January", [], days=[_day(2027, 1, 1)]),
        }
    )
    update_database_from_excel(book)
    assert _rows(
        "SELECT item, start_date, end_date, ori_price, currency, price_sgd"
        " FROM recurring_expenses ORDER BY item"
    ) == [
        ("Insurance", "2027-01-01", "", 4211000, "JPY", 3000),
        ("Streaming", "2026-09-01", "", 1066, "SGD", 1066),
    ]


def test_new_price_ends_the_old_open_row(tmp_db_dir):
    """A later workbook's new price closes the old open-ended row."""
    old = _book(
        {"Recurring": _recurring("Price", [_open("Others", "TV", -10, "Jan", 2024)])}
    )
    new = _book(
        {"Recurring": _recurring("Price", [_open("Others", "TV", -12, "Jan", 2025)])}
    )
    update_database_from_excel(old)
    update_database_from_excel(new)
    new.seek(0)
    update_database_from_excel(new)
    assert _rows(
        "SELECT start_date, end_date, ori_price, price_sgd FROM recurring_expenses"
        " ORDER BY id"
    ) == [("2024-01-01", "2024-12-01", 1000, 1000), ("2025-01-01", "", 1200, 1200)]


def test_salary_periods_close_the_previous_one(tmp_db_dir):
    for year, amount in ((2024, 4000), (2025, 4500)):
        row = _open("Work", "Monthly Salary", amount, "Feb", year)
        update_database_from_excel(_book({"Recurring": _recurring("Price", [row])}))
    assert _rows("SELECT start_date, end_date, amount FROM salary ORDER BY id") == [
        ("2024-02-01", "2025-01-31", 400000),
        ("2025-02-01", "", 450000),
    ]
    assert _rows("SELECT id FROM recurring_expenses") == []


def test_identical_rows_are_all_kept(tmp_db_dir):
    """Two identical same-day purchases are two rows; re-import adds none."""
    trip = [_day(2025, 5, 2), "Transportation", "Bus", "SMRT", -1.19, None]
    update_database_from_excel(_book({"May": _month_2024("May", [trip, trip])}))
    update_database_from_excel(_book({"May": _month_2024("May", [trip, trip])}))
    assert len(_rows("SELECT id FROM expenses")) == 2


def _blank_book():
    return _book(
        {
            "Recurring": _recurring(
                "Price", [_open("Others", "Gym", None, "Jan", 2025)]
            ),
            "March": _month_2024(
                "March",
                [
                    [_day(2025, 3, 1), "Food", "Lunch", "Hawker", -5, None],
                    [_day(2025, 3, 2), "Food", "Dinner", "Hawker", None, None],
                    [_day(2025, 3, 3), "Food", "Snack", "Kiosk", "abc", None],
                ],
            ),
        }
    )


def test_blank_prices_are_reported_and_nothing_is_imported(tmp_db_dir):
    with pytest.raises(BlankPriceError) as exc:
        update_database_from_excel(_blank_book())
    found = [(r.sheet, r.row, r.kind, r.item, r.value) for r in exc.value.rows]
    assert found == [
        ("March", 11, "expense", "Dinner", ""),
        ("March", 12, "expense", "Snack", "abc"),
        ("Recurring", 3, "recurring", "Gym", ""),
    ]
    assert found == [
        (r.sheet, r.row, r.kind, r.item, r.value)
        for r in find_blank_prices(_blank_book())
    ]
    assert _rows("SELECT id FROM expenses") == []
    assert _rows("SELECT id FROM recurring_expenses") == []


def test_price_overrides_fill_the_blanks(tmp_db_dir):
    overrides = {("March", 11): "7.80", ("March", 12): 2, ("Recurring", 3): "45"}
    update_database_from_excel(_blank_book(), overrides)
    assert _rows("SELECT item, price_sgd FROM expenses ORDER BY id") == [
        ("Lunch", 500),
        ("Dinner", 780),
        ("Snack", 200),
    ]
    assert _rows("SELECT item, price_sgd FROM recurring_expenses") == [("Gym", 4500)]


def test_missing_override_still_raises(tmp_db_dir):
    with pytest.raises(BlankPriceError) as exc:
        update_database_from_excel(_blank_book(), {("March", 11): "7.80"})
    assert [r.row for r in exc.value.rows] == [12, 3]


def test_older_workbook_does_not_overlap_later_salaries(tmp_db_dir):
    """Importing (or re-importing) an old year keeps the newer salary's dates."""
    for year, amount in ((2025, 4500), (2024, 4000), (2024, 4000)):
        row = _open("Work", "Monthly Salary", amount, "Feb", year)
        update_database_from_excel(_book({"Recurring": _recurring("Price", [row])}))
    assert _rows(
        "SELECT start_date, end_date, amount FROM salary ORDER BY start_date"
    ) == [("2024-02-01", "2025-01-31", 400000), ("2025-02-01", "", 450000)]


def test_import_returns_the_number_of_rows_added(tmp_db_dir):
    book = {"May": _month_2024("May", [_lunch(_day(2025, 5, 2))])}
    assert update_database_from_excel(_book(book)) == 1
    assert update_database_from_excel(_book(book)) == 0
