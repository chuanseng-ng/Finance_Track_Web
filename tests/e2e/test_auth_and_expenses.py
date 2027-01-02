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
    expect_toast,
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
    expect(page.locator("#ft-month-title")).to_have_text(today().strftime("%B %Y"))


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
    # An SGD amount is shown once, without the "12.34 SGD ->" conversion.
    expect(row.locator(".cell-price")).to_have_count(0)
    expect(row.locator(".cell-sgd")).to_have_text("SGD 12.34")


def test_quick_add_validation_error_shows_server_message(
    logged_in_page: Page,
) -> None:
    """A rejected quick-add shows the server's ``error`` text in the form."""
    page = logged_in_page
    page.goto("/")

    # Expense form: the drop-down offers only valid codes, so add a bogus one
    # the way a stale page or a crafted request might send it.
    form = page.locator("#expense-form")
    form.locator("#date").fill(this_month_day())
    form.locator("#category").select_option("Food")
    form.locator("#item").fill("Bagel")
    form.locator("#location").fill("Bakery")
    form.locator("#price").fill("3.00")
    form.locator("#currency").evaluate(
        "s => { s.add(new Option('XYZ', 'XYZ')); s.value = 'XYZ'; }"
    )
    form.get_by_role("button", name="Add Expense").click()
    expect(form.get_by_role("alert")).to_have_text("Unsupported currency code: XYZ")
    # A failed add keeps what was typed.
    expect(form.locator("#item")).to_have_value("Bagel")

    # Recurring form (Recurring page): end date before start date.
    page.goto("/recurring")
    page.locator("#add-recurring").evaluate("d => { d.open = true; }")
    form = page.locator("#recurring-form")
    form.locator("#start_date").fill(this_month_day(10))
    form.locator("#end_date").fill(this_month_day(1))
    form.locator("#recurring_category").select_option("Bills")
    form.locator("#recurring_item").fill("Phone")
    form.locator("#recurring_location").fill("Telco")
    form.locator("#recurring_price").fill("30")
    form.get_by_role("button", name="Add Recurring Expense").click()
    expect(form.get_by_role("alert")).to_have_text(
        "The end date must not be before the start date."
    )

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
    expect(moved.locator(".cell-date time")).to_have_attribute("datetime", moved_date)
    expect(moved.locator(".cell-price_sgd")).to_have_text("6.25")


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


def test_quick_add_updates_the_dashboard_in_place(logged_in_page: Page) -> None:
    """After an add the totals refresh without a reload; Item and Cost clear,
    Date, Category and Currency stay for the next entry."""
    page = logged_in_page
    page.goto("/")
    form = page.locator("#expense-form")
    # The date defaults to today.
    expect(form.locator("#date")).to_have_value(today().isoformat())
    spending = page.locator("#ft-dashboard-live .metric-value").first
    before = float(spending.inner_text().replace("SGD", "").strip())

    page.evaluate("window.__noReload = true")
    form.locator("#category").select_option("Food")
    form.locator("#item").fill("Croissant")
    form.locator("#location").fill("Bakery")
    form.locator("#price").fill("4.25")
    form.locator("#currency").select_option("SGD")
    form.get_by_role("button", name="Add Expense").click()
    expect_toast(page, "Expense added successfully")
    expect(spending).not_to_have_text(f"SGD{before:.2f}")
    after = float(
        page.locator("#ft-dashboard-live .metric-value")
        .first.inner_text()
        .replace("SGD", "")
        .strip()
    )
    assert round(after - before, 2) == 4.25
    assert page.evaluate("window.__noReload") is True  # no page reload
    expect(form.locator("#item")).to_have_value("")
    expect(form.locator("#price")).to_have_value("")
    expect(form.locator("#date")).to_have_value(today().isoformat())
    expect(form.locator("#category")).to_have_value("Food")
    expect(page.locator(".ft-legend-name", has_text="Food")).to_be_visible()


def test_currency_and_category_are_remembered(logged_in_page: Page) -> None:
    page = logged_in_page
    add_expense_via_dashboard(
        page, item="Ramen", category="Food", price="900", currency="JPY"
    )
    page.goto("/")
    form = page.locator("#expense-form")
    expect(form.locator("#currency")).to_have_value("JPY")
    # Typing an item used before suggests its category.
    form.locator("#category").evaluate("s => { s.value = ''; }")
    form.locator("#item").fill("ramen")
    expect(form.locator("#category")).to_have_value("Food")
    page.goto("/income")
    expect(page.locator("#salary_currency")).to_have_value("JPY")
    page.locator("#salary_currency").select_option("SGD")


def test_navbar_logout(logged_in_page: Page) -> None:
    page = logged_in_page
    page.goto("/expenses")
    page.locator("#nav-logout").click()
    expect(page).to_have_url(re.compile(r"/login"))
    expect(page.locator(".alert-success")).to_contain_text("Logged out successfully.")
