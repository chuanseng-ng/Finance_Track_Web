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


def ensure_category(page: Page, name: str) -> None:
    """List category *name* through Admin > Categories (logging in as admin).

    Forms offer only listed categories; tests use their own names so they stay
    independent on the shared server.
    """
    from tests.e2e.conftest import PASSWORD, USERNAME

    page.goto("/admin/categories")
    if "/admin/login" in page.url:
        page.fill("#username", USERNAME)
        page.fill("#password", PASSWORD)
        page.get_by_role("button", name="Login").click()
        expect(page).to_have_url(re.compile(r"/admin/categories$"))
    names = page.locator("td.cell-name", has_text=re.compile(rf"^{re.escape(name)}$"))
    if names.count() == 0:
        page.fill("#new-category", name)
        page.get_by_role("button", name="Add", exact=True).click()
        added = page.locator(".alert-success")
        expect(added).to_contain_text(f"Added category '{name}'")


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
    """Submit the dashboard's "Add an Expense" quick-add form.

    A *category* not in the drop-down is first added under Admin > Categories.
    """
    page.goto("/")
    form = page.locator("#expense-form")
    if form.locator(f'#category option[value="{category}"]').count() == 0:
        ensure_category(page, category)
        page.goto("/")
    form.locator("#date").fill(on or this_month_day())
    form.locator("#category").select_option(category)
    form.locator("#item").fill(item)
    form.locator("#location").fill(location)
    form.locator("#price").fill(price)
    form.locator("#currency").select_option(currency)
    form.get_by_role("button", name="Add Expense").click()
    expect_toast(page, "Expense added successfully")
    # The form clears Item once the add is done, then the totals refresh.
    expect(form.locator("#item")).to_have_value("")
    expect(page.locator("body[data-ft-refreshing]")).to_have_count(0)


def expect_toast(page: Page, text: str) -> Locator:
    """The newest toast (quick adds, saves, errors) says *text*."""
    toast = page.locator(".ft-toast").last
    expect(toast).to_contain_text(text)
    return toast


def expense_row(page: Page, item: str) -> Locator:
    """The /expenses table row whose Item cell is exactly *item*."""
    return page.locator("tbody tr").filter(
        has=page.locator("td.cell-item", has_text=re.compile(rf"^{re.escape(item)}$"))
    )


def open_expenses(page: Page, year: int | None = None) -> None:
    page.goto("/expenses" if year is None else f"/expenses?year={year}")
    expect(page.get_by_role("heading", name="Expense List")).to_be_visible()
