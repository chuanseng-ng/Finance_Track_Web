"""E2E: login gate and the expense add / edit / delete / export flows."""

from __future__ import annotations

import csv
import io
import re

import pytest
from playwright.sync_api import Page, expect

from tests.e2e.conftest import PASSWORD, USERNAME, login
from tests.e2e.ui import (
    add_expense_via_dashboard,
    dashboard_spending,
    expense_row,
    open_expenses,
    this_month_day,
    today,
)

pytestmark = pytest.mark.e2e


def test_login_gate(page: Page) -> None:
    page.goto("/")
    expect(page).to_have_url(re.compile(r"/login\?next=(/|%2F)$"))

    login(page, USERNAME, "wrong-password")
    expect(page.locator(".alert-danger")).to_contain_text(
        "Invalid username or password."
    )
    expect(page).to_have_url(re.compile(r"/login"))

    login(page, USERNAME, PASSWORD)
    expect(page).to_have_url(re.compile(r"/$"))
    expect(page.get_by_text("Current Month's Spending")).to_be_visible()


def test_add_expense_via_dashboard(logged_in_page: Page) -> None:
    page = logged_in_page
    before = dashboard_spending(page)

    add_expense_via_dashboard(
        page, item="Sandwich", price="12.34", category="Food", location="Deli"
    )

    assert dashboard_spending(page) == pytest.approx(before + 12.34)
    open_expenses(page)
    row = expense_row(page, "Sandwich")
    expect(row).to_have_count(1)
    expect(row.locator(".cell-category")).to_have_text("Food")
    expect(row.locator(".cell-location")).to_have_text("Deli")
    expect(row.locator(".cell-price")).to_have_text("12.34")
    expect(row.locator(".cell-currency")).to_have_text("SGD")
    expect(row.locator(".cell-price_sgd")).to_have_text("12.34")


def test_quick_add_validation_error_shows_server_message(
    logged_in_page: Page,
) -> None:
    """A rejected quick-add alerts the server's ``error`` text, not "undefined"."""
    page = logged_in_page
    messages: list[str] = []
    page.on("dialog", lambda dialog: messages.append(dialog.message))
    page.goto("/")

    # Expense form: the browser accepts any currency text; the server rejects it.
    form = page.locator("#expense-form")
    form.locator("#date").fill(this_month_day())
    form.locator("#category").fill("Food")
    form.locator("#item").fill("Bagel")
    form.locator("#location").fill("Bakery")
    form.locator("#price").fill("3.00")
    form.locator("#currency").fill("XYZ")
    with page.expect_event("dialog"):
        form.get_by_role("button", name="Add Expense").click()

    # Recurring form: end date before start date.
    form = page.locator("#recurring-form")
    form.locator("#start_date").fill(this_month_day(10))
    form.locator("#end_date").fill(this_month_day(1))
    form.locator("#recurring_category").fill("Bills")
    form.locator("#recurring_item").fill("Phone")
    form.locator("#recurring_location").fill("Telco")
    form.locator("#recurring_price").fill("30")
    with page.expect_event("dialog"):
        form.get_by_role("button", name="Add Recurring Expense").click()

    assert messages == [
        "Unsupported currency code: XYZ",
        "end_date must not be before start_date.",
    ]
    open_expenses(page)
    expect(expense_row(page, "Bagel")).to_have_count(0)


def _save_edit_modal(page: Page) -> None:
    modal = page.locator("#editModal")
    with page.expect_navigation():
        modal.get_by_role("button", name="Save").click()


def test_edit_expense_price_and_move_to_previous_year(logged_in_page: Page) -> None:
    page = logged_in_page
    add_expense_via_dashboard(page, item="Coffee", price="4.50", location="Cafe")

    open_expenses(page)
    row = expense_row(page, "Coffee")
    row.get_by_role("button", name="Edit").click()
    modal = page.locator("#editModal")
    expect(modal).to_be_visible()
    expect(modal.locator("#edit-price")).to_have_value("4.5")
    modal.locator("#edit-price").fill("6.25")
    _save_edit_modal(page)

    row = expense_row(page, "Coffee")
    expect(row.locator(".cell-price")).to_have_text("6.25")
    expect(row.locator(".cell-price_sgd")).to_have_text("6.25")

    # Changing the date into the previous year lists the row under that year.
    prev_year = today().year - 1
    moved_date = f"{prev_year}-06-15"
    row.get_by_role("button", name="Edit").click()
    expect(modal).to_be_visible()
    modal.locator("#edit-date").fill(moved_date)
    _save_edit_modal(page)

    expect(expense_row(page, "Coffee")).to_have_count(0)
    open_expenses(page, prev_year)
    moved = expense_row(page, "Coffee")
    expect(moved).to_have_count(1)
    expect(moved.locator(".cell-date")).to_have_text(moved_date)
    expect(moved.locator(".cell-price")).to_have_text("6.25")


def test_delete_expense(logged_in_page: Page) -> None:
    page = logged_in_page
    add_expense_via_dashboard(page, item="Umbrella", price="15.00", location="Mall")

    open_expenses(page)
    row = expense_row(page, "Umbrella")
    expect(row).to_have_count(1)
    # The confirm() dialog is accepted by the page fixture.
    row.get_by_role("button", name="Delete").click()
    expect(row).to_have_count(0)

    page.reload()
    expect(expense_row(page, "Umbrella")).to_have_count(0)


def test_export_csv(logged_in_page: Page) -> None:
    page = logged_in_page
    add_expense_via_dashboard(
        page, item="Notebook", price="3.25", category="Stationery", location="Bookshop"
    )

    open_expenses(page)
    with page.expect_download() as download_info:
        page.get_by_role("link", name="Export CSV").click()
    download = download_info.value
    assert download.suggested_filename == f"expenses_{today().year}.csv"

    path = download.path()
    with open(path, encoding="utf-8", newline="") as fh:
        content = fh.read()
    reader = csv.DictReader(io.StringIO(content))
    assert reader.fieldnames is not None
    for column in ("date", "category", "item", "location", "price", "currency"):
        assert column in reader.fieldnames
    assert "price_sgd" in reader.fieldnames
    rows = [r for r in reader if r["item"] == "Notebook"]
    assert len(rows) == 1
    row = rows[0]
    assert row["category"] == "Stationery"
    assert row["location"] == "Bookshop"
    assert row["currency"] == "SGD"
    assert float(row["price"]) == pytest.approx(3.25)
    assert float(row["price_sgd"]) == pytest.approx(3.25)
