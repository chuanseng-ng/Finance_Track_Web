"""Shared UI helpers for the end-to-end tests (drive the real page controls)."""

from __future__ import annotations

import re
from datetime import date

from playwright.sync_api import Locator, Page, expect


def today() -> date:
    return date.today()


def this_month_day(day: int = 1) -> str:
    """A date in the current month (the dashboard only counts this month)."""
    return today().replace(day=day).isoformat()


def dashboard_spending(page: Page) -> float:
    """Return the dashboard's "Current Month's Spending" figure (SGD)."""
    page.goto("/")
    text = page.locator(".metric-value").first.inner_text()
    match = re.search(r"-?\d+(?:\.\d+)?", text.replace(",", ""))
    assert match, f"no amount in {text!r}"
    return float(match.group())


def add_expense_via_dashboard(
    page: Page,
    *,
    item: str,
    price: str,
    category: str = "Food",
    location: str = "Shop",
    on: str | None = None,
    currency: str = "SGD",
) -> None:
    """Submit the dashboard's "Add an Expense" quick-add form."""
    page.goto("/")
    form = page.locator("#expense-form")
    form.locator("#date").fill(on or this_month_day())
    form.locator("#category").fill(category)
    form.locator("#item").fill(item)
    form.locator("#location").fill(location)
    form.locator("#price").fill(price)
    form.locator("#currency").fill(currency)
    with page.expect_event("dialog") as dialog_info:
        form.get_by_role("button", name="Add Expense").click()
    assert dialog_info.value.message == "Expense added successfully"


def expense_row(page: Page, item: str) -> Locator:
    """The /expenses table row whose Item cell is exactly *item*."""
    return page.locator("tbody tr").filter(
        has=page.locator("td.cell-item", has_text=re.compile(rf"^{re.escape(item)}$"))
    )


def open_expenses(page: Page, year: int | None = None) -> None:
    page.goto("/expenses" if year is None else f"/expenses?year={year}")
    expect(page.get_by_role("heading", name="Expense List")).to_be_visible()
