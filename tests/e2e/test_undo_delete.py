"""E2E: delete -> Undo toast, and restore from the "Recently deleted" page."""

from __future__ import annotations

import re
from datetime import datetime, timedelta

import pytest
from playwright.sync_api import Page, expect

from tests.e2e.ui import (
    add_expense_via_dashboard,
    dashboard_spending,
    expense_row,
    open_expenses,
)

pytestmark = pytest.mark.e2e


def test_delete_expense_then_undo(logged_in_page: Page) -> None:
    page = logged_in_page
    before = dashboard_spending(page)
    add_expense_via_dashboard(page, item="Kite", price="21.00", location="Beach")

    open_expenses(page)
    row = expense_row(page, "Kite")
    expect(row).to_have_count(1)
    # The confirm() dialog is accepted by the page fixture.
    row.get_by_role("button", name="Delete").click()
    expect(row).to_have_count(0)

    toast = page.locator(".toast", has_text="Expense deleted.")
    expect(toast).to_be_visible()
    with page.expect_navigation():
        toast.get_by_role("button", name="Undo").click()

    restored = expense_row(page, "Kite")
    expect(restored).to_have_count(1)
    expect(restored.locator(".cell-price")).to_have_text("21.00")
    assert dashboard_spending(page) == pytest.approx(before + 21.0)


def test_delete_expense_then_restore_from_recently_deleted(
    logged_in_page: Page,
) -> None:
    page = logged_in_page
    add_expense_via_dashboard(page, item="Lantern", price="8.40", location="Market")

    open_expenses(page)
    expense_row(page, "Lantern").get_by_role("button", name="Delete").click()
    expect(expense_row(page, "Lantern")).to_have_count(0)

    page.get_by_role("link", name="Recently deleted").click()
    expect(page.get_by_role("heading", name="Recently Deleted")).to_be_visible()
    deleted = page.locator("tbody tr").filter(has_text="Lantern @ Market")
    expect(deleted).to_have_count(1)
    expect(deleted.locator(".cell-amount")).to_have_text("8.40 SGD")

    deleted.get_by_role("button", name="Restore").click()
    expect(deleted).to_have_count(0)
    expect(page.locator(".toast", has_text="Restored.")).to_be_visible()

    open_expenses(page)
    expect(expense_row(page, "Lantern")).to_have_count(1)
    page.goto("/deleted")
    expect(page.locator("tbody tr").filter(has_text="Lantern")).to_have_count(0)


def test_delete_permanently_from_recently_deleted(logged_in_page: Page) -> None:
    page = logged_in_page
    add_expense_via_dashboard(page, item="Balloon", price="2.00", location="Fair")
    open_expenses(page)
    expense_row(page, "Balloon").get_by_role("button", name="Delete").click()
    expect(expense_row(page, "Balloon")).to_have_count(0)

    page.goto("/deleted")
    deleted = page.locator("tbody tr").filter(has_text="Balloon @ Fair")
    deleted.get_by_role("button", name="Delete permanently").click()
    expect(deleted).to_have_count(0)
    page.reload()
    expect(page.locator("tbody tr").filter(has_text="Balloon")).to_have_count(0)


@pytest.mark.browser_context_args(timezone_id="Asia/Singapore")
def test_recently_deleted_shows_local_time(logged_in_page: Page) -> None:
    """deleted_at (stored UTC) is shown in the browser's zone (UTC+8 here)."""
    page = logged_in_page
    add_expense_via_dashboard(page, item="Compass", price="5.00", location="Store")
    open_expenses(page)
    expense_row(page, "Compass").get_by_role("button", name="Delete").click()
    expect(expense_row(page, "Compass")).to_have_count(0)

    page.goto("/deleted")
    stamp = (
        page.locator("tbody tr")
        .filter(has_text="Compass @ Store")
        .locator("time[data-ft-localtime]")
    )
    expect(stamp).to_have_class(re.compile(r"\bft-localized\b"))
    iso = stamp.get_attribute("datetime")
    assert iso and iso.endswith("Z")
    utc = datetime.strptime(iso, "%Y-%m-%dT%H:%M:%SZ")
    local = (utc + timedelta(hours=8)).strftime("%Y-%m-%d %H:%M:%S")
    expect(stamp).to_have_text(f"{local} GMT+8")
    # The raw UTC text survives only as the hover title.
    assert stamp.get_attribute("title") == f"{utc:%Y-%m-%d %H:%M:%S} UTC"
